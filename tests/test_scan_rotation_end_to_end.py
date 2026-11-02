"""A frame's rotation reaches its scan, through the real server and page.

User report (2026-10-28): a rotation given to a frame after the thumbnails
was not carried over when the real scan came in. User report (2026-11-01):
a rotation given after Scan was pressed was lost the same way. These tests run the real
web UI server and page with a stand-in nkscan that writes small scans.
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

FAKE_NKSCAN = '''#!{python}
import sys
from pathlib import Path
import numpy as np
import tifffile
args = sys.argv[1:]
if "--version" in args:
    print("nkscan test"); sys.exit(0)
if not args or args[0] != "scan":
    sys.exit(0)
base = Path(args[args.index("--basename") + 1])
import os, time
gate = os.environ.get("NKSCAN_TEST_GATE")
if gate:
    Path(gate + ".waiting").write_text("1")
    while not Path(gate).exists():
        time.sleep(0.05)
count = len(args[args.index("--frames") + 1].split(",")) if "--frames" in args else 1
for n in range(1, count + 1):
    scan = np.full((60, 90, 3), 20000, dtype=np.uint16)
    tifffile.imwrite(f"{{base}}_{{n}}.tiff", scan, photometric="rgb")
    tifffile.imwrite(f"{{base}}_{{n}}_meter_1.tiff", np.full((281, 413, 3), 20000, dtype=np.uint16), photometric="rgb")
    Path(f"{{base}}_{{n}}_meter.txt").write_text(
        "format=nkscan-meter-v2\\nstartup=red:10,green:20,blue:30\\n"
        "pass=1 dpi=285 rows=281 cols=413 bits=14 channels=[1, 2, 3] complete=true "
        "exposures=red:16,green:80,blue:161\\nselected=red:100,green:200,blue:300\\n")
    print(f"wrote {{base}}_{{n}}.tiff", flush=True)
'''

FRAMES = """scanWorkspace.applyJob({state:'complete',kind:'thumbnail',transient:true,items:[],result:{id:'strip',
  frames:[[100,0,6059,3945],[6200,0,12159,3945]],thumbnail:false,thumbnail_bounds:[0,0,20000,3945],
  thumbnail_frames:null,default_offsets:[0,0]}});$('lockPipeline').checked=false;true"""


def _until(page, expression, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = page.evaluate(expression)
        if value:
            return value
        time.sleep(0.25)
    raise AssertionError(f"timed out waiting for {expression}")


@pytest.fixture
def app(tmp_path, monkeypatch):
    import nkcolor_webui.app as application

    nkscan = tmp_path / "nkscan"
    nkscan.write_text(FAKE_NKSCAN.format(python=sys.executable))
    nkscan.chmod(0o755)
    roll = tmp_path / "roll"
    roll.mkdir()
    # The HTTP server looks up the host name at start. Keep the test offline.
    monkeypatch.setattr(socket, "getfqdn", lambda name="": "localhost")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    threading.Thread(
        target=application.serve,
        args=(None, "127.0.0.1", port, "", str(nkscan), tmp_path / "library", roll),
        daemon=True,
    ).start()
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    with running_blank_browser(profile_prefix="nkcolor-rotation-e2e-") as page:
        page.call("Page.enable")
        page.call("Page.navigate", {"url": f"http://127.0.0.1:{port}/"})
        _until(page, "typeof sessionFeature!=='undefined' && sessionFeature.hydrated===true", 30)
        page.evaluate(FRAMES)
        yield page, port


def _scan_all(page, port):
    page.evaluate("scanFeature.scan(scanFrames.filter(f=>f.queued)).catch(e=>window.SCAN_ERROR=String(e));true")
    _until(page, "libraryItems.filter(e=>!e.preview&&String(e.name).startsWith('Scan')).length>=2 || !!window.SCAN_ERROR", 90)
    assert page.evaluate("window.SCAN_ERROR||null") is None
    time.sleep(3)
    shown = page.evaluate(
        "libraryItems.filter(e=>!e.preview&&String(e.name).startsWith('Scan')).sort((a,b)=>a.frame-b.frame)"
        ".map(e=>[e.frame_rotation,savedEditState.read('capture:'+e.id)?.geometry?.quarter_turns])"
    )
    server = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ui-state").read())
    edits = (server["state"] or {}).get("frame_edits", {})
    stored = [
        [item.get("frame_rotation"), edits.get("capture:" + item["id"], {}).get("geometry", {}).get("quarter_turns")]
        for item in sorted(server["library"], key=lambda value: value.get("frame") or 0)
        if not item.get("preview")
    ]
    return shown, stored


def test_a_card_rotation_reaches_the_scan(app):
    page, port = app
    page.evaluate("rotateScanFrame(scanFrames[0],1);true")
    time.sleep(1.5)
    assert page.evaluate("scanFeature.settings().frame_items.map(i=>i.quarter_turns)") == [0, 3]

    shown, stored = _scan_all(page, port)

    assert shown == [[0, 0], [3, 3]]
    assert stored == [[0, 0], [3, 3]]


def test_an_editor_rotation_of_a_preview_reaches_the_scan(app):
    page, port = app
    page.evaluate("previewFrame(scanFrames[0]).catch(e=>window.PREVIEW_ERROR=String(e));true")
    _until(page, "!!scanFrames[0].preview_capture_id || !!window.PREVIEW_ERROR", 60)
    assert page.evaluate("window.PREVIEW_ERROR||null") is None
    time.sleep(1)
    page.evaluate(
        "selectLibraryItem(libraryItems.find(e=>e.id===scanFrames[0].preview_capture_id),true)"
        ".catch(e=>window.SELECT_ERROR=String(e));true"
    )
    _until(page, "activeCapture()===scanFrames[0].preview_capture_id || !!window.SELECT_ERROR", 30)
    time.sleep(3)
    page.evaluate("document.getElementById('rotateCw').click();true")
    time.sleep(1)
    # Clockwise from the default 3 is 2. The frame follows the editor.
    assert page.evaluate("scanFrames[0].quarterTurns") == 2, page.evaluate(
        "[activeCapture(), editorIsAvailable(), state.geometry.quarter_turns, window.SELECT_ERROR||null]"
    )
    assert page.evaluate("scanFeature.settings().frame_items.map(i=>i.quarter_turns)") == [2, 3]

    shown, stored = _scan_all(page, port)

    assert shown == [[2, 2], [3, 3]], stored
    assert stored == [[2, 2], [3, 3]]


def test_a_rotation_made_while_the_scan_runs_reaches_the_scan(app, tmp_path, monkeypatch):
    page, port = app
    gate = tmp_path / "gate"
    monkeypatch.setenv("NKSCAN_TEST_GATE", str(gate))
    page.evaluate("scanFeature.scan(scanFrames.filter(f=>f.queued)).catch(e=>window.SCAN_ERROR=String(e));true")
    deadline = time.monotonic() + 60
    while not Path(str(gate) + ".waiting").exists():
        assert time.monotonic() < deadline, "nkscan never started"
        time.sleep(0.1)
    # Scan was pressed with both frames at the default 3. Turn frame 1 now.
    page.evaluate("rotateScanFrame(scanFrames[0],1);true")
    time.sleep(1.5)
    gate.write_text("go")
    _until(page, "libraryItems.filter(e=>!e.preview&&String(e.name).startsWith('Scan')).length>=2 || !!window.SCAN_ERROR", 90)
    assert page.evaluate("window.SCAN_ERROR||null") is None
    time.sleep(3)
    shown = page.evaluate(
        "libraryItems.filter(e=>!e.preview&&String(e.name).startsWith('Scan')).sort((a,b)=>a.frame-b.frame)"
        ".map(e=>[e.frame_rotation,savedEditState.read('capture:'+e.id)?.geometry?.quarter_turns])"
    )
    server = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ui-state").read())
    edits = (server["state"] or {}).get("frame_edits", {})
    stored = [
        [item.get("frame_rotation"), edits.get("capture:" + item["id"], {}).get("geometry", {}).get("quarter_turns")]
        for item in sorted(server["library"], key=lambda value: value.get("frame") or 0)
        if not item.get("preview")
    ]

    assert shown == [[0, 0], [3, 3]], stored
    assert stored == [[0, 0], [3, 3]]
