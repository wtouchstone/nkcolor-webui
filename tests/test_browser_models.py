import json
from pathlib import Path
import shutil
import subprocess

import pytest

from nkcolor_webui.models import (
    BuilderViewRequest,
    CaptureIdRequest,
    ClientPrecalModelRequest,
    ClientPrecalSourceRequest,
    DebugEventRequest,
    EditInput,
    EmptyJsonRequest,
    ExportRequest,
    FolderCreateRequest,
    FolderOpenRequest,
    GeometryState,
    LevelRequest,
    PixelProbeRequest,
    ProjectItemApiRecord,
    RenderRequest,
    SavePrecalPresetRequest,
    SaveScanPresetRequest,
    ScanFrameRequest,
    ScanSettings,
    ScannerCapabilitiesRequest,
)


MODELS = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "api-models.js"
)
APP = MODELS.with_name("app.js")
NODE = shutil.which("node")


def run_models(expression):
    script = f"""
const fs = require('fs');
const vm = require('vm');
const {{URL}} = require('url');
const context = {{globalThis: {{}}, URL}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(MODELS))}, 'utf8'), context);
const models = context.globalThis.NkcolorApiModels;
let answer;
try {{ answer = {{ok: true, value: ({expression})}}; }}
catch (error) {{ answer = {{ok: false, name: error.name, message: error.message}}; }}
process.stdout.write(JSON.stringify(answer));
"""
    completed = subprocess.run(
        [NODE, "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


pytestmark = pytest.mark.skipif(NODE is None, reason="Node is required")


def test_geometry_defaults_and_serialized_form_match_python():
    result = run_models("({adapted: models.adaptGeometry({}), serialized: models.serializeGeometry({})})")
    assert result["ok"] is True
    expected = {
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
    assert result["value"] == {"adapted": expected, "serialized": expected}


def test_geometry_matches_python_and_preserves_unknown_fields_without_mutating_input():
    source = {
        "quarter_turns": -1,
        "crop": [0.1, 0.2, 0.8, 0.9],
        "debug_crop": True,
        "future_geometry": {"mode": "safe", "levels": [1, 2]},
    }
    result = run_models(
        f"""(() => {{
          const source = {json.dumps(source)};
          const before = JSON.stringify(source);
          return {{value: models.adaptGeometry(source), serialized: models.serializeGeometry(source), unchanged: JSON.stringify(source) === before}};
        }})()"""
    )
    assert result["ok"] is True
    assert result["value"]["value"] == GeometryState.from_mapping(source).to_mapping()
    assert result["value"]["serialized"] == GeometryState.from_mapping(source).to_mapping()
    assert result["value"]["unchanged"] is True


@pytest.mark.parametrize(
    "expression,error_name",
    [
        ("models.adaptGeometry({crop: [0, 0, 0, 1]})", "RangeError"),
        ("models.adaptGeometry({rotation: 'bad'})", "TypeError"),
        ("models.adaptScanFrameState({frame: 0})", "RangeError"),
        ("models.adaptScanFrameRequest({frame: 1, rect: [0, 0, 0, 4]})", "RangeError"),
        ("models.adaptProjectItem({})", "TypeError"),
        ("models.adaptSharedStateUpdate({state: []})", "TypeError"),
    ],
)
def test_invalid_records_are_rejected(expression, error_name):
    result = run_models(expression)
    assert result["ok"] is False
    assert result["name"] == error_name


def test_scan_frame_state_adapter_matches_current_ui_keys_and_saved_queue_rule():
    result = run_models(
        """(() => {
          const source = {frame: 2, offset: '8', quarter_turns: -1, queued: false,
            rect: [10, 20, 30, 40], preview_capture_id: 'preview-2'};
          return {adapted: models.adaptScanFrameState(source), saved: models.serializeScanFrameState(source)};
        })()"""
    )
    assert result["ok"] is True
    adapted = result["value"]["adapted"]
    assert adapted["index"] == 1
    assert adapted["frame"] == 2
    assert adapted["autoOffset"] == 0
    assert adapted["offset"] == 8
    assert adapted["quarterTurns"] == 3
    assert adapted["queued"] is False
    assert adapted["hasThumbnail"] is False
    assert adapted["state"] == "queued"
    assert adapted["preview_capture_id"] == "preview-2"
    assert "queued" not in result["value"]["saved"]


def test_a_saved_frame_keeps_the_film_base_its_thumbnail_measured():
    """2026-10-29: the base travels with the frame table, so a scan after a
    restart still gives nkscan the thumbnail's film base."""
    result = run_models(
        """(() => {
          const source = {frame: 1, rect: [10, 20, 30, 40], baseDensity: [0.416, 0.773, 1.062]};
          return models.serializeScanFrameState(source).baseDensity;
        })()"""
    )
    assert result["ok"] is True
    assert result["value"] == [0.416, 0.773, 1.062]
    bad = run_models("models.adaptScanFrameState({frame: 1, baseDensity: [0.4, 0.7]})")
    assert bad["ok"] is False


def test_scan_frame_request_adapter_matches_python_and_preserves_future_fields():
    source = {
        "frame": "5",
        "rect": [23905, 0, 29574, 3945],
        "adjustment": [3, 19],
        "quarter_turns": 5,
        "thumbnail": True,
        "preview": True,
        "replace_scan_capture_id": "old-capture",
        "future_scan_option": {"value": [1, 2]},
    }
    result = run_models(f"models.adaptScanFrameRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == ScanFrameRequest.from_mapping(source).to_mapping()


def test_project_item_adapter_matches_the_server_library_record():
    result = run_models(
        """models.adaptProjectItem({id: 'abc', name: 'frame-01.tiff', process: 'negative',
          nikon_available: true, frame: 0, frame_offset: 12, frame_rotation: 1,
          prepared: true, cache_ready: true, thumbnail_version: 4})"""
    )
    assert result["ok"] is True
    assert result["value"] == {
        "id": "abc",
        "name": "frame-01.tiff",
        "active": False,
        "process": "negative",
        "nikon_available": True,
        "infrared_available": False,
        "warning": None,
        "preview": False,
        "frame": 0,
        "frame_offset": 12,
        "frame_rotation": 1,
        "prepared": True,
        "cache_ready": True,
        "cache_error": None,
        "thumbnail_version": 4,
    }


def test_project_item_requires_name_and_matches_python_unknown_field_round_trip():
    missing = run_models("models.adaptProjectItem({id: 'abc'})")
    assert missing["ok"] is False

    source = {
        "id": "abc",
        "name": "frame-01.tiff",
        "frame_rotation": 3,
        "future_status": {"ready": True},
    }
    result = run_models(f"models.adaptProjectItem({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == ProjectItemApiRecord.from_mapping(source).to_mapping()


def test_shared_state_update_round_trip_matches_the_current_post_body():
    result = run_models(
        """(() => {
          const source = {server_id: 'server-1', author: 'browser-1', base_revision: 9,
            base_state: {schema: 10, scan_frames: [{frame: 1, offset: 0}]},
            state: {schema: 10, scan_frames: [{frame: 1, offset: 8}]}};
          const before = JSON.stringify(source);
          const adapted = models.adaptSharedStateUpdate(source);
          adapted.state.scan_frames[0].offset = 12;
          return {saved: models.serializeSharedStateUpdate(source), unchanged: JSON.stringify(source) === before};
        })()"""
    )
    assert result["ok"] is True
    assert result["value"]["saved"] == {
        "server_id": "server-1",
        "author": "browser-1",
        "base_revision": 9,
        "base_state": {"schema": 10, "scan_frames": [{"frame": 1, "offset": 0}]},
        "state": {"schema": 10, "scan_frames": [{"frame": 1, "offset": 8}]},
    }
    assert result["value"]["unchanged"] is True


def test_shared_state_update_accepts_initial_revision_and_preserves_future_fields():
    result = run_models(
        "models.adaptSharedStateUpdate({server_id: ' server-1 ', base_revision: -1, future_envelope: {sequence: 9}})"
    )
    assert result == {
        "ok": True,
        "value": {
            "future_envelope": {"sequence": 9},
            "server_id": "server-1",
            "author": "",
            "base_revision": -1,
            "base_state": {},
            "state": {},
        },
    }


def test_model_versions_are_explicit():
    result = run_models(
        "({model: models.MODEL_VERSION, sharedState: models.SHARED_STATE_SCHEMA, scanTurns: models.DEFAULT_SCAN_QUARTER_TURNS})"
    )
    assert result == {
        "ok": True,
        "value": {"model": 1, "sharedState": 12, "scanTurns": 3},
    }


def test_edit_input_preserves_the_validated_raw_payload():
    source = {
        "curves": {"red": [[0, 0], [0.5, 0.4], [1, 1]]},
        "matrix": [[1, 0.1, 0], [0, 1, 0], [0, 0, 1]],
        "analysis_rect": [0.1, 0.2, 0.9, 0.8],
        "output": {"brightness": 0.25, "future_output": True},
        "cms": False,
        "future_edit": {"version": 2},
    }
    result = run_models(f"models.adaptEditInput({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == EditInput.from_mapping(source).to_mapping()


def test_render_request_defaults_and_round_trip_match_python():
    default_result = run_models("models.adaptRenderRequest({})")
    assert default_result["ok"] is True
    assert default_result["value"] == RenderRequest.from_mapping({}).to_mapping()

    source = {
        "quality": "thumbnail",
        "preview_resolution": "full",
        "edit_preview_pixels": "1200",
        "client_geometry": True,
        "geometry": {"rotation": 2.5, "future_geometry": "kept"},
        "output": {"contrast": 0.2},
        "future_edit": [1, 2],
    }
    result = run_models(f"models.adaptRenderRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == RenderRequest.from_mapping(source).to_mapping()


def test_pixel_probe_request_matches_python_and_preserves_unknown_fields():
    source = {
        "point": [0.25, 0.75],
        "geometry": {"crop": [0.1, 0.2, 0.9, 0.8]},
        "density_bounds": [[-0.1, 1.1], [-0.2, 1.2], [-0.3, 1.3]],
        "future_probe": {"sample": 4},
    }
    result = run_models(f"models.adaptPixelProbeRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == PixelProbeRequest.from_mapping(source).to_mapping()


def test_builder_view_request_matches_python_defaults_and_edit_fields():
    source = {"channel": "2", "cms": False, "future_builder": "kept"}
    result = run_models(f"models.adaptBuilderViewRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == BuilderViewRequest.from_mapping(source).to_mapping()


@pytest.mark.parametrize(
    "source",
    [
        {"mode": "horizontal", "line": [10, 20, 100, 24], "future_level": 1},
        {"mode": "vertical", "lines": [[10, 20, 14, 100]], "center_x": 50},
        {
            "mode": "guided",
            "lines": [[10, 20, 100, 24], [10, 20, 14, 100]],
            "center_x": 50,
        },
    ],
)
def test_level_request_modes_match_python(source):
    result = run_models(f"models.adaptLevelRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == LevelRequest.from_mapping(source).to_mapping()


@pytest.mark.parametrize(
    "expression,error_name",
    [
        ("models.adaptEditInput({curves: {red: [[0, 0], [0.5, 0.7], [1, 0.6]]}})", "RangeError"),
        ("models.adaptRenderRequest({quality: 'full'})", "RangeError"),
        ("models.adaptRenderRequest({edit_preview_pixels: 279})", "RangeError"),
        ("models.adaptPixelProbeRequest({point: [0, 0], geometry: {}})", "RangeError"),
        ("models.adaptPixelProbeRequest({point: [2, 0], geometry: {}, density_bounds: [[0, 1], [0, 1], [0, 1]]})", "RangeError"),
        ("models.adaptBuilderViewRequest({channel: 3})", "RangeError"),
        ("models.adaptLevelRequest({mode: 'horizontal', line: [1, 1, 1, 1]})", "RangeError"),
        ("models.adaptLevelRequest({mode: 'guided', lines: [], center_x: 2})", "RangeError"),
    ],
)
def test_edit_and_geometry_requests_reject_invalid_values(expression, error_name):
    result = run_models(expression)
    assert result["ok"] is False
    assert result["name"] == error_name


def test_precal_preset_request_matches_python_and_preserves_edit_fields():
    source = {
        "stock": " Portra 400 ",
        "development": " ECN-2 ",
        "film": {"type": "c41", "ecn2_development": True, "balance": "daylight"},
        "curves": {"red": [[0, 0], [1, 1]]},
        "density_curves": {"red": [[0.0, 0.0], [1.5, 1.5]]},
        "shadow_rolloff": True,
        "future_preset": {"version": 2},
    }
    result = run_models(f"models.adaptSavePrecalPresetRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == SavePrecalPresetRequest.from_mapping(source).to_mapping()


def test_scan_preset_request_matches_python_defaults_and_unknown_fields():
    source = {
        "name": " Film default ",
        "settings": {"film": "negative", "device": "usb:1", "future_setting": True},
        "future_preset": 3,
    }
    result = run_models(f"models.adaptSaveScanPresetRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == SaveScanPresetRequest.from_mapping(source).to_mapping()


def test_client_precal_source_request_matches_python_defaults_and_fields():
    default_source = {"id": "frame-a"}
    result = run_models(f"models.adaptClientPrecalSourceRequest({json.dumps(default_source)})")
    assert result["ok"] is True
    assert result["value"] == ClientPrecalSourceRequest.from_mapping(default_source).to_mapping()

    source = {
        "id": "frame-a",
        "geometry": {"quarter_turns": 3, "future_geometry": "kept"},
        "future_source": [1, 2],
    }
    result = run_models(f"models.adaptClientPrecalSourceRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == ClientPrecalSourceRequest.from_mapping(source).to_mapping()


def test_client_precal_model_request_matches_python_defaults_and_fields():
    source = {"id": "frame-a", "edit": {"cms": False}, "future_model": True}
    result = run_models(f"models.adaptClientPrecalModelRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == ClientPrecalModelRequest.from_mapping(source).to_mapping()


def test_export_request_matches_python_defaults_and_full_payload():
    minimal = {"items": [{"id": "frame-a"}]}
    result = run_models(f"models.adaptExportRequest({json.dumps(minimal)})")
    assert result["ok"] is True
    assert result["value"] == ExportRequest.from_mapping(minimal).to_mapping()

    source = {
        "items": [{"id": "frame-a", "edit": {"cms": False}, "future_item": "kept"}],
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
    result = run_models(f"models.adaptExportRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == ExportRequest.from_mapping(source).to_mapping()

    for encoded in (
        {"items": [{"id": "a"}], "format": "avif", "bit_depth": 12, "encoding": {"chroma": "422"}},
        {"items": [{"id": "a"}], "format": "jxl", "encoding": {"lossless": False, "distance": 0.5}},
        {"items": [{"id": "a"}], "format": "webp", "encoding": {"effort": 6}},
        {"items": [{"id": "a"}], "format": "jpeg"},
    ):
        result = run_models(f"models.adaptExportRequest({json.dumps(encoded)})")
        assert result["ok"] is True
        assert result["value"] == ExportRequest.from_mapping(encoded).to_mapping()


def test_debug_event_request_matches_python_defaults_and_unknown_fields():
    result = run_models("models.adaptDebugEventRequest({})")
    assert result["ok"] is True
    assert result["value"] == DebugEventRequest.from_mapping({}).to_mapping()

    source = {
        "event": "frame.selected",
        "details": {"frames": [1, 2]},
        "client_id": "browser-a",
        "future_debug": True,
    }
    result = run_models(f"models.adaptDebugEventRequest({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"] == DebugEventRequest.from_mapping(source).to_mapping()


@pytest.mark.parametrize(
    "expression,error_name",
    [
        ("models.adaptSavePrecalPresetRequest({stock: '', development: 'ECN-2'})", "RangeError"),
        ("models.adaptSaveScanPresetRequest({name: '---'})", "RangeError"),
        ("models.adaptSaveScanPresetRequest({name: 'Default', settings: []})", "TypeError"),
        ("models.adaptClientPrecalSourceRequest({})", "RangeError"),
        ("models.adaptClientPrecalSourceRequest({id: 'a', quality: 'full'})", "RangeError"),
        ("models.adaptClientPrecalModelRequest({id: 'a', edit: []})", "TypeError"),
        ("models.adaptExportRequest({})", "RangeError"),
        ("models.adaptExportRequest({items: [{id: 'a'}], format: 'bmp'})", "RangeError"),
        ("models.adaptExportRequest({items: [{id: 'a'}], format: 'jpeg', bit_depth: 16})", "RangeError"),
        ("models.adaptExportRequest({items: [{id: 'a'}], format: 'png', encoding: {quality: 9}})", "RangeError"),
        ("models.adaptExportRequest({items: [{id: 'a'}], format: 'jxl', encoding: {effort: 11}})", "RangeError"),
        ("models.adaptExportRequest({items: [{id: 'a'}], upload: {destination: 'immich', server_url: 'photos.test', api_key: 'x'}})", "RangeError"),
        ("models.adaptDebugEventRequest({details: () => 1})", "TypeError"),
    ],
)
def test_operation_requests_reject_invalid_values(expression, error_name):
    result = run_models(expression)
    assert result["ok"] is False
    assert result["name"] == error_name


def test_scanner_capabilities_request_matches_python():
    source = {"device": "usb:1", "future": True}
    result = run_models(
        f"models.adaptScannerCapabilitiesRequest({json.dumps(source)})"
    )
    assert result["ok"] is True
    assert result["value"] == ScannerCapabilitiesRequest.from_mapping(source).to_mapping()


def test_scan_settings_defaults_match_python():
    result = run_models(
        "({adapted: models.adaptScanSettings({}), serialized: models.serializeScanSettings({})})"
    )
    expected = ScanSettings.from_mapping({}).to_mapping()
    assert result == {
        "ok": True,
        "value": {"adapted": expected, "serialized": expected},
    }


def test_scan_settings_full_payload_matches_python_and_preserves_unknown_fields():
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
                "thumbnail": True,
                "preview": True,
                "replace_scan_capture_id": "old-scan",
                "future_frame": "kept",
            }
        ],
        "frame_table_items": [
            {"frame": 2, "rect": [10, 0, 20, 30], "future": True}
        ],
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
    result = run_models(
        f"({{adapted: models.adaptScanSettings({json.dumps(source)}), serialized: models.serializeScanSettings({json.dumps(source)})}})"
    )
    expected = ScanSettings.from_mapping(source).to_mapping()
    assert result == {
        "ok": True,
        "value": {"adapted": expected, "serialized": expected},
    }


@pytest.mark.parametrize(
    "expression",
    [
        "models.adaptScanSettings(null)",
        "models.adaptScanSettings({film: 'slide'})",
        "models.adaptScanSettings({format: 'unknown'})",
        "models.adaptScanSettings({dpi: 0})",
        "models.adaptScanSettings({preview_dpi: null})",
        "models.adaptScanSettings({samples: 17})",
        "models.adaptScanSettings({superfine: null})",
        "models.adaptScanSettings({ir_dust_removal: 'other'})",
        "models.adaptScanSettings({dust_quality: 'quick'})",
        "models.adaptScanSettings({white_balance: 'auto'})",
        "models.adaptScanSettings({focus_mode: 'auto'})",
        "models.adaptScanSettings({focus: [0.5]})",
        "models.adaptScanSettings({focus: [0.5, 1.1]})",
        "models.adaptScanSettings({exposures: [1, 2]})",
        "models.adaptScanSettings({exposures: [1, 0, 3]})",
        "models.adaptScanSettings({frame_items: [{frame: 1}, {frame: 1}]})",
        "models.adaptScanSettings({frame_items: [{frame: 1, adjustment: null}]})",
        "models.adaptScanSettings({frame_items: [{frame: 1, quarter_turns: null}]})",
        "models.adaptScanSettings({frame_items: [{frame: 1, thumbnail: null}]})",
        "models.adaptScanSettings({frame_table_items: [null]})",
        "models.adaptScanSettings({frame: 65535})",
        "models.adaptScanSettings({frame_number: 0})",
        "models.adaptScanSettings({frame_rect: [0, 0, 0, 4]})",
        "models.adaptScanSettings({frame_adjustment: null})",
        "models.adaptScanSettings({quarter_turns: null})",
    ],
)
def test_scan_settings_reject_invalid_values(expression):
    result = run_models(expression)
    assert result["ok"] is False
    assert result["name"] in {"TypeError", "RangeError"}


def test_all_scanner_post_calls_use_the_scan_settings_serializer():
    application = APP.read_text()
    scan = APP.parent.joinpath("features", "scan.js").read_text()
    assert "this._request('/api/scanner/discover', payload)" in scan
    assert "api('/api/scanner/preview',apiModels.serializeScanSettings({...settings" in application
    assert "payload = this._serializers.settings(settings)" in scan
    assert "this._request('/api/scanner/scan', payload)" in scan
    assert "this._request('/api/scanner/eject', payload)" in scan
    assert "settings:apiModels.serializeScanSettings" in application


@pytest.mark.parametrize(
    "adapter,serializer,python_model,source",
    [
        (
            "adaptEmptyJsonRequest",
            "serializeEmptyJsonRequest",
            EmptyJsonRequest,
            {"future": {"version": 2}},
        ),
        (
            "adaptCaptureIdRequest",
            "serializeCaptureIdRequest",
            CaptureIdRequest,
            {"id": "capture-a", "future": True},
        ),
        (
            "adaptFolderOpenRequest",
            "serializeFolderOpenRequest",
            FolderOpenRequest,
            {"path": " /tmp/roll ", "future": [1]},
        ),
        (
            "adaptFolderCreateRequest",
            "serializeFolderCreateRequest",
            FolderCreateRequest,
            {"parent": "/tmp", "name": " Roll 1 ", "future": 3},
        ),
    ],
)
def test_common_request_adapters_match_python_and_preserve_unknown_fields(
    adapter, serializer, python_model, source
):
    result = run_models(
        f"({{adapted: models.{adapter}({json.dumps(source)}), serialized: models.{serializer}({json.dumps(source)})}})"
    )
    expected = python_model.from_mapping(source).to_mapping()
    assert result == {
        "ok": True,
        "value": {"adapted": expected, "serialized": expected},
    }


@pytest.mark.parametrize(
    "expression",
    [
        "models.adaptEmptyJsonRequest([])",
        "models.adaptCaptureIdRequest({})",
        "models.adaptCaptureIdRequest({id: ''})",
        "models.adaptFolderOpenRequest({})",
        "models.adaptFolderOpenRequest({path: '   '})",
        "models.adaptFolderCreateRequest({parent: '/tmp'})",
        "models.adaptFolderCreateRequest({parent: ' ', name: 'roll'})",
        "models.adaptFolderCreateRequest({parent: '/tmp', name: '..'})",
        "models.adaptFolderCreateRequest({parent: '/tmp', name: 'one/two'})",
    ],
)
def test_common_request_adapters_reject_invalid_values(expression):
    result = run_models(expression)
    assert result["ok"] is False
    assert result["name"] in {"TypeError", "RangeError"}


def test_current_browser_calls_use_matching_request_serializers():
    application = APP.read_text()
    scan = APP.parent.joinpath("features", "scan.js").read_text()
    project = APP.parent.joinpath("features", "project.js").read_text()
    shell = APP.parent.joinpath("features", "shell.js").read_text()
    expected_calls = (
        "api('/api/library/select',apiModels.serializeCaptureIdRequest(",
        "api('/api/library/delete',apiModels.serializeCaptureIdRequest(",
        "api('/api/raw-negative.jpg',withActiveCapture(apiModels.serializeEmptyJsonRequest(",
        "api('/api/crop-source.jpg',withActiveCapture(apiModels.serializeRenderRequest(",
        "api('/api/edit-base.jpg',withActiveCapture(apiModels.serializeRenderRequest(",
        "api('/api/pixel-probe',withActiveCapture(apiModels.serializePixelProbeRequest(",
        "api('/api/level',apiModels.serializeLevelRequest(",
    )
    for call in expected_calls:
        assert call in application
    assert "requestRender:(payload,{signal}={})=>api('/api/render',withActiveCapture(payload),{signal})" in application
    assert "serializePayload:apiModels.serializeRenderRequest" in application
    assert "this._request('/api/folders/create', payload)" in project
    assert "this._request('/api/project/open', payload)" in project
    assert "this._request('/api/debug-log/clear', this._serializeEmpty({}))" in shell
    assert "openFolder:apiModels.serializeFolderOpenRequest" in application
    assert "createFolder:apiModels.serializeFolderCreateRequest" in application
    assert "this._request('/api/scanner/cancel', this._serializers.empty({}))" in scan
    assert "empty:apiModels.serializeEmptyJsonRequest" in application
    assert application.count("api('/api/geometry',withActiveCapture(apiModels.serializeGeometry(") == 2
    assert "requestGeometry:({geometry})=>editPreviewSnapshot().sourceMode==='raw'?api('/api/geometry',withActiveCapture(apiModels.serializeGeometry(geometry)))" in application
    assert "function cleanGeometry(geometry){const result=apiModels.serializeGeometry(geometry);delete result.debug_crop;return result}" in application


def test_project_item_keeps_the_scan_hash_as_the_server_sends_it():
    # 2026-12-02: a rescan writes the same file and keeps its ID; the scan
    # pixels' hash tells the browser that the pixels changed
    source = {"id": "abc", "name": "frame-01.tiff", "scan_hash": "f00d"}
    result = run_models(f"models.adaptProjectItem({json.dumps(source)})")
    assert result["ok"] is True
    assert result["value"]["scan_hash"] == "f00d"
    assert result["value"] == ProjectItemApiRecord.from_mapping(source).to_mapping()
    plain = run_models("models.adaptProjectItem({id: 'abc', name: 'frame-01.tiff'})")
    assert "scan_hash" not in plain["value"]
    assert "scan_hash" not in ProjectItemApiRecord.from_mapping({"id": "abc", "name": "n"}).to_mapping()
