import json
from pathlib import Path

from nkcolor_webui import app
from saved_records import saved_settings


TESTS = Path(__file__).parent


def _snapshot(name):
    return json.loads((TESTS / name).read_text())


def test_empty_shared_state_api_matches_phase0_snapshot(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path, open_library_project=False)
    try:
        actual = state.shared_ui_state()
        actual["server_id"] = "<server-id>"
        actual["revision"] = "<revision>"
        actual["work"]["workers"] = "<workers>"

        assert actual == _snapshot("baseline-api-v1.json")
    finally:
        state.close()


def test_saved_shared_state_matches_phase0_snapshot(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path, open_library_project=False)
    try:
        state.update_shared_ui_state({
            "author": "phase0",
            "state": {
                "schema": app.SHARED_STATE_SCHEMA,
                "edit": {
                    "curves": {"red": [[0, 0], [0.5, 0.4], [1, 1]]},
                    "matrix": [[1, 0.1, 0], [0, 1, 0], [0, 0, 1]],
                    "output": {"brightness": 0.25},
                },
                "pre_calibration": {
                    "clientProcessing": True,
                    "analysis_rect": [0.1, 0.2, 0.9, 0.8],
                },
                "scanner": {
                    "scanFolder": "<scan-folder>",
                    "dpi": "2000",
                    "focusMode": "position",
                },
                "scan_frames": [{"frame": 1, "offset": 8, "queued": False}],
                "preferences": {
                    "editPreviewPixels": 1200,
                    "memoryLimitMb": 512,
                    "modules": ["histogram", "curves"],
                    "quickActions": ["rotate-cw"],
                },
            },
        })

        saved = saved_settings(tmp_path)
        assert saved == _snapshot("baseline-saved-state-v1.json")
    finally:
        state.close()
