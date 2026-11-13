"""Nikon Scan's Curves grey midpoint (user direction 2026-10-09).

Each tone channel and the master has its own gamma ``g`` (default 1, limits
0.45 to 3.0). For x strictly between the black and white points,
``n = (x - P0.x) / (Plast.x - P0.x)`` and ``v = spline(x) + n^(1/g) - n``
(NikonScan4.ds MakeLut 0x10112cc5), clamped to 0..1. The triangle sits at
``P0.x + span * 0.5^g`` (0x1010cd40). A drag sets ``g = ln(m) / ln(0.5)``
and adds no point (0x10110bd0).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from nkcolor_webui.output_edit import (
    OutputRenderer,
    OutputSettings,
    apply_curve_gamma,
    gamma_for_midpoint,
    midpoint_input,
)
from nkcolor_webui.output_edit.curves import evaluate_curve_python
from nkcolor_webui.render.dependencies import OutputKey

from browser_harness import CHROME, running_browser
from test_output_edit_characterization import COMBINED_OUTPUT, OUTPUT_CASES, SOURCE


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
needs_chrome = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
UNIT = [[0.0, 0.0], [1.0, 1.0]]
SHIFTED = [[0.2, 0.0], [0.8, 1.0]]


def _image() -> np.ndarray:
    random = np.random.default_rng(20261009)
    return random.integers(0, 65536, size=(41, 37, 3), dtype=np.uint16)


@pytest.mark.parametrize("mapping", [case[1] for case in OUTPUT_CASES] + [COMBINED_OUTPUT, {}])
def test_gamma_one_gives_identical_bytes_and_identical_cache_keys(mapping):
    with_gamma = {**mapping, "curve_gamma": {"master": 1, "red": 1.0, "green": 1, "blue": 1}}
    image = _image()

    assert np.array_equal(
        OutputRenderer().apply(image, OutputSettings.from_mapping(with_gamma)),
        OutputRenderer().apply(image, OutputSettings.from_mapping(mapping)),
    )
    assert OutputKey.from_payload(None, {"output": with_gamma}, apply_output=True) == (
        OutputKey.from_payload(None, {"output": mapping}, apply_output=True)
    )


def test_gamma_changes_the_curve_and_the_cache_key():
    plain = OutputSettings.from_mapping({})
    darker = OutputSettings.from_mapping({"curve_gamma": {"master": 2}})

    assert not np.array_equal(
        OutputRenderer().apply(SOURCE, darker), OutputRenderer().apply(SOURCE, plain)
    )
    assert OutputKey.from_payload(None, {"output": {"curve_gamma": {"master": 2}}}, apply_output=True) != (
        OutputKey.from_payload(None, {"output": {}}, apply_output=True)
    )


@pytest.mark.parametrize("gamma", [0.45, 0.7, 1.6, 3.0])
def test_identity_curve_with_gamma_is_n_to_the_one_over_gamma(gamma):
    x = np.linspace(0.0, 1.0, 257, dtype=np.float32)
    values = apply_curve_gamma(x.copy(), x, ((0.0, 0.0), (1.0, 1.0)), gamma)

    assert values == pytest.approx(np.power(x.astype(np.float64), 1.0 / gamma), abs=1e-6)
    # The triangle input maps to middle grey.
    middle = np.float32(midpoint_input(((0.0, 0.0), (1.0, 1.0)), gamma))
    assert apply_curve_gamma(np.asarray([middle]), np.asarray([middle]), ((0.0, 0.0), (1.0, 1.0)), gamma)[0] == pytest.approx(0.5, abs=1e-6)


def test_gamma_bump_is_zero_at_and_outside_the_black_and_white_points():
    points = ((0.2, 0.0), (0.8, 1.0))
    x = np.asarray([0.0, 0.1, 0.2, 0.8, 0.9, 1.0], dtype=np.float64)
    spline = evaluate_curve_python(x.astype(np.float32), points)

    assert np.array_equal(apply_curve_gamma(spline, x, points, 2.0), np.clip(spline, 0, 1))


def test_gamma_result_is_clamped_like_nikon():
    points = ((0.0, 0.0), (0.3, 0.95), (1.0, 1.0))
    x = np.linspace(0.0, 1.0, 1001, dtype=np.float32)
    values = apply_curve_gamma(evaluate_curve_python(x, points), x, points, 0.45)

    assert float(values.max()) <= 1.0
    assert float(values.min()) >= 0.0


def test_gamma_stays_between_the_output_black_and_white_points():
    # Nikon Scan clamps the curve value after the gamma and then applies the
    # output range (NikonScan4.ds MakeLut 0x10112d5f to 0x10112db5). User
    # report, 2026-11-13: with the grey triangle moved, a lowered output
    # white point crushed the shadows, and a raised output black point
    # clipped the highlights.
    x = np.linspace(0.0, 1.0, 257)
    lowered = ((0.0, 0.0), (1.0, 0.5))
    raised = ((0.0, 0.6), (1.0, 1.0))
    flat = ((0.0, 0.4), (1.0, 0.4))

    def tone(points, gamma):
        return apply_curve_gamma(evaluate_curve_python(x.astype(np.float32), points), x, points, gamma)

    assert tone(lowered, 0.5) == pytest.approx(0.5 * x ** 2, abs=1e-6)
    assert tone(raised, 2.0) == pytest.approx(0.6 + 0.4 * np.sqrt(x), abs=1e-6)
    assert tone(flat, 2.0) == pytest.approx(np.full_like(x, 0.4), abs=1e-6)


def test_midpoint_position_follows_the_black_and_white_points():
    assert midpoint_input(((0.0, 0.0), (1.0, 1.0)), 1.0) == 0.5
    assert midpoint_input(((0.2, 0.0), (1.0, 1.0)), 1.0) == pytest.approx(0.6)
    assert midpoint_input(((0.2, 0.0), (0.8, 1.0)), 2.0) == pytest.approx(0.35)
    assert midpoint_input(((0.1, 0.0), (0.5, 0.3), (0.9, 1.0)), 1.0) == pytest.approx(0.5)


def test_midpoint_drag_sets_gamma_and_respects_nikons_limits():
    points = ((0.2, 0.0), (0.8, 1.0))

    assert gamma_for_midpoint(points, 0.2 + 0.6 * 0.25) == pytest.approx(2.0)
    assert gamma_for_midpoint(points, midpoint_input(points, 1.7)) == pytest.approx(1.7)
    assert gamma_for_midpoint(points, 0.79) == 0.45
    assert gamma_for_midpoint(points, 0.0) == 3.0


def test_saved_edit_without_gamma_reads_as_gamma_one():
    assert OutputSettings.from_mapping({}).curve_gamma == (1.0, 1.0, 1.0, 1.0)
    assert OutputSettings.from_mapping({"curve_gamma": {"red": 2}}).curve_gamma == (1.0, 2.0, 1.0, 1.0)


@pytest.fixture(scope="module")
def page():
    sources = [STATIC / "curve-editor.js", STATIC / "features" / "edit-pixels.js"]
    with running_browser() as browser_page:
        browser_page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        browser_page.evaluate(
            "globalThis.M = NkcolorEditPixelsFeature.createPixelMath({"
            "evaluate: NkcolorCurveEditor.evaluateCurve, curveIsIdentity: () => false,"
            " hueCurveIsIdentity: () => true})"
        )
        yield browser_page


@needs_chrome
@pytest.mark.parametrize("points", [UNIT, SHIFTED, [[0.1, 0.05], [0.45, 0.6], [0.9, 0.95]], [[0, 0.6], [1, 1]], [[0.2, 0], [0.8, 0.5]], [[0, 0.4], [1, 0.4]]])
@pytest.mark.parametrize("gamma", [1.0, 0.45, 1.8, 3.0])
def test_browser_tone_curve_gamma_matches_the_server(page, points, gamma):
    xs = np.linspace(0.0, 1.0, 129)
    browser = page.evaluate(f"{json.dumps(xs.tolist())}.map(x => M.toneCurveValue({json.dumps(points)}, {gamma}, x))")
    curve = tuple(tuple(point) for point in points)
    spline = evaluate_curve_python(xs.astype(np.float32), curve)
    server = apply_curve_gamma(spline, xs, curve, gamma)

    assert browser == pytest.approx(np.asarray(server, dtype=np.float64).tolist(), abs=2e-6)


@needs_chrome
def test_browser_midpoint_position_and_drag_match_the_server(page):
    cases = [(SHIFTED, 1.0), (SHIFTED, 2.2), ([[0.0, 0.0], [0.7, 1.0]], 0.6)]
    browser = page.evaluate(
        f"{json.dumps(cases)}.map(([points, gamma]) => [M.toneMidpointInput(points, gamma),"
        " M.toneGammaForMidpoint(points, M.toneMidpointInput(points, gamma))])"
    )
    for (points, gamma), (position, recovered) in zip(cases, browser):
        curve = tuple(tuple(point) for point in points)
        assert position == pytest.approx(midpoint_input(curve, gamma), abs=1e-12)
        assert recovered == pytest.approx(gamma_for_midpoint(curve, position), abs=1e-12)
    limits = page.evaluate(f"[M.toneGammaForMidpoint({json.dumps(SHIFTED)}, 0.79), M.toneGammaForMidpoint({json.dumps(SHIFTED)}, 0)]")
    assert limits == [0.45, 3]


@needs_chrome
def test_browser_gamma_one_luts_equal_luts_without_the_field(page):
    base = {
        "curves": {"master": [[0, 0], [0.4, 0.3], [1, 1]], "red": UNIT, "green": [[0, 0], [0.5, 0.6], [1, 1]], "blue": UNIT},
        "balance": [0.1, 0, -0.2], "temperature": 0.1, "contrast": 0.2, "brightness": -0.1,
    }
    with_gamma = {**base, "curve_gamma": {"master": 1, "red": 1, "green": 1, "blue": 1}}
    changed = {**base, "curve_gamma": {"master": 1.5, "red": 1, "green": 1, "blue": 1}}
    result = page.evaluate(
        f"[{json.dumps(base)}, {json.dumps(with_gamma)}, {json.dumps(changed)}]"
        ".map(output => M.outputLuts(output).map(lut => Array.from(lut)))"
    )
    assert result[0] == result[1]
    assert result[0] != result[2]
