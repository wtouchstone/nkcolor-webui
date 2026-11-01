import json

import numpy as np
import pytest

from nkcolor_webui.app import (
    apply_geometry,
    displayed_point_to_raw,
    geometry_metadata,
    recovery_raw_bounds,
)
from nkcolor_webui.autocrop import CropRecord, detect, inset_bounds, rotation_safe_bounds


def test_detects_dark_film_inside_bright_scanner_bed():
    image = np.full((700, 1000, 3), 65535, dtype=np.uint16)
    image[90:620, 80:920] = (9000, 12000, 15000)

    result = detect(image)

    assert result.confidence >= 0.5
    assert np.allclose(result.bounds, (0.08, 90 / 700, 0.92, 620 / 700), atol=0.03)


def test_crop_record_keeps_bounds_and_image_identity(tmp_path):
    image = np.full((100, 160, 3), 65535, dtype=np.uint16)
    image[10:90, 20:140] = 8000
    capture = tmp_path / "frame-0001"
    capture.mkdir()
    store = CropRecord(tmp_path / "bounds")

    first = store.load_or_detect(capture, "abc123", image)
    second = store.load_or_detect(capture, "abc123", np.zeros_like(image))
    record = json.loads(store.path_for(capture, "abc123").read_text())

    assert second == first
    assert record["capture"] == str(capture.resolve())
    assert record["scan_sha256"] == "abc123"
    assert record["source_size"] == [160, 100]


def test_buffer_insets_each_detected_edge_in_full_scan_pixels():
    result = inset_bounds((0.1, 0.2, 0.9, 0.8), 20, (1000, 2000))
    assert np.allclose(result, (0.11, 0.22, 0.89, 0.78))


def test_rotation_safe_crop_stays_inside_rotated_detected_box():
    bounds = (0.08, 0.12, 0.92, 0.88)
    shape = (800, 1200)
    angle = 13.0
    safe = rotation_safe_bounds(bounds, angle, shape)
    radians = np.deg2rad(angle)
    cosine, sine = np.cos(radians), np.sin(radians)
    cx, cy = shape[1] / 2, shape[0] / 2

    for x, y in ((safe[0], safe[1]), (safe[2], safe[1]), (safe[2], safe[3]), (safe[0], safe[3])):
        px, py = x * shape[1] - cx, y * shape[0] - cy
        source_x = (cosine * px + sine * py + cx) / shape[1]
        source_y = (-sine * px + cosine * py + cy) / shape[0]
        assert bounds[0] - 1e-8 <= source_x <= bounds[2] + 1e-8
        assert bounds[1] - 1e-8 <= source_y <= bounds[3] + 1e-8


def test_rotated_render_has_no_pixels_outside_detected_crop():
    image = np.full((400, 600, 3), 255, dtype=np.uint8)
    result, metadata = apply_geometry(
        image,
        {"rotation": 12, "autocrop": True, "crop": [0, 0, 1, 1]},
        (0.1, 0.1, 0.9, 0.9),
        image.shape,
    )

    assert result.min() == 255
    assert result.shape[0] > 200
    assert result.shape[1] > 300
    assert metadata["real_crop"][0] >= 0
    assert metadata["real_crop"][2] <= 1


def test_geometry_flip_buttons_map_to_pixel_flips():
    image = np.arange(18, dtype=np.uint8).reshape(2, 3, 3)
    horizontal, _ = apply_geometry(
        image,
        {"flip_horizontal": True, "autocrop": False, "debug_crop": True},
        (0, 0, 1, 1),
        image.shape,
    )
    vertical, _ = apply_geometry(
        image,
        {"flip_vertical": True, "autocrop": False, "debug_crop": True},
        (0, 0, 1, 1),
        image.shape,
    )

    assert np.array_equal(horizontal, np.fliplr(image))
    assert np.array_equal(vertical, np.flipud(image))


def test_debug_rotation_expands_canvas_and_keeps_all_source_pixels():
    image = np.full((80, 120, 3), 255, dtype=np.uint8)
    result, metadata = apply_geometry(
        image,
        {"rotation": 15, "autocrop": False, "debug_crop": True},
        (0, 0, 1, 1),
        image.shape,
    )

    assert result.shape[0] > image.shape[0]
    assert result.shape[1] > image.shape[1]
    assert metadata["output_shape"] == result.shape[:2]
    assert all(0 <= coordinate <= 1 for point in metadata["detected_polygon"] for coordinate in point)


def test_detected_boundary_rotates_with_fine_rotation():
    metadata = geometry_metadata(
        {"rotation": 12, "autocrop": True},
        (0.1, 0.2, 0.9, 0.8),
        (800, 1200, 3),
    )

    polygon = metadata["detected_polygon"]
    assert polygon[0][1] != pytest.approx(polygon[1][1])
    assert polygon[1][0] != pytest.approx(polygon[2][0])


def test_manual_crop_ignores_a_stale_auto_crop_flag_and_uses_the_full_image():
    metadata = geometry_metadata(
        {
            "autocrop": True,
            "crop_modified": True,
            "crop": [0.02, 0.03, 0.98, 0.97],
        },
        (0.2, 0.2, 0.8, 0.8),
        (800, 1200, 3),
    )

    assert np.allclose(metadata["real_crop"], (0.02, 0.03, 0.98, 0.97))
    assert np.allclose(metadata["safe_crop"], (0.2, 0.2, 0.8, 0.8))
    assert np.allclose(metadata["movement_crop"], (0.0, 0.0, 1.0, 1.0))


def test_manual_crop_uses_full_image_boundary_when_detected_safety_is_disabled():
    metadata = geometry_metadata(
        {
            "autocrop": False,
            "crop_modified": True,
            "crop": [0.02, 0.03, 0.98, 0.97],
        },
        (0.2, 0.2, 0.8, 0.8),
        (800, 1200, 3),
    )

    assert metadata["real_crop"] == (0.02, 0.03, 0.98, 0.97)
    assert np.allclose(metadata["movement_crop"], (0.0, 0.0, 1.0, 1.0))


def test_rotated_manual_crop_stays_inside_its_selection_without_blank_pixels():
    image = np.full((400, 600, 3), 255, dtype=np.uint8)
    selected = (0.1, 0.1, 0.9, 0.9)

    result, metadata = apply_geometry(
        image,
        {
            "rotation": 15,
            "autocrop": False,
            "crop_modified": True,
            "crop": selected,
        },
        (0.25, 0.2, 0.75, 0.8),
        image.shape,
    )

    real = metadata["real_crop"]
    assert real[0] >= selected[0]
    assert real[1] >= selected[1]
    assert real[2] <= selected[2]
    assert real[3] <= selected[3]
    assert result.min() == 255


def test_recovery_crop_maps_back_through_a_quarter_turn():
    bounds = recovery_raw_bounds(
        {
            "quarter_turns": 1,
            "autocrop": False,
            "crop_modified": True,
            "crop": [0.1, 0.2, 0.5, 0.7],
        },
        (0.0, 0.0, 1.0, 1.0),
        (800, 1200, 3),
    )

    assert np.allclose(bounds, (0.3, 0.1, 0.8, 0.5))


def test_displayed_point_maps_through_crop_and_quarter_turn():
    cropped = displayed_point_to_raw(
        (0.5, 0.25),
        {
            "quarter_turns": 0,
            "autocrop": False,
            "crop_modified": True,
            "crop": [0.2, 0.1, 0.8, 0.9],
        },
        (0.0, 0.0, 1.0, 1.0),
        (800, 1200, 3),
    )
    turned = displayed_point_to_raw(
        (0.2, 0.3),
        {"quarter_turns": 1, "autocrop": False},
        (0.0, 0.0, 1.0, 1.0),
        (800, 1200, 3),
    )

    assert np.allclose(cropped, (0.5, 0.3))
    assert np.allclose(turned, (0.7, 0.2))


def test_failed_detection_uses_negpy_fallback_and_standard_frame_ratio():
    image = np.full((100, 160, 3), 32768, dtype=np.uint16)

    result = detect(image)

    assert result.confidence == 0.0
    assert result.bounds == (12 / 160, 5 / 100, 146 / 160, 94 / 100)
