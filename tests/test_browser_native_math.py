"""The browser pixel math in WebAssembly matches its JavaScript reference (2026-11-03).

User: "let's try a port of all js to webassembly first ... going forward if
this goes well i think we want to go all rust/webassembly for the prod
version". The page and the worker run the same checks before they use the
module. These tests run them in Chrome, on random settings and the default
settings, and fail on the first byte that differs.
"""

import base64
import json

import pytest

from browser_harness import CHROME, STATIC, running_blank_browser


WASM = STATIC / "nkcolor-native.wasm"

pytestmark = [
    pytest.mark.skipif(not CHROME.is_file(), reason="Chrome is required"),
    pytest.mark.skipif(not WASM.exists(), reason="run build-browser-native.sh first"),
]


@pytest.fixture(scope="module")
def page():
    sources = [STATIC / "curve-editor.js", STATIC / "hue-curve.js", STATIC / "features" / "edit-pixels.js",
               STATIC / "features" / "edit-quick-tones.js", STATIC / "native-math.js"]
    with running_blank_browser(profile_prefix="nkcolor-native-math-") as browser_page:
        browser_page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        encoded = base64.b64encode(WASM.read_bytes()).decode()
        browser_page.evaluate(
            f"globalThis.WASM_BYTES = Uint8Array.from(atob({json.dumps(encoded)}), c => c.charCodeAt(0)).buffer; true"
        )
        yield browser_page


EDIT_SETUP = """
  const identity = () => [[0, 0], [1, 1]];
  const curveIsIdentity = points => points.length >= 2 && points[0][0] === 0 && points[0][1] === 0
    && points.at(-1)[0] === 1 && points.at(-1)[1] === 1 && points.every(point => Math.abs(point[0] - point[1]) < 1e-12);
  const helpers = {curveIsIdentity, hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity, hslValues: NkcolorEditPixelsFeature.hslValues};
  const curves = {evaluate: (points, x) => NkcolorCurveEditor.evaluateCurve(points, x), curveIsIdentity,
    hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity};
  const defaults = {curves: {master: identity(), red: identity(), green: identity(), blue: identity()},
    curve_gamma: {master: 1, red: 1, green: 1, blue: 1}, brightness: 0, contrast: 0, balance: [0, 0, 0], temperature: 0,
    luminance: 0, saturation: 0, vibrance: 0, hue: 0, lch: {lightness: identity(), chroma: identity(), hue: [], hue_offset: 0},
    grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]}};
  const native = await NkcolorNativeMath.instantiate(WASM_BYTES.slice(0));
  const reference = NkcolorEditPixelsFeature.createPixelMath(curves);
  const candidate = NkcolorNativeMath.createPixelMath(native, NkcolorEditPixelsFeature.createPixelMath(curves), helpers);
"""


def test_edit_pixel_math_matches_the_javascript(page):
    mismatch = page.evaluate(f"""(async () => {{
      {EDIT_SETUP}
      return await NkcolorNativeMath.checkPixelMath(candidate, reference, defaults);
    }})()""")
    assert mismatch is None


def test_precalibration_worker_math_matches_the_javascript(page):
    worker_source = (STATIC / "precal-worker.js").read_text()
    loader = (STATIC / "native-math.js").read_text() + "\n" + (STATIC / "gpu-math.js").read_text()
    answer = page.evaluate(f"""(async () => {{
      const source = {json.dumps(loader)} + '\\n' + {json.dumps(worker_source)};
      const worker = new Worker(URL.createObjectURL(new Blob([source], {{type: 'text/javascript'}})));
      try {{
        return await new Promise((resolve, reject) => {{
          worker.onmessage = event => resolve(event.data);
          worker.onerror = event => reject(new Error(event.message));
          worker.postMessage({{job: 1, action: 'load-native', wasmBuffer: WASM_BYTES.slice(0)}});
        }});
      }} finally {{ worker.terminate(); }}
    }})()""")
    assert answer["error"] is None, answer
    assert answer["mismatch"] is None, answer
    assert answer["implementation"] == "wasm"
