"""Film-bound detection adapted from NegPy's geometry detector.

Source: https://github.com/marcinz606/NegPy
Commit: ed7cc6fc9cf510c71e451e7fcc81bc167c436298
License: GPL-3.0

This keeps the single-image path used here: detection-size reduction, several
adaptive threshold trials, agreement between trials, a surround check, and a
per-side walk from the film edge toward the exposed image.

The native library runs the detection (port step 5, 2026-11-13: step
``autocrop``, ``nkcolor/native/src/autocrop``). ``_detect_python`` and the
helpers below are its Python reference, with OpenCV and NumPy; the tests
compare the two. The reference takes two percentiles of float32 values with a
scalar percentile (``_percentile32``): NumPy 2.2, which ships, computes those
in float32, NumPy 1.24 computed them in float64. ``_percentile32`` writes out
the NumPy 2.2 computation, so both NumPy versions give the shipped result.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import math
from typing import Iterable, Optional, Sequence, Tuple

import cv2
import numpy as np

from nkcolor import native_codecs, native_prepare
from nkcolor.native_core import get_native_core


ROI = Tuple[int, int, int, int]  # top, bottom, left, right; lower bounds excluded
DETECT_LONG_EDGE = 1800
_THRESHOLD_COUNT = 7
_MIN_FILM_COVERAGE = 0.25
_EDGE_MASK_LEVEL = 0.03
_EDGE_BASE_LEVEL = 0.95
_EDGE_BRIDGE = 8
_EDGE_TRIM_CAP = 0.03
_EDGE_CORE = 0.70
_EDGE_QUANTILE = 80
_EDGE_MIN_SUPPORT = 0.45
_EDGE_REBATE_MARGIN = 0.10
_EDGE_SHADE_MARGIN = 0.16
_EDGE_REBATE_STEP = 0.18
_EDGE_REBATE_REF = 60
_EDGE_DEEP_CAP = 0.10
_EDGE_DEEP_BRIDGE = 12
_EDGE_DEEP_STRAIGHT = 0.025
_EDGE_DEEP_FULL = 0.92
_EDGE_STEP_SHARE = 0.45
_EDGE_STEP_FLOOR = 0.06
_EDGE_DEEP_OUTER_SPREAD = 0.15
_EDGE_ORIENT = {
    "top": lambda box: box,
    "bottom": lambda box: box[::-1],
    "left": lambda box: box.T,
    "right": lambda box: box.T[::-1],
}
_FILM_RATIOS = ((1, 1), (3, 2), (2, 3), (4, 3), (3, 4), (5, 4), (4, 5), (6, 7), (7, 6), (65, 24), (24, 65))


@dataclass(frozen=True)
class Detection:
    bounds: Tuple[float, float, float, float]  # left, top, right, bottom
    confidence: float
    angle: float


def _resize(image: np.ndarray) -> Tuple[np.ndarray, float]:
    height, width = image.shape[:2]
    scale = min(1.0, DETECT_LONG_EDGE / max(height, width))
    if scale >= 1.0:
        return np.ascontiguousarray(image), 1.0
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return native_codecs.resize_area(image, size), scale


def _percentile32(values: np.ndarray, q: float) -> float:
    """``np.percentile(values, q)`` of float32 values with a scalar ``q``,
    as NumPy 2.2 computes it: the quantile, the position, the fraction and
    the step between the two order statistics are all float32."""
    flat = np.sort(np.asarray(values, dtype=np.float32).ravel())
    count = flat.size
    quantile = np.float32(q) / np.float32(100)
    position = np.float32(count - 1) * quantile
    if position >= np.float32(count - 1):
        previous = following = -1
    else:
        previous = int(np.floor(position))
        following = previous + 1
    gamma = np.float32(np.float64(position) - np.float64(previous))
    low, high = flat[previous], flat[following]
    difference = np.float32(high - low)
    if gamma >= 0.5:
        return float(np.float32(high - np.float32(difference * np.float32(np.float32(1) - gamma))))
    return float(np.float32(low + np.float32(difference * gamma)))


def _luminance(image: np.ndarray) -> np.ndarray:
    values = image.astype(np.float32)
    if values.max(initial=0) > 2.0:
        values /= np.float32(np.iinfo(image.dtype).max)
    if values.ndim == 2:
        luminance = values
    else:
        luminance = 0.2126 * values[..., 0] + 0.7152 * values[..., 1] + 0.0722 * values[..., 2]
    anchor = _percentile32(luminance, 99.5)
    return np.clip(luminance / max(anchor, 1e-6), 0.0, 2.0)


def _odd(value: float, low: int, high: int) -> int:
    size = min(max(int(round(value)), low), high)
    return size + 1 if size % 2 == 0 and size < high else size - 1 if size % 2 == 0 else size


def _outer_ring(luminance: np.ndarray) -> np.ndarray:
    height, width = luminance.shape
    edge = min(max(2, round(0.02 * min(height, width))), max(1, min(height, width) // 2))
    parts = [luminance[:edge].ravel(), luminance[-edge:].ravel()]
    if height > 2 * edge:
        parts.extend((luminance[edge:-edge, :edge].ravel(), luminance[edge:-edge, -edge:].ravel()))
    return np.concatenate(parts)


def _polarities(luminance: np.ndarray, span: float, ring: float) -> Sequence[str]:
    height, width = luminance.shape
    center = luminance[round(.2 * height):round(.8 * height), round(.2 * width):round(.8 * width)]
    difference = ring - float(np.median(center))
    gate = max(.025, .05 * span)
    if difference > gate:
        return ("dark",)
    if difference < -gate:
        return ("bright",)
    return ("dark", "bright")


def _levels(luminance: np.ndarray, polarity: str) -> Iterable[float]:
    low, high = (float(value) for value in np.percentile(luminance, (2, 98)))
    if high - low < .04:
        return ()
    fractions = (.35, .50, .62, .72, .80, .87, .93) if polarity == "dark" else (.07, .13, .20, .28, .38, .50, .65)
    return tuple(low + fraction * (high - low) for fraction in fractions)


def _mask(luminance: np.ndarray, threshold: float, polarity: str) -> np.ndarray:
    selected = luminance <= threshold if polarity == "dark" else luminance >= threshold
    result = selected.astype(np.uint8) * 255
    minimum = min(result.shape)
    close = cv2.getStructuringElement(cv2.MORPH_RECT, (_odd(.010 * minimum, 3, 21),) * 2)
    opening = cv2.getStructuringElement(cv2.MORPH_RECT, (_odd(.003 * minimum, 3, 9),) * 2)
    result = cv2.morphologyEx(result, cv2.MORPH_CLOSE, close)
    return cv2.morphologyEx(result, cv2.MORPH_OPEN, opening)


def _order_quad(quad: np.ndarray) -> np.ndarray:
    points = np.asarray(quad, dtype=np.float32).reshape(4, 2)
    ordered = np.empty((4, 2), dtype=np.float32)
    sums = points.sum(axis=1)
    differences = np.diff(points, axis=1).reshape(-1)
    ordered[0] = points[int(np.argmin(sums))]
    ordered[1] = points[int(np.argmin(differences))]
    ordered[2] = points[int(np.argmax(sums))]
    ordered[3] = points[int(np.argmax(differences))]
    return ordered


def _polygon_values(luminance: np.ndarray, polygon: np.ndarray) -> np.ndarray:
    height, width = luminance.shape
    points = np.asarray(polygon, dtype=np.float32)
    left = max(0, int(np.floor(float(np.min(points[:, 0])))))
    right = min(width, int(np.ceil(float(np.max(points[:, 0])))) + 1)
    top = max(0, int(np.floor(float(np.min(points[:, 1])))))
    bottom = min(height, int(np.ceil(float(np.max(points[:, 1])))) + 1)
    if right <= left or bottom <= top:
        return np.empty(0, dtype=np.float32)
    local = np.rint(points - np.array([left, top], dtype=np.float32)).astype(np.int32)
    mask = np.zeros((bottom - top, right - left), dtype=np.uint8)
    cv2.fillConvexPoly(mask, local, 1)
    return luminance[top:bottom, left:right][mask.astype(bool)]


def _boundary_evidence(
    luminance: np.ndarray,
    quad: np.ndarray,
    polarity: str,
    ring_median: float,
    span: float,
) -> Tuple[float, int]:
    ordered = _order_quad(quad)
    lengths = np.linalg.norm(np.roll(ordered, -1, axis=0) - ordered, axis=1)
    band = float(max(2, min(24, round(.012 * max(1.0, float(np.min(lengths)))))))
    contrast_gate = max(.02, .04 * span)
    contrast_scale = max(.06, .20 * span)
    ring_tolerance = max(.06, .16 * span)
    scores = []
    for index in range(4):
        start, end = ordered[index], ordered[(index + 1) % 4]
        vector = end - start
        length = float(np.linalg.norm(vector))
        if length < 4:
            continue
        inner_start, inner_end = start + .08 * vector, end - .08 * vector
        inward = np.array([-vector[1], vector[0]], dtype=np.float32) / length
        inside = _polygon_values(luminance, np.array([inner_start, inner_end, inner_end + inward * band, inner_start + inward * band]))
        outside = _polygon_values(luminance, np.array([inner_start, inner_end, inner_end - inward * band, inner_start - inward * band]))
        expected = max(8.0, .20 * .84 * length * band)
        if inside.size < expected or outside.size < expected:
            continue
        inside_median, outside_median = float(np.median(inside)), float(np.median(outside))
        contrast = outside_median - inside_median if polarity == "dark" else inside_median - outside_median
        ring_delta = abs(outside_median - ring_median)
        if contrast < contrast_gate or ring_delta > ring_tolerance:
            continue
        scores.append(.75 * np.clip(contrast / contrast_scale, 0, 1) + .25 * np.clip(1 - ring_delta / ring_tolerance, 0, 1))
    return float(sum(scores) / 4), len(scores)


def _candidate_boxes(
    mask: np.ndarray,
    luminance: np.ndarray,
    ring_median: float,
    span: float,
    polarity: str,
) -> Iterable[Tuple[ROI, float, float]]:
    height, width = luminance.shape
    area = float(height * width)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:12]:
        rectangle = cv2.minAreaRect(contour)
        rect_width, rect_height = rectangle[1]
        rect_area = float(rect_width * rect_height)
        if rect_area <= 0:
            continue
        contour_area = float(cv2.contourArea(contour))
        coverage = rect_area / max(area, 1.0)
        short, long = min(rect_width, rect_height), max(rect_width, rect_height)
        fill = contour_area / rect_area
        if coverage < .08 or coverage > 1.02 or short < max(8, .04 * min(height, width)) or long / max(short, 1) > 8 or fill < .30:
            continue
        quad = cv2.boxPoints(rectangle)
        boundary_score, supported_sides = _boundary_evidence(luminance, quad, polarity, ring_median, span)
        if supported_sides < 2:
            continue
        x, y, box_width, box_height = cv2.boundingRect(quad.astype(np.float32))
        roi = (max(0, y), min(height, y + box_height), max(0, x), min(width, x + box_width))
        edge = max(rectangle[1])
        vector = np.roll(quad, -1, axis=0) - quad
        longest = vector[int(np.argmax(np.linalg.norm(vector, axis=1)))]
        angle = np.degrees(np.arctan2(float(longest[1]), float(longest[0])))
        while angle >= 90:
            angle -= 180
        while angle < -90:
            angle += 180
        if angle > 45:
            angle -= 90
        elif angle < -45:
            angle += 90
        rectangularity = float(np.clip((fill - .30) / .65, 0, 1))
        geometry = .70 * rectangularity + .30 * (supported_sides / 4)
        yield roi, float(np.clip(boundary_score * geometry, 0, 1)), float(angle if edge else 0)


def _iou(first: ROI, second: ROI) -> float:
    top, bottom = max(first[0], second[0]), min(first[1], second[1])
    left, right = max(first[2], second[2]), min(first[3], second[3])
    overlap = max(0, bottom - top) * max(0, right - left)
    a = (first[1] - first[0]) * (first[3] - first[2])
    b = (second[1] - second[0]) * (second[3] - second[2])
    return overlap / max(float(a + b - overlap), 1.0)


def _edge_distance(first: ROI, second: ROI, shape: Tuple[int, int]) -> float:
    height, width = shape
    scales = (max(height, 1), max(height, 1), max(width, 1), max(width, 1))
    return max(abs(a - b) / scale for a, b, scale in zip(first, second, scales))


def _surround_is_plausible(luminance: np.ndarray, roi: ROI) -> bool:
    height, width = luminance.shape
    top, bottom, left, right = roi
    outside_mask = np.ones((height, width), dtype=bool)
    outside_mask[top:bottom, left:right] = False
    outside = luminance[outside_mask]
    if outside.size < .005 * luminance.size:
        return True
    outside_median = float(np.median(outside))
    outside_high = _percentile32(outside, 90)
    inside_median = float(np.median(luminance[top:bottom, left:right]))
    return (outside_median >= .85 and outside_high >= .98) or (
        outside_median <= .30 and outside_median <= inside_median - .15
    )


def _fallback(image: np.ndarray) -> ROI:
    values = image.astype(np.float32)
    if np.issubdtype(image.dtype, np.integer):
        values /= np.float32(np.iinfo(image.dtype).max)
    luminance = values if values.ndim == 2 else 0.2126 * values[..., 0] + 0.7152 * values[..., 1] + 0.0722 * values[..., 2]
    height, width = luminance.shape
    rows = np.where(np.mean(luminance, axis=1) < .96)[0]
    columns = np.where(np.mean(luminance, axis=0) < .96)[0]
    if len(rows) < 10 or len(columns) < 10:
        return 0, height, 0, width
    return int(rows[0]), int(rows[-1]), int(columns[0]), int(columns[-1])


def _trim_opaque_border(luminance: np.ndarray, roi: ROI) -> ROI:
    top, bottom, left, right = roi
    box = luminance[top:bottom, left:right]
    height, width = box.shape
    if height < 4 or width < 4:
        return roi
    row_black = (box < .02).mean(axis=1)
    column_black = (box < .02).mean(axis=0)

    def run(profile: np.ndarray, limit: int, from_start: bool) -> int:
        index = 0
        while index < limit and profile[index if from_start else profile.size - 1 - index] >= .70:
            index += 1
        return 0 if index >= limit else index

    vertical_limit = int(round(.20 * height))
    horizontal_limit = int(round(.20 * width))
    trim_top = run(row_black, vertical_limit, True)
    trim_bottom = run(row_black, vertical_limit, False)
    trim_left = run(column_black, horizontal_limit, True)
    trim_right = run(column_black, horizontal_limit, False)
    refined = top + trim_top, bottom - trim_bottom, left + trim_left, right - trim_right
    return roi if refined[1] <= refined[0] or refined[3] <= refined[2] else refined


def _walk_border_depth(lines: np.ndarray, limit: int, bridge: int, relative_step: bool) -> np.ndarray:
    head = lines[:limit + 1]
    picture = np.median(lines[limit:limit + _EDGE_REBATE_REF], axis=0)
    firm = (head < _EDGE_MASK_LEVEL) | (head > _EDGE_BASE_LEVEL)
    reference = picture[None, :]
    border = firm | (head > reference + _EDGE_REBATE_MARGIN) | (head < reference - _EDGE_SHADE_MARGIN)
    depth = np.zeros(head.shape[1], dtype=np.int32)
    last = np.full(head.shape[1], -1, dtype=np.int32)
    soft = np.zeros(head.shape[1], dtype=bool)
    alive = np.ones(head.shape[1], dtype=bool)
    firm_depth = np.zeros(head.shape[1], dtype=np.int32)
    firm_last = np.full(head.shape[1], -1, dtype=np.int32)
    firm_alive = np.ones(head.shape[1], dtype=bool)
    for index in range(head.shape[0]):
        alive &= (index - last) <= bridge
        firm_alive &= (index - firm_last) <= bridge
        if not alive.any() and not firm_alive.any():
            break
        hit = alive & border[index]
        last = np.where(hit, index, last)
        depth = np.where(hit, index + 1, depth)
        soft = np.where(hit, ~firm[index], soft)
        firm_hit = firm_alive & firm[index]
        firm_last = np.where(firm_hit, index, firm_last)
        firm_depth = np.where(firm_hit, index + 1, firm_depth)
    span = np.abs(lines[3:limit + 3] - lines[:limit])
    reach = np.arange(span.shape[0])[:, None] < depth[None, :]
    masked = np.where(reach, span, -1.0)
    peak = masked.max(axis=0)
    peak_at = np.argmax(masked >= (0.9 * peak)[None, :], axis=0)
    resolved = np.clip(peak_at + 3, 0, limit)
    if relative_step:
        outer = np.median(head[:3], axis=0)
        gate = np.maximum(_EDGE_STEP_FLOOR, _EDGE_STEP_SHARE * np.abs(outer - picture))
    else:
        gate = np.full(peak.shape, _EDGE_REBATE_STEP, dtype=peak.dtype)
    depth = np.where(soft, np.where(peak >= gate, resolved, 0), depth)
    return np.maximum(depth, firm_depth)


def _pool_border_depth(depth: np.ndarray, limit: int) -> int:
    if float((depth > 0).mean()) < _EDGE_MIN_SUPPORT:
        return 0
    return int(min(limit, np.percentile(depth, _EDGE_QUANTILE)))


def _border_edge_scatter(depth: np.ndarray) -> float:
    live = depth > 0
    if int(live.sum()) < 8:
        return float("inf")
    indexes = np.nonzero(live)[0].astype(np.float64)
    values = depth[live].astype(np.float64)
    step = max(1, indexes.size // 48)
    sample_indexes, sample_values = indexes[::step], values[::step]
    delta_indexes = sample_indexes[:, None] - sample_indexes[None, :]
    delta_values = sample_values[:, None] - sample_values[None, :]
    upper = np.triu(np.ones_like(delta_indexes, dtype=bool), 1) & (delta_indexes != 0)
    slope = float(np.median(delta_values[upper] / delta_indexes[upper])) if upper.any() else 0.0
    intercept = float(np.median(values - slope * indexes))
    return float(np.median(np.abs(values - (slope * indexes + intercept))))


def _edge_depth(box: np.ndarray, side: str, limit: int, deep_limit: int) -> int:
    lines = _EDGE_ORIENT[side](box)
    line_count = lines.shape[1]
    margin = int(round((1.0 - _EDGE_CORE) * .5 * line_count))
    if line_count - 2 * margin >= 8:
        lines = lines[:, margin:line_count - margin]
    if limit < 2 or lines.shape[0] < limit + 8 or lines.shape[1] < 8:
        return 0
    near = _pool_border_depth(_walk_border_depth(lines, limit, _EDGE_BRIDGE, False), limit)
    if deep_limit <= limit or lines.shape[0] < deep_limit + _EDGE_REBATE_REF:
        return near
    deep = _walk_border_depth(lines, deep_limit, _EDGE_DEEP_BRIDGE, True)
    far = _pool_border_depth(deep, deep_limit)
    if far <= near or far >= _EDGE_DEEP_FULL * deep_limit:
        return near
    if _border_edge_scatter(deep) > _EDGE_DEEP_STRAIGHT * deep_limit:
        return near
    outer = np.median(lines[:3], axis=0)[deep > 0]
    if not outer.size or float(np.median(np.abs(outer - np.median(outer)))) > _EDGE_DEEP_OUTER_SPREAD:
        return near
    return far


def _trim_edges(luminance: np.ndarray, roi: ROI) -> ROI:
    top, bottom, left, right = roi
    box = luminance[top:bottom, left:right]
    height, width = box.shape
    if height < 16 or width < 16:
        return roi
    top_depth = _edge_depth(box, "top", round(_EDGE_TRIM_CAP * height), round(_EDGE_DEEP_CAP * height))
    bottom_depth = _edge_depth(box, "bottom", round(_EDGE_TRIM_CAP * height), round(_EDGE_DEEP_CAP * height))
    left_depth = _edge_depth(box, "left", round(_EDGE_TRIM_CAP * width), round(_EDGE_DEEP_CAP * width))
    right_depth = _edge_depth(box, "right", round(_EDGE_TRIM_CAP * width), round(_EDGE_DEEP_CAP * width))
    refined = (top + top_depth, bottom - bottom_depth, left + left_depth, right - right_depth)
    if refined[1] - refined[0] < .5 * height or refined[3] - refined[2] < .5 * width:
        return roi
    return refined


def detect(image: np.ndarray) -> Detection:
    """The film bounds, a confidence and the frame angle of one scan."""
    native = get_native_core(native_prepare.AUTOCROP)
    if native is None:
        return _detect_python(image)
    reduced, scale = _resize(image)
    bounds, confidence, angle = native_prepare.autocrop(native, reduced, image.shape[:2], scale)
    return Detection(bounds, confidence, angle)


def _detect_python(image: np.ndarray) -> Detection:
    reduced, scale = _resize(image)
    luminance = _luminance(reduced)
    low, high = (float(value) for value in np.percentile(luminance, (2, 98)))
    span = high - low
    candidates = []
    ring_median = float(np.median(_outer_ring(luminance)))
    if span >= .04:
        blurred = cv2.GaussianBlur(luminance, (_odd(.004 * min(luminance.shape), 3, 9),) * 2, 0)
        for polarity in _polarities(luminance, span, ring_median):
            for trial, threshold in enumerate(_levels(luminance, polarity)):
                for roi, score, angle in _candidate_boxes(_mask(blurred, threshold, polarity), luminance, ring_median, span, polarity):
                    candidates.append((roi, score, angle, polarity, trial))

    best = None
    for candidate in candidates:
        cluster = [
            other for other in candidates
            if other[3] == candidate[3]
            and _iou(candidate[0], other[0]) >= .78
            and _edge_distance(candidate[0], other[0], luminance.shape) <= .035
        ]
        trials = {other[4] for other in cluster}
        if len(trials) < 3:
            continue
        edges = tuple(int(round(np.median([item[0][edge] for item in cluster]))) for edge in range(4))
        coverage = (edges[1] - edges[0]) * (edges[3] - edges[2]) / float(luminance.size)
        if coverage < _MIN_FILM_COVERAGE or not _surround_is_plausible(luminance, edges):
            continue
        confidence = .40 * min(1.0, len(trials) / _THRESHOLD_COUNT) + .35 * min(1.0, float(np.median([item[1] for item in cluster]))) + .25
        angle = float(np.median([item[2] for item in cluster]))
        if confidence >= .55 and (best is None or confidence > best[0]):
            best = confidence, edges, angle

    if best is None:
        roi, confidence, angle = _fallback(reduced), 0.0, 0.0
    else:
        confidence, roi, angle = best
    roi = _trim_edges(luminance, _trim_opaque_border(luminance, roi))
    top, bottom, left, right = roi
    source_height, source_width = image.shape[:2]
    if scale < 1.0:
        top = max(0, int(round(top / scale)))
        bottom = min(source_height, int(round(bottom / scale)))
        left = max(0, int(round(left / scale)))
        right = min(source_width, int(round(right / scale)))
    top, bottom, left, right = (
        max(0, top + 2),
        min(source_height, bottom - 2),
        max(0, left + 2),
        min(source_width, right - 2),
    )
    crop_width, crop_height = right - left, bottom - top
    if crop_width > 0 and crop_height > 0:
        detected_ratio = crop_width / crop_height
        landscape = crop_width >= crop_height
        candidates = [
            width / height
            for width, height in _FILM_RATIOS
            if (width >= height) == landscape or width == height
        ]
        target = min(candidates, key=lambda value: abs(math.log(detected_ratio) - math.log(value)))
        image_ratio = source_width / source_height
        if abs(math.log(detected_ratio)) > abs(math.log(image_ratio)) and abs(math.log(image_ratio) - math.log(target)) > .3:
            target = min(candidates, key=lambda value: abs(math.log(image_ratio) - math.log(value)))
        if detected_ratio > target:
            target_width = crop_height * target
            adjusted_left = left + (crop_width - target_width) / 2
            adjusted_right = adjusted_left + target_width
            left, right = int(adjusted_left), int(adjusted_right)
        elif detected_ratio < target:
            target_height = crop_width / target
            adjusted_top = top + (crop_height - target_height) / 2
            adjusted_bottom = adjusted_top + target_height
            top, bottom = int(adjusted_top), int(adjusted_bottom)
    bounds = (
        left / source_width,
        top / source_height,
        right / source_width,
        bottom / source_height,
    )
    return Detection(tuple(float(np.clip(value, 0, 1)) for value in bounds), confidence, angle)


class CropRecord:
    """Store one detected boundary for each capture image."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, capture: Path, scan_hash: str) -> Path:
        if self.root.name == "nkcolor":
            return self.root / "autocrop.json"
        key = hashlib.sha256(f"{Path(capture).resolve()}|{scan_hash}".encode()).hexdigest()[:24]
        return self.root / f"{key}.json"

    def load(self, capture: Path, scan_hash: str) -> Optional[Detection]:
        path = self.path_for(capture, scan_hash)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text())
            if data.get("format") != "nkcolor-autocrop-v4":
                return None
            # The per-image file keeps its name when a new scan replaces the
            # image. Reject a record that belongs to the previous pixels.
            if str(data.get("scan_sha256", "")) != str(scan_hash):
                return None
            return Detection(
                tuple(data["bounds"]),
                float(data["confidence"]),
                float(data["angle"]),
            )
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def load_or_detect(self, capture: Path, scan_hash: str, image: np.ndarray) -> Detection:
        path = self.path_for(capture, scan_hash)
        result = self.load(capture, scan_hash)
        if result is not None:
            return result
        result = detect(image)
        record = {
            "format": "nkcolor-autocrop-v4",
            "capture": str(Path(capture).resolve()),
            "scan_sha256": scan_hash,
            "source_size": [int(image.shape[1]), int(image.shape[0])],
            "bounds": result.bounds,
            "confidence": result.confidence,
            "angle": result.angle,
        }
        path.write_text(json.dumps(record, indent=2) + "\n")
        return result


def rotate_bounds(bounds: Sequence[float], quarter_turns: int) -> Tuple[float, float, float, float]:
    left, top, right, bottom = (float(value) for value in bounds)
    for _ in range(quarter_turns % 4):
        left, top, right, bottom = top, 1.0 - right, bottom, 1.0 - left
    return left, top, right, bottom


def inset_bounds(bounds: Sequence[float], pixels: float, shape: Sequence[int]) -> Tuple[float, float, float, float]:
    left, top, right, bottom = (float(value) for value in bounds)
    height, width = int(shape[0]), int(shape[1])
    dx, dy = max(0.0, pixels) / max(width, 1), max(0.0, pixels) / max(height, 1)
    result = left + dx, top + dy, right - dx, bottom - dy
    return tuple(float(value) for value in bounds) if result[2] <= result[0] or result[3] <= result[1] else result


def rotation_safe_bounds(bounds: Sequence[float], angle: float, shape: Sequence[int]) -> Tuple[float, float, float, float]:
    """Return a centered axis-aligned crop that stays inside a rotated box."""
    left, top, right, bottom = (float(value) for value in bounds)
    height, width = float(shape[0]), float(shape[1])
    box_width, box_height = (right - left) * width, (bottom - top) * height
    radians = abs(np.deg2rad(float(angle)))
    sine, cosine = float(np.sin(radians)), float(np.cos(radians))
    if sine < 1e-8:
        return left, top, right, bottom
    # Largest centered rectangle with the same aspect ratio as the detected frame.
    aspect = box_width / max(box_height, 1e-9)
    safe_height = min(box_height / (cosine + aspect * sine), box_width / (aspect * cosine + sine))
    safe_width = aspect * safe_height
    center_x, center_y = (left + right) * width / 2, (top + bottom) * height / 2
    image_x, image_y = width / 2, height / 2
    relative_x, relative_y = center_x - image_x, center_y - image_y
    # Positive fine rotation is clockwise in the displayed image.
    center_x = cosine * relative_x - np.sin(np.deg2rad(float(angle))) * relative_y + image_x
    center_y = np.sin(np.deg2rad(float(angle))) * relative_x + cosine * relative_y + image_y
    return (
        (center_x - safe_width / 2) / width,
        (center_y - safe_height / 2) / height,
        (center_x + safe_width / 2) / width,
        (center_y + safe_height / 2) / height,
    )


def expanded_rotation_geometry(bounds: Sequence[float], angle: float, shape: Sequence[int]):
    """Map one box into an expanded rotation canvas and return its safe crop."""
    left, top, right, bottom = (float(value) for value in bounds)
    height, width = float(shape[0]), float(shape[1])
    radians = np.deg2rad(float(angle))
    cosine, sine = float(np.cos(radians)), float(np.sin(radians))
    output_width = max(1.0, float(np.ceil(abs(width * cosine) + abs(height * sine))))
    output_height = max(1.0, float(np.ceil(abs(width * sine) + abs(height * cosine))))
    source_cx, source_cy = width / 2, height / 2
    output_cx, output_cy = output_width / 2, output_height / 2

    polygon = []
    for x, y in ((left, top), (right, top), (right, bottom), (left, bottom)):
        dx, dy = x * width - source_cx, y * height - source_cy
        polygon.append(
            (
                (cosine * dx - sine * dy + output_cx) / output_width,
                (sine * dx + cosine * dy + output_cy) / output_height,
            )
        )

    box_width, box_height = (right - left) * width, (bottom - top) * height
    aspect = box_width / max(box_height, 1e-9)
    safe_height = min(
        box_height / (abs(cosine) + aspect * abs(sine)),
        box_width / (aspect * abs(cosine) + abs(sine)),
    )
    safe_width = aspect * safe_height
    center_x, center_y = (left + right) * width / 2, (top + bottom) * height / 2
    dx, dy = center_x - source_cx, center_y - source_cy
    center_x = cosine * dx - sine * dy + output_cx
    center_y = sine * dx + cosine * dy + output_cy
    safe = (
        (center_x - safe_width / 2) / output_width,
        (center_y - safe_height / 2) / output_height,
        (center_x + safe_width / 2) / output_width,
        (center_y + safe_height / 2) / output_height,
    )
    return polygon, safe, (int(output_height), int(output_width))


def rotate_polygon(bounds: Sequence[float], angle: float, shape: Sequence[int]):
    left, top, right, bottom = (float(value) for value in bounds)
    height, width = float(shape[0]), float(shape[1])
    center_x, center_y = width / 2, height / 2
    radians = np.deg2rad(float(angle))
    cosine, sine = float(np.cos(radians)), float(np.sin(radians))
    result = []
    for x, y in ((left, top), (right, top), (right, bottom), (left, bottom)):
        dx, dy = x * width - center_x, y * height - center_y
        result.append(((cosine * dx - sine * dy + center_x) / width, (sine * dx + cosine * dy + center_y) / height))
    return result
