"""Small Chrome DevTools test harness with no third-party dependency."""

from __future__ import annotations

import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import tempfile
import threading
import time
import zlib
from urllib.parse import urlparse
from urllib.request import urlopen


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
CML4 = Path(__file__).resolve().parents[2] / "nkcolor" / "src" / "nkcolor" / "assets" / "nikon" / "cml4"
_PLAYWRIGHT_CHROMIUM = sorted(
    (Path.home() / "Library" / "Caches" / "ms-playwright").glob(
        "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium"
    ),
    reverse=True,
)
_SYSTEM_CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def _select_chrome(system_chrome, playwright_chromium):
    if playwright_chromium:
        return playwright_chromium[0]
    return system_chrome


CHROME = _select_chrome(_SYSTEM_CHROME, _PLAYWRIGHT_CHROMIUM)


def _chrome_command(debug_port, profile_path, *, browser_path=None):
    browser_path = browser_path or CHROME
    cached_test_browser = browser_path in _PLAYWRIGHT_CHROMIUM
    process_flags = ["--single-process", "--no-zygote"] if cached_test_browser else []
    return [
        str(browser_path),
        "--headless" if cached_test_browser else "--headless=new",
        *process_flags,
        "--disable-gpu",
        "--disable-software-rasterizer",
        "--disable-crash-reporter",
        "--disable-crashpad",
        "--disable-background-networking",
        "--disable-breakpad",
        "--disable-component-update",
        "--disable-default-apps",
        "--disable-extensions",
        "--disable-features=Translate",
        "--disable-sync",
        "--metrics-recording-only",
        "--no-default-browser-check",
        "--no-first-run",
        "--remote-allow-origins=*",
        f"--remote-debugging-port={debug_port}",
        f"--user-data-dir={profile_path}",
        "about:blank",
    ]


def shutdown_browser(page, process, profile, *, timeout=5):
    """Ask Chromium to exit cleanly before using process signals as a fallback."""
    graceful_requested = page is not None
    if page is not None:
        try:
            page.call("Browser.close")
        except (OSError, RuntimeError, ValueError):
            # Chromium can close the DevTools socket before it sends the reply.
            pass
        finally:
            try:
                page.close()
            except OSError:
                pass

    try:
        if graceful_requested:
            process.wait(timeout=timeout)
        elif process.poll() is None:
            raise subprocess.TimeoutExpired(process.args, timeout)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=timeout)
    finally:
        profile.cleanup()


@contextmanager
def running_blank_browser(*, profile_prefix="nkcolor-browser-test-"):
    if not CHROME.is_file():
        raise RuntimeError(f"Google Chrome is required at {CHROME}")
    profile = tempfile.TemporaryDirectory(prefix=profile_prefix)
    debug_socket = socket.socket()
    debug_socket.bind(("127.0.0.1", 0))
    debug_port = debug_socket.getsockname()[1]
    debug_socket.close()
    process = subprocess.Popen(
        _chrome_command(debug_port, profile.name),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    page = None
    try:
        endpoint = f"http://127.0.0.1:{debug_port}/json/list"
        deadline = time.monotonic() + 10
        targets = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(process.stderr.read())
            try:
                with urlopen(endpoint, timeout=0.25) as response:
                    targets = json.load(response)
                if targets:
                    break
            except OSError:
                time.sleep(0.05)
        if not targets:
            raise RuntimeError("Chrome did not expose a page target")
        page = ChromePage(targets[0]["webSocketDebuggerUrl"])
        page.call("Runtime.enable")
        yield page
    finally:
        shutdown_browser(page, process, profile)

def _png_pixel(red, green, blue):
    def chunk(name, data):
        body = name + data
        return struct.pack("!I", len(data)) + body + struct.pack("!I", zlib.crc32(body))

    header = struct.pack("!IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    pixels = zlib.compress(bytes((0, red, green, blue, 255)))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


RED_PNG = _png_pixel(255, 0, 0)
BLUE_PNG = _png_pixel(0, 0, 255)


def _idle_job():
    return {"state": "idle", "kind": "", "log": [], "items": []}


class _TestServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A cancelled stale-image request can close its socket before the slow
        # response is written. That is expected in this harness.
        return


class BrowserTestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        return

    def _write(self, content, content_type, status=200, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    def _json(self, value, status=200):
        self._write(json.dumps(value).encode(), "application/json", status)

    def _ui_state(self, body=None):
        state = body.get("state") if isinstance(body, dict) else None
        return {
            "server_id": "browser-test",
            "revision": 1 if state is not None else 0,
            "author": body.get("author", "") if isinstance(body, dict) else "",
            "state": state,
            "library": [],
            "job": _idle_job(),
            "work": {"active": [], "queued": [], "failed": []},
            "project_path": "",
            "active_capture_id": None,
        }

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._write((STATIC / "index.html").read_bytes(), "text/html")
        if path.startswith("/static/"):
            name = path[len("/static/") :]
            target = STATIC / name
            types = {".css": "text/css", ".js": "text/javascript"}
            if target.is_file() and target.parent in {STATIC, STATIC / "features", STATIC / "styles"}:
                return self._write(target.read_bytes(), types.get(target.suffix, "application/octet-stream"))
        if path in ("/test/cml4-ls5000.bin", "/test/cml4-ls8000.bin"):
            stage1 = (
                (
                    "cml4-ls8000-stage1-input-lut0.bin",
                    "cml4-ls8000-stage1-clut0.bin",
                    "cml4-ls8000-stage1-output-lut0.bin",
                )
                if "ls8000" in path
                else (
                    "cml4-stage1-input-lut0.bin",
                    "cml4-stage1-clut0.bin",
                    "cml4-stage1-output-lut0.bin",
                )
            )
            names = (
                "lch-atan-u16le.bin",
                "lch-sincos-i16le.bin",
                "lch-reciprocal-u16le.bin",
                *stage1,
                "cml4-stage2-input-lut0.bin",
                "cml4-stage2-clut0.bin",
                "cml4-stage2-output-lut0.bin",
            )
            return self._write(b"".join((CML4 / name).read_bytes() for name in names), "application/octet-stream")
        if path == "/test/slow-red.png":
            time.sleep(0.25)
            return self._write(RED_PNG, "image/png")
        if path in {"/test/blue.png", "/api/library/thumbnail.jpg"}:
            return self._write(BLUE_PNG, "image/png")
        if path == "/api/ui-state":
            return self._json(self._ui_state())
        if path == "/api/status":
            return self._json(
                {
                    "editor": False,
                    "active_capture_id": None,
                    "library": [],
                    "nikon_available": False,
                    "cms_supported": False,
                    "direct_scanner": False,
                    "devices": [],
                    "project_path": "",
                    "nkscan_version": "browser test",
                    "export_formats": {"tiff": True, "png": True, "jxl": False},
                    "dust_drivers": {"off": {"available": True}, "nkscan": {"available": True}},
                    "job": _idle_job(),
                }
            )
        if path in {"/api/presets", "/api/scan-presets"}:
            return self._json({"presets": []})
        if path == "/api/scanner/job":
            return self._json(_idle_job())
        if path == "/api/debug-log":
            return self._json({"lines": [], "server_log_path": ""})
        return self._json({})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b""
        body = json.loads(raw) if raw else {}
        if urlparse(self.path).path == "/api/ui-state":
            return self._json(self._ui_state(body))
        return self._json({})


class ChromePage:
    def __init__(self, websocket_url):
        parsed = urlparse(websocket_url)
        self.socket = socket.create_connection((parsed.hostname, parsed.port), timeout=10)
        self.stream = self.socket.makefile("rb")
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        request_target = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        request = (
            f"GET {request_target} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            "Origin: http://localhost\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.socket.sendall(request.encode())
        status = self.stream.readline().decode("latin1")
        while self.stream.readline() not in {b"\r\n", b"\n", b""}:
            pass
        if " 101 " not in status:
            raise RuntimeError(f"Chrome rejected the WebSocket connection: {status.strip()}")
        self.next_id = 0
        self.events = []

    def close(self):
        try:
            self.socket.close()
        finally:
            self.stream.close()

    def _send(self, message):
        payload = json.dumps(message, separators=(",", ":")).encode()
        mask = secrets.token_bytes(4)
        size = len(payload)
        header = bytearray([0x81])
        if size < 126:
            header.append(0x80 | size)
        elif size < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", size))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", size))
        header.extend(mask)
        header.extend(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.socket.sendall(header)

    def _receive(self):
        first, second = self.stream.read(2)
        opcode = first & 0x0F
        size = second & 0x7F
        if size == 126:
            size = struct.unpack("!H", self.stream.read(2))[0]
        elif size == 127:
            size = struct.unpack("!Q", self.stream.read(8))[0]
        if second & 0x80:
            mask = self.stream.read(4)
        else:
            mask = None
        payload = self.stream.read(size)
        if mask:
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        if opcode == 0x9:
            self._send_pong(payload)
            return self._receive()
        if opcode == 0x8:
            raise RuntimeError("Chrome closed the DevTools connection")
        return json.loads(payload)

    def _send_pong(self, payload):
        size = len(payload)
        if size >= 126:
            raise RuntimeError("Unexpected large WebSocket ping")
        mask = secrets.token_bytes(4)
        frame = bytearray([0x8A, 0x80 | size])
        frame.extend(mask)
        frame.extend(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.socket.sendall(frame)

    def call(self, method, params=None):
        self.next_id += 1
        call_id = self.next_id
        self._send({"id": call_id, "method": method, "params": params or {}})
        while True:
            message = self._receive()
            if message.get("id") != call_id:
                self.events.append(message)
                continue
            if "error" in message:
                raise RuntimeError(f"Chrome command {method} failed: {message['error']}")
            return message.get("result", {})

    def evaluate(self, expression, await_promise=True):
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "awaitPromise": await_promise,
                "returnByValue": True,
            },
        )
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            exception = details.get("exception", {})
            raise AssertionError(exception.get("description") or details.get("text") or json.dumps(details))
        return result.get("result", {}).get("value")

    def wait_for(self, expression, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.evaluate(expression):
                return
            time.sleep(0.025)
        raise AssertionError(f"Browser condition did not become true: {expression}")


@contextmanager
def running_browser(*, wait_for_app=True, handler=None):
    if not CHROME.is_file():
        raise RuntimeError(f"Google Chrome is required at {CHROME}")
    server = _TestServer(("127.0.0.1", 0), handler or BrowserTestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with running_blank_browser(profile_prefix="nkcolor-browser-test-") as page:
            page.call("Page.enable")
            url = f"http://127.0.0.1:{server.server_port}/"
            page.call("Page.navigate", {"url": url})
            if wait_for_app:
                try:
                    page.wait_for(
                        "typeof renderFrameLists === 'function' "
                        "&& typeof sessionFeature !== 'undefined' && sessionFeature.hydrated === true",
                        timeout=10,
                    )
                except AssertionError as error:
                    details = page.evaluate(
                        "(async () => ({url: location.href, ready: document.readyState, scripts: [...document.scripts].map(item => item.src), resources: performance.getEntriesByType('resource').map(item => [item.name, item.transferSize]), appBytes: (await (await fetch('/static/app.js')).text()).length, connection: document.getElementById('connection')?.textContent}))()"
                    )
                    exceptions = [event for event in page.events if event.get("method") == "Runtime.exceptionThrown"]
                    raise AssertionError(f"{error}; page={details}; exceptions={exceptions[-3:]}") from error
            yield page
    finally:
        server.shutdown()
        server.server_close()
