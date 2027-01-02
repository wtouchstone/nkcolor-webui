"""The Edit tab "Lens correction": the colour fringe correction (user request, 2026-11-11).

The server measures each frame in the background, keeps the measurement
beside the frame's app data, and corrects the picture after CMS and before
the output edits. These tests cover the measurement service, the render
keys, the request path, and the browser feature.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from nkcolor import lens_fringe

from nkcolor_webui import app, lens_correction
from nkcolor_webui.render.dependencies import (
    CmsKey,
    DeeKey,
    DragKey,
    FringeKey,
    InversionKey,
    OutputKey,
    PrecalibrationKey,
    SourceKey,
    after_cms,
)

from browser_harness import CHROME, STATIC, running_browser
from test_render_dependencies import BASE_PAYLOAD


def _picture(height=600, width=900, soft=1.6, seed=3):
    """A grey sky with thin dark lines; red softer than green."""
    rng = np.random.default_rng(seed)
    base = np.full((height, width), 0.55, np.float32)
    for _ in range(140):
        x0, y0 = int(rng.integers(0, width)), int(rng.integers(0, height))
        x1, y1 = x0 + int(rng.integers(-200, 200)), y0 + int(rng.integers(-200, 200))
        cv2.line(base, (x0, y0), (x1, y1), 0.06, int(rng.integers(2, 5)), cv2.LINE_AA)
    red = cv2.GaussianBlur(base, (0, 0), soft) if soft else base
    lin = np.stack([red * 0.9, base, base * 1.1], axis=2)
    lin = lin + rng.normal(0, 0.004, lin.shape).astype(np.float32) * np.sqrt(np.maximum(lin, 1e-4))
    return lens_fringe.from_linear(lin)


class ImmediateQueue:
    """Runs submitted work when ``run_all`` is called, in order."""

    def __init__(self):
        self.pending = []

    def submit(self, name, priority, function, **options):
        self.pending.append((name, priority, function, options))

    def run_all(self):
        while self.pending:
            _name, _priority, function, _options = self.pending.pop(0)
            function(None)


def _frame(tmp_path, scan_hash="scan-a"):
    return lens_correction.FringeFrame(
        capture_id="frame-a", name="frame-a.tiff", scan_hash=scan_hash,
        cache_path=tmp_path / "frame-a" / "nkcolor" / lens_correction.CACHE_NAME,
    )


def _service(picture, store=None):
    queue = ImmediateQueue()
    events = []
    renders = []

    def render(capture_id, payload):
        renders.append((capture_id, dict(payload)))
        return picture, 1.0

    service = lens_correction.FringeService(
        queue, render, lambda *event: events.append(event),
        store=store or lens_correction.MeasurementStore(),
    )
    return service, queue, events, renders


def test_a_frame_renders_without_the_correction_until_its_measurement_is_ready(tmp_path):
    service, queue, events, renders = _service(_picture())
    frame = _frame(tmp_path)
    assert service.token(frame, "key-1", {"fringe_correction": True}) is None
    assert events == [("frame-a", lens_correction.MEASURING, False)]
    assert len(queue.pending) == 1
    _name, priority, _function, options = queue.pending[0]
    assert options["group"] == "background" and priority > 0
    # Asking again does not start a second measurement
    assert service.token(frame, "key-1", {}) is None
    assert len(queue.pending) == 1
    queue.run_all()
    assert events[-1] == ("frame-a", lens_correction.READY, True)
    token = service.token(frame, "key-1", {})
    assert token and service.store.get(token) is not None
    assert len(renders) == 1


def test_the_measurement_is_kept_beside_the_frame_and_tied_to_the_scan(tmp_path):
    service, queue, _events, _renders = _service(_picture())
    frame = _frame(tmp_path)
    service.token(frame, "key-1", {})
    queue.run_all()
    token = service.token(frame, "key-1", {})
    saved = json.loads(frame.cache_path.read_text())
    assert saved["scan_sha256"] == "scan-a" and saved["render_key"] == "key-1"
    lens_fringe.FringeMeasurement.from_mapping(saved["measurement"])

    # A new server reads it back without measuring
    again, queue, _events, renders = _service(_picture())
    assert again.token(frame, "key-1", {}) == token
    assert not queue.pending and not renders
    # Another scan in the same place does not use it
    other = _frame(tmp_path, scan_hash="scan-b")
    assert again.token(other, "key-1", {}, schedule=False) is None


def test_new_settings_keep_the_last_measurement_while_a_new_one_runs(tmp_path):
    service, queue, events, renders = _service(_picture())
    frame = _frame(tmp_path)
    service.token(frame, "key-1", {})
    queue.run_all()
    first = service.token(frame, "key-1", {})
    assert service.token(frame, "key-2", {"cms": False}) == first
    assert len(queue.pending) == 1
    # A newer request replaces one that has not started
    assert service.token(frame, "key-3", {"cms": True}) == first
    queue.run_all()
    assert len(renders) == 2 and renders[-1][1] == {"cms": True}
    assert events[-1] == ("frame-a", lens_correction.READY, True)
    assert service.token(frame, "key-3", {}) is not None


def test_export_measures_a_frame_that_has_no_measurement(tmp_path):
    service, queue, _events, renders = _service(_picture())
    frame = _frame(tmp_path)
    token = service.token(frame, "key-1", {}, schedule=False, wait=True)
    assert token and not queue.pending and len(renders) == 1


def test_a_failed_measurement_is_not_tried_again_for_the_same_settings(tmp_path):
    queue = ImmediateQueue()
    events = []

    def render(_capture_id, _payload):
        raise OSError("the scan cannot be read")

    service = lens_correction.FringeService(queue, render, lambda *event: events.append(event),
                                            store=lens_correction.MeasurementStore())
    frame = _frame(tmp_path)
    service.token(frame, "key-1", {})
    with pytest.raises(OSError):
        queue.run_all()
    assert events[-1] == ("frame-a", lens_correction.FAILED, False)
    assert service.token(frame, "key-1", {}) is None
    assert not queue.pending


def test_the_correction_runs_only_with_a_known_token_and_scales_px_for_a_preview():
    picture = _picture()
    measurement = lens_fringe.measure(picture)
    token = lens_correction.STORE.register(measurement)
    editor = SimpleNamespace(scan_dpi=4000, full_source_shape=(1200, 1800, 3))
    assert lens_correction.apply_to(editor, picture, {}) is picture
    assert lens_correction.apply_to(editor, picture, {"_fringe": "unknown"}) is picture
    assert lens_correction.picture_px(editor, picture.shape) == pytest.approx(0.5)
    assert lens_correction.picture_px(SimpleNamespace(full_source_shape=(600, 900)), (600, 900, 3)) == 1.0
    assert lens_correction.picture_px(SimpleNamespace(scan_dpi=2000, full_source_shape=(600, 900)),
                                      (600, 900, 3)) == pytest.approx(0.5)
    corrected = lens_correction.apply_to(editor, picture, {"_fringe": token})
    assert np.array_equal(corrected, lens_fringe.apply(picture, measurement, 0.5))
    assert not np.array_equal(corrected, picture)


def _cms_key(payload):
    source = SourceKey("capture", "raw", "full")
    inversion = InversionKey.from_payload(PrecalibrationKey.from_payload(source, payload), payload)
    return CmsKey.from_payload(DeeKey.from_payload(DragKey.from_payload(inversion, payload), payload), payload)


def test_render_keys_change_only_when_a_measurement_is_applied():
    payload = copy.deepcopy(BASE_PAYLOAD)
    cms = _cms_key(payload)
    assert after_cms(cms, payload) is cms
    assert after_cms(cms, {**payload, "fringe_correction": True}) is cms
    corrected = after_cms(cms, {**payload, "_fringe": "abc"})
    assert corrected == FringeKey(cms, "abc")
    off = OutputKey.from_payload(cms, payload, apply_output=True)
    on = OutputKey.from_payload(corrected, payload, apply_output=True)
    assert off != on


def test_the_preview_cache_adds_the_fringe_stage_only_with_a_measurement():
    editor = SimpleNamespace(
        sources={"thumbnail": np.zeros((4, 4, 3), np.uint16)},
        full_source_shape=(4, 4, 3),
        _source_path="frame.tiff",
    )
    cache = app.EditorPreviewCache(editor)
    payload = {**copy.deepcopy(BASE_PAYLOAD), "edit_preview_pixels": 1000}
    off = cache.cache_keys(payload, True)
    asked = cache.cache_keys({**payload, "fringe_correction": True}, True)
    on = cache.cache_keys({**payload, "fringe_correction": True, "_fringe": "abc"}, True)
    assert off == asked
    assert "_fringe" not in off[0] and on[0]["_fringe"] == "abc"
    assert isinstance(on[4], FringeKey) and on[4].cms == off[4]
    assert off[5] != on[5]


def test_the_server_alone_sets_the_measurement_token(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path, open_library_project=False)
    try:
        payload = {"cms": True, "_fringe": "sent-by-a-browser"}
        assert "_fringe" not in state.resolve_fringe(payload, None)
        assert "_fringe" not in state.resolve_fringe({**payload, "fringe_correction": True}, None)
    finally:
        state.close()


def test_the_open_image_routes_resolve_the_measurement(monkeypatch):
    from nkcolor_webui.routes import editor as editor_routes
    from nkcolor_webui.routes.primitives import HttpRequest

    seen = []

    class Stop(Exception):
        pass

    class FakeState:
        active_capture_id = "frame-a"
        editor_preview_cache = None
        render_cache = None

        def render_payload(self, payload):
            return dict(payload)

        def resolve_fringe(self, payload, capture_id):
            seen.append((dict(payload), capture_id))
            raise Stop()

    for path in ("/api/edit-base.jpg", "/api/crop-source.jpg", "/api/render"):
        request = HttpRequest.from_target("POST", path, {"fringe_correction": True})
        with pytest.raises(Stop):
            editor_routes.post(request, FakeState(), geometry_handler=None, timing_header=None)
    assert [capture for _payload, capture in seen] == ["frame-a"] * 3


def test_the_lens_correction_tab_sits_between_inversion_and_color():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    start, inversion, tones = (html.index(f'id="{name}"') for name in
                               ("lensCorrectionSection", "inversionSection", "quickTonesSection"))
    assert inversion < start < tones
    section = html[start:tones]
    assert "<summary>Lens correction</summary>" in section
    assert 'id="fringeCorrection" type="checkbox"' in section
    assert "<span>Color fringe correction</span>" in section
    assert 'id="fringeCorrectionStatus"' in section
    assert html.index("features/edit-lens-correction.js") < html.index('src="/static/app.js"')
    assert "fringe_correction:preferences?.defaults?.lensCorrection===true" in javascript
    saved = (STATIC / "features" / "saved-edit-state.js").read_text()
    assert saved.count("'fringe_correction'") == 2


@pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
def test_the_browser_feature_saves_the_choice_and_refreshes_on_a_new_measurement():
    module = (STATIC / "features" / "edit-lens-correction.js").read_text()
    with running_browser() as page:
        page.evaluate(f"(0, eval)({json.dumps(module)})")
        result = page.evaluate(
            """
            (async()=>{
              const {LensCorrectionFeature,payloadPart}=NkcolorEditLensCorrection;
              const checkbox=document.createElement('input');checkbox.type='checkbox';
              const status=document.createElement('p');status.className='hidden';
              const calls=[];let item={id:'a',fringe_state:'measuring',fringe_version:0};
              const state={};
              const feature=new LensCorrectionFeature({state,elements:{checkbox,status},services:{
                commitBatch:()=>calls.push('commit'),scheduleState:()=>calls.push('schedule'),
                invalidateBase:()=>calls.push('invalidate'),clearClientSources:()=>calls.push('clear'),
                loadSettledPreview:async()=>calls.push('load'),activeItem:()=>item}}).bind();
              feature.sync();
              const before={checked:checkbox.checked,status:status.textContent};
              checkbox.checked=true;checkbox.dispatchEvent(new Event('change'));
              const after={field:state.fringe_correction,calls:[...calls],status:status.textContent,
                hidden:status.classList.contains('hidden')};
              calls.length=0;
              feature.observeLibrary([item],'a');
              const same=[...calls];
              item={...item,fringe_state:'ready',fringe_version:1};
              feature.observeLibrary([item],'a');
              const refreshed=[...calls];
              calls.length=0;state.fringe_correction=false;
              item={...item,fringe_version:2};feature.observeLibrary([item],'a');
              return {before,after,same,refreshed,offRefresh:[...calls],readyStatus:status.textContent,
                parts:[payloadPart({fringe_correction:true}),payloadPart({fringe_correction:true},true),payloadPart({})]};
            })()
            """
        )
    assert result["before"] == {"checked": False, "status": ""}
    assert result["after"]["field"] is True
    assert result["after"]["calls"] == ["commit", "schedule", "clear", "invalidate", "load"]
    assert result["after"]["status"].startswith("The server is measuring the color fringes.")
    assert result["after"]["hidden"] is False
    assert result["same"] == []
    assert result["refreshed"] == ["invalidate", "load"]
    assert result["offRefresh"] == []
    assert result["readyStatus"] == ""
    assert result["parts"] == [{"fringe_correction": True}, {}, {}]


class PictureEditor:
    """A staged editor whose picture after CMS is a fixed photograph-like image."""

    def __init__(self, picture):
        self.picture = picture
        self.full_source_shape = picture.shape
        self.scan_dpi = 4000
        self.calls = []

    def render_full_inversion(self, settings, recovery_bounds=None, progress=None):
        self.calls.append("full-inversion")
        return self.picture.copy(), {"render_ms": 1.0, "final_exposures": [1, 1, 1]}

    def apply_full_enhancements(self, image, settings, progress=None):
        return image, {}

    def apply_full_cms(self, image, settings, progress=None):
        self.calls.append("full-cms")
        return image, {}, 1

    def render_full_base(self, settings, recovery_bounds=None, progress=None):
        self.calls.append("full-base")
        return self.picture.copy(), {"render_ms": 1.0, "final_exposures": [1, 1, 1], "timings_ms": {}}

    def render_preview_inversion(self, settings, quality="editor", recovery_bounds=None, max_pixels=None):
        small = cv2.resize(self.picture, (450, 300), interpolation=cv2.INTER_AREA)
        return small, {"render_ms": 1.0, "final_exposures": [1, 1, 1]}

    def render_post_cms(self, settings, quality="thumbnail", recovery_bounds=None, max_pixels=None):
        return self.render_preview_inversion(settings, quality, recovery_bounds)

    @staticmethod
    def apply_drag_stage(image, settings):
        return image

    @staticmethod
    def apply_dee_stage(image, settings):
        return image

    @staticmethod
    def apply_cms_stage(image, settings):
        return image

    def release_full_source(self):
        pass


def test_every_render_path_applies_the_measurement_after_cms(monkeypatch):
    import nkcolor.nikon.edit as nikon_edit

    monkeypatch.setattr(nikon_edit, "full_base_metadata", lambda metadata, *args, **kwargs: dict(metadata))
    monkeypatch.setattr(app, "full_base_metadata", lambda metadata, *args, **kwargs: dict(metadata))
    picture = _picture()
    measurement = lens_fringe.measure(picture)
    token = lens_correction.STORE.register(measurement)
    editor = PictureEditor(picture)
    plain = {"cms": False, "geometry": {"crop": [0, 0, 1, 1], "autocrop": False}}
    corrected = {**plain, "fringe_correction": True, "_fringe": token}
    expected = lens_fringe.apply(picture, measurement, 1.0)

    full = app.FullBaseCache(editor, (0, 0, 1, 1))
    base_off = full.get(plain)[0]
    base_on = full.get(corrected)[0]
    assert np.array_equal(base_off, picture)
    assert np.array_equal(base_on, expected)
    # The correction starts from the kept CMS result
    assert editor.calls.count("full-cms") == 1
    crop = app.CropPreviewCache(editor, full)
    assert crop.get(plain)[0] != crop.get(corrected)[0]

    preview = app.EditorPreviewCache(editor, (0, 0, 1, 1))
    preview_plain = {**plain, "edit_preview_pixels": 1000}
    preview_on = {**corrected, "edit_preview_pixels": 1000}
    assert preview.get(preview_plain, apply_output=False)[0] != preview.get(preview_on, apply_output=False)[0]

    exported = app.render_export_pixels(editor, corrected, (0, 0, 1, 1), 16)
    assert np.array_equal(exported, expected)
    assert np.array_equal(app.render_export_pixels(editor, plain, (0, 0, 1, 1), 16), picture)

    assert app.render_edited_thumbnail(editor, plain, (0, 0, 1, 1), "thumbnail") != \
        app.render_edited_thumbnail(editor, corrected, (0, 0, 1, 1), "thumbnail")


def test_an_open_packed_scan_is_measured_in_the_background_and_then_rendered_with_it(tmp_path):
    from test_project import _write_packed

    path = tmp_path / "negative.tiff"
    _write_packed(path)
    state = app.State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    try:
        item = state.library_items()[0]
        state.open_capture(item["id"])
        payload = {"cms": False, "fringe_correction": True,
                   "geometry": {"crop": [0, 0, 1, 1], "autocrop": False}}
        first = state.resolve_fringe(payload, item["id"])
        assert "_fringe" not in first
        deadline = time.monotonic() + 120
        second = first
        while "_fringe" not in second and time.monotonic() < deadline:
            time.sleep(0.05)
            second = state.resolve_fringe(payload, item["id"])
        assert second["_fringe"]
        listed = next(entry for entry in state.library_items() if entry["id"] == item["id"])
        assert listed["fringe_state"] == lens_correction.READY and listed["fringe_version"] == 1
        cache = Path(state.captures[item["id"]]["metadata"]) / "nkcolor" / lens_correction.CACHE_NAME
        assert json.loads(cache.read_text())["render_key"]
        # Off, the request carries no measurement and starts no work
        assert "_fringe" not in state.resolve_fringe({**payload, "fringe_correction": False}, item["id"])
        jpeg, _metadata = state.editor_preview_cache.get({**second, "edit_preview_pixels": 1000},
                                                           apply_output=False)
        assert jpeg
    finally:
        state.close()
