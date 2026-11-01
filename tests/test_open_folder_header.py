"""The open-folder header must not switch back to the folder of a finished scan.

User report (2026-10-28): after a roll is scanned into folder A and the user
opens a new folder B, the header switches between A and B without end.
"""

from __future__ import annotations

import time
from urllib.parse import urlparse

import pytest

from browser_harness import CHROME, BrowserTestHandler, _idle_job, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

SCANNED = "/rolls/A finished roll"
OPENED = "/rolls/B new roll"


class _AfterScanHandler(BrowserTestHandler):
    """A server whose project is B and whose last scanner job wrote to A."""

    def _finished_scan(self):
        return {
            "state": "complete",
            "kind": "scan",
            "project": SCANNED,
            "session": SCANNED + "/metadata",
            "log": ["Scan complete."],
            "items": [{"slot": 1, "frame": 1, "kind": "scan", "state": "complete", "progress": 1.0}],
            "captures": [SCANNED + "/Scan (001).tiff"],
        }

    def _ui_state(self, body=None):
        value = super()._ui_state(body)
        value["project_path"] = OPENED
        value["job"] = self._finished_scan()
        return value

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/status":
            return self._json({
                "editor": False,
                "active_capture_id": None,
                "library": [],
                "nikon_available": False,
                "cms_supported": False,
                "direct_scanner": True,
                "devices": [{"name": "LS-50 ED", "location": "usb:1"}],
                "project_path": OPENED,
                "nkscan_version": "browser test",
                "export_formats": {"tiff": True, "png": True, "jxl": False},
                "dust_drivers": {"off": {"available": True}, "nkscan": {"available": True}},
                "job": self._finished_scan(),
            })
        if path == "/api/scanner/status":
            return self._json({
                "media_loaded": True,
                "busy": False,
                "job": self._finished_scan(),
                "devices": [{"name": "LS-50 ED", "location": "usb:1"}],
            })
        if path == "/api/scanner/job":
            return self._json(self._finished_scan())
        return super().do_GET()


def test_the_header_keeps_the_opened_folder_after_a_scan_into_another_folder():
    with running_browser(handler=_AfterScanHandler) as page:
        samples = []
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            samples.append(page.evaluate("document.getElementById('projectName').textContent"))
            time.sleep(0.05)
        polls = page.evaluate(
            "performance.getEntriesByType('resource')"
            ".filter(item => item.name.includes('/api/scanner/status')).length"
        )

    # The scanner status poll ran, so the stale job reached the page many times.
    assert polls >= 3
    settled = samples[len(samples) // 4:]
    switches = sum(1 for before, after in zip(settled, settled[1:]) if before != after)
    assert set(settled) == {OPENED}, f"{switches} switches in 3 s: {sorted(set(settled))}"


def test_only_the_open_folder_owner_writes_the_folder():
    """A structural guard: no feature module can set the open folder."""
    import re
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
    features = sorted((static / "features").glob("*.js"))
    for path in features:
        source = path.read_text()
        assert "currentProjectPath:" not in source, path.name
        if path.name not in ("project.js", "workspace-state.js"):
            assert not re.search(r"\.setProject\(", source.replace("workspace.setProject", "")), path.name
    app = (static / "app.js").read_text()
    assignments = re.findall(r"currentProjectPath=", app)
    # The declaration and applyOpenFolder. A finished Open Folder reads the
    # path back from workspaceState in handleProjectFeature.
    assert len(assignments) == 2, assignments
    assert app.count("({path:currentProjectPath,library:libraryItems}=workspaceState.getProject())") == 1
    assert "throw new Error('Only applyOpenFolder sets the open folder.')" in app
