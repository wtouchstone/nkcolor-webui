"""Regression: the hue control must behave like Nikon Scan's Hue tab.

Reported 2026-10-09: the hue control did not work. Its pixel hue axis ran the
opposite way to its rainbow background, and the background did not show what
a point does. Nikon's behaviour is in docs/research/32-nikon-hue-editor.md.
"""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from nkcolor_webui.output_edit import apply_hue_curve, hue_curve_shift

MODULE = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static" / "hue-curve.js"
NODE = shutil.which("node")
POINTS = [[0.3, 0.2, 0.3], [0.5, -0.1, 0.3], [0.95, 0.3, 0.1]]
PIXELS = [[0.2, 0.6, 0.2], [0.8, 0.2, 0.2], [0.5, 0.5, 0.5], [0.9, 0.8, 0.1], [0.1, 0.3, 0.9], [0.7, 0.2, 0.8]]

pytestmark = pytest.mark.skipif(NODE is None, reason="Node is required")


def run(expression):
    script = (
        f"require({json.dumps(str(MODULE))});"
        "const H = globalThis.NkcolorHueCurve;"
        f"process.stdout.write(JSON.stringify({expression}));"
    )
    return json.loads(subprocess.run([NODE, "-e", script], check=True, capture_output=True, text=True).stdout)


def test_browser_hue_curve_matches_the_server():
    xs = np.linspace(0.0, 1.0, 97, endpoint=False)
    browser = run(f"{json.dumps(xs.tolist())}.map(x => H.hueCurveShift({json.dumps(POINTS)}, x))")
    assert browser == pytest.approx(hue_curve_shift(xs, POINTS).tolist(), abs=1e-12)


def test_browser_hue_pixels_match_the_server():
    browser = run(f"{json.dumps(PIXELS)}.map(([r, g, b]) => H.applyHueCurve(r, g, b, {json.dumps(POINTS)}))")
    server = apply_hue_curve(np.asarray([PIXELS], np.float32), POINTS)[0]
    assert np.asarray(browser) == pytest.approx(server, abs=1e-5)


def test_raising_a_point_at_green_makes_green_cyan_and_the_background_agrees():
    green = run("H.rgbHueTurns(0.2, 0.6, 0.2)")
    up = run(f"H.applyHueCurve(0.2, 0.6, 0.2, [[{green}, 1 / 3, 0.3]])")
    down = run(f"H.applyHueCurve(0.2, 0.6, 0.2, [[{green}, -1 / 3, 0.3]])")
    assert up[2] > up[0] + 0.3  # toward cyan
    assert down[0] > down[2] + 0.3  # toward yellow
    # Background above the green column is cyan (blue up), below it is yellow.
    above = run(f"H.backgroundColor({green}, 1, 1)")
    below = run(f"H.backgroundColor({green}, -1, 1)")
    centre = run(f"H.backgroundColor({green}, 0, 1)")
    assert centre[1] == 192 and above[2] > centre[2] and below[0] > centre[0]


def test_browser_offset_matches_the_server():
    browser = run(f"{json.dumps(PIXELS)}.map(([r, g, b]) => H.applyHueCurve(r, g, b, {json.dumps(POINTS)}, 0.2))")
    server = apply_hue_curve(np.asarray([PIXELS], np.float32), POINTS, 0.2)[0]
    assert np.asarray(browser) == pytest.approx(server, abs=1e-5)
