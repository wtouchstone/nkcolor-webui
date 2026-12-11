"""The browser crop calculation must equal the server calculation.

The crop tool repeats `nkcolor_webui.app.geometry_metadata` in the browser so
the image and its overlay move in the same frame. These checks compare the two
implementations over a grid of geometries.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser

from nkcolor_webui.app import geometry_metadata, recovery_raw_bounds


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "crop-geometry.js"

DETECTED = (0.081, 0.114, 0.928, 0.877)
SHAPE = (3944, 5784)

CASES = [
    {},
    {"rotation": 0.05},
    {"rotation": -0.05},
    {"rotation": 1.75},
    {"rotation": -3.5},
    {"rotation": 45.0},
    {"rotation": -45.0},
    {"quarter_turns": 1},
    {"quarter_turns": 2, "rotation": 2.25},
    {"quarter_turns": 3, "rotation": -1.0},
    {"flip_horizontal": True},
    {"flip_vertical": True, "rotation": 4.0},
    {"flip_horizontal": True, "flip_vertical": True, "quarter_turns": 1, "rotation": -2.0},
    {"autocrop": False, "crop": [0.1, 0.2, 0.7, 0.9], "crop_modified": True},
    {"autocrop": False, "crop": [0.1, 0.2, 0.7, 0.9], "crop_modified": True, "rotation": 6.0},
    {"autocrop": True, "crop": [0.3, 0.3, 0.6, 0.6], "crop_modified": True, "rotation": -6.0},
    {"autocrop_buffer": 24.0},
    {"autocrop_buffer": 24.0, "rotation": 3.0, "quarter_turns": 3},
    {"autocrop_buffer": 1000.0},
    {"debug_crop": True, "rotation": 0.5},
    {"quarter_turns": 2, "autocrop": False, "crop": [0.0037335723, 0.0335787595, 0.9885005974, 0.9372676454], "crop_modified": True},
]


def _geometry(overrides):
    return {
        "quarter_turns": 0,
        "flip_horizontal": False,
        "flip_vertical": False,
        "rotation": 0.0,
        "crop": [0.0, 0.0, 1.0, 1.0],
        "crop_modified": False,
        "autocrop": True,
        "autocrop_buffer": 0.0,
        "debug_crop": False,
        **overrides,
    }


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-crop-geometry-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        yield page


def _browser_result(browser, geometry):
    return browser.evaluate(
        "globalThis.NkcolorCropGeometry.geometryMetadata("
        f"{json.dumps(geometry)},{json.dumps(list(DETECTED))},{json.dumps(list(SHAPE))})"
    )


def _flat(value):
    if isinstance(value, bool):
        return [value]
    if isinstance(value, (list, tuple)):
        result = []
        for item in value:
            result.extend(_flat(item))
        return result
    return [float(value)]


@pytest.mark.parametrize("overrides", CASES, ids=range(len(CASES)))
def test_browser_crop_geometry_equals_the_server_result(browser, overrides):
    geometry = _geometry(overrides)
    expected = geometry_metadata(geometry, DETECTED, SHAPE)
    actual = _browser_result(browser, geometry)

    assert set(expected) <= set(actual)
    for key, value in expected.items():
        assert _flat(actual[key]) == pytest.approx(_flat(value), abs=1e-9), key


def test_browser_result_carries_the_source_of_its_own_calculation(browser):
    actual = _browser_result(browser, _geometry({"rotation": 1.0}))

    assert actual["detected_raw"] == pytest.approx(list(DETECTED))
    assert actual["source_shape"] == list(SHAPE)


def test_server_result_carries_the_source_of_the_browser_calculation():
    result = geometry_metadata(_geometry({}), DETECTED, SHAPE)

    assert result["detected_raw"] == pytest.approx(list(DETECTED))
    assert result["source_shape"] == list(SHAPE)


@pytest.mark.parametrize("overrides", CASES, ids=range(len(CASES)))
def test_browser_recovery_raw_bounds_equals_server(browser, overrides):
    geometry = _geometry(overrides)
    expected = list(recovery_raw_bounds(geometry, DETECTED, SHAPE))
    actual = browser.evaluate(
        "(() => {"
        f"const g = {json.dumps(geometry)};"
        f"const meta = globalThis.NkcolorCropGeometry.geometryMetadata(g, {json.dumps(list(DETECTED))}, {json.dumps(list(SHAPE))});"
        "return globalThis.NkcolorCropGeometry.recoveryRawBounds(g, meta);"
        "})()"
    )
    assert actual == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize("rotation", [2.0, 5.0, 20.0, -20.0, 45.0])
def test_the_auto_crop_stays_inside_the_manual_crop_area(rotation):
    """Crop fuzzing, 2026-12-06: on Berlin frame 001 (detected frame against
    the bottom edge) the auto crop reached 0.5 px past the manual crop area
    at 2 degrees and 8.5 px at 20. The first drag cut those pixels off."""
    detected = (0.0375, 0.0779, 0.9645, 0.9987)
    result = geometry_metadata(_geometry({"rotation": rotation}), detected, (986, 1489))
    safe, movement, real = result["safe_crop"], result["movement_crop"], result["real_crop"]

    for box in (safe, real):
        assert box[0] >= movement[0] - 1e-12 and box[1] >= movement[1] - 1e-12
        assert box[2] <= movement[2] + 1e-12 and box[3] <= movement[3] + 1e-12
