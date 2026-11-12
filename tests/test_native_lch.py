"""The LCH and HSL output edits run in Rust, byte for byte (port step 3).

User direction, 2026-11-11: port the shipping work code to Rust "with VERY
robust tests to ensure parity". ``output_edit.lch.apply_lch_edits`` (with
``hsl.hsl_mix`` and ``apply_hue_curve``) runs in ``nkcolor.native_pixels``.
The Rust code copies NumPy's own float32 sine and cosine, and calls the C
library for every other function, as NumPy does. The hue step's matrix
products now add left to right with a written-out inverse matrix, so the
reference does not depend on the BLAS or LAPACK of one NumPy build.

These tests compare the native edit with the Python reference over random
settings, each control alone, extremes, odd sizes and a real picture. Run
them under the workspace interpreter (NumPy 1.24) and the shipped build
interpreter (NumPy 2.2).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from nkcolor import native_core, native_pixels
from nkcolor_webui.output_edit import lch
from nkcolor_webui.output_edit.hsl import HSL_COLORS
from nkcolor_webui.output_edit.settings import OutputSettings

REPO = Path(__file__).resolve().parents[2]
PICTURE = (REPO / "images/verification/ls8000/LS-8000 Verification"
           / "Frame 2 - Nikon Scan CMS Off Reference 1.tiff")


@pytest.fixture(scope="module")
def native():
    result = native_core.get_native_core(native_pixels.LCH)
    if result is None:
        pytest.skip("the test run selects the Python references")
    return result


def check(image: np.ndarray, payload: dict) -> None:
    settings = OutputSettings.from_mapping(payload)
    actual = lch.apply_lch_edits(image, settings)
    with native_core.python_reference_for_tests():
        expected = lch.apply_lch_edits(image, settings)
    assert actual.dtype == np.uint16 and actual.shape == image.shape
    np.testing.assert_array_equal(actual, expected, err_msg=repr(payload))


def random_payload(generator) -> dict:
    def value():
        return float(generator.choice([0.0, generator.uniform(-1, 1), -1.0, 1.0]))

    def curve():
        count = int(generator.integers(0, 4))
        xs = np.concatenate([[0.0], np.sort(generator.uniform(0.02, 0.98, count)), [1.0]])
        ys = np.sort(generator.uniform(0.0, 1.0, count + 2))
        return [[float(x), float(y)] for x, y in zip(xs, ys)]

    payload = {
        "luminance": value(), "saturation": value(), "vibrance": value(), "hue": value(),
        "lch": {"lightness": curve(), "chroma": curve()},
    }
    if generator.random() < 0.6:
        payload["hsl"] = {
            name: [float(v) for v in generator.uniform(-1, 1, 3)]
            for name in HSL_COLORS if generator.random() < 0.5
        }
    if generator.random() < 0.5:
        count = int(generator.integers(1, 4))
        points = sorted(
            [float(generator.uniform(0, 1)), float(generator.uniform(-1, 1)), float(generator.uniform(0.01, 0.5))]
            for _ in range(count)
        )
        payload["lch"]["hue"] = points
    if generator.random() < 0.4:
        payload["lch"]["hue_offset"] = float(generator.uniform(-1, 1))
    return payload


def pixels(generator, shape) -> np.ndarray:
    image = generator.integers(0, 65536, shape + (3,), dtype=np.uint16)
    flat = image.reshape(-1, 3)
    count = len(flat)
    flat[: count // 8] = flat[: count // 8, :1]  # greys
    flat[count // 8: count // 6] = generator.choice([0, 1, 32767, 32768, 65534, 65535], (count // 6 - count // 8, 3))
    return image


@pytest.mark.parametrize("seed", range(40))
def test_random_settings_match_reference(native, seed):
    generator = np.random.default_rng(seed)
    image = pixels(generator, (64, 97))
    check(image, random_payload(generator))


@pytest.mark.parametrize("payload", [
    {"luminance": 0.4}, {"luminance": -1.0}, {"saturation": 1.0}, {"saturation": -1.0},
    {"vibrance": 1.0}, {"vibrance": -0.7}, {"hue": 1.0}, {"hue": -0.25},
    {"lch": {"lightness": [[0, 0.2], [1, 0.8]]}},
    {"lch": {"chroma": [[0, 0], [0.2, 0.5], [1, 1]]}},
    {"lch": {"hue": [[0.25, 0.5, 0.1]]}},
    {"lch": {"hue_offset": 0.5}},
    {"hsl": {"red": [1.0, 0.0, 0.0]}}, {"hsl": {"blue": [0.0, -1.0, 0.0]}},
    {"hsl": {"green": [0.0, 0.0, 1.0]}}, {"hsl": {"magenta": [-1.0, 1.0, -1.0]}},
])
def test_each_control_matches_reference(native, payload):
    check(pixels(np.random.default_rng(1), (128, 128)), payload)


@pytest.mark.parametrize("shape", [(1, 1), (1, 7), (7, 1), (3, 5), (257, 3)])
def test_odd_sizes_match_reference(native, shape):
    generator = np.random.default_rng(sum(shape))
    check(pixels(generator, shape), random_payload(generator))


def test_every_eight_bit_colour_level(native):
    """All 16-bit values of 8-bit levels on each channel, with all edits on."""
    levels = (np.arange(256, dtype=np.uint16) * 257)
    grid = np.stack(np.meshgrid(levels, levels[::5], levels[::5], indexing="ij"), axis=-1)
    image = np.ascontiguousarray(grid.reshape(256, -1, 3))
    check(image, {
        "luminance": 0.1, "saturation": 0.3, "vibrance": -0.4, "hue": 0.05,
        "hsl": {name: [0.3, -0.2, 0.4] for name in HSL_COLORS},
        "lch": {"lightness": [[0, 0], [0.4, 0.5], [1, 1]], "chroma": [[0, 0], [0.5, 0.7], [1, 1]],
                "hue": [[0.1, 0.3, 0.2], [0.7, -0.4, 0.1]], "hue_offset": 0.1},
    })


def test_real_picture_matches_reference(native):
    if not PICTURE.exists():
        pytest.skip("the picture is not present")
    import tifffile

    image = np.ascontiguousarray(tifffile.imread(PICTURE)[400:800, 600:1200, :3]).astype(np.uint16)
    generator = np.random.default_rng(77)
    for _ in range(4):
        check(image, random_payload(generator))


def test_written_out_matrices():
    """The written-out inverse and white match what NumPy computes."""
    product = lch._XYZ_TO_RGB @ lch._RGB_TO_XYZ
    np.testing.assert_allclose(product, np.eye(3), atol=1e-14)
    np.testing.assert_allclose(lch._XYZ_TO_RGB, np.linalg.inv(lch._RGB_TO_XYZ), rtol=1e-15, atol=0)
    matrix = lch._RGB_TO_XYZ
    for row in range(3):
        assert lch._WHITE[row] == (matrix[row, 0] + matrix[row, 1]) + matrix[row, 2]


def test_matrix_sums_add_left_to_right():
    values = np.random.default_rng(3).random((1000, 3))
    actual = lch._matrix(values, lch._RGB_TO_XYZ)
    m = lch._RGB_TO_XYZ
    for row in range(3):
        expected = values[:, 0] * m[row, 0] + values[:, 1] * m[row, 1] + values[:, 2] * m[row, 2]
        np.testing.assert_array_equal(actual[:, row], expected)
