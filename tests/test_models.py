from dataclasses import FrozenInstanceError

import numpy as np
import pytest

from nkcolor_webui.output_edit import OutputSettings
from nkcolor_webui.models import (
    BuilderViewRequest,
    ClientPrecalModelRequest,
    ClientPrecalSourceRequest,
    DebugEventRequest,
    EditInput,
    ExportRequest,
    ExportUploadSettings,
    GeometryState,
    LevelRequest,
    PixelProbeRequest,
    ProjectItemApiRecord,
    RenderRequest,
    SavePrecalPresetRequest,
    SaveScanPresetRequest,
    ScanFrameRequest,
    ScannerCapabilitiesRequest,
    SharedStateEnvelope,
    SharedStateUpdateEnvelope,
)


def test_geometry_defaults_match_the_browser_edit_state():
    model = GeometryState.from_mapping({})

    assert model.to_mapping() == {
        "quarter_turns": 0,
        "flip_horizontal": False,
        "flip_vertical": False,
        "rotation": 0,
        "crop": [0, 0, 1, 1],
        "crop_modified": False,
        "autocrop": True,
        "autocrop_buffer": 0,
        "debug_crop": False,
    }


def test_geometry_round_trip_normalizes_turns_and_preserves_new_fields():
    source = {
        "quarter_turns": -1,
        "flip_horizontal": True,
        "flip_vertical": False,
        "rotation": 2.5,
        "crop": [0.1, 0.2, 0.8, 0.9],
        "crop_modified": True,
        "autocrop": False,
        "autocrop_buffer": 14,
        "debug_crop": True,
        "future_geometry": {"mode": "safe", "levels": [1, 2]},
    }

    result = GeometryState.from_mapping(source)

    assert result.quarter_turns == 3
    assert result.to_mapping() == {**source, "quarter_turns": 3}
    with pytest.raises(TypeError):
        result.extra_fields["future_geometry"] = {}  # type: ignore[index]
    with pytest.raises(TypeError):
        result.extra_fields["future_geometry"]["mode"] = "changed"  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        result.rotation = 0  # type: ignore[misc]


@pytest.mark.parametrize(
    "value, message",
    [
        ({"crop": [0, 0, 1]}, "four numbers"),
        ({"crop": [0.8, 0, 0.2, 1]}, "positive width"),
        ({"crop": [-0.1, 0, 1, 1]}, "from 0 through 1"),
        ({"rotation": 46}, "from -45 through 45"),
        ({"rotation": float("nan")}, "must be finite"),
        ({"autocrop_buffer": 1001}, "from 0 through 1000"),
        ({"autocrop": "false"}, "must be a boolean"),
    ],
)
def test_geometry_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        GeometryState.from_mapping(value)


def test_scan_frame_defaults_match_the_browser_request():
    model = ScanFrameRequest.from_mapping({"frame": 2})

    assert model.to_mapping() == {
        "frame": 2,
        "rect": None,
        "adjustment": 0,
        "quarter_turns": 3,
        "thumbnail": False,
        "preview": False,
        "replace_scan_capture_id": None,
    }


def test_scan_frame_round_trip_keeps_current_and_future_fields():
    source = {
        "frame": "5",
        "rect": [23905, 0, 29574, 3945],
        "adjustment": -42,
        "quarter_turns": 5,
        "thumbnail": True,
        "preview": True,
        "replace_scan_capture_id": "old-capture",
        "future_scan_option": {"value": [1, 2]},
    }

    result = ScanFrameRequest.from_mapping(source).to_mapping()

    assert result == {
        **source,
        "frame": 5,
        "quarter_turns": 1,
    }


def test_scan_frame_accepts_the_existing_legacy_adjustment_list():
    model = ScanFrameRequest.from_mapping({"frame": 1, "adjustment": [3, 19]})
    assert model.adjustment == 19


@pytest.mark.parametrize(
    "value, message",
    [
        ({}, "needs a frame number"),
        ({"frame": 0}, "at least 1"),
        ({"frame": 1, "rect": [0, 0, 0, 4]}, "positive height"),
        ({"frame": 1, "rect": [-1, 0, 4, 4]}, "must not be negative"),
        ({"frame": 1, "thumbnail": 1}, "must be a boolean"),
        ({"frame": 1, "adjustment": []}, "must not be an empty list"),
    ],
)
def test_scan_frame_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        ScanFrameRequest.from_mapping(value)


def test_project_item_defaults_match_library_items_response():
    model = ProjectItemApiRecord.from_mapping({"id": "abc", "name": "frame-01.tiff"})

    assert model.to_mapping() == {
        "id": "abc",
        "name": "frame-01.tiff",
        "active": False,
        "process": None,
        "nikon_available": False,
        "infrared_available": False,
        "warning": None,
        "preview": False,
        "frame": None,
        "frame_offset": None,
        "frame_rotation": None,
        "prepared": False,
        "cache_ready": False,
        "cache_error": None,
        "thumbnail_version": 0,
    }


def test_project_item_round_trip_preserves_an_unknown_api_field():
    source = {
        "id": "abc",
        "name": "frame-01.tiff",
        "active": True,
        "process": "negative",
        "nikon_available": True,
        "infrared_available": False,
        "warning": None,
        "preview": False,
        "frame": 0,
        "frame_offset": -10,
        "frame_rotation": 3,
        "prepared": True,
        "cache_ready": True,
        "cache_error": None,
        "thumbnail_version": 12,
        "future_status": {"ready": True},
    }
    assert ProjectItemApiRecord.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "value, message",
    [
        ({"name": "frame.tiff"}, "needs id and name"),
        ({"id": "", "name": "frame.tiff"}, "must not be empty"),
        ({"id": "id", "name": "frame.tiff", "frame": -1}, "must not be negative"),
        ({"id": "id", "name": "frame.tiff", "frame_rotation": 4}, "from 0 through 3"),
        ({"id": "id", "name": "frame.tiff", "cache_ready": "yes"}, "must be a boolean"),
    ],
)
def test_project_item_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        ProjectItemApiRecord.from_mapping(value)


def test_shared_state_update_defaults_match_the_current_server_reads():
    model = SharedStateUpdateEnvelope.from_mapping({})

    assert model.to_mapping() == {
        "server_id": "",
        "author": "",
        "base_revision": -1,
        "base_state": {},
        "state": {},
    }


def test_shared_state_update_round_trip_preserves_old_and_future_state():
    source = {
        "server_id": " server-a ",
        "author": "client-a",
        "base_revision": "42",
        "base_state": {"schema": 6, "old_field": [1, 2]},
        "state": {"schema": 10, "edit": {"cms": True}},
        "future_envelope": {"sequence": 9},
    }

    result = SharedStateUpdateEnvelope.from_mapping(source)

    assert result.server_id == "server-a"
    assert result.base_revision == 42
    assert result.to_mapping() == {
        **source,
        "server_id": "server-a",
        "base_revision": 42,
    }
    with pytest.raises(TypeError):
        result.state["schema"] = 11  # type: ignore[index]


def test_shared_state_response_round_trip_uses_project_item_models():
    source = {
        "server_id": "server-a",
        "revision": 42,
        "author": "client-a",
        "state": {"schema": 10},
        "project_path": "/tmp/roll",
        "active_capture_id": "abc",
        "library": [{"id": "abc", "name": "frame-01.tiff", "prepared": True}],
        "job": {"state": "idle", "items": []},
        "render": {"state": "idle", "phase": "", "progress": None},
        "work": {"active": [], "queued": []},
        "future_response": True,
    }

    result = SharedStateEnvelope.from_mapping(source)

    assert result.library[0].prepared is True
    mapped = result.to_mapping()
    assert mapped["future_response"] is True
    assert mapped["library"][0] == {
        "id": "abc",
        "name": "frame-01.tiff",
        "active": False,
        "process": None,
        "nikon_available": False,
        "infrared_available": False,
        "warning": None,
        "preview": False,
        "frame": None,
        "frame_offset": None,
        "frame_rotation": None,
        "prepared": True,
        "cache_ready": False,
        "cache_error": None,
        "thumbnail_version": 0,
    }


@pytest.mark.parametrize(
    "model, value, message",
    [
        (SharedStateUpdateEnvelope, [], "must be an object"),
        (SharedStateUpdateEnvelope, {"base_revision": -2}, "must be at least -1"),
        (SharedStateUpdateEnvelope, {"state": []}, "must be an object"),
        (SharedStateEnvelope, {"server_id": "a"}, "needs server_id, revision, and state"),
        (
            SharedStateEnvelope,
            {"server_id": "a", "revision": 1, "state": {}, "library": {}},
            "must be a list",
        ),
    ],
)
def test_shared_state_envelopes_reject_invalid_values(model, value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        model.from_mapping(value)


def test_edit_input_uses_nkcolor_defaults_and_is_deeply_immutable():
    model = EditInput.from_mapping({})

    assert model.to_mapping() == {}
    assert np.array_equal(model.settings.matrix, np.eye(3, dtype=np.float32))
    assert model.settings.cms is True
    assert model.settings.highlight_recovery is False
    assert model.settings.matrix.flags.writeable is False
    with pytest.raises(ValueError):
        model.settings.matrix[0, 0] = 2


def test_edit_input_preserves_unknown_fields_and_uses_edit_settings_validation():
    source = {
        "cms": False,
        "highlight_recovery": True,
        "output": {"brightness": 0.25},
        "future_edit": {"amount": [1, 2]},
    }

    model = EditInput.from_mapping(source)

    assert model.settings.cms is False
    assert model.settings.highlight_recovery is True
    assert not hasattr(model.settings, "brightness")
    assert OutputSettings.from_edit(model.to_mapping()).brightness == 0.25
    assert model.to_mapping() == source
    with pytest.raises(TypeError):
        model.fields["future_edit"]["amount"] = []  # type: ignore[index]


def test_edit_input_rejects_values_rejected_by_edit_settings():
    with pytest.raises(ValueError, match="curve needs at least two points"):
        EditInput.from_mapping({"curves": {"red": [[0, 0]]}})


def test_render_request_defaults_match_the_current_render_paths():
    model = RenderRequest.from_mapping({})

    assert model.edit.to_mapping() == {}
    assert model.quality == "editor"
    assert model.preview_resolution == "fast"
    assert model.edit_preview_pixels == 1800
    assert model.client_geometry is False
    assert model.geometry == GeometryState.from_mapping({})


def test_render_request_round_trip_preserves_edit_and_future_fields():
    source = {
        "cms": False,
        "quality": "thumbnail",
        "preview_resolution": "full",
        "edit_preview_pixels": 1200,
        "client_geometry": True,
        "geometry": {
            "quarter_turns": 1,
            "flip_horizontal": False,
            "flip_vertical": False,
            "rotation": 0,
            "crop": [0, 0, 1, 1],
            "crop_modified": False,
            "autocrop": True,
            "autocrop_buffer": 0,
            "debug_crop": False,
            "future_geometry": "kept",
        },
        "future_render": {"version": 2},
    }

    assert RenderRequest.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "value, message",
    [
        ({"quality": "display"}, "must be thumbnail or editor"),
        ({"quality": "large"}, "must be thumbnail or editor"),
        ({"preview_resolution": "medium"}, "must be fast or full"),
        ({"edit_preview_pixels": 599}, "from 600 through 2400"),
        ({"edit_preview_pixels": 2401}, "from 600 through 2400"),
        ({"client_geometry": 1}, "must be a boolean"),
        ({"geometry": {"crop": [0, 0, 2, 1]}}, "from 0 through 1"),
    ],
)
def test_render_request_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        RenderRequest.from_mapping(value)


def test_pixel_probe_round_trip_preserves_current_and_future_fields():
    source = {
        "point": [0.25, 0.75],
        "geometry": {"crop": [0.1, 0.2, 0.9, 0.8]},
        "density_bounds": [[0.1, 1.1], [0.2, 1.2], [0.3, 1.3]],
        "future_probe": True,
    }

    assert PixelProbeRequest.from_mapping(source).to_mapping() == {
        **source,
        "geometry": GeometryState.from_mapping(source["geometry"]).to_mapping(),
    }


@pytest.mark.parametrize(
    "value, message",
    [
        ({"geometry": {}, "density_bounds": [[0, 1]] * 3}, "needs a point"),
        ({"point": [2, 0], "geometry": {}, "density_bounds": [[0, 1]] * 3}, "inside the image"),
        ({"point": [0, 0], "density_bounds": [[0, 1]] * 3}, "needs geometry"),
        ({"point": [0, 0], "geometry": {}}, "needs density bounds"),
        ({"point": [0, 0], "geometry": {}, "density_bounds": [[0, 1]]}, "three channel pairs"),
        ({"point": [0, 0], "geometry": {}, "density_bounds": [[0, 1], [0, 0], [0, 1]]}, "below its high"),
    ],
)
def test_pixel_probe_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        PixelProbeRequest.from_mapping(value)


def test_builder_view_defaults_and_round_trip():
    assert BuilderViewRequest.from_mapping({}).to_mapping() == {"channel": 0}
    source = {"channel": 2, "cms": False, "future_builder": [1, 2]}
    model = BuilderViewRequest.from_mapping(source)
    assert model.channel == 2
    assert model.edit.settings.cms is False
    assert model.to_mapping() == source


@pytest.mark.parametrize("channel", [-1, 3, 1.5, True])
def test_builder_view_rejects_an_invalid_channel(channel):
    with pytest.raises((TypeError, ValueError), match="builder channel"):
        BuilderViewRequest.from_mapping({"channel": channel})


@pytest.mark.parametrize(
    "source",
    [
        {"mode": "horizontal", "line": [10, 20, 80, 22]},
        {"mode": "vertical", "lines": [[10, 20, 12, 80]], "center_x": 50},
        {
            "mode": "guided",
            "lines": [[10, 20, 80, 22], [12, 20, 10, 80]],
            "center_x": 50,
            "future_level": "kept",
        },
    ],
)
def test_level_request_round_trips_each_current_mode(source):
    assert LevelRequest.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "value, message",
    [
        ({}, "must be horizontal, vertical, or guided"),
        ({"mode": "diagonal"}, "must be horizontal, vertical, or guided"),
        ({"mode": "horizontal"}, "must contain two points"),
        ({"mode": "horizontal", "line": [1, 1, 1, 1]}, "too short"),
        ({"mode": "vertical", "lines": [], "center_x": 1}, "at least one line"),
        ({"mode": "vertical", "lines": [[0, 0, 4, 1]], "center_x": 1}, "vertical guide"),
        ({"mode": "guided", "lines": [[0, 0, 1, 0]], "center_x": 1}, "usable guide"),
        ({"mode": "guided", "lines": [[0, 0, 4, 0]]}, "must be a number"),
    ],
)
def test_level_request_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        LevelRequest.from_mapping(value)


def test_precal_preset_round_trip_uses_edit_settings_validation():
    source = {
        "stock": " Portra 400 ",
        "development": " ECN-2 ",
        "curves": {"red": [[0, 0], [1, 1]]},
        "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "future_preset": {"version": 2},
    }

    model = SavePrecalPresetRequest.from_mapping(source)

    assert model.stock == "Portra 400"
    assert model.development == "ECN-2"
    assert model.edit.settings.matrix.flags.writeable is False
    assert model.to_mapping() == {
        **source,
        "stock": "Portra 400",
        "development": "ECN-2",
    }


@pytest.mark.parametrize(
    "value, message",
    [
        ({"stock": "", "development": "ECN-2"}, "stock must not be blank"),
        ({"stock": "---", "development": "ECN-2"}, "stock has no usable characters"),
        ({"stock": "Stock", "development": ""}, "development must not be blank"),
        (
            {"stock": "Stock", "development": "Process", "curves": {"red": []}},
            "curve needs at least two points",
        ),
    ],
)
def test_precal_preset_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        SavePrecalPresetRequest.from_mapping(value)


def test_scan_preset_defaults_and_filtered_storage_match_the_store():
    model = SaveScanPresetRequest.from_mapping(
        {
            "name": " Film default ",
            "settings": {
                "film": "negative",
                "dpi": "4000",
                "device": "usb:1",
                "future_setting": True,
            },
            "future_preset": 3,
        }
    )

    assert model.to_mapping() == {
        "name": "Film default",
        "settings": {
            "film": "negative",
            "dpi": "4000",
            "device": "usb:1",
            "future_setting": True,
        },
        "future_preset": 3,
    }
    assert model.stored_settings() == {"film": "negative", "dpi": "4000"}


def test_scan_preset_accepts_empty_settings_but_rejects_bad_names_and_settings():
    assert SaveScanPresetRequest.from_mapping({"name": "Default"}).to_mapping() == {
        "name": "Default",
        "settings": {},
    }
    with pytest.raises(ValueError, match="must not be blank"):
        SaveScanPresetRequest.from_mapping({"name": " "})
    with pytest.raises(ValueError, match="no usable characters"):
        SaveScanPresetRequest.from_mapping({"name": "---"})
    with pytest.raises(TypeError, match="must be an object"):
        SaveScanPresetRequest.from_mapping({"name": "Default", "settings": []})


def test_client_precal_source_defaults_and_round_trip():
    model = ClientPrecalSourceRequest.from_mapping({"id": "frame-a"})
    assert model.to_mapping() == {
        "id": "frame-a",
        "geometry": GeometryState.from_mapping({}).to_mapping(),
        "quality": "thumbnail",
        "apply_geometry": True,
    }
    source = {
        "id": "frame-a",
        "geometry": {"quarter_turns": 3, "future_geometry": "kept"},
        "future_source": [1, 2],
    }
    result = ClientPrecalSourceRequest.from_mapping(source).to_mapping()
    assert result["id"] == source["id"]
    assert result["geometry"]["quarter_turns"] == 3
    assert result["geometry"]["future_geometry"] == "kept"
    assert result["future_source"] == [1, 2]


def test_client_precal_source_takes_fine_rotation_and_a_full_source_without_geometry():
    with pytest.raises(ValueError, match="needs an id"):
        ClientPrecalSourceRequest.from_mapping({})
    # The server rotates the source, as the browser test's reference does
    rotated = ClientPrecalSourceRequest.from_mapping(
        {"id": "frame-a", "geometry": {"rotation": 0.5}}
    )
    assert rotated.geometry.rotation == 0.5
    full = ClientPrecalSourceRequest.from_mapping(
        {"id": "frame-a", "quality": "full", "apply_geometry": False}
    )
    assert full.quality == "full"
    with pytest.raises(ValueError, match="no geometry"):
        ClientPrecalSourceRequest.from_mapping({"id": "frame-a", "quality": "full"})
    raw = ClientPrecalSourceRequest.from_mapping(
        {
            "id": "frame-a",
            "geometry": {"rotation": 0.25},
            "quality": "editor",
            "apply_geometry": False,
        }
    )
    assert raw.quality == "editor"
    assert raw.apply_geometry is False


def test_client_precal_model_round_trip_and_defaults():
    source = {
        "id": "frame-a",
        "edit": {"cms": False, "future_edit": 2},
        "future_model": True,
    }
    model = ClientPrecalModelRequest.from_mapping(source)
    assert model.edit.settings.cms is False
    assert model.to_mapping() == source
    assert ClientPrecalModelRequest.from_mapping({"id": "frame-a"}).to_mapping() == {
        "id": "frame-a",
        "edit": {},
    }


def test_client_precal_model_rejects_bad_id_and_edit():
    with pytest.raises(ValueError, match="needs an id"):
        ClientPrecalModelRequest.from_mapping({})
    with pytest.raises(TypeError, match="edit must be an object"):
        ClientPrecalModelRequest.from_mapping({"id": "frame-a", "edit": []})


def test_export_defaults_match_the_current_export_service():
    model = ExportRequest.from_mapping({"items": [{"id": "frame-a"}]})

    assert model.to_mapping() == {
        "items": [{"id": "frame-a", "edit": {}}],
        "folder": "",
        "format": "tiff",
        "bit_depth": 16,
        # RGB unless Grayscale is asked for (2026-11-13)
        "color": "rgb",
        "name_template": "{{original name}}_edited",
        "upload": {
            "destination": "none",
            "server_url": "",
            "api_key": "",
            "raw_scans": False,
            "create_album": False,
            "album_name": "",
        },
        "encoding": {"compression": "deflate"},
    }


def test_export_round_trip_preserves_items_uploads_and_future_fields():
    source = {
        "items": [
            {"id": "frame-a", "edit": {"cms": False}, "future_item": "kept"},
            {"id": "frame-b", "edit": {}},
        ],
        "folder": " /tmp/exports ",
        "format": "PNG",
        "bit_depth": "8",
        "name_template": "{{original name}}-{{frame}}-{{index}}",
        "upload": {
            "destination": "IMMICH",
            "server_url": " https://photos.example.test/api/ ",
            "api_key": " secret ",
            "raw_scans": True,
            "create_album": True,
            "album_name": " Roll 1 ",
            "future_upload": 1,
        },
        "future_export": {"version": 2},
    }

    result = ExportRequest.from_mapping(source).to_mapping()

    assert result == {
        **source,
        "folder": "/tmp/exports",
        "format": "png",
        "bit_depth": 8,
        "color": "rgb",
        "upload": {
            **source["upload"],
            "destination": "immich",
            "server_url": "https://photos.example.test/api/",
            "api_key": "secret",
            "album_name": "Roll 1",
        },
        "encoding": {"level": 3},
    }


def test_export_encoding_fills_defaults_and_keeps_given_settings():
    model = ExportRequest.from_mapping(
        {
            "items": [{"id": "a"}],
            "format": "avif",
            "encoding": {"lossless": True, "chroma": "420"},
        }
    )

    assert model.bit_depth == 10
    assert model.encoding.to_mapping() == {
        "lossless": True,
        "quality": 80,
        "effort": 4,
        "chroma": "420",
    }
    jxl = ExportRequest.from_mapping(
        {"items": [{"id": "a"}], "format": "jxl", "encoding": {"distance": 2}}
    )
    assert jxl.encoding.to_mapping() == {"lossless": True, "distance": 2.0, "effort": 7}
    assert ExportRequest.from_mapping({"items": [{"id": "a"}], "format": "jpeg"}).bit_depth == 8


@pytest.mark.parametrize(
    "value, message",
    [
        ({}, "select at least one image"),
        ({"items": []}, "select at least one image"),
        ({"items": [{}]}, "export item needs an id"),
        ({"items": [{"id": "a"}], "format": "bmp"}, "TIFF, PNG, JPEG XL, JPEG, WebP, or AVIF"),
        ({"items": [{"id": "a"}], "bit_depth": 12}, "must be 8 or 16"),
        ({"items": [{"id": "a"}], "format": "webp", "bit_depth": 16}, "WebP export bit depth must be 8"),
        ({"items": [{"id": "a"}], "format": "jpeg", "encoding": {"quality": 0}}, "from 1 to 100"),
        ({"items": [{"id": "a"}], "format": "jxl", "encoding": {"lossless": 1}}, "must be a boolean"),
        ({"items": [{"id": "a"}], "format": "jpeg", "encoding": {"chroma": "411"}}, "must be one of"),
        ({"items": [{"id": "a"}], "encoding": []}, "export encoding must be an object"),
        ({"items": [{"id": "a"}], "name_template": "{{camera}}"}, "unknown filename placeholder"),
        ({"items": [{"id": "a"}], "upload": []}, "upload settings must be an object"),
        (
            {"items": [{"id": "a"}], "upload": {"destination": "cloud"}},
            "unknown upload destination",
        ),
    ],
)
def test_export_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        ExportRequest.from_mapping(value)


def test_export_rejects_more_than_two_hundred_items():
    with pytest.raises(ValueError, match="at most 200"):
        ExportRequest.from_mapping({"items": [{"id": str(index)} for index in range(201)]})


def test_immich_upload_settings_match_current_validation():
    model = ExportUploadSettings.from_mapping(
        {
            "destination": "immich",
            "server_url": "https://photos.example.test/api",
            "api_key": "secret",
            "raw_scans": True,
            "create_album": True,
            "album_name": "Roll",
        }
    )
    assert model.destination == "immich"
    with pytest.raises(ValueError, match="http"):
        ExportUploadSettings.from_mapping(
            {"destination": "immich", "server_url": "photos.test", "api_key": "x"}
        )
    with pytest.raises(ValueError, match="API key"):
        ExportUploadSettings.from_mapping(
            {"destination": "immich", "server_url": "https://photos.test", "api_key": ""}
        )
    with pytest.raises(ValueError, match="album name"):
        ExportUploadSettings.from_mapping(
            {
                "destination": "immich",
                "server_url": "https://photos.test",
                "api_key": "x",
                "create_album": True,
            }
        )


def test_debug_event_defaults_and_round_trip_are_immutable():
    assert DebugEventRequest.from_mapping({}).to_mapping() == {
        "event": "browser.event",
        "details": None,
        "client_id": "",
    }
    source = {
        "event": "frame.selected",
        "details": {"frames": [1, 2]},
        "client_id": "browser-a",
        "future_debug": True,
    }
    model = DebugEventRequest.from_mapping(source)
    assert model.to_mapping() == source
    with pytest.raises(TypeError):
        model.details["frames"] = []  # type: ignore[index]


def test_debug_event_rejects_non_json_details():
    with pytest.raises(TypeError, match="must contain JSON values"):
        DebugEventRequest.from_mapping({"details": object()})


def test_scanner_capabilities_request_preserves_future_fields():
    source = {"device": "usb:1", "future": True}
    assert ScannerCapabilitiesRequest.from_mapping(source).to_mapping() == source


def test_scanner_capabilities_request_requires_a_string_device():
    with pytest.raises(TypeError, match="must be a string"):
        ScannerCapabilitiesRequest.from_mapping({"device": 1})


def test_client_precal_requests_reject_display_and_validate_max_pixels():
    from nkcolor_webui.models.operations import ClientPrecalReferenceRequest

    for cls in (ClientPrecalSourceRequest, ClientPrecalReferenceRequest):
        base = {"id": "frame-a"}
        assert cls.from_mapping(base).quality == "thumbnail"
        for quality in ("thumbnail", "editor", "full"):
            assert cls.from_mapping({**base, "quality": quality, "apply_geometry": quality != "full"}).quality == quality
        with pytest.raises(ValueError, match="invalid"):
            cls.from_mapping({**base, "quality": "display"})
        with pytest.raises(ValueError, match="cannot set max pixels"):
            cls.from_mapping({**base, "quality": "full", "apply_geometry": False, "max_pixels": 1800})
        with pytest.raises(ValueError, match="from 1 through 2400"):
            cls.from_mapping({**base, "quality": "editor", "max_pixels": 2401})
        with pytest.raises(ValueError, match="from 1 through 2400"):
            cls.from_mapping({**base, "quality": "editor", "max_pixels": 0})
        model = cls.from_mapping({**base, "quality": "editor", "max_pixels": 1800, "apply_geometry": False})
        assert model.max_pixels == 1800
        assert model.to_mapping()["max_pixels"] == 1800
