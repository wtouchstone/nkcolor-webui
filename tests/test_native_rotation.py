"""The fine rotation runs in Rust, byte for byte (port step 3, 2026-11-11).

User direction, 2026-11-11: port the shipping work code to Rust "with VERY
robust tests to ensure parity". ``app.apply_geometry`` turns the picture by
bilinear sampling. Its Python reference is ``app._rotate_bilinear_python``.
Its float type used to come from NumPy's promotion rules (float32 under
NumPy 1.24, float64 under NumPy 2, the shipped build); the reference now
says float64, so it gives the shipped result under both. These tests check
the native rotation against the reference over angles, sizes, both pixel
types, 3 and 4 channels, quarter turns and flips (views with negative
strides), and through ``apply_geometry``. Under NumPy 2 they also check
that the reference equals the code that shipped before the change.
"""

from __future__ import annotations

import numpy as np
import pytest

from nkcolor import native_core, native_pixels
from nkcolor_webui.app import _rotate_bilinear_python, apply_geometry

ANGLES = [0.0011, -0.0011, 0.37, -0.37, 1.0, -2.5, 7.25, 15.0, -33.3, 45.0, 89.9, -90.0, 135.0, 179.99]
SHAPES = [(2, 2), (2, 9), (9, 2), (17, 23), (64, 64), (101, 57), (240, 320)]


@pytest.fixture(scope="module")
def native():
    result = native_core.get_native_core(native_pixels.ROTATION)
    if result is None:
        pytest.skip("the test run selects the Python references")
    return result


def size_for(angle: float, shape):
    radians = np.deg2rad(angle)
    cosine, sine = float(np.cos(radians)), float(np.sin(radians))
    height, width = shape
    output_width = int(np.ceil(abs(width * cosine) + abs(height * sine)))
    output_height = int(np.ceil(abs(width * sine) + abs(height * cosine)))
    return cosine, sine, output_height, output_width


def shipped_rotation(result, angle):
    """The rotation as it shipped before 2026-11-11 (``apply_geometry``)."""
    height, width = result.shape[:2]
    radians = np.deg2rad(angle)
    cosine, sine = np.cos(radians), np.sin(radians)
    output_width = int(np.ceil(abs(width * cosine) + abs(height * sine)))
    output_height = int(np.ceil(abs(width * sine) + abs(height * cosine)))
    source_cx, source_cy = (width - 1) / 2.0, (height - 1) / 2.0
    output_cx, output_cy = (output_width - 1) / 2.0, (output_height - 1) / 2.0
    rotated = np.zeros((output_height, output_width, result.shape[2]), dtype=result.dtype)
    x_axis = np.arange(output_width, dtype=np.float32)[None, :]
    tile_rows = max(1, 1_000_000 // max(1, output_width))
    for row in range(0, output_height, tile_rows):
        stop = min(output_height, row + tile_rows)
        y_axis = np.arange(row, stop, dtype=np.float32)[:, None]
        source_x = cosine * (x_axis - output_cx) + sine * (y_axis - output_cy) + source_cx
        source_y = -sine * (x_axis - output_cx) + cosine * (y_axis - output_cy) + source_cy
        x0 = np.floor(source_x).astype(np.int32)
        y0 = np.floor(source_y).astype(np.int32)
        x1, y1 = x0 + 1, y0 + 1
        valid = (x0 >= 0) & (y0 >= 0) & (x1 < width) & (y1 < height)
        x0c, x1c = np.clip(x0, 0, width - 1), np.clip(x1, 0, width - 1)
        y0c, y1c = np.clip(y0, 0, height - 1), np.clip(y1, 0, height - 1)
        fx, fy = source_x - x0, source_y - y0
        mixed = (
            result[y0c, x0c] * ((1 - fx) * (1 - fy))[..., None]
            + result[y0c, x1c] * (fx * (1 - fy))[..., None]
            + result[y1c, x0c] * ((1 - fx) * fy)[..., None]
            + result[y1c, x1c] * (fx * fy)[..., None]
        )
        block = rotated[row:stop]
        block[valid] = np.rint(mixed[valid]).astype(result.dtype)
    return rotated


def images(seed: int):
    generator = np.random.default_rng(seed)
    for shape in SHAPES:
        yield generator.integers(0, 65536, shape + (3,), dtype=np.uint16)
        yield generator.integers(0, 256, shape + (3,), dtype=np.uint8)
    yield np.full((50, 70, 3), 65535, np.uint16)
    yield generator.integers(0, 65536, (40, 30, 4), dtype=np.uint16)


@pytest.mark.parametrize("seed", range(3))
def test_rotation_matches_reference(native, seed):
    for image in images(seed):
        for angle in ANGLES:
            cosine, sine, height, width = size_for(angle, image.shape[:2])
            expected = _rotate_bilinear_python(image, cosine, sine, height, width)
            actual = native_pixels.rotate_bilinear(native, image, cosine, sine, height, width)
            assert actual.dtype == image.dtype
            np.testing.assert_array_equal(actual, expected)


def test_rotation_reads_views(native):
    """Quarter turns, flips and a 3-channel view of a 4-channel image."""
    generator = np.random.default_rng(9)
    base = generator.integers(0, 65536, (61, 47, 4), dtype=np.uint16)
    views = [
        base[..., :3], np.rot90(base[..., :3], 1), np.rot90(base[..., :3], 2),
        np.rot90(base[..., :3], 3), np.fliplr(base[..., :3]), np.flipud(base[..., :3]),
        np.fliplr(np.rot90(base[..., :3], 1)), base[::2, ::3, :3],
    ]
    for view in views:
        for angle in (3.3, -41.0):
            cosine, sine, height, width = size_for(angle, view.shape[:2])
            expected = _rotate_bilinear_python(np.ascontiguousarray(view), cosine, sine, height, width)
            actual = native_pixels.rotate_bilinear(native, view, cosine, sine, height, width)
            np.testing.assert_array_equal(actual, expected)


@pytest.mark.parametrize("geometry", [
    {"rotation": 4.5, "autocrop": False, "debug_crop": True},
    {"rotation": -12.0, "autocrop": True, "crop": [0, 0, 1, 1]},
    {"rotation": 1.25, "quarter_turns": 1, "flip_horizontal": True, "autocrop": False,
     "crop": [0.1, 0.05, 0.8, 0.9]},
    {"rotation": -0.5, "quarter_turns": 3, "flip_vertical": True, "autocrop": True},
    {"rotation": 0.0005, "autocrop": False, "debug_crop": True},
])
def test_apply_geometry_matches_reference(native, geometry):
    image = np.random.default_rng(4).integers(0, 65536, (300, 410, 3), dtype=np.uint16)
    detected = (0.05, 0.08, 0.93, 0.95)
    actual, metadata = apply_geometry(image, geometry, detected, image.shape)
    with native_core.python_reference_for_tests():
        expected, expected_metadata = apply_geometry(image, geometry, detected, image.shape)
    np.testing.assert_array_equal(actual, expected)
    assert metadata == expected_metadata


@pytest.mark.skipif(int(np.__version__.split(".")[0]) < 2, reason="the shipped build runs NumPy 2")
def test_reference_equals_the_shipped_rotation():
    for image in images(5):
        for angle in ANGLES:
            cosine, sine, height, width = size_for(angle, image.shape[:2])
            expected = shipped_rotation(image, angle)
            np.testing.assert_array_equal(
                _rotate_bilinear_python(image, cosine, sine, height, width), expected
            )
