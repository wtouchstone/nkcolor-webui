"""Per-color HSL (user request, 2026-10-29): server math, browser twin, panel."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from browser_harness import CHROME, running_blank_browser
from nkcolor_webui.output_edit import OutputSettings, apply_output_edits
from nkcolor_webui.output_edit.hsl import CENTERS, HSL_COLORS, hsl_mix
from nkcolor_webui.output_edit.lch import lch_is_identity
from nkcolor_webui.render.dependencies import OutputKey


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
needs_chrome = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

# Pure and muted colors, a skin tone, a sky, and two greys.
SAMPLES = np.array(
    [
        [230, 40, 30], [230, 130, 30], [220, 210, 40], [40, 190, 60],
        [40, 200, 210], [40, 80, 220], [130, 50, 220], [220, 50, 190],
        [205, 150, 125], [100, 150, 220], [128, 128, 128], [40, 40, 40],
    ],
    dtype=np.uint8,
)


def _render(hsl):
    image = (SAMPLES.astype(np.uint16) * 257).reshape(1, -1, 3)
    settings = OutputSettings.from_mapping({"hsl": hsl})
    return apply_output_edits(image, settings).reshape(-1, 3).astype(np.float64) / 65535.0


def _luma(rgb):
    return rgb @ np.array([0.2126, 0.7152, 0.0722])


def _chroma(rgb):
    luma = _luma(rgb)
    return np.hypot(rgb[:, 0] - luma, rgb[:, 2] - luma)


def test_the_centres_follow_the_color_order_round_the_circle():
    assert list(HSL_COLORS) == ["red", "orange", "yellow", "green", "aqua", "blue", "purple", "magenta"]
    assert np.all(np.diff(CENTERS) > 0)


def test_no_hsl_values_leave_the_image_and_the_cache_key_unchanged():
    assert lch_is_identity(OutputSettings.from_mapping({}))
    assert lch_is_identity(OutputSettings.from_mapping({"hsl": {"red": [0, 0, 0]}}))
    assert not lch_is_identity(OutputSettings.from_mapping({"hsl": {"red": [0, 0.5, 0]}}))
    assert OutputKey.from_payload(None, {}, apply_output=True) == OutputKey.from_payload(
        None, {"output": {"hsl": {"blue": [0, 0, 0]}}}, apply_output=True
    )
    assert OutputKey.from_payload(None, {}, apply_output=True) != OutputKey.from_payload(
        None, {"output": {"hsl": {"blue": [0, 0, -1]}}}, apply_output=True
    )


def test_red_saturation_removes_red_and_keeps_blue_and_grey():
    before = _render({})
    after = _render({"red": [0, -1, 0]})

    assert _chroma(after[[0]])[0] < 0.02
    assert np.allclose(after[[5, 10, 11]], before[[5, 10, 11]], atol=1 / 255)


def test_blue_luminance_darkens_the_sky_and_keeps_greys():
    before = _render({})
    after = _render({"blue": [0, 0, -1]})

    assert _luma(after[[5]])[0] < 0.7 * _luma(before[[5]])[0]
    assert _luma(after[[9]])[0] < _luma(before[[9]])[0]
    assert np.allclose(after[[10, 11]], before[[10, 11]], atol=1 / 255)
    assert np.allclose(after[[0, 2, 3]], before[[0, 2, 3]], atol=1 / 255)


def test_a_positive_red_hue_turns_red_toward_orange():
    luma = np.array([0.3], dtype=np.float32)
    chroma = np.array([0.5], dtype=np.float32)
    red = np.array([-CENTERS[0]], dtype=np.float32)
    values = np.zeros((8, 3))
    values[0, 0] = 1.0
    _, _, angle = hsl_mix(values, luma, chroma, red)
    moved = np.mod(-angle[0], 2 * np.pi)

    # Half way from the red centre to the orange centre.
    assert moved == pytest.approx((CENTERS[0] + CENTERS[1]) / 2, abs=1e-5)


def test_saved_hsl_values_are_validated():
    settings = OutputSettings.from_mapping({"hsl": {"green": [2, -3, 0.5]}})
    assert settings.hsl[3].tolist() == [1.0, -1.0, 0.5]
    with pytest.raises(TypeError):
        OutputSettings.from_mapping({"hsl": [1, 2, 3]})
    with pytest.raises(ValueError):
        OutputSettings.from_mapping({"hsl": {"red": [float("nan"), 0, 0]}})


@pytest.fixture(scope="module")
def page():
    sources = [STATIC / "curve-editor.js", STATIC / "hue-curve.js", STATIC / "features" / "edit-pixels.js",
               STATIC / "features" / "edit-hsl.js"]
    with running_blank_browser(profile_prefix="nkcolor-hsl-") as browser_page:
        browser_page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        browser_page.evaluate(
            "globalThis.M = NkcolorEditPixelsFeature.createPixelMath({"
            "evaluate: NkcolorCurveEditor.evaluateCurve,"
            " curveIsIdentity: p => p.length===2&&p[0][0]===0&&p[0][1]===0&&p[1][0]===1&&p[1][1]===1,"
            " hueCurveIsIdentity: NkcolorHueCurve.hueCurveIsIdentity})"
        )
        yield browser_page


@needs_chrome
@pytest.mark.parametrize("hsl", [
    {"red": [0.6, -0.4, 0.3]},
    {"blue": [-1, 1, -1], "aqua": [0.5, 0, 0]},
    {"orange": [0.2, 0.5, 0.4], "green": [-0.7, -1, 1], "magenta": [1, 0.3, -0.5]},
])
def test_the_browser_preview_matches_the_server(page, hsl):
    browser = page.evaluate(
        f"""(() => {{
          const output = {{luminance:0,saturation:0,vibrance:0,hue:0,hsl:{json.dumps(hsl)},
            lch:{{lightness:[[0,0],[1,1]],chroma:[[0,0],[1,1]],hue:[],hue_offset:0}}}};
          return {json.dumps(SAMPLES.tolist())}.map(([r,g,b]) => M.applyColorControls(r,g,b,output));
        }})()"""
    )
    server = np.rint(_render(hsl) * 255)

    assert np.abs(np.asarray(browser) - server).max() <= 1


@needs_chrome
def test_the_panel_chooses_a_part_and_edits_every_color_for_it(page):
    """2026-10-29: the user wants Hue, Saturation, or Luminance chosen first,
    then a slider for each color."""
    result = page.evaluate(
        """(() => {
          const section=document.createElement('div');
          const parts=document.createElement('div');section.append(parts);
          parts.innerHTML=NkcolorEditHslFeature.PARTS.map(name=>`<button data-hsl-part="${name}"></button>`).join('');
          document.body.append(section);
          const output={};let syncs=0;
          const feature=new NkcolorEditHslFeature.HslFeature({elements:{parts},
            services:{readOutput:()=>output,syncControls:()=>{syncs++}}});
          const first=section.dataset.hslPart;
          feature.write('red',-40);feature.write('blue',30);
          parts.querySelector('[data-hsl-part=luminance]').click();
          const blueLuminance=feature.read('blue');
          feature.write('blue',25);
          const afterEdits=JSON.parse(JSON.stringify(output));
          const marks=[...parts.children].filter(item=>item.classList.contains('changed')).map(item=>item.dataset.hslPart);
          const chosen=[...parts.children].filter(item=>item.getAttribute('aria-checked')==='true').map(item=>item.dataset.hslPart);
          const shown=section.dataset.hslPart;
          feature.write('blue',0);
          parts.querySelector('[data-hsl-part=hue]').click();
          feature.write('red',0);feature.write('blue',0);
          const cleared=JSON.parse(JSON.stringify(output));
          feature.dispose();section.remove();
          return {first,blueLuminance,afterEdits,marks,chosen,shown,cleared,syncs};
        })()"""
    )

    assert result["first"] == "hue"
    assert result["blueLuminance"] == 0
    assert result["afterEdits"] == {"hsl": {"red": [-0.4, 0, 0], "blue": [0.3, 0, 0.25]}}
    assert result["marks"] == ["hue", "luminance"]
    assert result["chosen"] == ["luminance"]
    assert result["shown"] == "luminance"
    assert result["cleared"] == {}
    assert result["syncs"] == 2
