from dataclasses import FrozenInstanceError

import pytest
from http import HTTPStatus

from nkcolor_webui.app import _request_error_status

from nkcolor_webui.models.common import (
    ApiError,
    CaptureIdRequest,
    EmptyJsonRequest,
    FolderCreateRequest,
    FolderOpenRequest,
)
from nkcolor_webui.models.scanner_state import (
    ScanJobState,
    ScanSettings,
    WorkQueueState,
)


def test_common_route_models_preserve_unknown_fields():
    assert ApiError.from_mapping(
        {"error": "bad request", "request_id": "r1"}
    ).to_mapping() == {"error": "bad request", "request_id": "r1"}
    assert EmptyJsonRequest.from_mapping({"future": [1, 2]}).to_mapping() == {
        "future": [1, 2]
    }
    assert CaptureIdRequest.from_mapping(
        {"id": "capture-1", "future": {"value": True}}
    ).to_mapping() == {"id": "capture-1", "future": {"value": True}}
    assert FolderOpenRequest.from_mapping(
        {"path": "/tmp/roll", "select": "first"}
    ).to_mapping() == {"path": "/tmp/roll", "select": "first"}
    assert FolderCreateRequest.from_mapping(
        {"parent": "/tmp", "name": " New roll ", "future": 1}
    ).to_mapping() == {"parent": "/tmp", "name": "New roll", "future": 1}


@pytest.mark.parametrize(
    "model, value, message",
    [
        (ApiError, {}, "needs an error message"),
        (EmptyJsonRequest, [], "must be an object"),
        (CaptureIdRequest, {}, "needs an id"),
        (CaptureIdRequest, {"id": ""}, "must not be empty"),
        (FolderOpenRequest, {"path": "   "}, "must not be blank"),
        (FolderCreateRequest, {"parent": "/tmp"}, "needs parent and name"),
        (
            FolderCreateRequest,
            {"parent": "/tmp", "name": "one/two"},
            "must be one name",
        ),
    ],
)
def test_common_route_models_reject_invalid_values(model, value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        model.from_mapping(value)


def test_scan_settings_defaults_match_current_scan_request_defaults():
    settings = ScanSettings.from_mapping({})
    assert settings.to_mapping() == {
        "ui_scanner": {},
        "device": "",
        "scanner_model": "",
        "scan_folder": "",
        "name_prefix": "",
        "name_digits": 3,
        "name_suffix": "",
        "starting_index": 1,
        "overwrite_existing": False,
        "film": "negative",
        "format": "",
        "frame_items": [],
        "frame_table_items": [],
        "dpi": None,
        "preview_dpi": 500,
        "overscan": 0,
        "full_width": False,
        "samples": 1,
        "superfine": False,
        "ir_dust_removal": "during_scan",
        "dust_quality": "normal",
        "optical_dust_detect": False,
        "optical_capture_ir": False,
        "white_balance": "default",
        "lock_ae": False,
        "meter": True,
        "nikon_meter": True,
        "focus_mode": "default",
        "focus": [0.5, 0.5],
        "focus_position": 0,
        "force_autofocus": False,
        "exposures": None,
        "nikon_pipeline": True,
        "thumbnail": False,
        "no_eject": True,
        "cms": True,
        "frame": None,
        "frame_number": None,
        "frame_rect": None,
        "frame_adjustment": 0,
        "quarter_turns": 3,
    }


def test_scan_settings_round_trip_validates_and_preserves_future_fields():
    source = {
        "ui_scanner": {"device": "usb:1", "future_control": 9},
        "device": "usb:1",
        "scanner_model": "LS-50 ED",
        "scan_folder": "/tmp/roll",
        "film": "negative",
        "format": "135",
        "frame_items": [
            {
                "frame": "2",
                "rect": [10, 0, 20, 30],
                "adjustment": -4,
                "quarter_turns": 5,
                "future_frame": "kept",
            }
        ],
        "frame_table_items": [{"frame": 2, "rect": [10, 0, 20, 30], "future": True}],
        "dpi": "4000",
        "preview_dpi": 500,
        "overscan": "315",
        "samples": "4",
        "superfine": True,
        "ir_dust_removal": "after_scan",
        "dust_quality": "fine",
        "white_balance": "locked",
        "lock_ae": True,
        "meter": True,
        "nikon_meter": True,
        "focus_mode": "point",
        "focus": [0.25, 0.75],
        "focus_position": "120",
        "force_autofocus": True,
        "exposures": [100, "200", 300],
        "nikon_pipeline": True,
        "thumbnail": True,
        "no_eject": False,
        "cms": False,
        "frame": 1,
        "frame_number": 2,
        "frame_rect": [10, 0, 20, 30],
        "frame_adjustment": "-4",
        "quarter_turns": -1,
        "future_scan_field": {"mode": "new"},
    }
    model = ScanSettings.from_mapping(source)
    mapped = model.to_mapping()

    assert mapped["dpi"] == 4000
    assert mapped["samples"] == 4
    assert mapped["focus_position"] == 120
    assert mapped["exposures"] == [100, 200, 300]
    assert mapped["quarter_turns"] == 3
    assert mapped["frame_items"][0]["quarter_turns"] == 1
    assert mapped["frame_items"][0]["future_frame"] == "kept"
    assert mapped["frame_table_items"] == source["frame_table_items"]
    assert mapped["future_scan_field"] == {"mode": "new"}
    with pytest.raises(TypeError):
        model.ui_scanner["device"] = "changed"  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        model.device = "changed"  # type: ignore[misc]


@pytest.mark.parametrize(
    "value, message",
    [
        ({"film": "slide"}, "unsupported film type"),
        ({"format": "unknown"}, "unsupported scan format"),
        ({"dpi": 0}, "from 1 through 65535"),
        ({"overscan": -1}, "from 0 through 4294967295"),
        ({"overscan": 4294967296}, "from 0 through 4294967295"),
        ({"samples": 17}, "from 1 through 16"),
        ({"ir_dust_removal": "other"}, "unsupported IR dust-removal mode"),
        ({"white_balance": "auto"}, "unsupported white-balance mode"),
        ({"focus_mode": "auto"}, "unsupported focus mode"),
        ({"focus": [0.5]}, "must contain x and y"),
        ({"focus": [0.5, 1.1]}, "from 0 through 1"),
        ({"exposures": [1, 2]}, "red, green, and blue"),
        (
            {"frame_items": [{"frame": 1}, {"frame": 1}]},
            "must be unique",
        ),
        ({"frame_rect": [0, 0, 0, 4]}, "must have positive bounds"),
    ],
)
def test_scan_settings_reject_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        ScanSettings.from_mapping(value)


def test_scan_job_state_round_trip_preserves_live_and_future_fields():
    source = {
        "state": "scanning",
        "kind": "scan",
        "transient": False,
        "log": ["opening", "scanning"],
        "items": [{"frame": 1, "progress": 0.5, "future": True}],
        "captures": ["/tmp/frame-01.tiff"],
        "project": "/tmp/roll",
        "session": "/tmp/session",
        "command": ["nkscan", "scan"],
        "future_job_field": {"sequence": 3},
    }
    assert ScanJobState.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "value, message",
    [
        ({}, "needs a state"),
        ({"state": "idle", "items": {}}, "must be a list"),
        ({"state": "idle", "log": [1]}, "must be a string"),
        ({"state": "idle", "transient": 1}, "must be a boolean"),
        ({"state": "idle", "result": []}, "must be an object"),
    ],
)
def test_scan_job_state_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        ScanJobState.from_mapping(value)


def test_work_queue_state_round_trip_preserves_work_items_and_new_fields():
    source = {
        "workers": "4",
        "active": [{"id": "a", "progress": 0.2}],
        "queued": [{"id": "b", "wait_ms": 10.0}],
        "queued_count": "1",
        "failed": [{"id": "c", "error": "stopped"}],
        "future_queue_field": True,
    }
    mapped = WorkQueueState.from_mapping(source).to_mapping()
    assert mapped == {**source, "workers": 4, "queued_count": 1}


@pytest.mark.parametrize(
    "value, message",
    [
        ({}, "needs workers"),
        (
            {"workers": 0, "active": [], "queued": [], "queued_count": 0, "failed": []},
            "at least 1",
        ),
        (
            {"workers": 1, "active": [], "queued": [], "queued_count": -1, "failed": []},
            "must not be negative",
        ),
        (
            {"workers": 1, "active": {}, "queued": [], "queued_count": 0, "failed": []},
            "must be a list",
        ),
    ],
)
def test_work_queue_state_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        WorkQueueState.from_mapping(value)


def test_request_error_status_separates_bad_input_from_server_failures():
    assert _request_error_status(ValueError("bad")) == HTTPStatus.BAD_REQUEST
    assert _request_error_status(TypeError("bad")) == HTTPStatus.BAD_REQUEST
    assert _request_error_status(KeyError("bad")) == HTTPStatus.BAD_REQUEST
    assert _request_error_status(RuntimeError("failed")) == HTTPStatus.INTERNAL_SERVER_ERROR
