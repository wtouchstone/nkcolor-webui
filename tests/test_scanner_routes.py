from __future__ import annotations

import json
from pathlib import Path

import pytest

from nkcolor_webui.routes.primitives import HttpRequest, HttpResponse, NOT_FOUND
from nkcolor_webui.routes.scanner import get, post
from nkcolor_webui.work_queue import WorkPriority


def _json(response: HttpResponse):
    return json.loads(response.body)


def _item():
    return {"id": "preview-id", "name": "Frame 1 preview", "preview": True}


def _capabilities():
    return {
        "vendor": "Nikon",
        "product": "LS-50 ED",
        "revision": "1.00",
        "model": "ls-50",
        "x_dpi_range": [500, 4000],
        "y_dpi_range": [500, 4000],
        "optical_dpi": 4000,
        "max_frames": 6,
        "thumbnail_dpi": [97, 97],
        "focus_range": [0, 255],
        "max_samples": 16,
        "framing": "perforation",
        "thumbnail": True,
        "multi_line": False,
        "eject": True,
        "autofocus": True,
        "hardware_metering": True,
        "interleavings": ["line"],
        "x_boundary": 3946,
        "y_boundary": 5782,
        "exposure_range": [1, 67108863],
        "exact_nikon": True,
        "nikon_cms": True,
        "nikon_negative_meter": True,
        "nkscan_dust": True,
    }


class _ScanPresets:
    def __init__(self, events):
        self.events = events

    def list(self):
        self.events.append("preset-list")
        return [{
            "id": "preset",
            "format": "nkcolor-scan-preset-v1",
            "name": "Preset",
            "settings": {"dpi": 4000},
        }]

    def save(self, value):
        self.events.append(("preset-save", value))
        return {
            "id": "saved",
            "format": "nkcolor-scan-preset-v1",
            "name": value["name"],
            "settings": value["settings"],
        }


class _ScanService:
    def __init__(self, events):
        self.events = events

    def job_status(self):
        self.events.append("job-status")
        return {"state": "idle", "items": [], "log": []}

    def capabilities(self, device):
        self.events.append(("capabilities", device))
        return _capabilities()

    def close_direct(self):
        self.events.append("close-direct")

    def cancel(self):
        self.events.append("cancel")

    def eject(self, device):
        self.events.append(("eject", device))
        return "Film ejected"

    def calibrate(self, device):
        self.events.append(("calibrate", device))
        return "Calibrated"

    def banding_status(self, scanner_model):
        self.events.append(("banding-status", scanner_model))
        return {"calibrated": True, "dpi": 4000, "created_utc": "2026-10-27", "error": None}

    def queue_banding_calibration(self, data):
        self.events.append(("banding-calibrate", data["scanner_model"], data["dpi"]))
        return {"state": "queued", "kind": "banding-calibration", "items": [], "log": []}

    def queue_banding_diagnostics(self, data):
        self.events.append(
            ("banding-diagnostics", data["scanner_model"], data["dpi"], data["diagnostics_folder"])
        )
        return {"state": "queued", "kind": "banding-diagnostics", "items": [], "log": []}


class _WorkQueue:
    def __init__(self, events):
        self.events = events

    def run(self, label, priority, operation, **options):
        self.events.append(("work", label, priority, options))
        return operation(object())


class _State:
    def __init__(self):
        self.events = []
        self.scan_presets = _ScanPresets(self.events)
        self.scan_service = _ScanService(self.events)
        self.work_queue = _WorkQueue(self.events)
        self.strip_thumbnail = b"strip-jpeg"
        self.name_conflicts = ()

    def scanner_status(self, device):
        self.events.append(("status", device))
        return {
            "media_loaded": True,
            "busy": False,
            "job": {"state": "idle", "items": []},
            "active_capture_id": "preview-id",
            "editor": True,
            "library": [_item()],
        }

    def scanner_strip_thumbnail(self):
        self.events.append("strip-thumbnail")
        return self.strip_thumbnail

    def scan_name_suggestion(self, data):
        self.events.append(("name-suggestion", dict(data)))
        return {
            "starting_index": 11,
            "example": "Scan (011).tiff",
            "matches": ["Scan (010).tiff"],
        }

    def scan_name_conflicts(self, _data):
        return self.name_conflicts

    def remember_scanner_settings(self, value):
        self.events.append(("remember", value))

    def queue_scanner_thumbnails(self, data):
        self.events.append(("discover", dict(data)))
        return {"state": "queued", "items": []}

    def banding_diagnostics_folder(self, data):
        self.events.append(("diagnostics-folder", data.get("scan_folder")))
        return Path("/roll")

    def scanner_options(self, data):
        self.events.append(("options", dict(data)))
        result = dict(data)
        result["scanner_model"] = "LS-50 ED"
        return result

    def queue_scanner_preview(self, data):
        self.events.append(("preview", dict(data)))
        return "preview-id", (10, 20, 3)

    def library_items(self):
        self.events.append("library")
        return [_item()]

    def start_scan(self, data):
        self.events.append(("scan", dict(data)))
        return {"state": "queued", "items": []}

    def shared_ui_state(self):
        self.events.append("shared-state")
        return {
            "server_id": "server",
            "revision": 1,
            "author": "",
            "state": {},
            "project_path": None,
            "active_capture_id": None,
            "library": [],
            "job": {},
            "render": {},
            "work": {},
        }


def test_get_scan_presets():
    state = _State()
    response = get(HttpRequest.from_target("GET", "/api/scan-presets"), state)

    assert response.status == 200
    assert _json(response)["presets"][0]["id"] == "preset"
    assert state.events == ["preset-list"]


def test_get_scanner_job():
    state = _State()
    response = get(HttpRequest.from_target("GET", "/api/scanner/job"), state)

    assert response.status == 200
    assert _json(response) == {"state": "idle", "items": [], "log": []}
    assert state.events == ["job-status"]


def test_get_scanner_status_passes_device():
    state = _State()
    response = get(
        HttpRequest.from_target("GET", "/api/scanner/status?device=usb%3A1"),
        state,
    )

    assert response.status == 200
    assert _json(response)["media_loaded"] is True
    assert state.events == [("status", "usb:1")]


def test_get_strip_thumbnail_preserves_work_queue_contract_and_headers():
    state = _State()
    response = get(
        HttpRequest.from_target("GET", "/api/scanner/strip-thumbnail.jpg"),
        state,
    )

    assert response.body == b"strip-jpeg"
    assert response.content_type == "image/jpeg"
    assert response.headers["Cache-Control"] == "private, max-age=31536000, immutable"
    assert state.events == [
        (
            "work",
            "Prepare framing strip",
            WorkPriority.VISIBLE,
            {
                "category": "thumbnail",
                "key": "scanner-strip-thumbnail",
                "group": "background",
            },
        ),
        "strip-thumbnail",
    ]


def test_post_scan_name_suggestion_uses_validated_settings():
    state = _State()
    data = {
        "scan_folder": "/roll",
        "name_prefix": "Scan (",
        "name_digits": 3,
        "name_suffix": ")",
    }

    response = post(
        HttpRequest.from_target("POST", "/api/scanner/name-suggestion", data), state
    )

    assert response.status == 200
    assert _json(response) == {
        "starting_index": 11,
        "example": "Scan (011).tiff",
        "matches": ["Scan (010).tiff"],
    }
    assert state.events == [("name-suggestion", data)]


def test_missing_strip_thumbnail_returns_native_404():
    state = _State()
    state.strip_thumbnail = None

    assert get(
        HttpRequest.from_target("GET", "/api/scanner/strip-thumbnail.jpg"), state
    ) == NOT_FOUND


def test_post_scan_preset_validates_saves_and_returns_created():
    state = _State()
    request = HttpRequest.from_target(
        "POST",
        "/api/scan-presets",
        {"name": "Fine", "settings": {"dpi": 4000}},
    )

    response = post(request, state)

    assert response.status == 201
    assert _json(response)["id"] == "saved"
    assert state.events == [
        ("preset-save", {"name": "Fine", "settings": {"dpi": 4000}})
    ]


def test_post_scanner_capabilities_uses_validated_device():
    state = _State()
    response = post(
        HttpRequest.from_target(
            "POST", "/api/scanner/capabilities", {"device": "usb:1"}
        ),
        state,
    )

    assert response.status == 200
    assert _json(response)["product"] == "LS-50 ED"
    assert state.events == [("capabilities", "usb:1")]


def test_post_discover_preserves_settings_before_queue_order():
    state = _State()
    data = {"device": "usb:1", "format": "135", "ui_scanner": {"dpi": "4000"}}

    response = post(
        HttpRequest.from_target("POST", "/api/scanner/discover", data), state
    )

    assert response.status == 202
    assert _json(response)["state"] == "queued"
    assert state.events == [
        ("remember", {"dpi": "4000"}),
        ("discover", data),
    ]


def test_post_preview_orders_options_settings_capture_and_library():
    state = _State()
    data = {"device": "usb:1", "frame": 0, "ui_scanner": {"dpi": "500"}}

    response = post(
        HttpRequest.from_target("POST", "/api/scanner/preview", data), state
    )

    assert response.status == 200
    assert _json(response)["capture_id"] == "preview-id"
    assert _json(response)["shape"] == [10, 20, 3]
    assert state.events == [
        ("options", data),
        ("remember", {"dpi": "500"}),
        ("preview", {**data, "scanner_model": "LS-50 ED"}),
        "library",
    ]


def test_post_scan_closes_direct_binding_before_queue():
    state = _State()
    data = {
        "device": "usb:1",
        "frame_items": [{"frame": 1}],
        "ui_scanner": {"dpi": "4000"},
    }

    response = post(
        HttpRequest.from_target("POST", "/api/scanner/scan", data), state
    )

    assert response.status == 202
    assert _json(response)["state"] == "queued"
    assert state.events == [
        ("options", data),
        ("remember", {"dpi": "4000"}),
        "close-direct",
        ("scan", {**data, "scanner_model": "LS-50 ED"}),
    ]


def test_post_scan_collision_does_not_close_or_start_the_scanner():
    state = _State()
    state.name_conflicts = (Path("/roll/Scan (011).tiff"),)
    data = {
        "device": "usb:1",
        "frame_items": [{"frame": 1, "scan_index": 11}],
        "name_prefix": "Scan (",
        "name_digits": 3,
        "name_suffix": ")",
        "starting_index": 11,
    }

    response = post(
        HttpRequest.from_target("POST", "/api/scanner/scan", data), state
    )

    assert response.status == 409
    assert _json(response)["filenames"] == ["Scan (011).tiff"]
    assert "close-direct" not in state.events
    assert not any(event[0] == "scan" for event in state.events if isinstance(event, tuple))


def test_post_cancel_calls_scan_service():
    state = _State()

    response = post(HttpRequest.from_target("POST", "/api/scanner/cancel", {}), state)

    assert response.status == 200
    assert _json(response) == {"state": "cancelling"}
    assert state.events == ["cancel"]


def test_post_eject_preserves_settings_then_cleans_before_shared_snapshot():
    state = _State()
    data = {"device": "usb:1", "ui_scanner": {"noEject": True}}

    response = post(HttpRequest.from_target("POST", "/api/scanner/eject", data), state)

    assert response.status == 200
    assert _json(response)["message"] == "Film ejected"
    assert state.events == [
        ("remember", {"noEject": True}),
        ("eject", "usb:1"),
        "shared-state",
    ]


def test_post_calibrate_runs_the_scanner_calibration_then_returns_shared_state():
    state = _State()
    data = {"device": "usb:1", "ui_scanner": {"noEject": True}}

    response = post(HttpRequest.from_target("POST", "/api/scanner/calibrate", data), state)

    assert response.status == 200
    assert _json(response)["message"] == "Calibrated"
    assert state.events == [
        ("remember", {"noEject": True}),
        ("calibrate", "usb:1"),
        "shared-state",
    ]


def test_banding_status_reads_the_saved_file_without_opening_the_scanner():
    state = _State()
    data = {"device": "usb:1", "scanner_model": "LS-8000 ED"}

    response = post(HttpRequest.from_target("POST", "/api/scanner/banding", data), state)

    assert response.status == 200
    assert _json(response)["dpi"] == 4000
    assert state.events == [("banding-status", "LS-8000 ED")]


def test_banding_calibration_reads_the_model_then_queues_the_pair_scan():
    state = _State()
    data = {
        "device": "usb:1",
        "dpi": 4000,
        "ui_scanner": {"noEject": True},
        "frame_items": [{"frame": 2}],
    }

    response = post(
        HttpRequest.from_target("POST", "/api/scanner/banding/calibrate", data), state
    )

    assert response.status == 202
    assert _json(response)["kind"] == "banding-calibration"
    assert state.events[0][0] == "options"
    assert state.events[1:] == [
        ("remember", {"noEject": True}),
        ("banding-calibrate", "LS-50 ED", 4000),
    ]


def test_banding_diagnostics_reads_the_model_and_the_folder_then_queues_the_pair_scan():
    state = _State()
    data = {
        "device": "usb:1",
        "dpi": 4000,
        "scan_folder": "/scans",
        "ui_scanner": {"noEject": True},
        "frame_items": [{"frame": 2}],
    }

    response = post(
        HttpRequest.from_target("POST", "/api/scanner/banding/diagnostics", data), state
    )

    assert response.status == 202
    assert _json(response)["kind"] == "banding-diagnostics"
    assert state.events[0][0] == "options"
    assert state.events[1:] == [
        ("remember", {"noEject": True}),
        ("diagnostics-folder", "/scans"),
        ("banding-diagnostics", "LS-50 ED", 4000, str(Path("/roll"))),
    ]


def test_unmatched_or_wrong_method_returns_none():
    state = _State()

    assert get(HttpRequest.from_target("GET", "/api/not-scanner"), state) is None
    assert post(HttpRequest.from_target("POST", "/api/not-scanner"), state) is None
    assert get(HttpRequest.from_target("POST", "/api/scanner/job"), state) is None
    assert post(HttpRequest.from_target("GET", "/api/scanner/cancel"), state) is None
