import json
import os
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


IMAGE_VIEWPORT = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "image-viewport.js"
)


@pytest.fixture(scope="module")
def browser():
    if not CHROME.is_file():
        pytest.skip("Google Chrome is required")
    source = IMAGE_VIEWPORT.read_text()
    with running_blank_browser(profile_prefix="nkcolor-viewport-test-") as page:
        page.evaluate(
            f"""(() => {{
              {source}
              globalThis.hideScrollbars = () => {{
                const style = document.createElement('style');
                style.textContent = '::-webkit-scrollbar{{width:0;height:0}}';
                document.head.append(style);
              }};
              globalThis.makeViewport = () => {{
                document.body.replaceChildren();
                document.body.style.margin = '0';
                const viewer = document.createElement('div');
                viewer.style.cssText = 'position:relative;width:800px;height:600px;overflow:auto';
                const stage = document.createElement('div'); stage.style.position = 'relative';
                const frame = document.createElement('div'); frame.style.position = 'absolute';
                const image = document.createElement('div'); image.style.position = 'absolute';
                const live = document.createElement('div'); live.style.position = 'absolute';
                frame.append(image, live); stage.append(frame); viewer.append(stage); document.body.append(viewer);
                let layouts = 0;
                const viewport = new globalThis.NkcolorImageViewport.ImageViewport({{
                  viewer, stage, frame, image, layers: [live], onLayout: () => {{ layouts += 1; }},
                }});
                return {{viewer, stage, frame, image, live, viewport, layouts: () => layouts}};
              }};
            }})()"""
        )
        yield page


def test_fit_geometry_has_no_stretch_and_half_window_margins(browser):
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          const snapshot = state.viewport.setSource({width: 1200, height: 800, mode: 'display'});
          return {
            scale: snapshot.displayScale,
            frame: snapshot.frame,
            stage: [state.stage.style.width, state.stage.style.height],
            image: [state.image.style.width, state.image.style.height, state.image.style.transform],
            center: state.viewport.normalizedCenter(),
          };
        })()"""
    )

    assert result["scale"] == pytest.approx(2 / 3)
    assert result["frame"] == pytest.approx({"left": 400, "top": 300, "width": 800, "height": 1600 / 3})
    assert result["stage"] == ["1600px", "1133.33px"]
    assert result["image"][:2] == ["800px", "533.333px"]
    assert result["image"][2] == "none"
    assert result["center"] == pytest.approx({"x": 0.5, "y": 0.5}, abs=0.001)


def test_true_pixel_presets_and_zoom_below_fit(browser):
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          state.viewport.setSource({width: 1200, height: 800, mode: 'display'});
          const one = state.viewport.setZoomPreset(1);
          const two = state.viewport.setZoomPreset(2);
          const four = state.viewport.setZoomPreset(4);
          const below = state.viewport.setZoom(.25);
          return {one: one.frame, two: two.frame, four: four.frame, below: below.frame, mode: below.zoomMode};
        })()"""
    )

    assert result["one"]["width"] == 1200
    assert result["two"]["width"] == 2400
    assert result["four"]["width"] == 4800
    assert result["below"]["width"] == 300
    assert result["below"]["height"] == 200
    assert result["mode"] == "custom"


def test_source_geometry_is_crop_aware_and_crop_mode_starts_at_80_percent_fit(browser):
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          const source = {width: 1000, height: 600, mode: 'source', crop: [.1, .2, .9, .8],
            geometry: {quarter_turns: 1, rotation: 0, flip_horizontal: true}};
          const cropped = state.viewport.setSource(source);
          const cropMode = state.viewport.enterCropMode();
          return {
            transformed: globalThis.NkcolorImageViewport.transformedSize(1000, 600, source.geometry),
            cropped,
            cropMode,
            viewport: [state.viewer.clientWidth, state.viewer.clientHeight],
            image: [state.image.style.width, state.image.style.height, state.image.style.transform],
            layerMatches: state.live.style.cssText === state.image.style.cssText,
          };
        })()"""
    )

    assert result["transformed"] == [600, 1000]
    assert result["cropped"]["frame"] == pytest.approx({"left": 400, "top": 300, "width": 480, "height": 600})
    assert result["cropMode"]["zoomMode"] == "crop-fit"
    expected_scale = 0.8 * min(result["viewport"][0] / 600, result["viewport"][1] / 1000)
    assert result["cropMode"]["displayScale"] == pytest.approx(expected_scale)
    assert result["cropMode"]["frame"]["width"] == pytest.approx(600 * expected_scale)
    assert result["cropMode"]["frame"]["height"] == pytest.approx(1000 * expected_scale)
    assert float(result["image"][0][:-2]) == pytest.approx(1000 * expected_scale)
    assert float(result["image"][1][:-2]) == pytest.approx(600 * expected_scale)
    assert result["image"][2] == "rotate(0deg) scale(-1, 1) rotate(-90deg)"
    assert result["layerMatches"] is True


def test_custom_zoom_replacement_keeps_displayed_size_and_center(browser):
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          state.viewport.setSource({width: 1200, height: 800, mode: 'display'});
          state.viewport.setZoom(1);
          state.viewer.scrollLeft = 610; state.viewer.scrollTop = 390;
          const before = {frame: state.viewport.snapshot().frame, center: state.viewport.normalizedCenter()};
          const after = state.viewport.setSource({width: 2400, height: 1600, mode: 'display'}, {preserveView: true});
          return {before, after, center: state.viewport.normalizedCenter()};
        })()"""
    )

    assert result["after"]["frame"]["width"] == pytest.approx(result["before"]["frame"]["width"])
    assert result["after"]["frame"]["height"] == pytest.approx(result["before"]["frame"]["height"])
    assert result["after"]["zoomScale"] == pytest.approx(0.5)
    assert result["center"] == pytest.approx(result["before"]["center"])


def test_resize_relayout_keeps_the_same_normalized_center(browser):
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          state.viewport.setSource({width: 1600, height: 1000, mode: 'display'});
          state.viewport.setZoom(1);
          state.viewer.scrollLeft = 730; state.viewer.scrollTop = 510;
          const before = state.viewport.normalizedCenter();
          state.viewer.style.width = '620px'; state.viewer.style.height = '420px';
          const after = state.viewport.relayout();
          return {before, center: state.viewport.normalizedCenter(), frame: after.frame,
            viewport: [state.viewer.clientWidth, state.viewer.clientHeight]};
        })()"""
    )

    assert result["center"] == pytest.approx(result["before"])
    assert result["frame"]["left"] == result["viewport"][0] / 2
    assert result["frame"]["top"] == result["viewport"][1] / 2
    assert result["frame"]["width"] == 1600


def test_wheel_zoom_and_two_axis_pan(browser):
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          state.viewport.setSource({width: 1600, height: 1000, mode: 'display'});
          state.viewport.setZoom(1);
          state.viewer.scrollLeft = 500; state.viewer.scrollTop = 300;
          const zoom = new WheelEvent('wheel', {deltaY: -40, clientX: 300, clientY: 200, ctrlKey: true, cancelable: true});
          state.viewer.dispatchEvent(zoom);
          const afterZoom = state.viewport.displayScale;
          const afterZoomScroll = [state.viewer.scrollLeft, state.viewer.scrollTop];
          const pan = new WheelEvent('wheel', {deltaX: 35, deltaY: 18, clientX: 300, clientY: 200, cancelable: true});
          state.viewer.dispatchEvent(pan);
          const beforeDrag = [state.viewer.scrollLeft, state.viewer.scrollTop];
          state.viewport.beginPan({button: 0, pointerId: 9, clientX: 200, clientY: 150, preventDefault() {}});
          state.viewport.movePan({pointerId: 9, clientX: 170, clientY: 120});
          state.viewport.endPan({pointerId: 9});
          return {
            zoomPrevented: zoom.defaultPrevented,
            afterZoom,
            wheelDelta: [beforeDrag[0] - afterZoomScroll[0], beforeDrag[1] - afterZoomScroll[1]],
            dragDelta: [state.viewer.scrollLeft - beforeDrag[0], state.viewer.scrollTop - beforeDrag[1]],
            ended: state.viewport.panDrag === null && !state.viewer.classList.contains('panning'),
          };
        })()"""
    )

    assert result["zoomPrevented"] is True
    assert result["afterZoom"] > 1
    assert result["wheelDelta"] == pytest.approx([35, 18], abs=1)
    assert result["dragDelta"] == pytest.approx([30, 30])
    assert result["ended"] is True


def test_backgrounds_and_invalid_zoom_preset(browser):
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          const colors = {};
          for (const name of ['white', 'middle', 'dark', 'black', 'invalid']) {
            colors[name] = [state.viewport.setBackground(name), state.viewer.style.getPropertyValue('--viewer-bg')];
          }
          let error = '';
          try { state.viewport.setZoomPreset(3); } catch (caught) { error = caught.message; }
          return {colors, error};
        })()"""
    )

    assert result["colors"] == {
        "white": ["white", "#fff"],
        "middle": ["middle", "#808080"],
        # 2026-10-09: neutral greys with no blue cast.
        "dark": ["dark", "#2c2c2c"],
        # Pure black (user report, 2026-11-01: black was a near-black).
        "black": ["black", "#000"],
        "invalid": ["black", "#000"],
    }
    assert result["error"] == "ImageViewport zoom preset must be Fit, 100%, 200%, or 400%"


def measure_relayouts(browser):
    return browser.evaluate(
        """(() => {
          const state = makeViewport();
          state.viewport.setSource({width: 1600, height: 1000, mode: 'display'});
          const before = state.layouts();
          const started = performance.now();
          for (let index = 0; index < 100; index += 1) state.viewport.relayout();
          return {callbacks: state.layouts() - before, elapsed: performance.now() - started};
        })()"""
    )


def test_100_relayouts_call_layout_once_each(browser):
    result = measure_relayouts(browser)
    if os.environ.get("NKCOLOR_REPORT_VIEWPORT_PERF"):
        print(json.dumps(result, sort_keys=True))

    assert result["callbacks"] == 100
    assert result["elapsed"] < 2000


def test_a_fast_preview_and_the_full_image_keep_one_zoom_meaning(browser):
    """Reported defect: the Full detail switch changed the zoom."""
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          hideScrollbars();
          const fast = {width: 1200, height: 800, mode: 'source', detail: 4,
            geometry: {rotation: 0}, crop: [0, 0, 1, 1]};
          const full = {width: 4800, height: 3200, mode: 'source', detail: 1,
            geometry: {rotation: 0}, crop: [0, 0, 1, 1]};
          state.viewport.setSource(fast);
          const fitFast = state.viewport.snapshot();
          state.viewport.setSource(full, {preserveView: true});
          const fitFull = state.viewport.snapshot();
          state.viewport.setSource(fast, {preserveView: true});
          const fitBack = state.viewport.snapshot();
          state.viewport.setZoom(1);
          const zoomFast = {snapshot: state.viewport.snapshot(),
            image: state.image.style.width};
          state.viewport.setSource(full, {preserveView: true});
          const zoomFull = {snapshot: state.viewport.snapshot(),
            image: state.image.style.width};
          return {fitFast, fitFull, fitBack, zoomFast, zoomFull};
        })()"""
    )

    assert result["fitFast"]["displayScale"] == pytest.approx(result["fitFull"]["displayScale"])
    assert result["fitFast"]["frame"] == pytest.approx(result["fitFull"]["frame"])
    assert result["fitBack"]["frame"] == pytest.approx(result["fitFast"]["frame"])
    # 100% means one full-resolution pixel for each display pixel in both views.
    assert result["zoomFast"]["snapshot"]["displayScale"] == 1
    assert result["zoomFull"]["snapshot"]["displayScale"] == 1
    assert result["zoomFast"]["snapshot"]["frame"]["width"] == 4800
    assert result["zoomFull"]["snapshot"]["frame"]["width"] == 4800
    assert result["zoomFast"]["image"] == result["zoomFull"]["image"] == "4800px"


def test_the_buffer_fit_mode_leaves_space_around_every_edge(browser):
    result = browser.evaluate(
        """(() => {
          const state = makeViewport();
          hideScrollbars();
          state.viewport.setSource({width: 1200, height: 800, mode: 'display'});
          state.viewport.layout();
          const fit = state.viewport.snapshot();
          state.viewport.zoomMode = 'fit-buffer';
          state.viewport.layout();
          const buffered = state.viewport.snapshot();
          return {fit, buffered};
        })()"""
    )

    assert result["buffered"]["displayScale"] == pytest.approx(
        result["fit"]["displayScale"] * 0.85
    )
    assert result["buffered"]["frame"]["width"] < result["fit"]["frame"]["width"]
