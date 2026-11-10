"""Whites, Highlights, Mids, Shadows, and Blacks (user request, 2026-11-10).

"i want those quick edit tools for highlights, mids, shadows, blacks, and
whites like LR". These tests cover the tone curve, its place in the output
tables, the browser twin and its WebAssembly port, the saved edit, and the
Tone section in the Edit bar.
"""

from __future__ import annotations

import base64
import itertools
import json

import numpy as np
import pytest

from browser_harness import CHROME, STATIC, running_blank_browser, running_browser
from nkcolor_webui import app
from nkcolor_webui.output_edit import OutputSettings, apply_output_edits, build_tone_tables
from nkcolor_webui.output_edit.quick_tones import (
    QUICK_TONE_NAMES,
    apply_quick_tones,
    quick_tone_values,
)
from nkcolor_webui.output_edit.renderer import OutputRenderer
from nkcolor_webui.render.dependencies import OutputKey


WASM = STATIC / "nkcolor-native.wasm"
needs_chrome = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

X = np.linspace(0.0, 1.0, 4097)
#: The centre of each slider's own part of the tone range.
REGIONS = {"whites": 0.98, "highlights": 0.75, "mids": 0.5, "shadows": 0.25, "blacks": 0.02}
#: The part of the tone range where each slider must make its largest move.
BANDS = {"whites": (0.85, 1.0), "highlights": (0.6, 0.9), "mids": (0.35, 0.65),
         "shadows": (0.1, 0.4), "blacks": (0.0, 0.15)}


def _tones(**values):
    return tuple(float(values.get(name, 0.0)) for name in QUICK_TONE_NAMES)


def test_zero_sliders_change_nothing():
    assert np.array_equal(apply_quick_tones(X, _tones()), X)
    for raw in ({}, {"quick_tones": {}}, {"quick_tones": {name: 0 for name in QUICK_TONE_NAMES}}):
        assert build_tone_tables(OutputSettings.from_mapping(raw)) is None
    curve = {"curves": {"master": [[0, 0.05], [0.4, 0.5], [1, 0.95]]}, "contrast": 0.2}
    before = build_tone_tables(OutputSettings.from_mapping(curve))
    after = build_tone_tables(
        OutputSettings.from_mapping({**curve, "quick_tones": {"mids": 0, "whites": 0.0}})
    )
    assert np.array_equal(before, after)


def test_zero_sliders_keep_the_render_cache_keys():
    plain = OutputKey.from_payload(None, {}, apply_output=True)
    zero = OutputKey.from_payload(None, {"output": {"quick_tones": {"blacks": 0}}}, apply_output=True)
    moved = OutputKey.from_payload(None, {"output": {"quick_tones": {"blacks": 0.3}}}, apply_output=True)
    assert plain == zero
    assert plain != moved
    renderer = OutputRenderer(backend=None)
    assert renderer._key(OutputSettings.from_mapping({})) != renderer._key(
        OutputSettings.from_mapping({"quick_tones": {"mids": 0.1}})
    )


@pytest.mark.parametrize("steps", [(-1.0, 0.0, 1.0), (-1.0, -0.5, 0.0, 0.5, 1.0)])
def test_every_setting_keeps_the_tone_order(steps):
    for combination in itertools.product(steps, repeat=5):
        curve = apply_quick_tones(X, combination)
        assert np.all(np.diff(curve) >= 0.0), combination
        assert curve.min() >= 0.0 and curve.max() <= 1.0


def test_random_settings_keep_the_tone_order_in_the_16_bit_tables():
    random = np.random.default_rng(20261110)
    for _ in range(12):
        tones = dict(zip(QUICK_TONE_NAMES, random.uniform(-1.0, 1.0, 5).tolist()))
        tables = build_tone_tables(OutputSettings.from_mapping({"quick_tones": tones}))
        assert np.all(np.diff(tables.astype(np.int64), axis=1) >= 0), tones


@pytest.mark.parametrize("name", QUICK_TONE_NAMES)
@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_each_slider_moves_its_own_region_most(name, sign):
    def move(slider, x):
        return float(apply_quick_tones(np.array([x]), _tones(**{slider: sign}))[0] - x)

    own = move(name, REGIONS[name])
    assert np.sign(own) == sign
    for other in QUICK_TONE_NAMES:
        if other != name:
            assert abs(own) > abs(move(other, REGIONS[name])), other
    # The slider's largest move falls in its own part of the range. Whites
    # and Blacks move the ends; a clipped end moves most where it clips.
    moved = np.abs(apply_quick_tones(X, _tones(**{name: sign})) - X)
    low, high = BANDS[name]
    assert low <= X[moved.argmax()] <= high


def test_the_ends_move_as_in_lightroom():
    curve = lambda **values: apply_quick_tones(np.array([0.0, 0.05, 0.9, 1.0]), _tones(**values))
    assert curve(whites=1)[2] == 1.0 and curve(whites=1)[0] == 0.0
    assert curve(whites=-1)[3] == pytest.approx(0.8)
    assert curve(blacks=-1)[1] == 0.0 and curve(blacks=-1)[3] == 1.0
    assert curve(blacks=1)[0] == pytest.approx(0.2)
    for name in ("highlights", "mids", "shadows"):
        ends = curve(**{name: 1})
        assert ends[0] == 0.0 and ends[3] == 1.0


def test_the_sliders_run_after_every_other_tone_step():
    tones = {"shadows": 0.6, "whites": -0.4}
    others = {"curves": {"master": [[0, 0], [0.5, 0.3], [1, 1]], "red": [[0.1, 0], [1, 1]]},
              "contrast": 0.3, "brightness": -0.2, "balance": [0.1, 0, -0.1]}
    without = build_tone_tables(OutputSettings.from_mapping(others))
    tables = build_tone_tables(OutputSettings.from_mapping({**others, "quick_tones": tones}))
    expected = np.rint(apply_quick_tones(without / 65535.0, quick_tone_values(tones)) * 65535)
    # The quick tone curve takes the other steps' result; one 16-bit rounding
    # apart at most.
    assert np.abs(tables.astype(np.int64) - expected.astype(np.int64)).max() <= 1


def test_the_rendered_image_follows_the_sliders_and_keeps_greys_grey():
    ramp = np.linspace(0, 65535, 256).astype(np.uint16)
    image = np.repeat(ramp[None, :, None], 3, axis=2)
    lifted = apply_output_edits(image, OutputSettings.from_mapping({"quick_tones": {"shadows": 1}}))
    assert np.array_equal(lifted[..., 0], lifted[..., 1]) and np.array_equal(lifted[..., 1], lifted[..., 2])
    quarter = 64
    assert int(lifted[0, quarter, 0]) > int(image[0, quarter, 0]) + 0.1 * 65535
    assert int(lifted[0, 0, 0]) == 0 and int(lifted[0, 255, 0]) == 65535


def test_saved_values_are_validated_and_clamped():
    settings = OutputSettings.from_mapping({"quick_tones": {"whites": 3, "blacks": -2, "mids": 0.25}})
    assert settings.quick_tones == (1.0, 0.0, 0.25, 0.0, -1.0)
    assert OutputSettings.from_mapping({}).quick_tones == (0.0,) * 5
    with pytest.raises(TypeError):
        OutputSettings.from_mapping({"quick_tones": [1, 2]})
    with pytest.raises(ValueError):
        OutputSettings.from_mapping({"quick_tones": {"exposure": 0.2}})
    with pytest.raises(ValueError):
        OutputSettings.from_mapping({"quick_tones": {"mids": float("nan")}})


def test_a_saved_module_list_gets_the_tone_section_once():
    old = app.sanitize_shared_state({"schema": 11, "preferences": {"modules": ["histogram", "curves", "lch"]}})
    assert old["preferences"]["modules"] == ["histogram", "quick-tones", "curves", "lch"]
    hidden = app.sanitize_shared_state(
        {"schema": app.SHARED_STATE_SCHEMA, "preferences": {"modules": ["histogram", "curves"]}}
    )
    assert hidden["preferences"]["modules"] == ["histogram", "curves"]
    assert "quick-tones" in app.DEFAULT_PREFERENCES["modules"]


# ------------------------------------------------------------------ browser


@pytest.fixture(scope="module")
def page():
    sources = [STATIC / "curve-editor.js", STATIC / "hue-curve.js", STATIC / "features" / "edit-pixels.js",
               STATIC / "features" / "edit-quick-tones.js", STATIC / "native-math.js"]
    with running_blank_browser(profile_prefix="nkcolor-quick-tones-") as browser_page:
        browser_page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        encoded = base64.b64encode(WASM.read_bytes()).decode()
        browser_page.evaluate(
            f"globalThis.WASM_BYTES = Uint8Array.from(atob({json.dumps(encoded)}), c => c.charCodeAt(0)).buffer; true"
        )
        yield browser_page


SETTINGS = [
    {"shadows": 0.6},
    {"whites": 1, "blacks": -1},
    {"whites": -0.35, "highlights": 0.8, "mids": -0.5, "shadows": 0.27, "blacks": 0.4},
]

MATH = """
  const identity = () => [[0, 0], [1, 1]];
  const curveIsIdentity = p => p.length >= 2 && p[0][0] === 0 && p[0][1] === 0 && p.at(-1)[0] === 1
    && p.at(-1)[1] === 1 && p.every(q => Math.abs(q[0] - q[1]) < 1e-12);
  const curves = {evaluate: (p, x) => NkcolorCurveEditor.evaluateCurve(p, x), curveIsIdentity,
    hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity};
  const reference = NkcolorEditPixelsFeature.createPixelMath(curves);
  const defaults = {curves: {master: identity(), red: identity(), green: identity(), blue: identity()},
    curve_gamma: {master: 1, red: 1, green: 1, blue: 1}, brightness: 0, contrast: 0, balance: [0, 0, 0],
    temperature: 0, luminance: 0, saturation: 0, vibrance: 0, hue: 0,
    lch: {lightness: identity(), chroma: identity(), hue: [], hue_offset: 0},
    grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]}};
"""


@needs_chrome
@pytest.mark.parametrize("tones", SETTINGS)
def test_the_browser_curve_is_the_server_curve(page, tones):
    browser = page.evaluate(
        f"""(() => {{
          const tones = NkcolorEditQuickTones.values({{quick_tones: {json.dumps(tones)}}});
          return Array.from({{length: 256}}, (_, code) => NkcolorEditQuickTones.apply(tones, code / 255));
        }})()"""
    )
    server = apply_quick_tones(np.arange(256) / 255.0, quick_tone_values(tones))
    assert np.array_equal(np.asarray(browser), server)


@needs_chrome
@pytest.mark.parametrize("tones", SETTINGS)
def test_the_browser_tables_match_the_server_tables(page, tones):
    browser = page.evaluate(
        f"""(() => {{
          {MATH}
          return reference.outputLuts({{...defaults, quick_tones: {json.dumps(tones)},
            curves: {{...defaults.curves, master: [[0, 0.02], [0.6, 0.55], [1, 1]]}}}}).map(table => Array.from(table));
        }})()"""
    )
    server = build_tone_tables(
        OutputSettings.from_mapping({"quick_tones": tones, "curves": {"master": [[0, 0.02], [0.6, 0.55], [1, 1]]}})
    )
    server8 = np.rint(server[:, np.arange(256) * 257].astype(np.float64) / 257.0)
    assert np.abs(np.asarray(browser) - server8).max() <= 1


@needs_chrome
@pytest.mark.skipif(not WASM.exists(), reason="run build-browser-native.sh first")
def test_the_webassembly_tables_match_the_javascript(page):
    result = page.evaluate(f"""(async () => {{
      {MATH}
      const helpers = {{curveIsIdentity, hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity,
        hslValues: NkcolorEditPixelsFeature.hslValues}};
      const native = await NkcolorNativeMath.instantiate(WASM_BYTES.slice(0));
      const candidate = NkcolorNativeMath.createPixelMath(native, NkcolorEditPixelsFeature.createPixelMath(curves), helpers);
      const rows = [];
      for (const tones of [{{}}, ...{json.dumps(SETTINGS)}]) {{
        const output = {{...defaults, quick_tones: tones, brightness: 0.2}};
        const expected = reference.outputLuts(output), found = candidate.outputLuts(output);
        rows.push(expected.every((table, channel) => NkcolorNativeMath.equalArrays(table, found[channel])));
      }}
      const selfTest = await NkcolorNativeMath.checkPixelMath(candidate, reference, defaults);
      return {{rows, selfTest}};
    }})()""")
    assert result == {"rows": [True, True, True, True], "selfTest": None}


@needs_chrome
def test_the_tone_section_sits_under_the_histogram_and_saves_its_values():
    with running_browser() as app_page:
        result = app_page.evaluate(
            """(() => {
              const panel = document.getElementById('editPanel');
              const section = document.getElementById('quickTonesSection');
              const labels = [...section.querySelectorAll('.slider-label')].map(item => item.textContent);
              const order = [...panel.children].indexOf(document.getElementById('colorSection'));
              const view = JSON.stringify(editViewportFeature.snapshot()), layouts = editViewportFeature.layoutCount;
              const shadows = document.getElementById('quickToneShadows');
              shadows.value = '40';
              shadows.dispatchEvent(new Event('input', {bubbles: true}));
              shadows.dispatchEvent(new Event('change', {bubbles: true}));
              const typed = document.getElementById('quickToneWhitesValue');
              typed.value = '-25';
              typed.dispatchEvent(new Event('change', {bubbles: true}));
              const edited = JSON.parse(JSON.stringify(state.output.quick_tones));
              const saved = savedEditState.snapshot().output.quick_tones;
              shadows.dispatchEvent(new MouseEvent('dblclick', {bubbles: true, cancelable: true}));
              const afterReset = JSON.parse(JSON.stringify(state.output.quick_tones));
              document.getElementById('quickToneWhites').dispatchEvent(new MouseEvent('dblclick', {bubbles: true, cancelable: true}));
              const cleared = 'quick_tones' in state.output;
              savedEditState.restore({output: {quick_tones: {mids: 0.3}}}, true);
              editColorFeature.sync();
              const restored = document.getElementById('quickToneMidsValue').value;
              savedEditState.restore({}, true);
              editColorFeature.sync();
              const other = document.getElementById('quickToneMidsValue').value;
              return {
                firstChild: panel.firstElementChild.id,
                inColor: section.parentElement.id,
                hidden: section.classList.contains('module-hidden'),
                labels, order: order > 0, edited, saved, afterReset, cleared, restored, other,
                viewKept: view === JSON.stringify(editViewportFeature.snapshot()) && layouts === editViewportFeature.layoutCount,
              };
            })()"""
        )

    assert result == {
        "firstChild": "editHistogram",
        "inColor": "colorSection",
        "hidden": False,
        "labels": ["Whites", "Highlights", "Mids", "Shadows", "Blacks"],
        "order": True,
        "edited": {"shadows": 0.4, "whites": -0.25},
        "saved": {"shadows": 0.4, "whites": -0.25},
        "afterReset": {"whites": -0.25},
        "cleared": False,
        "restored": "30",
        "other": "0",
        "viewKept": True,
    }
