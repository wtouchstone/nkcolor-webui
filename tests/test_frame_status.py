"""One reader gives a scan frame's status text.

User report, 2026-12-05: "frames on the sidebar say not queue when if the
queue is checked they clearly are. enforce SSOT". The Scan button clears a
frame's queue check when it hands the frame to the scanner. The sidebar read
only that check, so a frame waiting in the scanner queue said "Not queued".
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "frame-status.js"

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-frame-status-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        yield page


def test_a_frame_the_scanner_holds_reads_queued_after_its_check_clears(browser):
    result = browser.evaluate(
        """
        (() => {
          const {text} = NkcolorFrameStatus;
          return {
            waiting: text({frame: 2, queued: false, state: 'queued'}),
            starting: text({frame: 2, queued: false, state: 'starting'}),
            checked: text({frame: 2, queued: true}),
            unchecked: text({frame: 2, queued: false}),
            scanning: text({frame: 2, queued: false, state: 'scanning'}),
            scanned: text({frame: 2, queued: false, state: 'complete', scan_capture_id: 'a', offset: 0}),
            moved: text({frame: 2, queued: false, scan_capture_id: 'a', scan_offset: 0, offset: 3}),
          };
        })()
        """
    )

    assert result == {
        "waiting": "Queued",
        "starting": "Queued",
        "checked": "Queued",
        "unchecked": "Not queued",
        "scanning": "Scanning",
        "scanned": "Scanned",
        "moved": "Position changed",
    }


def test_every_frame_status_reads_the_one_module():
    sources = {
        name: (STATIC / name).read_text()
        for name in ("app.js", "features/frame-library.js", "features/precalibration.js")
    }

    for name, source in sources.items():
        assert "NkcolorFrameStatus" in source, name
        assert "'Not queued'" not in source, name


def test_the_server_and_the_browser_keep_the_same_frame_fields_local(browser):
    """User report, 2026-12-05: "thumbnails are stuck and server is generally
    very slow". Each scan progress update changed the saved UI state, so the
    browser saved it to the server three times a second."""
    from nkcolor_webui.app import LOCAL_SCAN_FRAME_KEYS, sanitize_shared_state

    browser_keys = browser.evaluate("[...NkcolorFrameStatus.localKeys]")
    frame = {"frame": 2, "offset": 3, "queued": False, "state": "scanning", "progress": 0.4,
             "eta_seconds": 30, "activeReplacementStarted": True}

    assert set(browser_keys) == LOCAL_SCAN_FRAME_KEYS
    assert sanitize_shared_state({"scan_frames": [frame]})["scan_frames"] == [{"frame": 2, "offset": 3}]
    assert browser.evaluate(f"NkcolorFrameStatus.shared({json.dumps(frame)})") == {"frame": 2, "offset": 3}


def test_a_shared_frame_update_keeps_the_window_job_fields():
    from browser_harness import running_browser

    with running_browser() as page:
        result = page.evaluate(
            """
            (() => {
              scanFrames.splice(0, scanFrames.length, {frame: 2, offset: 0, queued: false,
                state: 'scanning', progress: 0.4, eta_seconds: 30, rect: [0, 0, 10, 10]});
              const merged = mergeSharedFrames([{frame: 2, offset: 5, rect: [0, 0, 10, 10],
                state: 'complete', progress: 1}]);
              const {queued, state, progress, eta_seconds, offset} = merged[0];
              return {queued, state, progress, eta_seconds, offset};
            })()
            """
        )

    assert result == {"queued": False, "state": "scanning", "progress": 0.4, "eta_seconds": 30, "offset": 5}
