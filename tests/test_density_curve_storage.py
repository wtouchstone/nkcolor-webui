"""Pre-calibration curves saved in density above film base (user direction,
2026-11-18: "i uncrop an image and the holder is included and all of a
sudden the color changes" ... "yes let's do density above base for curve
storage"). The browser rule matches the library's, and the app keeps a curve
at its densities when the bounds widen."""

from __future__ import annotations

import json

import pytest

from browser_harness import CHROME, running_browser
from nkcolor.density_curves import to_density, to_unit

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

CASES = [
    ([[0.0, 0.0], [0.3, 0.22], [0.6, 0.58], [1.0, 1.0]], (-0.04, 2.2), (-0.10, 3.4)),
    ([[0.5, 0.4], [1.5, 1.6]], (0.0, 2.0), (0.0, 2.0)),
    ([[0.0, 0.1], [0.2, 0.15], [0.9, 1.4], [2.1, 2.0]], (-0.2, 2.5), (0.1, 1.8)),
    # End points moved inward along the top and the bottom (2026-11-25)
    ([[-0.04, -0.04], [1.752, 2.2]], (-0.04, 2.2), (-0.04, 2.2)),
    ([[0.408, -0.04], [2.2, 2.2]], (-0.04, 2.2), (-0.04, 2.2)),
]


def test_the_browser_rule_matches_the_library():
    expected = [[list(p) for p in to_unit(curve, *bounds)] for curve, bounds, _wide in CASES]
    expected_density = [[list(p) for p in to_density(curve, *wide)] for curve, _b, wide in CASES]
    with running_browser() as page:
        result = page.evaluate(
            "(()=>{const D=NkcolorDensityCurves;const cases=%s;"
            "return {unit:cases.map(([c,b])=>D.toUnit(c,b[0],b[1])),"
            "density:cases.map(([c,_b,w])=>D.toDensity(c,w[0],w[1]))}})()" % json.dumps(CASES)
        )
    for got, want in zip(result["unit"], expected):
        assert [v for p in got for v in p] == pytest.approx([v for p in want for v in p], abs=1e-9)
    for got, want in zip(result["density"], expected_density):
        assert [v for p in got for v in p] == pytest.approx([v for p in want for v in p], abs=1e-9)


def test_wider_bounds_keep_the_saved_curve_at_its_densities():
    with running_browser() as page:
        result = page.evaluate(
            """
            (()=>{
              const narrow=[[-0.04,2.2],[-0.04,2.2],[-0.04,2.2]],wide=[[-0.1,3.4],[-0.1,3.4],[-0.1,3.4]];
              state.curves={red:[[0,0],[0.3,0.22],[0.6,0.58],[1,1]],green:[[0,0],[1,1]],blue:[[0,0],[1,1]]};
              delete state.density_curves;
              densityBoundsChanged(narrow);
              const migrated=JSON.parse(JSON.stringify(state.density_curves));
              densityBoundsChanged(wide);
              return {migrated,after:state.density_curves,curves:state.curves};
            })()
            """
        )
    # A roll saved before the change is read over the first bounds known
    assert result["migrated"]["red"][1] == pytest.approx([-0.04 + 0.3 * 2.24, -0.04 + 0.22 * 2.24])
    # New bounds change the 0 to 1 curves only; the saved curves stay
    assert result["after"] == result["migrated"]
    for name in ("red", "green", "blue"):
        want = [v for p in to_unit(result["migrated"][name], -0.1, 3.4) for v in p]
        assert [v for p in result["curves"][name] for v in p] == pytest.approx(want, abs=1e-9)


def test_a_white_point_moved_left_comes_back_as_one_point():
    """User report, 2026-11-25: the white point dragged left along the top of
    the pre-calibration curves looked right during the drag and spawned an
    extra point after the release. The release saves the curve in density
    and the curve editor reads it back."""
    with running_browser() as page:
        result = page.evaluate(
            """
            (()=>{
              const D=NkcolorDensityCurves,b=[-0.04,2.2];
              const white=[[0,0],[0.8,1]],black=[[0.2,0],[1,1]];
              const back=c=>D.toUnit(D.toDensity(c,b[0],b[1]),b[0],b[1]);
              return {white:back(white),black:back(black)};
            })()
            """
        )
    assert [v for p in result["white"] for v in p] == pytest.approx([0, 0, 0.8, 1], abs=1e-9)
    assert [v for p in result["black"] for v in p] == pytest.approx([0.2, 0, 1, 1], abs=1e-9)
