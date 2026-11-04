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


STAMP_SETUP = """
  const identity = () => [[0, 0], [1, 1]];
  const output = {curves: {master: identity(), red: identity(), green: identity(), blue: identity()},
    curve_gamma: {master: 1, red: 1, green: 1, blue: 1}, brightness: 0, contrast: 0, balance: [0, 0, 0], temperature: 0,
    luminance: 0, saturation: 0, vibrance: 0, hue: 0, lch: {lightness: identity(), chroma: identity(), hue: [], hue_offset: 0},
    grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]}};
  const canvas = document.createElement('canvas');
  let release = null;
  const feature = new NkcolorEditPixelsFeature.EditPixelsFeature({
    elements: {liveCanvas: canvas}, settleMs: 100000,
    curves: {evaluate: (p, x) => NkcolorCurveEditor.evaluateCurve(p, x), curveIsIdentity: () => true, hueCurveIsIdentity: () => true},
    services: {baseImage: () => null, output: () => output, geometry: () => ({}), cropGeometry: () => null,
      outputSize: (w, h) => [w, h], createCanvas: () => document.createElement('canvas'), activeId: () => 'a',
      densityBounds: () => null, requestProbe: async () => ({}), schedule: callback => setTimeout(callback, 0),
      gpuRender: pixels => new Promise(resolve => { release = () => { const image = new Uint8ClampedArray(pixels.length);
        for (let i = 0; i < image.length; i += 4) image.set([7, 7, 7, 255], i); resolve(image); }; })},
  });
  const base = colour => { const rgba = new Uint8ClampedArray(16 * 8 * 4); for (let i = 0; i < rgba.length; i += 4) rgba.set([colour, colour, colour, 255], i); return rgba.buffer; };
  const read = () => canvas.getContext('2d').getImageData(0, 0, 1, 1).data[0];
"""


def _stamp_page(script):
    sources = [STATIC / "curve-editor.js", STATIC / "hue-curve.js", STATIC / "features" / "edit-pixels.js"]
    with running_blank_browser(profile_prefix="nkcolor-gpu-stamps-") as page:
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        return page.evaluate("(async () => {" + STAMP_SETUP + script + "})()")


def test_a_late_gpu_live_image_never_replaces_a_later_exact_image():
    """User, 2026-11-03: a CPU render from the same or a later time stamp
    always takes priority over a GPU render."""
    result = _stamp_page("""
      feature.acceptClientBase({rgba: base(100), width: 16, height: 8}, 'key');
      feature.renderLive();                       // GPU request at t1, in flight
      feature._renderExact();                     // exact request at t2 > t1
      const exact = read();
      release();                                  // the t1 GPU image arrives late
      await new Promise(resolve => setTimeout(resolve, 0));
      return {exact, afterLateGpu: read()};
    """)

    assert result["exact"] != 7
    assert result["afterLateGpu"] == result["exact"]


def test_the_exact_base_of_a_request_wins_over_its_gpu_base_in_any_order():
    result = _stamp_page("""
      const requestedAt = feature.requestStamp();
      const exactFirst = feature.acceptClientBase({rgba: base(50), width: 16, height: 8}, 'key', {requestedAt, exact: true});
      const lateGpu = feature.acceptClientBase({rgba: base(90), width: 16, height: 8}, 'key', {requestedAt, exact: false});
      const kept = feature.basePixels[0];
      const newer = feature.requestStamp();
      const newerGpu = feature.acceptClientBase({rgba: base(90), width: 16, height: 8}, 'key', {requestedAt: newer, exact: false});
      const sameExact = feature.acceptClientBase({rgba: base(60), width: 16, height: 8}, 'key', {requestedAt: newer, exact: true});
      const olderExact = feature.acceptClientBase({rgba: base(70), width: 16, height: 8}, 'key', {requestedAt, exact: true});
      return {exactFirst, lateGpu, kept, newerGpu, sameExact, olderExact, final: feature.basePixels[0]};
    """)

    assert result == {"exactFirst": True, "lateGpu": False, "kept": 50, "newerGpu": True, "sameExact": True,
                      "olderExact": False, "final": 60}
