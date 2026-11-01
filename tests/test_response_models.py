from dataclasses import FrozenInstanceError

import pytest

from nkcolor_webui.models.responses import (
    DebugLogResponse,
    FolderBrowseResponse,
    HistogramPendingResponse,
    HistogramResponse,
    LibraryDeleteResponse,
    LibrarySelectionResponse,
    OkResponse,
    ProjectOpenResponse,
    ScannerCancelResponse,
    ScannerStatusResponse,
    StatusResponse,
)


ITEM = {"id": "capture-1", "name": "frame-01.tiff", "prepared": True}
JOB = {"state": "idle", "items": [], "log": []}
WORK = {"workers": 4, "active": [], "queued": [], "queued_count": 0, "failed": []}


def status_value():
    return {
        "capture": "/tmp/roll/frame-01.tiff",
        "active_capture_id": "capture-1",
        "library": [ITEM],
        "editor": True,
        "cms_supported": True,
        "nikon_available": True,
        "autocrop": {"bounds": [0.1, 0.2, 0.9, 0.8], "confidence": 0.8, "angle": 0},
        "nkscan_version": "nkscan 1.0",
        "dust_drivers": {"off": {"available": True}, "nkscan": {"available": True}},
        "direct_scanner": True,
        "devices": [{"location": "usb:1", "name": "LS-50 ED"}],
        "job": JOB,
        "render": {"state": "idle", "phase": "", "progress": None},
        "work": WORK,
        "project_path": "/tmp/roll",
        "export_formats": {"tiff": True, "png": True, "jxl": False},
        "future_status": {"version": 2},
    }


def test_status_response_round_trip_uses_named_nested_models():
    source = status_value()
    model = StatusResponse.from_mapping(source)
    mapped = model.to_mapping()

    assert model.library[0].prepared is True
    assert model.job.state == "idle"
    assert model.work.workers == 4
    assert mapped["future_status"] == {"version": 2}
    assert mapped["library"][0]["id"] == "capture-1"
    with pytest.raises(TypeError):
        model.autocrop["angle"] = 2  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        model.editor = False  # type: ignore[misc]


def test_status_response_requires_every_current_top_level_field():
    source = status_value()
    source.pop("work")
    with pytest.raises(ValueError, match="missing a required field"):
        StatusResponse.from_mapping(source)


def test_folder_browse_response_round_trip_preserves_path_entry_fields():
    source = {
        "path": "/tmp/roll",
        "parent": "/tmp",
        "folders": [{"name": "one", "path": "/tmp/roll/one", "future": True}],
        "breadcrumbs": [{"name": "tmp", "path": "/tmp"}],
        "places": [{"name": "Home", "path": "/Users/test"}],
        "writable": True,
        "future_response": 2,
    }
    assert FolderBrowseResponse.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "value, message",
    [
        ({"path": "/tmp"}, "missing a required field"),
        (
            {
                "path": "/tmp",
                "parent": None,
                "folders": [{}],
                "breadcrumbs": [],
                "places": [],
                "writable": True,
            },
            "need name and path",
        ),
        (
            {
                "path": "/tmp",
                "parent": None,
                "folders": [],
                "breadcrumbs": [],
                "places": [],
                "writable": 1,
            },
            "must be a boolean",
        ),
    ],
)
def test_folder_browse_response_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        FolderBrowseResponse.from_mapping(value)


def test_debug_log_response_round_trip_preserves_unknown_fields():
    source = {
        "path": "/tmp/debug.log",
        "server_log_path": None,
        "lines": ["one", "two"],
        "future": True,
    }
    assert DebugLogResponse.from_mapping(source).to_mapping() == source


def test_debug_log_response_rejects_non_text_lines():
    with pytest.raises(TypeError, match="must be a string"):
        DebugLogResponse.from_mapping(
            {"path": "/tmp/debug.log", "server_log_path": None, "lines": [1]}
        )


def test_histogram_response_round_trip_preserves_values_and_unknown_fields():
    source = {
        "capture_id": "capture-1",
        "bounds": [[-0.2, 1.0], [-0.1, 1.1], [0.0, 1.2]],
        "red": [0.0, 0.5, 1.0],
        "green": [0.1, 0.4, 0.9],
        "blue": [0.2, 0.3, 0.8],
        "future_histogram": {"bins": 3},
    }
    assert HistogramResponse.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "value, message",
    [
        (
            {
                "capture_id": "capture-1",
                "bounds": [[0, 1], [0, 1]],
                "red": [1],
                "green": [1],
                "blue": [1],
            },
            "three channel ranges",
        ),
        (
            {
                "capture_id": "capture-1",
                "bounds": [[0, 1], [0, 1], [0, 1]],
                "red": [1, 2],
                "green": [1],
                "blue": [1],
            },
            "same length",
        ),
        (
            {
                "capture_id": "capture-1",
                "bounds": [[0, 0], [0, 1], [0, 1]],
                "red": [1],
                "green": [1],
                "blue": [1],
            },
            "greater than low",
        ),
    ],
)
def test_histogram_response_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        HistogramResponse.from_mapping(value)


def test_pending_histogram_requires_true_and_preserves_unknown_fields():
    source = {"capture_id": "capture-1", "pending": True, "retry_ms": 500}
    assert HistogramPendingResponse.from_mapping(source).to_mapping() == source
    with pytest.raises(ValueError, match="must be pending"):
        HistogramPendingResponse.from_mapping(
            {"capture_id": "capture-1", "pending": False}
        )


def test_scanner_status_preserves_each_current_response_shape():
    busy = {"media_loaded": None, "busy": True, "job": JOB, "future": 1}
    assert ScannerStatusResponse.from_mapping(busy).to_mapping() == busy

    failed = {
        "media_loaded": None,
        "busy": False,
        "error": "not connected",
        "job": JOB,
    }
    assert ScannerStatusResponse.from_mapping(failed).to_mapping() == failed

    ready = {
        "media_loaded": True,
        "busy": False,
        "job": JOB,
        "active_capture_id": None,
        "editor": False,
        "library": [ITEM],
    }
    mapped = ScannerStatusResponse.from_mapping(ready).to_mapping()
    assert mapped["active_capture_id"] is None
    assert mapped["library"][0]["id"] == "capture-1"


@pytest.mark.parametrize(
    "value, message",
    [
        ({"busy": False, "job": JOB}, "needs media_loaded"),
        ({"media_loaded": None, "busy": 0, "job": JOB}, "must be a boolean"),
        ({"media_loaded": None, "busy": False, "job": JOB, "library": {}}, "must be a list"),
    ],
)
def test_scanner_status_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        ScannerStatusResponse.from_mapping(value)


def test_project_open_response_round_trip_uses_library_model():
    source = {
        "project_path": "/tmp/roll",
        "active_capture_id": None,
        "library": [ITEM],
        "future": "kept",
    }
    assert ProjectOpenResponse.from_mapping(source).to_mapping()["future"] == "kept"


def test_library_selection_response_round_trip_uses_library_model():
    source = {
        "active_capture_id": "capture-1",
        "cms_supported": True,
        "nikon_available": True,
        "library": [ITEM],
        "future": "kept",
    }
    mapped = LibrarySelectionResponse.from_mapping(source).to_mapping()
    assert mapped["active_capture_id"] == "capture-1"
    assert mapped["future"] == "kept"


def test_library_delete_response_round_trip_uses_library_model():
    source = {
        "deleted": "capture-1",
        "recoverable_from": "/tmp/trash/capture-1",
        "active_capture_id": None,
        "library": [],
        "future": "kept",
    }
    assert LibraryDeleteResponse.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "model, value, message",
    [
        (ProjectOpenResponse, {"project_path": "/tmp"}, "missing a required field"),
        (
            LibrarySelectionResponse,
            {
                "active_capture_id": "",
                "cms_supported": True,
                "nikon_available": True,
                "library": [],
            },
            "must not be empty",
        ),
        (
            LibraryDeleteResponse,
            {
                "deleted": "capture-1",
                "recoverable_from": "",
                "active_capture_id": None,
                "library": [],
            },
            "must not be empty",
        ),
    ],
)
def test_project_and_library_responses_reject_invalid_values(model, value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        model.from_mapping(value)


def test_simple_responses_round_trip_and_preserve_unknown_fields():
    assert OkResponse.from_mapping({"ok": True, "future": 1}).to_mapping() == {
        "ok": True,
        "future": 1,
    }
    assert ScannerCancelResponse.from_mapping(
        {"state": "cancelling", "future": 1}
    ).to_mapping() == {"state": "cancelling", "future": 1}


@pytest.mark.parametrize(
    "model, value, message",
    [
        (OkResponse, {}, "needs ok"),
        (OkResponse, {"ok": 1}, "must be a boolean"),
        (ScannerCancelResponse, {"state": "idle"}, "must be cancelling"),
    ],
)
def test_simple_responses_reject_invalid_values(model, value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        model.from_mapping(value)
