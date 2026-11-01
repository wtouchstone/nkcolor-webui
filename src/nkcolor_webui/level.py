"""Angle calculations for the guided level tools."""

from __future__ import annotations

from math import atan, atan2, degrees, hypot
from typing import Iterable, Sequence

import numpy as np


def horizontal_correction(line: Sequence[float]) -> float:
    """Return the added rotation that makes one dragged line horizontal."""
    x0, y0, x1, y1 = (float(value) for value in line)
    if x0 == x1 and y0 == y1:
        raise ValueError("the level line is too short")
    if x1 < x0:
        x0, y0, x1, y1 = x1, y1, x0, y0
    return -degrees(atan2(y1 - y0, x1 - x0))


def vertical_correction(lines: Iterable[Sequence[float]], center_x: float) -> float:
    """Estimate the vertical lean at the image center from one or more lines."""
    rows = []
    for line in lines:
        x0, y0, x1, y1 = (float(value) for value in line)
        if y1 < y0:
            x0, y0, x1, y1 = x1, y1, x0, y0
        height = y1 - y0
        if height < 2.0:
            continue
        rows.append(((x0 + x1) / 2.0 - center_x, (x1 - x0) / height, height))
    if not rows:
        raise ValueError("draw at least one vertical guide")
    if len(rows) == 1:
        center_slope = rows[0][1]
    else:
        x = np.asarray([row[0] for row in rows], dtype=np.float64)
        slope = np.asarray([row[1] for row in rows], dtype=np.float64)
        weight = np.sqrt(np.asarray([row[2] for row in rows], dtype=np.float64))
        design = np.column_stack((x, np.ones_like(x))) * weight[:, None]
        target = slope * weight
        change_across_frame, center_slope = np.linalg.lstsq(design, target, rcond=None)[0]
        if len(rows) >= 3:
            fitted = change_across_frame * x + center_slope
            residual_angles = np.abs(np.degrees(np.arctan(slope) - np.arctan(fitted)))
            if float(np.max(residual_angles)) > 1.5:
                raise ValueError(
                    "vertical guides do not describe one perspective field; remove the unrelated guide"
                )
    return degrees(atan(float(center_slope)))


def line_direction(line: Sequence[float]) -> str:
    """Classify a guide by the axis it is closest to."""
    x0, y0, x1, y1 = (float(value) for value in line)
    if x0 == x1 and y0 == y1:
        raise ValueError("the level line is too short")
    return "horizontal" if abs(x1 - x0) >= abs(y1 - y0) else "vertical"


def guided_correction(lines: Iterable[Sequence[float]], center_x: float) -> tuple[float, dict[str, int]]:
    """Use all guides and reject horizontal and vertical results that disagree."""
    horizontal = []
    vertical = []
    for line in lines:
        values = tuple(float(value) for value in line)
        if hypot(values[2] - values[0], values[3] - values[1]) < 2.0:
            continue
        (horizontal if line_direction(values) == "horizontal" else vertical).append(values)
    if not horizontal and not vertical:
        raise ValueError("draw at least one level guide")

    horizontal_result = None
    if horizontal:
        weights = np.asarray([hypot(line[2] - line[0], line[3] - line[1]) for line in horizontal])
        values = np.asarray([horizontal_correction(line) for line in horizontal])
        horizontal_result = float(np.average(values, weights=weights))
    vertical_result = vertical_correction(vertical, center_x) if vertical else None

    if horizontal_result is not None and vertical_result is not None:
        difference = abs(horizontal_result - vertical_result)
        if difference > 1.5:
            raise ValueError(
                f"horizontal and vertical guides disagree by {difference:.2f} degrees; adjust or remove a guide"
            )
        horizontal_weight = sum(hypot(line[2] - line[0], line[3] - line[1]) for line in horizontal)
        vertical_weight = sum(hypot(line[2] - line[0], line[3] - line[1]) for line in vertical)
        result = (horizontal_result * horizontal_weight + vertical_result * vertical_weight) / (
            horizontal_weight + vertical_weight
        )
    else:
        result = horizontal_result if horizontal_result is not None else vertical_result
    return float(result), {"horizontal": len(horizontal), "vertical": len(vertical)}
