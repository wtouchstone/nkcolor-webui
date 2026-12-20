"""Standalone and development launcher for the nkcolor server."""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import List, Optional

from nkcolor import native_core

from . import perf_trace
from .app import serve
from .runtime_logging import configure_logging


LOGGER = logging.getLogger("nkcolor.launcher")

_ACCELERATION_NAMES = {
    "rgb16_lut": "16-bit color table",
    "rgb16_to_rgb8": "16-bit to 8-bit conversion",
}


def default_library() -> Path:
    override = os.environ.get("NKCOLOR_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform.startswith(("darwin", "win")):
        return Path.home() / "Pictures" / "nkcolor" / "app-data"
    data_root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return data_root / "nkcolor" / "app-data"


def bundled_nkscan() -> str:
    name = "nkscan.exe" if os.name == "nt" else "nkscan"
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidate = Path(bundle_root) / "bin" / name
        if candidate.is_file():
            return str(candidate)

    workspace_candidate = Path(__file__).resolve().parents[3] / "nkscan" / "target" / "release" / name
    if workspace_candidate.is_file():
        return str(workspace_candidate)
    return shutil.which(name) or name


def lan_addresses() -> List[str]:
    addresses = set()
    names = {socket.gethostname(), socket.getfqdn()}
    for name in names:
        try:
            for result in socket.getaddrinfo(name, None, socket.AF_INET, socket.SOCK_STREAM):
                addresses.add(result[4][0])
        except OSError:
            pass

    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 80))
        addresses.add(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()

    commands = []
    if sys.platform == "darwin":
        commands = [["/sbin/ifconfig"]]
    elif os.name == "nt":
        commands = [["ipconfig"]]
    else:
        commands = [["ip", "-4", "-o", "addr", "show"]]
    for command in commands:
        try:
            output = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        if os.name == "nt":
            matches = re.findall(r"IPv4[^:]*:\s*(\d+(?:\.\d+){3})", output)
        else:
            matches = re.findall(r"\binet\s+(\d+(?:\.\d+){3})", output)
        addresses.update(matches)

    usable = []
    for value in addresses:
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            continue
        if not address.is_loopback and not address.is_link_local and not address.is_unspecified:
            usable.append(value)
    return sorted(usable, key=lambda value: tuple(int(part) for part in value.split(".")))


def server_urls(host: str, port: int) -> List[str]:
    if host not in ("0.0.0.0", "::", ""):
        return [f"http://{host}:{port}/"]
    return [f"http://127.0.0.1:{port}/"] + [
        f"http://{address}:{port}/" for address in lan_addresses()
    ]


def has_desktop_session() -> bool:
    if os.name == "nt":
        return os.environ.get("SESSIONNAME", "").lower() != "services"
    if sys.platform == "darwin":
        try:
            owner = Path("/dev/console").owner()
        except (OSError, KeyError):
            return False
        return owner not in ("", "root", "loginwindow")
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _open_browser(url: str) -> None:
    try:
        webbrowser.open(url, new=2)
    except Exception as error:
        print(f"Could not open the browser: {error}", flush=True)


BROWSER_CHOICE_FILE = "browser-choice.json"
_QUESTION_COLOUR = "\033[1;33m"
_COLOUR_END = "\033[0m"


def _saved_browser_choice(path: Path) -> Optional[bool]:
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("open_browser")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, bool) else None


def _console_colour() -> bool:
    """Turn on colour codes in a Windows console, and say if colour is wanted."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.name == "nt" and sys.stdout.isatty():
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except (AttributeError, OSError):
            pass
    return True


def _ask_browser_choice(path: Path) -> Optional[bool]:
    """Ask once if the server opens the browser at startup, and save the answer.

    User direction, 2026-11-13: ask on first launch, in a colour that stands
    out, because it is the only question in setup.
    """
    colour = _console_colour()
    question = "Open nkcolor in your default browser each time the server starts? [Y/n] "
    if colour:
        question = f"{_QUESTION_COLOUR}{question}{_COLOUR_END}"
    while True:
        print("", flush=True)
        try:
            answer = input(question).strip().lower()
        except EOFError:
            print("", flush=True)
            return None
        if answer in ("", "y", "yes"):
            choice = True
            break
        if answer in ("n", "no"):
            choice = False
            break
        print("Type y for yes or n for no.", flush=True)
    try:
        path.write_text(json.dumps({"open_browser": choice}) + "\n", encoding="utf-8")
        print(f"nkcolor saved your answer. Delete {path} to see the question again.", flush=True)
    except OSError as error:
        print(f"nkcolor could not save your answer: {error}", flush=True)
    print("", flush=True)
    return choice


def browser_choice(flag: Optional[bool], data_folder: Path) -> bool:
    """Whether the server opens the default browser when it is ready.

    ``--browser`` and ``--no-browser`` decide for this start only. Otherwise
    the saved answer decides. With no saved answer, the server asks when a
    person can answer: a desktop session and a console for input.
    """
    if flag is not None:
        return flag
    path = data_folder / BROWSER_CHOICE_FILE
    saved = _saved_browser_choice(path)
    if saved is not None:
        return saved
    if not has_desktop_session() or not sys.stdin or not sys.stdin.isatty():
        return False
    return bool(_ask_browser_choice(path))


def announce(host: str, port: int, open_browser: bool) -> None:
    urls = server_urls(host, port)
    print("", flush=True)
    print("nkcolor is ready.", flush=True)
    print(f"Open on this machine: {urls[0]}", flush=True)
    if len(urls) > 1:
        print("Open on your local network:", flush=True)
        for url in urls[1:]:
            print(f"  {url}", flush=True)
    else:
        print("No local-network address was found.", flush=True)
    print("Press Ctrl+C to stop the server.", flush=True)
    print("", flush=True)

    if open_browser and has_desktop_session():
        threading.Thread(target=_open_browser, args=(urls[0],), daemon=True).start()
    elif open_browser:
        print("No desktop session was found. The server will continue without a browser.", flush=True)


def print_acceleration_results(native, acceleration) -> None:
    fingerprint = acceleration.get("fingerprint", {})
    gpu_name = fingerprint.get("gpu") or "unavailable"
    if gpu_name not in ("unavailable", "disabled") and not fingerprint.get(
        "gpu_compute", True
    ):
        gpu_name = f"{gpu_name} (compute shaders unavailable)"
    print("Acceleration benchmark:", flush=True)
    print(f"  CPU threads: {native.cpu_threads}", flush=True)
    print(f"  GPU: {gpu_name}", flush=True)
    for operation, details in acceleration.get("operations", {}).items():
        label = _ACCELERATION_NAMES.get(operation, operation)
        for sample in details.get("samples", ()):
            exact = "yes" if sample.get("exact") else "NO"
            print(
                f"  {label}, {int(sample['pixels']):,} pixels: "
                f"CPU {float(sample['cpu_ms']):.3f} ms, "
                f"GPU {float(sample['gpu_ms']):.3f} ms, exact {exact}",
                flush=True,
            )
        backend = str(details.get("backend", "cpu")).upper()
        threshold = details.get("minimum_pixels")
        suffix = f" from {int(threshold):,} pixels" if threshold is not None else ""
        print(f"  {label} selected: {backend}{suffix}", flush=True)
    print("", flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Start the nkcolor scanner and editing server")
    parser.add_argument("--capture", type=Path, help="an nkcolor packed TIFF to edit")
    parser.add_argument("--host", default="0.0.0.0", help="address to listen on")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default="none", help="optional access token, or 'none'")
    parser.add_argument("--nkscan", help="use a different nkscan executable")
    parser.add_argument("--data-folder", type=Path, help="folder for shared nkcolor settings and presets")
    parser.add_argument("--project", type=Path, help="roll folder to open at startup")
    parser.add_argument(
        "--browser", dest="browser", action="store_true", default=None,
        help="open the default browser for this start, without the first-launch question",
    )
    parser.add_argument(
        "--no-browser", dest="browser", action="store_false",
        help="do not open a browser for this start, and do not ask",
    )
    parser.add_argument(
        "--trace", action="store_true", default=False,
        help="write a verbose performance trace beside the server log (also NKCOLOR_TRACE=1)",
    )
    return parser


def report_native_library():
    """Load the native library, log its state, and return it or None.

    The server runs its image work only in the native library (user
    direction, 2026-11-11). When the library does not load, the server still
    starts, so that ``/api/status`` and the log can show the reason, but each
    image step stops with that reason. The server ignores the test switch
    for the Python references.
    """
    if native_core.disallow_test_reference():
        LOGGER.error(
            "The server ignores the environment variable %s. Only tests can use "
            "the Python references.",
            native_core.TEST_REFERENCE_ENV,
        )
    load = native_core.native_load()
    if load.core is None:
        message = native_core.unavailable_message(load)
        LOGGER.error("%s", message)
        print(f"Error: {message}", flush=True)
        return None
    LOGGER.info(
        "The native library %s is loaded. Its SHA-256 is %s, and its core version is %s.",
        load.path,
        load.sha256,
        load.core.version,
    )
    return load.core


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if not 1 <= args.port <= 65535:
        raise SystemExit("--port must be between 1 and 65535")

    data_folder = (args.data_folder or default_library()).expanduser().resolve()
    data_folder.mkdir(parents=True, exist_ok=True)
    try:
        open_browser = browser_choice(args.browser, data_folder)
    except KeyboardInterrupt:
        print("\nnkcolor stopped.", flush=True)
        return 0
    log_path = configure_logging()
    token = secrets.token_urlsafe(18) if args.token == "auto" else ("" if args.token == "none" else args.token)
    nkscan = args.nkscan or bundled_nkscan()

    LOGGER.info("nkcolor server startup")
    LOGGER.info("shared data folder: %s", data_folder)
    LOGGER.info("server log: %s", log_path)
    LOGGER.debug("nkscan executable: %s", nkscan)
    print(f"Server log: {log_path}", flush=True)
    # A full trace asked for from Preferences starts here, once (2026-11-18)
    if perf_trace.take_full_next_start(log_path.parent) or args.trace or perf_trace.requested():
        trace = perf_trace.start(log_path.parent)
        LOGGER.info("performance trace: %s", trace)
        print(f"Performance trace: {trace}", flush=True)
        entry = os.environ.get("NKCOLOR_ENTRY_EPOCH", "")
        perf_trace.event(
            "startup", data_folder=str(data_folder), log=str(log_path), nkscan=str(nkscan),
            project=str(args.project or ""),
            seconds_since_entry=round(time.time() - float(entry), 3) if entry else None,
        )

    with perf_trace.span("startup.native-core"):
        native = report_native_library()
    perf_trace.event(
        "native-core", path=str(getattr(native, "path", "")) or None,
        cpu_threads=getattr(native, "cpu_threads", None),
    )
    if native is not None:
        with perf_trace.span("startup.acceleration-benchmark"):
            acceleration = native.configure_acceleration()
        perf_trace.event("acceleration", result=acceleration)
        LOGGER.info(
            "acceleration cpu_threads=%s gpu=%s choices=%s",
            native.cpu_threads,
            acceleration.get("fingerprint", {}).get("gpu") or "unavailable",
            {
                name: details.get("backend")
                for name, details in acceleration.get("operations", {}).items()
            },
        )
        print_acceleration_results(native, acceleration)

    try:
        return int(
            serve(
                args.capture,
                args.host,
                args.port,
                token,
                nkscan,
                data_folder,
                project=args.project,
                ready=lambda: announce(args.host, args.port, open_browser),
            )
            or 0
        )
    except KeyboardInterrupt:
        print("\nnkcolor stopped.", flush=True)
    return 0
