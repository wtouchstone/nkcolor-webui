from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading

import cv2

import pytest

from nkcolor_webui import app
from saved_records import saved_settings


def test_routine_web_events_are_not_recorded(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)
    state.add_debug_event("frame.queue.change", {"frame": 2, "after": False}, client_id="test")

    snapshot = state.debug_log()
    assert snapshot["path"].endswith("debug.log")
    assert snapshot["lines"] == []

    cleared = state.clear_debug_log()
    assert cleared["lines"] == []
    assert Path(snapshot["path"]).is_file()


def test_image_open_browser_stages_are_recorded_without_enabling_routine_events(
    tmp_path, caplog
):
    state = app.State(None, "missing-nkscan", tmp_path)

    with caplog.at_level("INFO", logger="nkcolor.webui"):
        state.add_debug_event(
            "image.open.browser",
            {"stage": "select-request", "operation_id": "client-4", "capture_id": "frame-a"},
            client_id="browser-a",
        )
        state.add_debug_event("frame.queue.change", {"frame": 2}, client_id="browser-a")

    lines = state.debug_log()["lines"]
    assert len(lines) == 1
    assert lines[0].startswith("NKCOLOR_BROWSER_STATUS ")
    assert '"operation_id":"client-4"' in lines[0]
    assert "NKCOLOR_BROWSER_STATUS" in caplog.text
    assert "frame.queue.change" not in caplog.text


def test_debug_log_reports_the_stable_server_log(tmp_path, monkeypatch):
    crash_log = tmp_path / "logs" / "nkcolor-server.log"
    monkeypatch.setenv("NKCOLOR_CRASH_LOG", str(crash_log))

    state = app.State(None, "missing-nkscan", tmp_path / "library")

    assert state.debug_log()["server_log_path"] == str(crash_log)


def test_server_request_performance_is_not_logged(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)

    state.record_request_performance("GET", "/api/ui-state", 12.5, 200, 840, 0)
    state.record_request_performance("GET", "/api/library/edited-thumb.jpg", 450.0, 200, 2048, 0)

    assert state.debug_log()["lines"] == []


def test_precalibration_state_is_saved_in_the_shared_data_folder(tmp_path):
    first = app.State(None, "missing-nkscan", tmp_path)
    result = first.update_shared_ui_state(
        {"author": "first", "state": {"edit": {"curves": {"red": [[0, 0], [1, 1]]}}}}
    )

    assert result["state"]["edit"]["curves"]["red"][1] == [1, 1]
    second = app.State(None, "missing-nkscan", tmp_path)
    assert second.shared_ui_state()["state"]["edit"]["curves"]["red"] == result["state"]["edit"]["curves"]["red"]


def test_unchanged_shared_state_does_not_create_a_new_revision(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)
    first = state.update_shared_ui_state(
        {"author": "first", "state": {"edit": {"highlight_recovery": True}}}
    )
    second = state.update_shared_ui_state({
        "author": "duplicate",
        "base_state": first["state"],
        "state": first["state"],
    })

    assert second["revision"] == first["revision"]
    assert second["author"] == "first"


def test_each_save_logs_its_window_its_changes_and_its_step_times(tmp_path, caplog):
    """User, 2026-12-05: "keep diving from trace logs". Bursts of 160 saves a
    minute could not be traced to a window or a cause from the server log."""
    state = app.State(None, "missing-nkscan", tmp_path)
    caplog.set_level("INFO", logger="nkcolor.webui")
    first = state.update_shared_ui_state(
        {"author": "window-a", "state": {"edit": {"curves": {"red": [[0, 0], [1, 1]]}}}}
    )
    state.update_shared_ui_state({
        "author": "window-b",
        "base_state": first["state"],
        "state": {**first["state"], "edit": {"curves": {"red": [[0, 0.1], [1, 1]]}}},
    })
    state.update_shared_ui_state({"author": "window-b", "base_state": first["state"], "state": first["state"]})
    lines = [record.getMessage() for record in caplog.records if "NKCOLOR_STATE_SAVE" in record.getMessage()]
    saved = [json.loads(line.split("NKCOLOR_STATE_SAVE ", 1)[1]) for line in lines]

    # The third save changes nothing: its state is its own base
    assert [(item["stage"], item["author"]) for item in saved] == [
        ("saved", "window-a"), ("saved", "window-b"), ("unchanged", "window-b"),
    ]
    assert saved[1]["changed"] == ["edit.curves"]
    assert {"check", "update", "copy", "persist", "answer"} <= set(saved[1]["stage_ms"])


def test_persistence_writes_only_the_changed_image_record(tmp_path, monkeypatch):
    state = app.State(None, "missing-nkscan", tmp_path / "data", open_library_project=False)
    project_root = tmp_path / "project"
    project_root.mkdir()
    state.project = app.Project(project_root, data_root=tmp_path / "project-data")
    state.captures = {
        "first": {"id": "first", "metadata": tmp_path / "first", "preview": False},
        "second": {"id": "second", "metadata": tmp_path / "second", "preview": False},
    }
    saved = app.sanitize_shared_state({
        "frame_edits": {
            "capture:first": {"output": {"brightness": 0.1}},
            "capture:second": {"output": {"brightness": 0.2}},
        }
    })
    state.ui_state = saved
    calls = []
    repository = state._project_repository(state.project)
    original = repository.put_many

    def observed(values, **options):
        calls.append(sorted(values))
        return original(values, **options)

    monkeypatch.setattr(repository, "put_many", observed)
    state._persist_ui_state(saved, state.ui_revision)
    assert calls == [["image-edit:first", "image-edit:second"]]

    calls.clear()
    second = state._persist_ui_state(saved, state.ui_revision)
    assert calls == []
    assert second["project_written"] is False

    changed = json.loads(json.dumps(saved))
    changed["frame_edits"]["capture:first"]["output"]["brightness"] = 0.3
    state.ui_state = changed
    third = state._persist_ui_state(changed, state.ui_revision)
    assert calls == [["image-edit:first"]]
    assert third["project_written"] is True
    # Every saved version is kept, newest first (user choice, 2026-11-06)
    versions = repository.history("image-edit:first")
    assert [v["value"]["edit"]["output"]["brightness"] for v in versions] == [0.3, 0.1]
    state.close()


def test_concurrent_shared_state_writes_leave_valid_json(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)

    def save(index):
        return state.update_shared_ui_state({
            "author": f"client-{index}",
            "state": {"scanner": {"dpi": str(1000 + index)}},
        })

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(save, range(24)))

    global_state = saved_settings(tmp_path)
    current = state.shared_ui_state()["state"]
    assert global_state["state"]["scanner"] == current["scanner"]
    assert not list(tmp_path.glob("*.tmp"))


def test_shared_state_poll_omits_the_full_job_log(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)
    state.job.state = {"state": "scanning", "log": ["large line"], "items": []}

    assert "log" not in state.shared_ui_state()["job"]
    assert state.job.status()["log"] == ["large line"]


def test_each_server_process_has_a_new_identity(tmp_path):
    first = app.State(None, "missing-nkscan", tmp_path)
    second = app.State(None, "missing-nkscan", tmp_path)

    assert first.shared_ui_state()["server_id"]
    assert first.shared_ui_state()["server_id"] != second.shared_ui_state()["server_id"]


def test_old_server_identity_cannot_overwrite_restarted_server(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)

    try:
        state.update_shared_ui_state({
            "server_id": "stopped-server",
            "author": "old-browser",
            "state": {"scanner": {"dpi": "2000"}},
        })
    except ValueError as error:
        assert str(error) == "the server restarted; refresh the shared state"
    else:
        raise AssertionError("an obsolete browser state was accepted")


def test_stale_clients_merge_changes_to_different_controls(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)
    original = {"edit": {"brightness": 0}, "scanner": {"dpi": "4000"}}
    state.update_shared_ui_state({"author": "start", "state": original})
    state.update_shared_ui_state({
        "author": "editor",
        "base_state": original,
        "state": {"edit": {"brightness": 20}, "scanner": {"dpi": "4000"}},
    })
    result = state.update_shared_ui_state({
        "author": "scanner",
        "base_state": original,
        "state": {"edit": {"brightness": 0}, "scanner": {"dpi": "2000"}},
    })

    assert result["state"]["edit"] == {"brightness": 20}
    assert result["state"]["scanner"]["dpi"] == "2000"
    assert result["state"]["scanner"]["irDustRemoval"] == "during_scan"
    assert result["state"]["scanner"]["focusMode"] == "default"


def test_shared_state_merge_removes_applied_crop_drafts():
    base = {
        "geometry_drafts": {
            "capture:first": {"crop": [0.0, 0.0, 0.5, 1.0]},
            "capture:second": {"crop": [0.5, 0.0, 1.0, 1.0]},
        }
    }

    merged = app.merge_shared_changes(base, base, {"geometry_drafts": {}})

    assert merged["geometry_drafts"] == {}


def test_shared_state_drops_browser_layout_and_frame_queue_selection(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)

    result = state.update_shared_ui_state({
        "author": "browser",
        "state": {
            "ui": {"tab": "scan", "zoom": 4},
            "scan_frames": [{"frame": 1, "offset": 8, "queued": False}],
        },
    })

    assert "ui" not in result["state"]
    assert result["state"]["scan_frames"] == [{"frame": 1, "offset": 8}]


def test_old_state_restores_complete_nikon_capture_defaults(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)

    result = state.update_shared_ui_state({
        "author": "old-browser",
        "state": {"scanner": {"previewClean": False, "focusMode": "position"}},
    })

    scanner = result["state"]["scanner"]
    assert result["state"]["schema"] == app.SHARED_STATE_SCHEMA
    assert scanner["irDustRemoval"] == "during_scan"
    assert scanner["film"] == "negative"
    assert scanner["whiteBalance"] == "default"
    assert scanner["meter"] is True
    assert scanner["nikonMeter"] is True
    assert scanner["focusMode"] == "default"
    assert scanner["lockPipeline"] is True
    assert scanner["ejectAfterScan"] is False


def test_previous_schema_repairs_film_and_white_balance(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)
    result = state.update_shared_ui_state({
        "author": "old-browser",
        "state": {
            "schema": 5,
            "scanner": {"film": "positive", "whiteBalance": "locked"},
        },
    })

    scanner = result["state"]["scanner"]
    assert scanner["film"] == "negative"
    assert scanner["whiteBalance"] == "default"


def test_schema_six_changes_the_old_default_rotation_to_clockwise(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)
    result = state.update_shared_ui_state({
        "author": "old-browser",
        "state": {
            "schema": 6,
            "scanner": {"film": "positive", "whiteBalance": "locked"},
            "edit": {"geometry": {"quarter_turns": 1}},
            "frame_edits": {"frame:0": {"geometry": {"quarter_turns": 1}}},
        },
    })

    assert result["state"]["scanner"]["film"] == "positive"
    assert result["state"]["scanner"]["whiteBalance"] == "locked"
    assert result["state"]["edit"]["geometry"]["quarter_turns"] == 3
    assert result["state"]["frame_edits"]["frame:0"]["geometry"]["quarter_turns"] == 3


def test_scanner_settings_survive_a_project_change(tmp_path):
    library = tmp_path / "library"
    project = tmp_path / "project"
    project.mkdir()
    state = app.State(None, "missing-nkscan", library)
    state.update_shared_ui_state({
        "author": "browser",
        "state": {"schema": app.SHARED_STATE_SCHEMA, "scanner": {"dpi": "2000", "previewDust": True}},
    })

    state.open_project(project, select_first=False)

    assert state.shared_ui_state()["state"]["scanner"]["dpi"] == "2000"


def test_preferences_are_sanitized_persisted_without_a_memory_limit(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path, open_library_project=False)
    result = state.update_shared_ui_state({
        "author": "browser",
        "state": {
            "schema": app.SHARED_STATE_SCHEMA,
            "preferences": {
                "editPreviewPixels": 99999,
                "memoryLimitMb": 512,
                "modules": ["curves", "curves", "bogus", "crop-rotate"],
                "quickActions": ["auto-black", "bogus"],
            },
        },
    })

    preferences = result["state"]["preferences"]
    assert preferences["editPreviewPixels"] == 2400
    assert "memoryLimitMb" not in preferences
    assert preferences["modules"] == ["curves", "crop-rotate"]
    assert preferences["quickActions"] == ["auto-black"]
    assert state.editor_service.context_capacity == 2**31 - 1
    assert state.thumbnail_service.limit == 2**31 - 1
    cpus = max(2, os.cpu_count() or 2)
    _, expected_background = app.worker_limits(cpus, min(8, cpus))
    assert state.work_queue.group_limits["background"] == expected_background
    background_payload = state._editor_payload_for_item({"id": "scan", "nikon_available": False})
    assert background_payload["edit_preview_pixels"] == 2400
    saved = saved_settings(tmp_path)
    assert saved["state"]["preferences"] == preferences
    state.close()


def test_nikon_manifest_change_invalidates_editor_render_keys(tmp_path):
    capture = tmp_path / "nikon-metadata"
    capture.mkdir()
    manifest = capture / "manifest.json"
    manifest.write_text('{"version": 1}\n')
    state = app.State(None, "missing-nkscan", tmp_path / "state", open_library_project=False)
    item = {"id": "scan", "nikon_available": True, "path": str(capture)}

    first = state._editor_payload_for_item(item)
    manifest.write_text('{"version": 2}\n')
    second = state._editor_payload_for_item(item)

    assert first["_capture_revision"] != second["_capture_revision"]
    state.close()


def test_opening_a_project_replaces_and_persists_the_scan_folder(tmp_path):
    data = tmp_path / "app-data"
    old_roll = tmp_path / "Fuji 200"
    new_roll = tmp_path / "new roll"
    old_roll.mkdir()
    new_roll.mkdir()
    state = app.State(None, "missing-nkscan", data, open_library_project=False)
    state.update_shared_ui_state({
        "author": "browser",
        "state": {
            "schema": app.SHARED_STATE_SCHEMA,
            "scanner": {"scanFolder": str(old_roll), "dpi": "2000"},
        },
    })

    state.open_project(new_roll, select_first=False, as_scan_folder=True)

    scanner = state.shared_ui_state()["state"]["scanner"]
    assert scanner["scanFolder"] == str(new_roll.resolve())
    assert scanner["dpi"] == "2000"
    saved = saved_settings(data)
    assert saved["state"]["scanner"]["scanFolder"] == str(new_roll.resolve())
    state.close()


def test_project_open_route_sets_and_persists_scan_folder(tmp_path):
    from nkcolor_webui.routes import project as project_routes
    from nkcolor_webui.routes.primitives import HttpRequest

    data = tmp_path / "app-data"
    old_roll = tmp_path / "old-roll"
    new_roll = tmp_path / "new-roll"
    old_roll.mkdir()
    new_roll.mkdir()
    state = app.State(None, "missing-nkscan", data, open_library_project=False)
    try:
        state.set_scan_folder(str(old_roll))
        response = project_routes.post(
            HttpRequest("POST", "/api/project/open", {}, {"path": str(new_roll)}),
            state,
        )
        assert response is not None
        assert response.status == 200
        assert state.shared_ui_state()["state"]["scanner"]["scanFolder"] == str(new_roll.resolve())
        assert saved_settings(data)["state"]["scanner"]["scanFolder"] == str(new_roll.resolve())
    finally:
        state.close()


def test_restart_reopens_the_saved_scan_folder(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "saved roll"
    data.mkdir()
    roll.mkdir()
    first = app.State(None, "missing-nkscan", data, open_library_project=False)
    first.open_project(roll, select_first=False, as_scan_folder=True)
    first.close()

    restarted = app.State(None, "missing-nkscan", data, open_library_project=False)
    try:
        assert restarted.reopen_saved_project(background=False) is True
        assert restarted.project is not None
        assert restarted.project.root == roll.resolve()
        assert restarted.shared_ui_state()["project_path"] == str(roll.resolve())
    finally:
        restarted.close()


def test_restart_reopens_last_open_folder_even_when_scan_folder_differs(tmp_path):
    data = tmp_path / "app-data"
    scan_roll = tmp_path / "scan roll"
    edit_roll = tmp_path / "edit roll"
    data.mkdir()
    scan_roll.mkdir()
    edit_roll.mkdir()
    first = app.State(None, "missing-nkscan", data, open_library_project=False)
    first.set_scan_folder(scan_roll)
    first.open_project(edit_roll, select_first=False)
    first.close()

    restarted = app.State(None, "missing-nkscan", data, open_library_project=False)
    try:
        assert restarted.reopen_saved_project(background=False) is True
        assert restarted.project is not None
        assert restarted.project.root == edit_roll.resolve()
        assert restarted.shared_state_service.scanner_folder() == str(scan_roll.resolve())
    finally:
        restarted.close()


def test_scanner_action_commits_current_controls_without_resetting_other_state(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)
    state.update_shared_ui_state({
        "author": "browser",
        "state": {
            "schema": app.SHARED_STATE_SCHEMA,
            "edit": {"highlight_recovery": True},
            "scanner": {"dpi": "4000", "focusMode": "default"},
        },
    })

    state.remember_scanner_settings({"dpi": "2000", "focusMode": "position"})

    saved = state.shared_ui_state()["state"]
    assert saved["scanner"]["dpi"] == "2000"
    assert saved["scanner"]["focusMode"] == "position"
    assert saved["edit"]["highlight_recovery"] is True


def test_first_scanner_action_keeps_submitted_settings(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)
    state.ui_state = {}

    state.remember_scanner_settings({
        "film": "positive",
        "whiteBalance": "unlocked",
        "irDustRemoval": "none",
        "meter": False,
        "nikonMeter": False,
        "focusMode": "position",
        "lockPipeline": False,
        "ejectAfterScan": True,
    })

    saved = state.shared_ui_state()["state"]
    assert saved["schema"] == app.SHARED_STATE_SCHEMA
    assert saved["scanner"]["film"] == "positive"
    assert saved["scanner"]["whiteBalance"] == "unlocked"
    assert saved["scanner"]["irDustRemoval"] == "none"
    assert saved["scanner"]["lockPipeline"] is False
    assert saved["scanner"]["ejectAfterScan"] is True


def test_old_shared_settings_schema_restores_required_nikon_defaults(tmp_path):
    library = tmp_path / "library"
    settings = library / "shared-settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(app.json.dumps({
        "scanner": {
            "dpi": "2000",
            "dustDriver": "off",
            "previewDust": False,
            "infrared": False,
            "meter": False,
            "nikonMeter": False,
            "focusMode": "position",
            "lockPipeline": False,
            "ejectAfterScan": True,
        }
    }))

    state = app.State(None, "missing-nkscan", library)
    scanner = state.shared_ui_state()["state"]["scanner"]

    assert scanner["dpi"] == "2000"
    assert scanner["irDustRemoval"] == "during_scan"
    assert scanner["meter"] is True
    assert scanner["nikonMeter"] is True
    assert scanner["focusMode"] == "default"
    assert scanner["lockPipeline"] is True
    assert scanner["ejectAfterScan"] is False


def test_web_folder_browser_lists_places_and_creates_a_folder(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path)

    listing = state.browse_folders(str(tmp_path / "does-not-exist"))
    assert listing["path"] == str(tmp_path.resolve())
    assert listing["breadcrumbs"]
    assert listing["places"]
    assert listing["writable"] is True

    created = state.create_folder(str(tmp_path), "new scans")
    assert created["path"] == str((tmp_path / "new scans").resolve())
    assert (tmp_path / "new scans").is_dir()

    parent_listing = state.browse_folders(str(tmp_path))
    entry = next(item for item in parent_listing["folders"] if item["name"] == "new scans")
    assert isinstance(entry["created_at"], float)
    assert entry["created_at"] > 0


def test_strip_thumbnail_gamma_darkens_midtones_without_lowering_white():
    ramp = app.np.linspace(0, 65535, 64, dtype=app.np.uint16).reshape(8, 8)
    source = app.np.repeat(ramp[..., None], 3, axis=2)
    normal = app.display_negative(source)
    darker = app.display_negative(source, display_gamma=2.4)

    assert darker.max() == normal.max() == 255
    assert app.np.median(darker) < app.np.median(normal)
    assert app.np.array_equal(source[..., 0], ramp)


def test_analysis_image_uses_the_captured_meter_and_rectangle():
    editor = object.__new__(app.NikonEditSession)
    editor.meter_pixels = app.np.arange(10 * 20 * 3, dtype=app.np.uint16).reshape(10, 20, 3)
    editor.rect = (2, 4, 7, 15)
    state = object.__new__(app.State)
    state.capture_lock = threading.RLock()
    state.editor = editor
    state.active_capture_id = "capture-one"

    encoded, metadata = state.current_analysis_image()

    decoded = cv2.imdecode(app.np.frombuffer(encoded, app.np.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape[:2] == (10, 20)
    assert metadata == {
        "capture_id": "capture-one",
        "shape": [10, 20],
        "default_rect": [0.2, 0.2, 0.8, 0.8],
    }


def test_framing_thumbnail_route_uses_the_stronger_gamma():
    source = (
        Path(app.__file__).parent / "services" / "scan_service.py"
    ).read_text()
    assert "display_negative(thumbnail, display_gamma=2.4, reference=reference)" in source


def test_preferences_keep_the_open_zoom_and_hotkeys_the_browser_saves(tmp_path):
    """User report 2026-10-30: edits dropped on changing images.

    The server dropped these two fields. Each save answer then differed from
    the browser's state, and the browser applied it over its newer edits.
    """
    state = app.State(None, "missing-nkscan", tmp_path, open_library_project=False)
    sent = {
        "editPreviewPixels": 1800,
        "openZoom": "fit",
        # The Edit histogram: shown, and its height scale (2026-11-18)
        "showHistogram": False,
        "histogramScale": "linear",
        "defaults": {
            "highlightRecovery": True,
            "bandingCorrection": True,
            "ls5000BlackClip": True,
            "ls5000ChannelMix": False,
        },
        "hotkeys": {"rotate-cw": "Shift+R"},
        "modules": ["curves"],
        "quickActions": ["auto-black"],
        "experimental": {"precalibration": True},
    }
    result = state.update_shared_ui_state({
        "author": "browser",
        "state": {"schema": app.SHARED_STATE_SCHEMA, "preferences": sent},
    })
    rejected = app.sanitize_shared_state({
        "preferences": {"openZoom": "huge", "hotkeys": {"a": 3, "b": "B"}},
    })["preferences"]

    assert result["state"]["preferences"] == sent
    assert rejected["openZoom"] == "buffer"
    assert rejected["showHistogram"] is True and rejected["histogramScale"] == "log"
    assert rejected["hotkeys"] == {"b": "B"}
    state.close()


def test_precalibration_is_saved_per_roll_folder_and_never_leaks_across_folders(tmp_path):
    """Per-roll pre-calibration lives in each folder's SQLite DB, not global
    settings. Manual changes follow only that roll and reset on a new folder."""
    from nkcolor_webui.edit_repository import ROLL_PRECALIBRATION_KEY, SETTINGS_KEY

    roll_a = tmp_path / "roll-a"
    roll_b = tmp_path / "roll-b"
    roll_a.mkdir()
    roll_b.mkdir()
    app_data = tmp_path / "app-data"
    state = app.State(None, "missing-nkscan", app_data, open_library_project=False)

    state.open_project(roll_a, select_first=False, as_scan_folder=True)
    custom_curves = {
        "red": [[0.0, 0.0], [0.5, 0.62], [1.0, 1.0]],
        "green": [[0.0, 0.0], [0.5, 0.5], [1.0, 1.0]],
        "blue": [[0.0, 0.0], [0.5, 0.41], [1.0, 1.0]],
    }
    custom_matrix = [[1.0, 0.05, 0.0], [0.0, 1.0, -0.04], [0.0, 0.0, 1.0]]
    current = state.shared_ui_state()
    state.update_shared_ui_state({
        "author": "browser",
        "base_revision": current["revision"],
        "base_state": current["state"],
        "state": {
            **current["state"],
            "edit": {
                **current["state"].get("edit", {}),
                "curves": custom_curves,
                "matrix": custom_matrix,
                "shadow_rolloff": True,
            },
            "pre_calibration": {
                "curves": custom_curves,
                "matrix": custom_matrix,
                "shadow_rolloff": True,
            },
        },
    })

    # Verify roll-a's SQLite DB has the record indexed by folder and global settings do not.
    roll_a_record = state._project_repository(state.project).get(ROLL_PRECALIBRATION_KEY)
    assert roll_a_record is not None
    assert roll_a_record["folder"] == str(roll_a.resolve())
    assert roll_a_record["curves"]["red"][1] == [0.5, 0.62]
    assert roll_a_record["shadow_rolloff"] is True
    global_record = state.settings_repository.get(SETTINGS_KEY)
    assert "pre_calibration" not in global_record.get("state", {})
    assert "edit" not in global_record.get("state", {})

    # Opening roll-b must NOT inherit roll-a's manual pre-calibration edits.
    state.open_project(roll_b, select_first=False, as_scan_folder=True)
    roll_b_state = state.shared_ui_state()["state"]
    assert roll_b_state["edit"]["curves"] == app.DEFAULT_ROLL_PRECALIBRATION["curves"]
    assert roll_b_state["edit"]["matrix"] == app.DEFAULT_ROLL_PRECALIBRATION["matrix"]
    assert roll_b_state["edit"]["shadow_rolloff"] is False
    assert state._project_repository(state.project).get(ROLL_PRECALIBRATION_KEY) is None

    # Reopening roll-a restores roll-a's saved pre-calibration from SQLite.
    state.open_project(roll_a, select_first=False, as_scan_folder=True)
    restored = state.shared_ui_state()["state"]
    assert restored["edit"]["curves"]["red"][1] == [0.5, 0.62]
    assert restored["edit"]["matrix"] == custom_matrix
    assert restored["edit"]["shadow_rolloff"] is True
    state.close()


def test_precalibration_presets_save_shadow_rolloff_and_delete(tmp_path):
    from nkcolor_webui.presets import PresetStore

    store = PresetStore(tmp_path / "presets")
    saved = store.save({
        "stock": "Vision3 250D",
        "development": "ECN-2",
        "film": {"type": "ecn2", "ecn2_development": True, "balance": "daylight"},
        "curves": {
            "red": [[0.0, 0.0], [0.5, 0.55], [1.0, 1.0]],
            "green": [[0.0, 0.0], [1.0, 1.0]],
            "blue": [[0.0, 0.0], [1.0, 1.0]],
        },
        "density_curves": {
            "red": [[0.0, 0.0], [0.6, 0.7], [1.5, 1.5]],
            "green": [[0.0, 0.0], [1.5, 1.5]],
            "blue": [[0.0, 0.0], [1.5, 1.5]],
        },
        "matrix": [[1.0, 0.05, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        "shadow_rolloff": True,
    })
    assert saved["id"] == "vision3-250d-ecn-2"
    assert saved["shadow_rolloff"] is True
    assert saved["film"] == {"type": "ecn2", "ecn2_development": False, "balance": "daylight"}
    assert saved["density_curves"]["red"][1] == [0.6, 0.7]
    listed = store.list()
    assert [item["id"] for item in listed] == ["neutral", "vision3-250d-ecn-2"]
    assert listed[0]["film"] == {"type": "c41", "ecn2_development": False, "balance": "daylight"}
    assert listed[1]["shadow_rolloff"] is True
    assert listed[1]["film"] == {"type": "ecn2", "ecn2_development": False, "balance": "daylight"}
    assert listed[1]["density_curves"]["red"][1] == [0.6, 0.7]

    with pytest.raises(ValueError, match="neutral"):
        store.delete("neutral")

    remaining = store.delete("vision3-250d-ecn-2")
    assert [item["id"] for item in remaining] == ["neutral"]

