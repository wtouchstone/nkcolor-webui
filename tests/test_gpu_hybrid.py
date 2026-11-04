"""The live Edit image shows a GPU image first and the exact image after (2026-11-03).

User: "let's do a hybrid approach for webgpu. render everything with webgpu
first, snap in web assembly for perfect representation when it's done. add
a preference for client hardware acceleration. enabled by default, disabled
if not supported." These tests use a stand-in GPU image, so they need no GPU.
"""

import json

import pytest

from browser_harness import CHROME, STATIC, running_blank_browser, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Chrome is required")


def test_the_gpu_image_shows_first_and_the_exact_image_replaces_it():
    sources = [STATIC / "curve-editor.js", STATIC / "hue-curve.js", STATIC / "features" / "edit-pixels.js"]
    with running_blank_browser(profile_prefix="nkcolor-gpu-hybrid-") as page:
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        result = page.evaluate("""(async () => {
          const identity = () => [[0, 0], [1, 1]];
          const output = {curves: {master: [[0, 0], [0.5, 0.6], [1, 1]], red: identity(), green: identity(), blue: identity()},
            curve_gamma: {master: 1, red: 1, green: 1, blue: 1}, brightness: 0, contrast: 0, balance: [0, 0, 0], temperature: 0,
            luminance: 0, saturation: 0, vibrance: 0, hue: 0, lch: {lightness: identity(), chroma: identity(), hue: [], hue_offset: 0},
            grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]}};
          const canvas = document.createElement('canvas');
          let gpuCalls = 0;
          const feature = new NkcolorEditPixelsFeature.EditPixelsFeature({
            elements: {liveCanvas: canvas},
            settleMs: 30,
            curves: {evaluate: (p, x) => NkcolorCurveEditor.evaluateCurve(p, x),
              curveIsIdentity: p => p.length === 2 && p[0][0] === 0 && p[0][1] === 0 && p[1][0] === 1 && p[1][1] === 1,
              hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity},
            services: {baseImage: () => null, output: () => output, geometry: () => ({}), cropGeometry: () => null,
              outputSize: (w, h) => [w, h], createCanvas: () => document.createElement('canvas'), activeId: () => 'a',
              densityBounds: () => null, requestProbe: async () => ({}), schedule: callback => setTimeout(callback, 0),
              gpuRender: (pixels) => { gpuCalls += 1; const image = new Uint8ClampedArray(pixels.length).fill(7); for (let i = 3; i < image.length; i += 4) image[i] = 255; return Promise.resolve(image); }},
          });
          const width = 64, height = 32, rgba = new Uint8ClampedArray(width * height * 4);
          for (let i = 0; i < rgba.length; i += 4) rgba.set([100, 120, 140, 255], i);
          feature.acceptClientBase({rgba: rgba.buffer.slice(0), width, height}, 'key');
          const read = () => Array.from(canvas.getContext('2d').getImageData(0, 0, 1, 1).data);
          feature.renderLive();
          await new Promise(resolve => setTimeout(resolve, 0));
          const gpuPixel = read();
          // A second edit before the pause: the first exact image never runs.
          feature.renderLive();
          await new Promise(resolve => setTimeout(resolve, 10));
          const beforePause = read();
          await new Promise(resolve => setTimeout(resolve, 80));
          const exactPixel = read();
          const expected = new Uint8ClampedArray(4), math = feature.math;
          math.editPixels(Uint8ClampedArray.of(100, 120, 140, 255), expected, math.outputLuts(output), math.gradingOffsets(output), output);
          return {gpuPixel, beforePause, exactPixel, expected: Array.from(expected), gpuCalls};
        })()""")

    assert result["gpuPixel"] == [7, 7, 7, 255]
    assert result["beforePause"] == [7, 7, 7, 255]
    assert result["exactPixel"] == result["expected"]
    assert result["gpuCalls"] == 2


def test_hardware_acceleration_is_off_and_disabled_without_webgpu():
    # The test browser runs with --disable-gpu, so it has no WebGPU adapter.
    with running_browser() as page:
        page.wait_for("document.getElementById('hardwareAcceleration').disabled", timeout=10)
        result = page.evaluate("""(() => {
          const control = document.getElementById('hardwareAcceleration');
          return {checked: control.checked, disabled: control.disabled, title: control.closest('label').title};
        })()""")

    assert result == {"checked": False, "disabled": True, "title": "This browser does not support WebGPU."}


def test_the_view_follows_a_drag_when_each_gpu_image_takes_longer_than_a_step():
    """User, 2026-11-03: with WebGPU the image answered about half a second
    late. A GPU image took longer than one pointer step, so each one arrived
    out of date and was dropped, and the view stood still until the drag
    stopped. Now the newest finished image shows, and only the latest edit
    waits for the GPU."""
    sources = [STATIC / "curve-editor.js", STATIC / "hue-curve.js", STATIC / "features" / "edit-pixels.js"]
    with running_blank_browser(profile_prefix="nkcolor-gpu-drag-") as page:
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        log = page.evaluate("""(async () => {
          const identity = () => [[0, 0], [1, 1]];
          const output = {curves: {master: identity(), red: identity(), green: identity(), blue: identity()},
            curve_gamma: {master: 1, red: 1, green: 1, blue: 1}, brightness: 0, contrast: 0, balance: [0, 0, 0], temperature: 0,
            luminance: 0, saturation: 0, vibrance: 0, hue: 0, lch: {lightness: identity(), chroma: identity(), hue: [], hue_offset: 0},
            grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]}};
          const canvas = document.createElement('canvas');
          let busy = false;
          const feature = new NkcolorEditPixelsFeature.EditPixelsFeature({
            elements: {liveCanvas: canvas},
            curves: {evaluate: (p, x) => NkcolorCurveEditor.evaluateCurve(p, x), curveIsIdentity: () => true, hueCurveIsIdentity: () => true},
            services: {baseImage: () => null, output: () => output, geometry: () => ({}), cropGeometry: () => null,
              outputSize: (w, h) => [w, h], createCanvas: () => document.createElement('canvas'), activeId: () => 'a',
              densityBounds: () => null, requestProbe: async () => ({}), schedule: callback => setTimeout(callback, 0),
              // 30 ms per image; refuses work while busy, as gpu-math.js does.
              gpuRender: pixels => {
                if (busy) return Promise.resolve(null);
                busy = true;
                const value = Math.round(output.brightness * 100);
                return new Promise(resolve => setTimeout(() => {
                  busy = false;
                  const image = new Uint8ClampedArray(pixels.length);
                  for (let i = 0; i < image.length; i += 4) image.set([value, 0, 0, 255], i);
                  resolve(image);
                }, 30));
              }},
          });
          feature.acceptClientBase({rgba: new Uint8ClampedArray(64 * 32 * 4).fill(100).buffer, width: 64, height: 32}, 'key');
          const log = [];
          for (let step = 1; step <= 40; step++) {
            output.brightness = step / 100;
            feature.renderLive();
            await new Promise(resolve => setTimeout(resolve, 16));
            log.push([step, canvas.getContext('2d').getImageData(0, 0, 1, 1).data[0]]);
          }
          return log;
        })()""")

    lags = [step - shown for step, shown in log[10:]]
    assert max(lags) <= 6, log
