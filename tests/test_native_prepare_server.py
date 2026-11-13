"""The automatic crop and the negative display stretch run in Rust, bit for bit.

User direction, 2026-11-11: port the shipping work code to Rust "with VERY
robust tests to ensure parity". Port step 5 moves the automatic crop
(``autocrop.detect``) and ``image_primitives.display_negative``. The crop
repeats OpenCV 4.12: each OpenCV routine it uses is compared with ``cv2``
alone (Gaussian blur, morphology, contours, minimum area rectangle, box
points, bounding box, convex polygon fill), then the whole detection is
compared with the Python reference on synthetic scans and real captures.

Run them under the workspace interpreter (NumPy 1.24) and the shipped build
interpreter (NumPy 2.2). ``NKCOLOR_FULL_PARITY=1`` runs the crop on every
capture in ``images/nikon-capture``.
"""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest
import tifffile

from nkcolor import native_core, native_prepare
from nkcolor.capture import CaptureBundle, to_nikon_exposures
from nkcolor_webui import autocrop
from nkcolor_webui.image_primitives import display_negative

REPO = Path(__file__).resolve().parents[2]
CAPTURES = REPO / "images/nikon-capture"


@pytest.fixture(scope="module")
def native():
    result = native_core.get_native_core(native_prepare.AUTOCROP)
    if result is None:
        pytest.skip("the test run selects the Python references")
    return result


def reference(function, *args, **kwargs):
    with native_core.python_reference_for_tests():
        return function(*args, **kwargs)


def bits(array) -> np.ndarray:
    array = np.ascontiguousarray(np.asarray(array))
    return array.view({1: np.uint8, 2: np.uint16, 4: np.uint32, 8: np.uint64}[array.dtype.itemsize])


def assert_same(actual, expected):
    actual, expected = np.asarray(actual), np.asarray(expected)
    assert actual.dtype == expected.dtype and actual.shape == expected.shape
    np.testing.assert_array_equal(bits(actual), bits(expected))


def test_steps_are_registered_exact():
    steps = native_core.native_steps()
    for name in ("autocrop", "display_negative", "test_chart"):
        assert steps[name].exact is True


# ---------------------------------------------------------------------------
# OpenCV routines alone


@pytest.mark.parametrize("seed", range(10))
def test_blur_matches_opencv(native, seed):
    generator = np.random.default_rng(seed)
    for _ in range(12):
        height, width = int(generator.integers(1, 70)), int(generator.integers(1, 70))
        size = int(generator.choice([3, 5, 7, 9]))
        image = generator.uniform(0.0, 2.0, (height, width)).astype(np.float32)
        if generator.random() < 0.3:
            image = (np.round(image * 40) / 40).astype(np.float32)
        expected = cv2.GaussianBlur(image, (size, size), 0)
        assert_same(native_prepare.autocrop_test_blur(native, image, size), expected)
    # A detection-size picture: the vector and scalar columns of every row.
    image = generator.uniform(0.0, 2.0, (1345, 1800 - seed)).astype(np.float32)
    for size in (3, 5, 7):
        assert_same(native_prepare.autocrop_test_blur(native, image, size), cv2.GaussianBlur(image, (size, size), 0))


@pytest.mark.parametrize("seed", range(8))
def test_morphology_matches_opencv(native, seed):
    generator = np.random.default_rng(100 + seed)
    for _ in range(25):
        height, width = int(generator.integers(1, 140)), int(generator.integers(1, 140))
        mask = ((generator.random((height, width)) < generator.uniform(0.05, 0.95)) * 255).astype(np.uint8)
        close, open_ = int(generator.choice([3, 5, 7, 9, 11, 15, 21])), int(generator.choice([3, 5, 7, 9]))
        expected = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (close, close)))
        expected = cv2.morphologyEx(expected, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (open_, open_)))
        assert_same(native_prepare.autocrop_test_morphology(native, mask, close, open_), expected)


def random_mask(generator, height, width):
    kind = int(generator.integers(0, 4))
    if kind == 0:
        return ((generator.random((height, width)) < generator.uniform(0.05, 0.95)) * 255).astype(np.uint8)
    if kind == 1:
        mask = np.zeros((height, width), np.uint8)
        for _ in range(int(generator.integers(1, 7))):
            x0, y0 = int(generator.integers(0, width)), int(generator.integers(0, height))
            mask[y0:y0 + int(generator.integers(1, 40)), x0:x0 + int(generator.integers(1, 40))] = 255
            mask[int(generator.integers(0, height)), int(generator.integers(0, width))] = 0
        return mask
    if kind == 2:
        mask = ((generator.random((height, width)) < 0.5) * 255).astype(np.uint8)
        return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    mask = np.full((height, width), 255, np.uint8)
    mask[generator.random((height, width)) < 0.02] = 0
    return mask


@pytest.mark.parametrize("seed", range(10))
def test_contours_match_opencv(native, seed):
    """Order, points, area, minimum area rectangle and box of every contour."""
    generator = np.random.default_rng(200 + seed)
    for _ in range(30):
        height, width = int(generator.integers(1, 120)), int(generator.integers(1, 120))
        mask = random_mask(generator, height, width)
        expected, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        actual = native_prepare.autocrop_test_contours(native, mask)
        assert len(actual) == len(expected)
        for (points, area, rect, box), contour in zip(actual, expected):
            np.testing.assert_array_equal(points, contour.reshape(-1, 2))
            assert area == cv2.contourArea(contour)
            r = cv2.minAreaRect(contour)
            assert_same(rect, np.array([r[0][0], r[0][1], r[1][0], r[1][1], r[2]], np.float32))
            assert_same(box, cv2.boxPoints(r))


@pytest.mark.parametrize("seed", range(10))
def test_min_area_rect_matches_opencv(native, seed):
    generator = np.random.default_rng(300 + seed)
    for trial in range(300):
        count = int(generator.integers(3, 40))
        points = generator.integers(0, int(generator.choice([20, 200, 1800])), (count, 2)).astype(np.int32)
        if trial % 3 == 0:
            # A rotated film frame: four noisy corners.
            centre = generator.uniform(100, 900, 2)
            angle = generator.uniform(-0.4, 0.4)
            half = generator.uniform(25, 400, 2)
            corners = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * half
            turn = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
            points = np.rint(corners @ turn.T + centre + generator.normal(0, 2, (4, 2))).astype(np.int32)
        try:
            r = cv2.minAreaRect(points)
        except cv2.error:
            continue
        rect, corners, bounds = native_prepare.autocrop_test_min_area_rect(native, points)
        assert_same(rect, np.array([r[0][0], r[0][1], r[1][0], r[1][1], r[2]], np.float32))
        box = cv2.boxPoints(r)
        assert_same(corners, box)
        assert bounds == tuple(cv2.boundingRect(box.astype(np.float32)))


@pytest.mark.parametrize("seed", range(10))
def test_convex_fill_matches_opencv(native, seed):
    generator = np.random.default_rng(400 + seed)
    for trial in range(300):
        height, width = int(generator.integers(1, 60)), int(generator.integers(1, 60))
        count = 4 if trial % 2 else int(generator.integers(1, 7))
        points = generator.integers(-15, 75, (count, 2)).astype(np.int32)
        if count >= 3:
            points = cv2.convexHull(points).reshape(-1, 2).astype(np.int32)
        expected = np.zeros((height, width), np.uint8)
        cv2.fillConvexPoly(expected, points, 1)
        assert_same(native_prepare.autocrop_test_fill(native, points, height, width), expected)


def test_float32_percentile_follows_numpy_2():
    """The reference's scalar float32 percentile (``_percentile32``) is
    NumPy 2.2's computation, which ships."""
    generator = np.random.default_rng(5)
    for size in (1, 2, 3, 7, 100, 1001, 54_321):
        values = generator.uniform(0, 2, size).astype(np.float32)
        values[::4] = values[0]
        for q in (0, 2.5, 50, 90, 99.5, 100):
            actual = autocrop._percentile32(values, q)
            if int(np.__version__.split(".")[0]) >= 2:
                assert actual == float(np.percentile(values, q))
            else:
                # NumPy 1 interpolates in float64: the two agree to a few
                # float32 steps of the values' range.
                assert abs(actual - float(np.percentile(values, q))) <= 1e-6 * 2.0


# ---------------------------------------------------------------------------
# Whole detection


def synthetic_scan(generator, shape, dtype=np.uint16, channels=3):
    """A negative frame inside a holder: a bright or dark surround, a rotated
    frame with a thin rebate, and a smooth picture with grain."""
    height, width = shape
    top = np.iinfo(dtype).max
    surround = generator.choice([0.98, 0.04, 0.5])
    image = np.full((height, width, 3), surround)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float64)
    angle = np.deg2rad(generator.uniform(-3.0, 3.0))
    cy, cx = height * generator.uniform(0.45, 0.55), width * generator.uniform(0.45, 0.55)
    half_h, half_w = height * generator.uniform(0.3, 0.45), width * generator.uniform(0.3, 0.47)
    u = (xx - cx) * np.cos(angle) + (yy - cy) * np.sin(angle)
    v = -(xx - cx) * np.sin(angle) + (yy - cy) * np.cos(angle)
    inside = (np.abs(u) < half_w) & (np.abs(v) < half_h)
    rebate = inside & ((np.abs(u) > half_w * 0.97) | (np.abs(v) > half_h * 0.96))
    picture = 0.25 + 0.2 * np.sin(xx / generator.uniform(20, 90)) * np.cos(yy / generator.uniform(20, 90))
    picture = picture[..., None] * generator.uniform(0.6, 1.2, 3)
    image[inside] = picture[inside]
    image[rebate] = generator.uniform(0.7, 0.9)
    image += generator.normal(0, generator.choice([0.002, 0.02]), image.shape)
    image = np.clip(image, 0, 1) * top
    result = np.rint(image).astype(dtype)
    if channels == 1:
        return np.ascontiguousarray(result[..., 1])
    if channels == 4:
        return np.concatenate([result, np.full((height, width, 1), top // 3, dtype)], axis=2)
    return result


def assert_same_detection(actual, expected):
    assert actual.bounds == expected.bounds
    assert actual.confidence == expected.confidence
    assert actual.angle == expected.angle
    assert all(isinstance(value, float) for value in actual.bounds)


@pytest.mark.parametrize("seed", range(24))
def test_detection_matches_reference_on_synthetic_scans(native, seed):
    generator = np.random.default_rng(500 + seed)
    shapes = [(900, 1350), (2400, 3600), (3700, 2500), (400, 300), (1800, 1800), (60, 90)]
    shape = shapes[seed % len(shapes)]
    dtype = np.uint8 if seed % 5 == 4 else np.uint16
    channels = [3, 3, 4, 1][seed % 4]
    image = synthetic_scan(generator, shape, dtype, channels)
    assert_same_detection(autocrop.detect(image), reference(autocrop.detect, image))


def test_detection_falls_back_the_same_way(native):
    """No candidate: a flat picture, a picture with no contrast, an image
    whose film fills the frame."""
    generator = np.random.default_rng(9)
    flat = np.full((600, 900, 3), 30_000, np.uint16)
    faint = (30_000 + generator.integers(0, 200, (600, 900, 3))).astype(np.uint16)
    bright = np.full((500, 700, 3), 65_000, np.uint16)
    bright[100:400, 100:600] = 20_000
    for image in (flat, faint, bright, faint[::-1, ::3]):
        assert_same_detection(autocrop.detect(image), reference(autocrop.detect, image))


def real_frames() -> list:
    frames = sorted(CAPTURES.rglob("*.tif*"))
    if os.environ.get("NKCOLOR_FULL_PARITY"):
        return frames
    picked, seen = [], set()
    for path in frames:
        if path.parent not in seen:
            seen.add(path.parent)
            picked.append(path)
    return picked[::2]


@pytest.mark.parametrize("path", real_frames(), ids=lambda path: path.stem[-28:])
def test_detection_matches_reference_on_real_captures(native, path):
    """The server's call: the whole scan at Nikon Scan's exposures."""
    bundle = CaptureBundle.load(path, verify=False)
    scan = bundle.manifest["scan"]
    source = np.asarray(tifffile.memmap(bundle.path(scan["file"]), mode="r"))
    image = to_nikon_exposures(np.asarray(source[..., :3]), bundle.manifest)
    assert_same_detection(autocrop.detect(image), reference(autocrop.detect, image))


def test_crop_record_keeps_the_native_detection(native, tmp_path):
    generator = np.random.default_rng(3)
    image = synthetic_scan(generator, (1200, 1800))
    record = autocrop.CropRecord(tmp_path / "nkcolor")
    detected = record.load_or_detect(tmp_path / "frame.tiff", "abc", image)
    assert_same_detection(detected, reference(autocrop.detect, image))
    assert record.load(tmp_path / "frame.tiff", "abc") == detected


# ---------------------------------------------------------------------------
# Negative display stretch


@pytest.mark.parametrize("seed", range(16))
def test_display_negative_matches_reference(native, seed):
    generator = np.random.default_rng(700 + seed)
    shape = [(1, 1), (3, 5), (64, 80), (311, 97), (420, 16384 // 8)][seed % 5]
    dtype = [np.uint16, np.uint8, np.float32, np.uint16][seed % 4]
    if dtype == np.float32:
        image = generator.uniform(0, 70_000, shape + (3,)).astype(np.float32)
    else:
        image = generator.integers(0, np.iinfo(dtype).max + 1, shape + (3,)).astype(dtype)
    if seed % 3 == 0:
        image = np.concatenate([image, image[..., :1]], axis=2)
    reference_pixels = None if seed % 2 else image[..., :3].reshape(-1, 3)[::3]
    for gamma in (1.0, 2.4, 0.7):
        actual = display_negative(image, display_gamma=gamma, reference=reference_pixels)
        expected = reference(display_negative, image, display_gamma=gamma, reference=reference_pixels)
        assert_same(actual, expected)
        assert actual.shape == image.shape[:2] + (3,)


def test_display_negative_of_strided_and_empty_references(native):
    generator = np.random.default_rng(1)
    strip = generator.integers(0, 65536, (200, 900, 3)).astype(np.uint16)
    film = np.concatenate([strip[:, 100:300], strip[:, 400:700]], axis=1)
    for source, measured in ((strip, film), (strip[::2, ::3], None), (strip, np.zeros((0, 3), np.uint16)),
                             (strip[:, ::-1], film[::-1])):
        assert_same(display_negative(source, display_gamma=2.4, reference=measured),
                    reference(display_negative, source, display_gamma=2.4, reference=measured))


@pytest.mark.parametrize("path", real_frames()[:4], ids=lambda path: path.stem[-28:])
def test_display_negative_of_real_meter_images(native, path):
    """``State.current_analysis_image``: the captured meter image."""
    from nkcolor.nikon.edit import NikonEditSession

    meter = NikonEditSession(path, verify=False).meter_pixels
    assert_same(display_negative(meter), reference(display_negative, meter))
