"""Per-color hue, saturation, and luminance, as in Lightroom's HSL panel.

The browser twin is ``static/features/edit-pixels.js`` (``hslMix``).

Each color centre is the angle of its reference RGB in the same luma plane as
the global controls (u = R - Y, v = B - Y). Going round the circle in
``HSL_COLORS`` order, the angle falls, so position = -angle. A pixel blends
the two centres on each side of it with a cosine weight, so the weights always
add to 1. A full hue value moves a color half way to its neighbour, so two
colors never cross. Luminance multiplies luma by up to 2 or 0.5. Hue and
luminance fade out below a chroma of 0.12, so greys keep their tone.
"""

from __future__ import annotations

from typing import Mapping, Tuple

import numpy as np


HSL_COLORS = ("red", "orange", "yellow", "green", "aqua", "blue", "purple", "magenta")
_REFERENCES = np.array(
    [[1, 0, 0], [1, 0.5, 0], [1, 1, 0], [0, 1, 0], [0, 1, 1], [0, 0, 1], [0.5, 0, 1], [1, 0, 1]],
    dtype=np.float64,
)
_TAU = 2.0 * np.pi
_LUMA = _REFERENCES @ np.array([0.2126, 0.7152, 0.0722])
CENTERS = np.mod(
    -np.arctan2(_REFERENCES[:, 2] - _LUMA, _REFERENCES[:, 0] - _LUMA), _TAU
)
GAPS = np.mod(np.roll(CENTERS, -1) - CENTERS, _TAU)
CHROMA_FADE = 0.12


def hsl_values(value: object) -> np.ndarray:
    """Validate ``output.hsl``. Return an (8, 3) array from -1 to 1."""
    result = np.zeros((len(HSL_COLORS), 3), dtype=np.float32)
    if value is None:
        return result
    if not isinstance(value, Mapping):
        raise TypeError("HSL settings must be an object")
    for index, name in enumerate(HSL_COLORS):
        item = value.get(name, (0.0, 0.0, 0.0))
        row = np.asarray(item, dtype=np.float64).reshape(3)
        if not np.isfinite(row).all():
            raise ValueError("HSL values must be finite")
        result[index] = np.clip(row, -1.0, 1.0)
    return result


def hsl_mix(
    values: np.ndarray,
    luma: np.ndarray,
    chroma: np.ndarray,
    angle: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Apply the per-color values to luma, chroma, and angle arrays."""
    values = np.asarray(values, dtype=np.float64)
    count = len(HSL_COLORS)
    position = np.mod(-angle.astype(np.float64), _TAU)
    low = np.searchsorted(CENTERS, position, side="right") - 1
    low = np.where(low < 0, count - 1, low)
    high = (low + 1) % count
    t = np.minimum(1.0, np.mod(position - CENTERS[low], _TAU) / GAPS[low])
    weight_high = (1.0 - np.cos(np.pi * t)) / 2.0
    weight_low = 1.0 - weight_high
    hue_values = values[:, 0]
    shifts = hue_values * np.where(hue_values >= 0, GAPS, np.roll(GAPS, 1)) * 0.5
    x = np.clip(chroma.astype(np.float64) / CHROMA_FADE, 0.0, 1.0)
    fade = x * x * (3.0 - 2.0 * x)
    hue = (weight_low * shifts[low] + weight_high * shifts[high]) * fade
    saturation = weight_low * values[low, 1] + weight_high * values[high, 1]
    luminance = (weight_low * values[low, 2] + weight_high * values[high, 2]) * fade
    return (
        np.clip(luma * np.power(2.0, luminance), 0.0, 1.0).astype(np.float32),
        (chroma * np.maximum(0.0, 1.0 + saturation)).astype(np.float32),
        (angle - hue).astype(np.float32),
    )
