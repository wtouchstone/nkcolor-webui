from __future__ import annotations

import re

import json
import threading

import pytest

import nkcolor_webui.routes.editor as editor_routes
from nkcolor_webui.app import server_timing_header
from nkcolor_webui.routes import HttpRequest


def _json(response):
    return json.loads(response.body)


class _Queue:
    def __init__(self):
        self.calls = []

    def run(self, name, priority, operation, **options):
        self.calls.append((name, priority, options))
        return operation(None)


class _Cache:
    def __init__(self, value):
        self.value = value
        self.calls = []

    def get(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.value


class _Presets:
    def list(self):
        return [{
            "id": "neutral",
            "stock": "Any",
            "development": "None",
            "curves": {},
            "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "built_in": True,
        }]

    def save(self, value):
        return {
            "id": "saved",
            "stock": value["stock"],
            "development": value["development"],
            "curves": value.get("curves", {}),
            "matrix": value.get("matrix", [[1, 0, 0], [0, 1, 0], [0, 0, 1]]),
            "built_in": False,
            "format": "nkcolor-precalibration-v1",
        }


class _State:
    @staticmethod
    def render_payload(payload):
        return dict(payload)

    @staticmethod
    def capture_label(capture_id):
        return str(capture_id)

    def __init__(self):
        self.editor = type("Editor", (), {"full_source_shape": (10, 20, 3)})()
        self.autocrop = type("Crop", (), {"bounds": (0.1, 0.1, 0.9, 0.9)})()
        self.active_capture_id = "capture-a"
        self.capture_lock = threading.RLock()
        self.work_queue = _Queue()
        render_metadata = {
            "render_ms": 12.5,
            "quality": "display",
            "final_exposures": [1, 2, 3],
            "detected_crop": [0.1, 0.1, 0.9, 0.9],
            "detected_polygon": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
            "real_crop": [0.1, 0.1, 0.9, 0.9],
            "safe_crop": [0.1, 0.1, 0.9, 0.9],
            "movement_crop": [0, 0, 1, 1],
            "buffered_crop": [0.1, 0.1, 0.9, 0.9],
            "debug_crop": False,
            "shape": [10, 20, 3],
            "timings_ms": {"render": 12.5},
        }
        self.render_cache = _Cache((b"png", render_metadata))
        self.raw_preview_cache = _Cache(b"raw")
        self.crop_preview_cache = _Cache((b"crop", render_metadata))
        self.full_base_cache = _Cache((None, b"base", render_metadata))
        self.editor_preview_cache = _Cache((b"fast", render_metadata))
        self.presets = _Presets()

    def current_histograms(self, wait_for_project=False):
        assert wait_for_project is False
        return {"capture_id": "capture-a", "pending": True}

    def current_analysis_image(self):
        return b"analysis", {
            "capture_id": "capture-a",
            "shape": [10, 20],
            "default_rect": [0.1, 0.2, 0.9, 0.8],
        }

    def client_precalibration_source(
        self, capture_id, geometry, *, quality, apply_source_geometry
    ):
        assert capture_id == "capture-a"
        assert geometry["quarter_turns"] == 0
        assert quality == "display"
        assert apply_source_geometry is True
        return b"source", {
            "shape": [2, 3, 3],
            "native_bits": 14,
            "captured_exposures": [1, 2, 3],
            "profile": "ls5000",
        }

    def client_precalibration_context(self, capture_id):
        assert capture_id == "capture-a"
        return b"meter", {
            "shape": [4, 5, 3],
            "profile": "ls5000",
            "variant": 1,
            "native_bits": 14,
            "analysis_rect": [0, 1, 3, 4],
            "startup_exposures": [1, 2, 3],
            "meter_exposures": [4, 5, 6],
            "exposure_bits": 32,
            "reference": [0.1, 0.2, 0.3],
            "span": [1.1, 1.2, 1.3],
            "monochrome": True,
            "cms_supported": False,
        }

    def client_precalibration_assets(self, capture_id):
        assert capture_id == "capture-a"
        return b"assets", {"profile": "ls5000", "lengths": [2, 4, 6, 8]}

    def client_cml4_assets(self, capture_id):
        assert capture_id == "capture-a"
        return b"cml4", {"profile": "ls5000", "lengths": [2] * 9}

    def client_precalibration_reference(
        self, capture_id, payload, *, quality, apply_source_geometry
    ):
        assert capture_id == "capture-a"
        assert payload["cms"] is False
        assert quality == "display"
        assert apply_source_geometry is True
        return b"reference", {"shape": [2, 3, 4], "table_bytes": 6}

    def client_render_revision(self):
        return "1:4"

    def client_precalibration_model(self, capture_id, payload):
        assert capture_id == "capture-a"
        return b"model", {
            "native_bits": 14,
            "selected_exposures": [2, 3, 4],
            "final_reference": [0.1, 0.2, 0.3],
            "density_bounds": [[0, 1], [0, 1], [0, 1]],
            "table_length": 16384,
        }

    def current_pixel_probe(self, _payload):
        return {"capture_id": "capture-a", "density": [0.1, 0.2, 0.3]}


def _get(path, state):
    return editor_routes.get(HttpRequest.from_target("GET", path), state)


def _post(path, body, state):
    return editor_routes.post(
        HttpRequest.from_target("POST", path, body),
        state,
        geometry_handler=lambda _data, _bounds, _shape: {
            "detected_crop": [0, 0, 1, 1],
            "detected_polygon": [[0, 0], [1, 0], [1, 1], [0, 1]],
            "real_crop": [0, 0, 1, 1],
            "safe_crop": [0, 0, 1, 1],
            "movement_crop": [0, 0, 1, 1],
            "buffered_crop": [0, 0, 1, 1],
            "output_shape": [10, 20],
            "debug_crop": False,
        },
        timing_header=lambda _metadata: "render;dur=12.5",
    )


def test_get_routes_validate_json_and_analysis_headers(monkeypatch):
    state = _State()

    histogram = _get("/api/histograms", state)
    assert _json(histogram) == {"capture_id": "capture-a", "pending": True}
    assert histogram.content_type == "application/json"
    presets = _get("/api/presets", state)
    assert _json(presets)["presets"][0]["id"] == "neutral"
    assert _get("/api/precalibration/banding", state) is None

    class Nikon:
        pass

    monkeypatch.setattr(editor_routes, "NikonEditSession", Nikon)
    state.editor = Nikon()
    analysis = _get("/api/analysis-image.jpg?v=1", state)
    assert analysis.body == b"analysis"
    assert analysis.headers["X-Nkcolor-Capture-Id"] == "capture-a"
    assert analysis.headers["X-Nkcolor-Analysis-Shape"] == "[10, 20]"


def test_get_routes_return_json_404_without_an_editor():
    state = _State()
    state.editor = None

    assert _get("/api/histograms", state).status == 404
    assert _get("/api/analysis-image.jpg", state).status == 404
    assert _get("/not-editor", state) is None


def test_render_and_preview_routes_keep_exact_types_and_headers():
    state = _State()

    rendered = _post("/api/render", {}, state)
    raw = _post("/api/raw-negative.jpg", {}, state)
    crop = _post("/api/crop-source.jpg", {}, state)
    base = _post("/api/edit-base.jpg", {"preview_resolution": "full"}, state)

    assert rendered.body == b"png"
    assert rendered.content_type == "image/png"
    assert rendered.headers["X-Nkcolor-Exposures"] == "1,2,3"
    assert raw.body == b"raw"
    assert raw.headers["Cache-Control"].startswith("private")
    assert crop.body == b"fast"
    assert crop.headers["Server-Timing"] == "render;dur=12.5"
    assert base.body == b"base"


def test_preview_route_logs_the_correlated_request_and_response(caplog):
    state = _State()

    with caplog.at_level("INFO", logger="nkcolor.webui"):
        response = _post(
            "/api/crop-source.jpg",
            {"operation_id": "browser-12", "preview_resolution": "fast"},
            state,
        )

    assert response.body == b"fast"
    assert caplog.text.count("NKCOLOR_IMAGE_PREVIEW") == 2
    assert '"operation_id":"browser-12"' in caplog.text
    assert '"stage":"request"' in caplog.text
    assert '"stage":"response"' in caplog.text


def test_cached_preview_without_stage_timings_uses_total_render_time():
    state = _State()
    jpeg, metadata = state.editor_preview_cache.value
    metadata = dict(metadata)
    metadata.pop("timings_ms")
    state.editor_preview_cache.value = (jpeg, metadata)

    response = editor_routes.post(
        HttpRequest.from_target("POST", "/api/crop-source.jpg", {}),
        state,
        geometry_handler=lambda *_args: {},
        timing_header=server_timing_header,
    )

    assert response.status == 200
    assert response.body == b"fast"
    assert response.headers["Server-Timing"] == "render;dur=12.5"


def test_client_precal_routes_keep_binary_metadata():
    state = _State()
    source = _post(
        "/api/library/precal-source.bin", {"id": "capture-a", "geometry": {}}, state
    )
    model = _post(
        "/api/library/precal-model.bin", {"id": "capture-a", "edit": {"cms": False}}, state
    )
    context = _post("/api/library/precal-context.bin", {"id": "capture-a"}, state)
    assets = _post("/api/library/precal-assets.bin", {"id": "capture-a"}, state)
    cml4 = _post("/api/library/cml4-assets.bin", {"id": "capture-a"}, state)
    reference = _post(
        "/api/library/precal-reference.bin",
        {"id": "capture-a", "edit": {"cms": False}},
        state,
    )

    assert source.body == b"source"
    assert source.headers["X-Nkcolor-Shape"] == "2,3,3"
    assert source.headers["X-Nkcolor-Captured-Exposures"] == "1,2,3"
    assert source.headers["X-Nkcolor-Profile"] == "ls5000"
    assert context.body == b"meter"
    assert context.headers["X-Nkcolor-Analysis-Rect"] == "0,1,3,4"
    assert context.headers["X-Nkcolor-Exposure-Bits"] == "32"
    assert context.headers["X-Nkcolor-Monochrome"] == "1"
    assert context.headers["X-Nkcolor-Cms-Supported"] == "0"
    assert assets.body == b"assets"
    assert assets.headers["X-Nkcolor-Part-Lengths"] == "2,4,6,8"
    assert cml4.body == b"cml4"
    assert cml4.headers["X-Nkcolor-CML4"] == "1"
    assert cml4.headers["X-Nkcolor-Part-Lengths"] == "2,2,2,2,2,2,2,2,2"
    assert reference.body == b"reference"
    assert reference.headers["X-Nkcolor-Table-Bytes"] == "6"
    # The Preferences speed readout splits each round trip into server compute
    # and transfer from this header.
    for response in (source, reference):
        assert re.fullmatch(r"compute;dur=\d+\.\d", response.headers["Server-Timing"])
    assert model.body == b"model"
    assert model.headers["X-Nkcolor-Table-Length"] == "16384"
    assert model.headers["X-Nkcolor-Density-Bounds"] == "[[0,1],[0,1],[0,1]]"
    # The browser test counts only when both come from one roll state
    # (2026-11-21).
    assert model.headers["X-Nkcolor-Render-Revision"] == "1:4"
    assert reference.headers["X-Nkcolor-Render-Revision"] == "1:4"


def test_geometry_pixel_and_level_routes_validate_responses():
    state = _State()

    geometry = _post("/api/geometry", {}, state)
    probe = _post(
        "/api/pixel-probe",
        {"point": [0.5, 0.5], "geometry": {}, "density_bounds": [[0, 1]] * 3},
        state,
    )
    level = _post(
        "/api/level", {"mode": "horizontal", "line": [0, 0, 10, 5]}, state
    )

    assert _json(geometry)["output_shape"] == [10, 20]
    assert _json(probe)["density"] == [0.1, 0.2, 0.3]
    assert isinstance(_json(level)["correction"], float)


def test_builder_and_preset_routes_validate_models():
    state = _State()
    points = [[index / 256, index / 256] for index in range(257)]

    class Editor:
        def builder_view(self, _settings, channel):
            return {
                "channel": ("red", "green", "blue")[channel],
                "characteristic": [[0, 0], [1, 1]],
                "intermediate": points,
                "final": points,
                "exposure": 1,
                "values": [0.5],
            }

    state.editor = Editor()
    builder = _post("/api/builder", {"channel": 1}, state)
    preset = _post(
        "/api/presets", {"stock": "Stock", "development": "Process"}, state
    )

    assert _json(builder)["channel"] == "green"
    assert preset.status == 201
    assert _json(preset)["id"] == "saved"
    assert _post("/not-editor", {}, state) is None


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/render", {"quality": "bad"}),
        ("/api/library/precal-source.bin", {}),
        ("/api/pixel-probe", {}),
        ("/api/level", {"mode": "bad"}),
        ("/api/presets", {"stock": "", "development": "x"}),
    ],
)
def test_editor_routes_reject_invalid_requests(path, body):
    with pytest.raises((TypeError, ValueError)):
        _post(path, body, _State())
