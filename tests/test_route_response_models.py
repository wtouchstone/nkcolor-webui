from dataclasses import FrozenInstanceError

import pytest

from nkcolor_webui.models.route_responses import (
    BandingStatusResponse,
    BuilderViewResponse,
    ExportResponse,
    GeometryResult,
    LevelResponse,
    PixelProbeResponse,
    PrecalPresetItem,
    PrecalPresetListResponse,
    ScanPresetItem,
    ScanPresetListResponse,
    ScanNameSuggestionResponse,
    ScannerCapabilitiesResponse,
    ScannerEjectResponse,
    ScannerPreviewResponse,
)


def test_banding_status_round_trip_and_validation():
    value = {
        "calibrated": True,
        "dpi": 4000,
        "created_utc": "2026-10-27T12:00:00+00:00",
        "error": None,
    }
    assert BandingStatusResponse.from_mapping(value).to_mapping() == value
    with pytest.raises(ValueError, match="missing a required field"):
        BandingStatusResponse.from_mapping({"calibrated": True})
    with pytest.raises(TypeError):
        BandingStatusResponse.from_mapping({**value, "calibrated": 1})


def test_scan_name_suggestion_response_round_trip():
    value = {
        "starting_index": 11,
        "example": "Scan (011).tiff",
        "matches": ["Scan (001).tiff", "Scan (010).tiff"],
    }
    assert ScanNameSuggestionResponse.from_mapping(value).to_mapping() == value


def geometry_result():
    return {
        "detected_crop": [0.1, 0.1, 0.9, 0.9],
        "detected_polygon": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
        "real_crop": [0.2, 0.2, 0.8, 0.8],
        "safe_crop": [0.1, 0.1, 0.9, 0.9],
        "movement_crop": [0, 0, 1, 1],
        "buffered_crop": [0.11, 0.11, 0.89, 0.89],
        "output_shape": [3945, 5959],
        "debug_crop": False,
    }


def project_item():
    return {
        "id": "frame-a",
        "name": "frame-01.tiff",
        "active": True,
        "process": "negative",
        "nikon_available": True,
        "infrared_available": False,
        "warning": None,
        "preview": False,
        "frame": 0,
        "frame_offset": 0,
        "frame_rotation": 3,
        "prepared": True,
        "cache_ready": True,
        "cache_error": None,
        "thumbnail_version": 4,
    }


def scanner_capabilities():
    return {
        "vendor": "Nikon",
        "product": "LS-50 ED",
        "revision": "1.20",
        "model": "ls-50",
        "x_dpi_range": [97, 4000],
        "y_dpi_range": [97, 4000],
        "optical_dpi": 4000,
        "max_frames": 6,
        "thumbnail_dpi": [97, 97],
        "focus_range": [0, 1023],
        "max_samples": 16,
        "framing": "perforation",
        "thumbnail": True,
        "multi_line": True,
        "eject": True,
        "autofocus": True,
        "hardware_metering": False,
        "interleavings": ["line-without-distance"],
        "x_boundary": 3946,
        "y_boundary": 5959,
        "exposure_range": [1, 67108863],
        "exact_nikon": True,
        "nikon_cms": True,
        "nikon_negative_meter": True,
        "nkscan_dust": True,
    }


def test_geometry_result_round_trip_is_exact_and_immutable():
    source = {**geometry_result(), "future_geometry_result": {"version": [2]}}
    model = GeometryResult.from_mapping(source)
    assert model.to_mapping() == source
    with pytest.raises(FrozenInstanceError):
        model.debug_crop = True  # type: ignore[misc]
    with pytest.raises(TypeError):
        model.extra_fields["future_geometry_result"]["version"] = []  # type: ignore[index]


@pytest.mark.parametrize(
    "value, message",
    [
        ({}, "missing a required field"),
        ({**geometry_result(), "detected_polygon": [[0, 0]]}, "must contain 4 points"),
        ({**geometry_result(), "output_shape": [0, 4]}, "must be at least 1"),
        ({**geometry_result(), "debug_crop": 0}, "must be a boolean"),
    ],
)
def test_geometry_result_rejects_invalid_shapes_and_types(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        GeometryResult.from_mapping(value)


def test_pixel_probe_response_round_trip_and_validation():
    source = {"capture_id": "frame-a", "density": [-0.1, 0.5, 1.1], "future": True}
    assert PixelProbeResponse.from_mapping(source).to_mapping() == source
    with pytest.raises(ValueError, match="capture_id and density"):
        PixelProbeResponse.from_mapping({"capture_id": "frame-a"})
    with pytest.raises(ValueError, match="3 values"):
        PixelProbeResponse.from_mapping({"capture_id": "frame-a", "density": [0, 1]})


def test_builder_view_response_keeps_all_current_arrays():
    sample = [[index / 256, index / 256] for index in range(257)]
    source = {
        "channel": "green",
        "characteristic": [[0, 0.1], [1, 0.9]],
        "intermediate": sample,
        "final": sample,
        "exposure": 382990,
        "values": [0.1, 0.2, 0.3],
        "future_builder_result": "kept",
    }
    assert BuilderViewResponse.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "change, message",
    [
        ({"channel": "cyan"}, "red, green, or blue"),
        ({"exposure": 0}, "at least 1"),
        ({"characteristic": [[0, 0]]}, "at least two points"),
        ({"intermediate": [[0, 0]]}, "257 points"),
        ({"final": [[0, 0]]}, "257 points"),
        ({"values": []}, "must not be empty"),
    ],
)
def test_builder_view_response_rejects_wrong_shapes_and_values(change, message):
    sample = [[index / 256, index / 256] for index in range(257)]
    source = {
        "channel": "red",
        "characteristic": [[0, 0], [1, 1]],
        "intermediate": sample,
        "final": sample,
        "exposure": 1,
        "values": [0],
    }
    source.update(change)
    with pytest.raises((TypeError, ValueError), match=message):
        BuilderViewResponse.from_mapping(source)


def test_level_response_keeps_optional_guided_counts():
    assert LevelResponse.from_mapping({"correction": -1.25}).to_mapping() == {
        "correction": -1.25
    }
    guided = {
        "correction": 0.5,
        "counts": {"horizontal": 2, "vertical": 1},
        "future": "kept",
    }
    assert LevelResponse.from_mapping(guided).to_mapping() == guided


def test_level_response_rejects_missing_or_invalid_values():
    with pytest.raises(ValueError, match="needs a correction"):
        LevelResponse.from_mapping({})
    with pytest.raises(ValueError, match="must not be negative"):
        LevelResponse.from_mapping(
            {"correction": 0, "counts": {"horizontal": -1, "vertical": 0}}
        )


def test_precal_preset_item_supports_builtin_and_saved_shapes():
    built_in = {
        "id": "neutral",
        "stock": "Any stock",
        "development": "No pre-calibration",
        "curves": {},
        "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "built_in": True,
    }
    saved = {
        **built_in,
        "id": "vision3-ecn-2",
        "format": "nkcolor-precalibration-v1",
        "stock": "Vision3",
        "development": "ECN-2",
        "built_in": False,
        "future": 2,
    }
    assert PrecalPresetItem.from_mapping(built_in).to_mapping() == built_in
    assert PrecalPresetItem.from_mapping(saved).to_mapping() == saved
    response = {"presets": [built_in, saved], "future_list": True}
    assert PrecalPresetListResponse.from_mapping(response).to_mapping() == response


def test_precal_preset_response_rejects_invalid_items():
    with pytest.raises(TypeError, match="must be a list"):
        PrecalPresetListResponse.from_mapping({"presets": {}})
    with pytest.raises(ValueError, match="missing a required field"):
        PrecalPresetItem.from_mapping({"id": "neutral"})
    with pytest.raises(ValueError, match="density matrix"):
        PrecalPresetItem.from_mapping(
            {
                "id": "bad",
                "stock": "Stock",
                "development": "Process",
                "curves": {},
                "matrix": [[float("nan"), 0, 0], [0, 1, 0], [0, 0, 1]],
                "built_in": False,
            }
        )


def test_scan_preset_item_and_list_round_trip():
    item = {
        "id": "film-default",
        "format": "nkcolor-scan-preset-v1",
        "name": "Film default",
        "settings": {"film": "negative", "irDustRemoval": "during_scan"},
        "future": {"version": 2},
    }
    assert ScanPresetItem.from_mapping(item).to_mapping() == item
    response = {"presets": [item], "future_list": True}
    assert ScanPresetListResponse.from_mapping(response).to_mapping() == response


def test_scan_preset_response_rejects_bad_format_and_list():
    with pytest.raises(ValueError, match="must be nkcolor-scan-preset-v1"):
        ScanPresetItem.from_mapping(
            {"id": "a", "format": "old", "name": "A", "settings": {}}
        )
    with pytest.raises(TypeError, match="must be a list"):
        ScanPresetListResponse.from_mapping({"presets": {}})


def test_scanner_capabilities_round_trip_keeps_exact_shape_and_unknown_fields():
    source = {**scanner_capabilities(), "future_capability": [1, 2]}
    model = ScannerCapabilitiesResponse.from_mapping(source)
    assert model.to_mapping() == source
    assert model.model == "ls-50"


@pytest.mark.parametrize(
    "change, message",
    [
        ({"x_dpi_range": [4000]}, "2 values"),
        ({"x_boundary": -1}, "must not be negative"),
        ({"interleavings": "line"}, "must be a list"),
        ({"exact_nikon": 1}, "must be a boolean"),
    ],
)
def test_scanner_capabilities_rejects_invalid_values(change, message):
    source = scanner_capabilities()
    source.update(change)
    with pytest.raises((TypeError, ValueError), match=message):
        ScannerCapabilitiesResponse.from_mapping(source)


def test_scanner_preview_response_round_trip_uses_project_records():
    source = {
        "image": "/api/library/thumb.jpg?id=frame-a",
        "shape": [3945, 5959, 3],
        "capture_id": "frame-a",
        "library": [project_item()],
        "future_preview": True,
    }
    assert ScannerPreviewResponse.from_mapping(source).to_mapping() == source


def test_scanner_preview_response_rejects_non_rgb_shape():
    with pytest.raises(ValueError, match="positive RGB dimensions"):
        ScannerPreviewResponse.from_mapping(
            {"image": "/x", "shape": [10, 10, 4], "capture_id": "a", "library": []}
        )


def test_export_response_round_trip_covers_files_uploads_and_optional_album():
    source = {
        "folder": "/tmp/exports",
        "files": [
            {
                "id": "frame-a",
                "path": "/tmp/exports/frame-a.tiff",
                "width": 5959,
                "height": 3945,
                "bit_depth": 16,
                "format": "tiff",
                "future_file": True,
            }
        ],
        "uploads": [
            {
                "id": "asset-a",
                "capture_id": "frame-a",
                "name": "frame-a.tiff",
                "kind": "export",
                "status": "created",
                "future_upload": 2,
            }
        ],
        "album": {"id": "album-a", "albumName": "Roll 1"},
        "future_export": 3,
    }
    model = ExportResponse.from_mapping(source)
    assert model.to_mapping() == source
    with pytest.raises(TypeError):
        model.album["id"] = "changed"  # type: ignore[index]


def test_export_response_keeps_current_optional_defaults():
    assert ExportResponse.from_mapping({"folder": "/tmp/x", "files": []}).to_mapping() == {
        "folder": "/tmp/x",
        "files": [],
        "uploads": [],
        "album": None,
    }


@pytest.mark.parametrize(
    "value, message",
    [
        ({"folder": "/tmp/x"}, "needs folder and files"),
        ({"folder": "/tmp/x", "files": {}}, "files must be a list"),
        (
            {
                "folder": "/tmp/x",
                "files": [{"id": "a", "path": "/x", "width": 0, "height": 1, "bit_depth": 8, "format": "png"}],
            },
            "dimensions must be positive",
        ),
        (
            {
                "folder": "/tmp/x",
                "files": [],
                "uploads": [{"id": "u", "capture_id": "a", "name": "x", "kind": "other", "status": "ok"}],
            },
            "must be export or raw",
        ),
    ],
)
def test_export_response_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        ExportResponse.from_mapping(value)


def test_scanner_eject_response_adds_message_to_shared_state_shape():
    source = {
        "server_id": "server-a",
        "revision": 42,
        "author": "client-a",
        "state": {"schema": 10},
        "project_path": "/tmp/roll",
        "project_generation": 3,
        "active_capture_id": "frame-a",
        "active_serial": 5,
        "library": [project_item()],
        "job": {"state": "idle"},
        "render": {"state": "idle"},
        "work": {"active": []},
        "message": "Film ejected",
        "future_eject": True,
    }
    assert ScannerEjectResponse.from_mapping(source).to_mapping() == source


def test_scanner_eject_response_requires_a_message_and_shared_state():
    with pytest.raises(ValueError, match="needs a message"):
        ScannerEjectResponse.from_mapping({})
    with pytest.raises(ValueError, match="needs server_id, revision, and state"):
        ScannerEjectResponse.from_mapping({"message": "done"})
