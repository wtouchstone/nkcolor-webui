"""Pure image geometry calculations and transforms for previews and exports."""

from __future__ import annotations

from typing import Dict

import numpy as np

from nkcolor import native_core, native_pixels
from ..autocrop import expanded_rotation_geometry, inset_bounds, rotate_bounds
from ..models import GeometryState


#: A Pre-calibration point reads the median of a square of 2 r + 1 editor
#: pixels; one pixel carries grain (grey dropper, 2026-11-23).
PRECAL_POINT_RADIUS = 2


def _intersection(first, second):
    result = (
        max(first[0], second[0]),
        max(first[1], second[1]),
        min(first[2], second[2]),
        min(first[3], second[3]),
    )
    return first if result[2] <= result[0] or result[3] <= result[1] else result


def _clamp_bounds(bounds):
    left, top, right, bottom = (float(value) for value in bounds)
    left, right = sorted((max(0.0, min(1.0, left)), max(0.0, min(1.0, right))))
    top, bottom = sorted((max(0.0, min(1.0, top)), max(0.0, min(1.0, bottom))))
    if right <= left or bottom <= top:
        return 0.0, 0.0, 1.0, 1.0
    return left, top, right, bottom


def geometry_metadata(data: Dict[str, object], detected_raw, full_raw_shape):
    data = GeometryState.from_mapping(data).to_mapping()
    quarter_turns = int(data.get("quarter_turns", 0)) % 4
    flip_horizontal = bool(data.get("flip_horizontal", False))
    flip_vertical = bool(data.get("flip_vertical", False))
    angle = float(data.get("rotation", 0.0))
    oriented_full_shape = full_raw_shape[:2] if quarter_turns % 2 == 0 else full_raw_shape[:2][::-1]
    detected = rotate_bounds(detected_raw, quarter_turns)
    if flip_horizontal:
        detected = (1.0 - detected[2], detected[1], 1.0 - detected[0], detected[3])
    if flip_vertical:
        detected = (detected[0], 1.0 - detected[3], detected[2], 1.0 - detected[1])
    buffer_pixels = max(0.0, float(data.get("autocrop_buffer", 0.0)))
    requested_auto = bool(data.get("autocrop", True))
    crop_modified = bool(data.get("crop_modified", False))
    # A manual rectangle owns the crop even if an older saved state still has
    # the Auto crop flag set.
    auto_enabled = requested_auto and not crop_modified
    auto_base = inset_bounds(detected, buffer_pixels, oriented_full_shape)
    detected_polygon, _detected_safe, output_shape = expanded_rotation_geometry(detected, angle, oriented_full_shape)
    _buffered_polygon, rotation_safe, _ = expanded_rotation_geometry(auto_base, angle, oriented_full_shape)
    _full_polygon, movement, _ = expanded_rotation_geometry((0.0, 0.0, 1.0, 1.0), angle, oriented_full_shape)
    if abs(angle) >= 0.001:
        rotation_safe = inset_bounds(rotation_safe, 1.0, output_shape)
        movement = inset_bounds(movement, 1.0, output_shape)
    rotation_safe = _intersection(_clamp_bounds(rotation_safe), (0.0, 0.0, 1.0, 1.0))
    movement = _intersection(_clamp_bounds(movement), (0.0, 0.0, 1.0, 1.0))
    # Every crop lies inside the area a manual crop may use. The auto crop
    # reached a few pixels past it on a turned frame, and the first drag of
    # that crop cut them off (crop fuzzing, 2026-12-06).
    rotation_safe = _intersection(rotation_safe, movement)
    manual = _clamp_bounds(data.get("crop", (0, 0, 1, 1)))
    use_detected = auto_enabled
    selected = auto_base if use_detected else manual
    if use_detected:
        _selected_polygon, selected, _ = expanded_rotation_geometry(selected, angle, oriented_full_shape)
    # Automatic crops stay inside the rotated detected area. Manual crops can
    # move across the complete image, while the full-image rotation-safe area
    # keeps blank rotated corners out of the result.
    constraint = rotation_safe if auto_enabled else movement
    real = _clamp_bounds(_intersection(constraint, selected))
    return {
        "detected_crop": detected,
        "detected_polygon": detected_polygon,
        "real_crop": real,
        "safe_crop": rotation_safe,
        "movement_crop": movement,
        "buffered_crop": auto_base,
        "output_shape": output_shape,
        "debug_crop": bool(data.get("debug_crop", False)),
        # The browser repeats this calculation while the user moves the crop
        # or the rotation. These two values do not change with the geometry.
        "detected_raw": [float(value) for value in detected_raw],
        "source_shape": [int(full_raw_shape[0]), int(full_raw_shape[1])],
    }


def _display_pixel_to_raw(
    display_x: float,
    display_y: float,
    output_width: float,
    output_height: float,
    source_width: float,
    source_height: float,
    cosine: float,
    sine: float,
    flip_horizontal: bool,
    flip_vertical: bool,
    quarter_turns: int,
):
    """Map one rotated display pixel back to normalized raw-scan coordinates."""
    dx = display_x - output_width / 2.0
    dy = display_y - output_height / 2.0
    raw_x = (cosine * dx + sine * dy + source_width / 2.0) / source_width
    raw_y = (-sine * dx + cosine * dy + source_height / 2.0) / source_height
    if flip_horizontal:
        raw_x = 1.0 - raw_x
    if flip_vertical:
        raw_y = 1.0 - raw_y
    for _ in range(quarter_turns):
        raw_x, raw_y = 1.0 - raw_y, raw_x
    return raw_x, raw_y


def recovery_raw_bounds(data: Dict[str, object], detected_raw, full_raw_shape):
    """Map the current displayed crop back to an enclosing raw-image box."""
    geometry = geometry_metadata(data, detected_raw, full_raw_shape)
    left, top, right, bottom = geometry["real_crop"]
    quarter_turns = int(data.get("quarter_turns", 0)) % 4
    oriented_shape = full_raw_shape[:2] if quarter_turns % 2 == 0 else full_raw_shape[:2][::-1]
    source_height, source_width = (float(oriented_shape[0]), float(oriented_shape[1]))
    output_height, output_width = (float(value) for value in geometry["output_shape"])
    radians = np.deg2rad(float(data.get("rotation", 0.0)))
    cosine, sine = float(np.cos(radians)), float(np.sin(radians))
    flip_h = bool(data.get("flip_horizontal", False))
    flip_v = bool(data.get("flip_vertical", False))
    points = [
        _display_pixel_to_raw(
            x * output_width,
            y * output_height,
            output_width,
            output_height,
            source_width,
            source_height,
            cosine,
            sine,
            flip_h,
            flip_v,
            quarter_turns,
        )
        for x, y in ((left, top), (right, top), (right, bottom), (left, bottom))
    ]
    return _clamp_bounds((
        min(point[0] for point in points),
        min(point[1] for point in points),
        max(point[0] for point in points),
        max(point[1] for point in points),
    ))


def displayed_point_to_raw(point, data: Dict[str, object], detected_raw, full_raw_shape):
    """Map a point in the visible crop back to the unrotated scan."""
    if not isinstance(point, (list, tuple)) or len(point) != 2:
        raise ValueError("point must contain x and y")
    x, y = (float(value) for value in point)
    if not np.isfinite((x, y)).all() or x < 0.0 or x > 1.0 or y < 0.0 or y > 1.0:
        raise ValueError("point must be inside the image")
    geometry = geometry_metadata(data, detected_raw, full_raw_shape)
    left, top, right, bottom = geometry["real_crop"]
    output_height, output_width = (float(value) for value in geometry["output_shape"])
    display_x = (left + x * (right - left)) * output_width
    display_y = (top + y * (bottom - top)) * output_height
    quarter_turns = int(data.get("quarter_turns", 0)) % 4
    oriented_shape = full_raw_shape[:2] if quarter_turns % 2 == 0 else full_raw_shape[:2][::-1]
    source_height, source_width = (float(value) for value in oriented_shape)
    radians = np.deg2rad(float(data.get("rotation", 0.0)))
    cosine, sine = float(np.cos(radians)), float(np.sin(radians))
    raw_x, raw_y = _display_pixel_to_raw(
        display_x,
        display_y,
        output_width,
        output_height,
        source_width,
        source_height,
        cosine,
        sine,
        bool(data.get("flip_horizontal", False)),
        bool(data.get("flip_vertical", False)),
        quarter_turns,
    )
    return max(0.0, min(1.0, raw_x)), max(0.0, min(1.0, raw_y))


def rotate_bilinear_python(
    image: np.ndarray, cosine: float, sine: float, output_height: int, output_width: int
) -> np.ndarray:
    """The Python reference of the fine rotation (``native_pixels.rotate_bilinear``).

    Bilinear sampling about the centre, in float64. Until 2026-11-11 the
    float type came from NumPy's promotion rules: float32 under NumPy 1.24,
    float64 under NumPy 2, which the shipped server uses. The float64 is
    explicit now, so the result is the shipped one under both.
    """
    height, width = image.shape[:2]
    source_cx, source_cy = (width - 1) / 2.0, (height - 1) / 2.0
    output_cx, output_cy = (output_width - 1) / 2.0, (output_height - 1) / 2.0
    rotated = np.zeros((output_height, output_width, image.shape[2]), dtype=image.dtype)
    x_axis = np.arange(output_width, dtype=np.float64)[None, :]
    tile_rows = max(1, 1_000_000 // max(1, output_width))
    for row in range(0, output_height, tile_rows):
        stop = min(output_height, row + tile_rows)
        y_axis = np.arange(row, stop, dtype=np.float64)[:, None]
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
            image[y0c, x0c].astype(np.float64) * ((1.0 - fx) * (1.0 - fy))[..., None]
            + image[y0c, x1c].astype(np.float64) * (fx * (1.0 - fy))[..., None]
            + image[y1c, x0c].astype(np.float64) * ((1.0 - fx) * fy)[..., None]
            + image[y1c, x1c].astype(np.float64) * (fx * fy)[..., None]
        )
        block = rotated[row:stop]
        block[valid] = np.rint(mixed[valid]).astype(image.dtype)
    return rotated


def apply_geometry(
    image: np.ndarray,
    data: Dict[str, object],
    detected_raw,
    full_raw_shape,
):
    quarter_turns = int(data.get("quarter_turns", 0)) % 4
    result = np.rot90(image, quarter_turns) if quarter_turns else image
    flip_horizontal = bool(data.get("flip_horizontal", False))
    flip_vertical = bool(data.get("flip_vertical", False))
    if flip_horizontal:
        result = np.fliplr(result)
    if flip_vertical:
        result = np.flipud(result)
    angle = float(data.get("rotation", 0.0))
    height, width = result.shape[:2]
    if abs(angle) >= 0.001:
        radians = np.deg2rad(angle)
        cosine, sine = float(np.cos(radians)), float(np.sin(radians))
        output_width = int(np.ceil(abs(width * cosine) + abs(height * sine)))
        output_height = int(np.ceil(abs(width * sine) + abs(height * cosine)))
        native = native_core.get_native_core(native_pixels.ROTATION)
        if native is not None:
            result = native_pixels.rotate_bilinear(
                native, result, cosine, sine, output_height, output_width
            )
        else:
            result = rotate_bilinear_python(result, cosine, sine, output_height, output_width)

    geometry = geometry_metadata(data, detected_raw, full_raw_shape)
    real = geometry["real_crop"]
    debug = geometry["debug_crop"]
    if not debug:
        height, width = result.shape[:2]
        left, top, right, bottom = real
        x0, x1 = int(left * width), max(int(right * width), int(left * width) + 1)
        y0, y1 = int(top * height), max(int(bottom * height), int(top * height) + 1)
        result = result[max(0, y0):min(y1, height), max(0, x0):min(x1, width)]
    return result, geometry


__all__ = (
    "apply_geometry",
    "displayed_point_to_raw",
    "geometry_metadata",
    "recovery_raw_bounds",
    "rotate_bilinear_python",
)
