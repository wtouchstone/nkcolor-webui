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
            "quality": "thumbnail",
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
        self, capture_id, geometry, *, quality, apply_source_geometry, max_pixels=None
    ):
        assert capture_id == "capture-a"
        assert geometry["quarter_turns"] == 0
        assert quality == "thumbnail"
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
        self, capture_id, payload, *, quality, apply_source_geometry, max_pixels=None
    ):
        assert capture_id == "capture-a"
        assert payload["cms"] is False
        assert quality == "thumbnail"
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


def test_editor_routes_isolate_concurrent_sessions_by_capture_id():
    """Multi-session regression (2026-12-10): when session B switches the
    server's global active capture to frame-b, session A's requests carrying
    capture_id=frame-a must still resolve frame-a, never frame-b."""
    from types import SimpleNamespace

    class _NamedCache:
        def __init__(self, tag):
            self.tag = tag

        def get(self, payload=None, apply_output=False):
            if payload is None:
                return f"raw:{self.tag}".encode()
            if apply_output is False and payload.get("quality") == "thumbnail":
                return f"render:{self.tag}".encode(), {
                    "render_ms": 1.0,
                    "quality": "thumbnail",
                    "final_exposures": [1, 1, 1],
                    "detected_crop": [0, 0, 1, 1],
                    "detected_polygon": [[0, 0], [1, 0], [1, 1], [0, 1]],
                    "real_crop": [0, 0, 1, 1],
                    "safe_crop": [0, 0, 1, 1],
                    "movement_crop": [0, 0, 1, 1],
                    "buffered_crop": [0, 0, 1, 1],
                    "debug_crop": False,
                }
            return f"preview:{self.tag}:{int(apply_output)}".encode(), {
                "render_ms": 1.0,
                "quality": "fast",
                "shape": [10, 20, 3],
            }

    class _MultiSessionState(_State):
        def __init__(self):
            super().__init__()
            self.active_capture_id = "frame-b"
            self._contexts = {
                "frame-a": {
                    "editor": SimpleNamespace(full_source_shape=(100, 200)),
                    "autocrop": SimpleNamespace(bounds=(0.0, 0.0, 1.0, 1.0)),
                    "render_cache": _NamedCache("frame-a"),
                    "editor_preview_cache": _NamedCache("frame-a"),
                    "full_base_cache": _NamedCache("frame-a"),
                    "crop_preview_cache": _NamedCache("frame-a"),
                    "raw_preview_cache": _NamedCache("frame-a"),
                },
                "frame-b": {
                    "editor": SimpleNamespace(full_source_shape=(300, 400)),
                    "autocrop": SimpleNamespace(bounds=(0.0, 0.0, 1.0, 1.0)),
                    "render_cache": _NamedCache("frame-b"),
                    "editor_preview_cache": _NamedCache("frame-b"),
                    "full_base_cache": _NamedCache("frame-b"),
                    "crop_preview_cache": _NamedCache("frame-b"),
                    "raw_preview_cache": _NamedCache("frame-b"),
                },
            }

        def active_context_snapshot(self):
            return self.active_capture_id, self._contexts[self.active_capture_id]

        def resolve_capture_context(self, capture_id=None):
            target = capture_id or self.active_capture_id
            return target, self._contexts[target]

        def current_histograms(self, wait_for_project=True, capture_id=None):
            target = capture_id or self.active_capture_id
            return {
                "capture_id": target,
                "bounds": [[0.0, 1.0]] * 3,
                "red": [0.0],
                "green": [0.0],
                "blue": [0.0],
            }

        def current_pixel_probe(self, payload):
            target = payload.get("capture_id") or self.active_capture_id
            return {"capture_id": target, "density": [0.1, 0.2, 0.3]}

    state = _MultiSessionState()
    seen_shapes = []

    def geometry_handler(_payload, _bounds, shape):
        seen_shapes.append(shape)
        return {
            "detected_crop": [0, 0, 1, 1],
            "detected_polygon": [[0, 0], [1, 0], [1, 1], [0, 1]],
            "real_crop": [0, 0, 1, 1],
            "safe_crop": [0, 0, 1, 1],
            "movement_crop": [0, 0, 1, 1],
            "buffered_crop": [0, 0, 1, 1],
            "debug_crop": False,
            "output_shape": list(shape),
        }

    # Global active is frame-b, yet every request carrying capture_id=frame-a resolves frame-a!
    base = _post("/api/edit-base.jpg", {"capture_id": "frame-a"}, state)
    assert base.body == b"preview:frame-a:0"
    assert base.headers["X-Nkcolor-Capture-Id"] == "frame-a"

    crop_src = _post("/api/crop-source.jpg", {"capture_id": "frame-a"}, state)
    assert crop_src.body == b"preview:frame-a:1"
    assert crop_src.headers["X-Nkcolor-Capture-Id"] == "frame-a"

    rendered = _post("/api/render", {"capture_id": "frame-a", "quality": "thumbnail"}, state)
    assert rendered.body == b"render:frame-a"
    assert rendered.headers["X-Nkcolor-Capture-Id"] == "frame-a"

    raw = _post("/api/raw-negative.jpg", {"capture_id": "frame-a"}, state)
    assert raw.body == b"raw:frame-a"
    assert raw.headers["X-Nkcolor-Capture-Id"] == "frame-a"

    geom = editor_routes.post(
        HttpRequest("POST", "/api/geometry", json={"capture_id": "frame-a"}),
        state,
        geometry_handler=geometry_handler,
        timing_header=lambda _meta: "",
    )
    assert _json(geom)["output_shape"] == [100, 200]
    assert seen_shapes == [(100, 200)]

    hist = editor_routes.get(HttpRequest("GET", "/api/histograms", query={"id": ["frame-a"]}), state)
    assert _json(hist)["capture_id"] == "frame-a"

    probe = _post(
        "/api/pixel-probe",
        {"capture_id": "frame-a", "point": [0.5, 0.5], "geometry": {}, "density_bounds": [[0, 1]] * 3},
        state,
    )
    assert _json(probe)["capture_id"] == "frame-a"


def test_editor_preview_cache_evaluates_exact_preview_pixels_and_keys_by_size(monkeypatch):
    import numpy as np
    from nkcolor import native_codecs
    from nkcolor_webui import app

    calls = []

    class FakeEditor:
        cms_supported = False
        source_revision = "raw"
        full_source_shape = (1600, 2400, 3)
        sources = {
            "thumbnail": np.zeros((320, 480, 3), dtype=np.uint16),
            "editor": np.zeros((1600, 2400, 3), dtype=np.uint16),
        }

        def render_preview_inversion(self, settings, quality="editor", recovery_bounds=None, max_pixels=None):
            calls.append((quality, max_pixels))
            width = max_pixels if max_pixels is not None else 2400
            height = max(1, round(width * 2 / 3))
            image = np.full((height, width, 3), width % 65536, dtype=np.uint16)
            return image, {
                "quality": quality,
                "render_ms": 1.0,
                "shape": list(image.shape),
                "timings_ms": {},
            }

        @staticmethod
        def apply_drag_stage(image, _settings):
            return image

        @staticmethod
        def apply_dee_stage(image, _settings):
            return image

        @staticmethod
        def apply_cms_stage(image, _settings):
            return image

    def fail_resize(*_args, **_kwargs):
        raise AssertionError("EditorPreviewCache must not resize after inversion")

    monkeypatch.setattr(native_codecs, "resize_area", fail_resize)
    cache = app.EditorPreviewCache(FakeEditor())
    identity = [[0, 0], [1, 1]]
    base_payload = {
        "curves": {"red": identity, "green": identity, "blue": identity},
        "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "cms": False,
    }
    for pixels in (600, 1000, 1800, 2400):
        _jpeg, metadata = cache.get({**base_payload, "edit_preview_pixels": pixels}, apply_output=False)
        assert metadata["shape"][1] == pixels
    assert calls == [("editor", 600), ("editor", 1000), ("editor", 1800), ("editor", 2400)]


def test_thumbnail_paths_render_raw_thumbnail_without_post_render_resize(monkeypatch):
    import threading
    import numpy as np
    from nkcolor import native_codecs
    from nkcolor_webui import app

    seen_qualities = []

    class FakeEditor:
        cms_supported = False
        full_source_shape = (1600, 2400, 3)
        sources = {"thumbnail": np.full((320, 480, 3), 12000, dtype=np.uint16)}

        def render_post_cms(self, _settings, quality="thumbnail", recovery_bounds=None, max_pixels=None):
            seen_qualities.append(("render_post_cms", quality))
            image = np.full((320, 480, 3), 12000, dtype=np.uint16)
            return image, {"quality": quality, "render_ms": 1.0, "shape": list(image.shape)}

        def render(self, _settings, quality="thumbnail", recovery_bounds=None, max_pixels=None):
            seen_qualities.append(("render", quality))
            image = np.full((320, 480, 3), 128, dtype=np.uint8)
            return image, {"quality": quality, "render_ms": 1.0, "shape": list(image.shape)}

    def fail_resize(*_args, **_kwargs):
        raise AssertionError("thumbnail paths must not downscale after rendering")

    monkeypatch.setattr(native_codecs, "resize_area", fail_resize)
    editor = FakeEditor()
    identity = [[0, 0], [1, 1]]
    payload = {
        "curves": {"red": identity, "green": identity, "blue": identity},
        "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "cms": False,
        "geometry": {"autocrop": False},
    }
    edited_jpeg = app.render_edited_thumbnail(editor, payload, (0.0, 0.0, 1.0, 1.0), "thumbnail")
    assert edited_jpeg[:2] == b"\xff\xd8"

    fake_state = type("FakeState", (), {})()
    fake_state.capture_lock = threading.RLock()
    fake_state.captures = {"frame-a": {"id": "frame-a", "image": "missing.tiff", "scan_hash": "h", "frame_rotation": 0}}
    fake_state.active_capture_id = "frame-a"
    fake_state.editor = editor
    fake_state.editor_preview_cache = object()
    fake_state.active_context_snapshot = lambda: (
        "frame-a",
        {"editor": editor, "editor_preview_cache": object()},
    )
    thumb_jpeg = app.State.capture_thumbnail(fake_state, "frame-a")
    assert thumb_jpeg[:2] == b"\xff\xd8"
    assert seen_qualities == [("render_post_cms", "thumbnail"), ("render", "thumbnail")]


def test_full_base_cache_encodes_jpeg_lazily_and_crop_preview_skips_it(monkeypatch):
    import numpy as np
    from nkcolor_webui import app

    encode_calls = []

    def counting_encode(rgb8):
        encode_calls.append(rgb8.shape)
        return app.native_codecs.encode_jpeg(rgb8, app.FULL_DETAIL_JPEG_QUALITY, "444")

    monkeypatch.setattr(app, "encode_full_detail_jpeg", counting_encode)

    class FakeFullEditor:
        cms_supported = False
        source_revision = "raw"
        full_source_shape = (12, 16, 3)
        sources = {"editor": np.full((12, 16, 3), 20000, dtype=np.uint16)}

        def render_full_base(self, _settings, recovery_bounds=None, progress=None):
            return np.full((12, 16, 3), 20000, dtype=np.uint16), {
                "render_ms": 1.0,
                "final_exposures": [1, 1, 1],
                "timings_ms": {},
            }

        @staticmethod
        def release_full_source():
            pass

    full_cache = app.FullBaseCache(FakeFullEditor(), (0.0, 0.0, 1.0, 1.0))
    crop_cache = app.CropPreviewCache(FakeFullEditor(), full_cache)
    identity = [[0, 0], [1, 1]]
    payload = {
        "curves": {"red": identity, "green": identity, "blue": identity},
        "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "cms": False,
    }
    crop_jpeg, _meta = crop_cache.get(payload)
    assert crop_jpeg[:2] == b"\xff\xd8"
    assert len(encode_calls) == 1  # only CropPreviewCache encoded, not FullBaseCache

    _img, full_jpeg, _meta = full_cache.get(payload)
    assert full_jpeg[:2] == b"\xff\xd8"
    assert len(encode_calls) == 2

    _img, full_jpeg_cached, _meta = full_cache.get(payload)
    assert full_jpeg_cached == full_jpeg
    assert len(encode_calls) == 2


def test_editor_preview_cache_and_thumbnail_reuse_hot_higher_res_base():
    import numpy as np
    from nkcolor_webui import app

    inversion_calls = []
    post_cms_calls = []

    class FakeEditor:
        cms_supported = False
        source_revision = "raw"
        full_source_shape = (1200, 1800, 3)
        sources = {
            "thumbnail": np.zeros((320, 480, 3), dtype=np.uint16),
            "editor": np.zeros((1200, 1800, 3), dtype=np.uint16),
        }

        def render_preview_inversion(self, _settings, quality="editor", recovery_bounds=None, max_pixels=None):
            inversion_calls.append((quality, max_pixels))
            width = max_pixels or 1800
            height = round(width * 2 / 3)
            return np.full((height, width, 3), 24000, dtype=np.uint16), {
                "quality": quality,
                "render_ms": 1.0,
                "shape": [height, width, 3],
                "timings_ms": {},
            }

        def render_post_cms(self, _settings, quality="thumbnail", recovery_bounds=None, max_pixels=None):
            post_cms_calls.append(quality)
            return np.full((320, 480, 3), 24000, dtype=np.uint16), {
                "quality": quality,
                "render_ms": 1.0,
                "shape": [320, 480, 3],
            }

        @staticmethod
        def apply_drag_stage(image, _settings):
            return image

        @staticmethod
        def apply_dee_stage(image, _settings):
            return image

        @staticmethod
        def apply_cms_stage(image, _settings):
            return image

    editor = FakeEditor()
    cache = app.EditorPreviewCache(editor, (0.0, 0.0, 1.0, 1.0))
    identity = [[0, 0], [1, 1]]
    payload = {
        "curves": {"red": identity, "green": identity, "blue": identity},
        "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "cms": False,
        "geometry": {"autocrop": False},
    }
    _jpeg1800, meta1800 = cache.get({**payload, "edit_preview_pixels": 1800}, apply_output=False)
    assert meta1800["shape"][1] == 1800
    assert inversion_calls == [("editor", 1800)]

    _jpeg600, meta600 = cache.get({**payload, "edit_preview_pixels": 600}, apply_output=False)
    assert meta600["shape"][1] == 600
    assert inversion_calls == [("editor", 1800)]  # reused hot 1800 px base!

    thumb_jpeg = app.render_edited_thumbnail(
        editor, payload, (0.0, 0.0, 1.0, 1.0), "thumbnail", preview_cache=cache
    )
    assert thumb_jpeg[:2] == b"\xff\xd8"
    assert post_cms_calls == []  # reused hot base instead of re-rendering!

