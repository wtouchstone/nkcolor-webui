from __future__ import annotations

import http.client
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def live_server(tmp_path):
    port = _free_port()
    script = (
        "from pathlib import Path; from nkcolor_webui.app import serve; "
        f"serve(None, '127.0.0.1', {port}, 'secret', "
        f"'missing-nkscan', Path({str(tmp_path)!r}))"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stdout, stderr = process.communicate()
            raise AssertionError(f"server exited early\n{stdout}\n{stderr}")
        try:
            with urlopen(base + "/?token=secret", timeout=0.5) as response:
                if response.status == 200:
                    break
        except OSError:
            time.sleep(0.05)
    else:
        process.terminate()
        process.wait(timeout=5)
        raise AssertionError("production HTTP server did not start")
    try:
        yield base, port
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _open(base, path, *, method="GET", body=None, cookie=True):
    headers = {"Cookie": "nkcolor_token=secret"} if cookie else {}
    payload = None if body is None else json.dumps(body).encode()
    if payload is not None:
        headers["Content-Type"] = "application/json"
    return urlopen(
        Request(base + path, data=payload, headers=headers, method=method),
        timeout=3,
    )


def test_production_server_routes_status_project_editor_scanner_and_static(live_server):
    base, _port = live_server
    expected = [
        ("/static/app.js", 200, "text/javascript; charset=utf-8"),
        ("/api/status", 200, "application/json"),
        ("/api/folders", 200, "application/json"),
        ("/api/scanner/job", 200, "application/json"),
    ]
    for path, status, content_type in expected:
        with _open(base, path) as response:
            body = response.read()
            assert response.status == status
            assert response.headers["Content-Type"] == content_type
            assert response.headers["Content-Length"] == str(len(body))
            assert response.headers["Cache-Control"] == "no-store"

    with pytest.raises(HTTPError) as missing_editor:
        _open(base, "/api/analysis-image.jpg")
    assert missing_editor.value.code == 404
    assert missing_editor.value.headers["Content-Type"] == "application/json"

    # Pre-calibration is off by default, so its routes do not exist
    with pytest.raises(HTTPError) as unknown:
        _open(base, "/api/histograms")
    assert unknown.value.code == 404

    with pytest.raises(HTTPError) as invalid_export:
        _open(base, "/api/export", method="POST", body={"items": []})
    assert invalid_export.value.code == 400
    assert json.loads(invalid_export.value.read()) == {
        "error": "select at least one image to export"
    }


def test_production_server_preserves_auth_body_and_not_found_boundaries(live_server):
    base, port = live_server
    with pytest.raises(HTTPError) as unknown:
        _open(base, "/api/not-found")
    assert unknown.value.code == 404
    assert unknown.value.headers["Content-Type"].startswith("text/html")

    with pytest.raises(HTTPError) as malformed:
        urlopen(
            Request(
                base + "/api/ui-state",
                data=b"[",
                headers={"Cookie": "nkcolor_token=secret"},
                method="POST",
            ),
            timeout=3,
        )
    assert malformed.value.code == 400
    assert json.loads(malformed.value.read()) == {
        "error": "Expecting value: line 1 column 2 (char 1)"
    }

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    connection.putrequest("POST", "/api/ui-state")
    connection.putheader("Content-Length", "2000001")
    connection.endheaders()
    response = connection.getresponse()
    try:
        assert response.status == 403
        assert json.loads(response.read()) == {"error": "invalid access token"}
    finally:
        connection.close()
