"""Whites, Highlights, Mids, Shadows, and Blacks: quick tone sliders.

The user asked for Lightroom's quick tone tools (2026-11-10). Each slider runs
from -1 to 1 (-100 to 100 in the interface). All five at 0 leave the image
unchanged, and the output-edit stage then skips this module completely.

The sliders build one smooth tone curve. The output-edit stage applies it to
red, green, and blue alike, in the same 16-bit tables as the tone curves
(``tones.build_tone_tables``), so the sliders cost nothing per pixel. The
curve runs last, after the tone curves, balance, contrast, and brightness. So
Whites and Blacks move the ends of the image that the user sees, and the
per-channel curves still see the scan values that Auto black and Auto white
measure. The curve acts on each channel, as the RGB tone curve does: greys stay
grey, and a colour can change a little in saturation and hue.

Each slider is one step ``v -> clamp(v + a * b(v), 0, 1)`` with ``a = K * s``
for slider value ``s``. The steps run in this order: Shadows, Mids,
Highlights, Blacks, Whites. Each bump ``b`` has a peak of 1:

* Shadows: ``x^2 (1 - x)^6 * 65536 / 729``, peak at 0.25, K = 0.12.
* Mids: ``x^2 (1 - x)^2 * 16``, peak at 0.5, K = 0.15.
* Highlights: ``x^6 (1 - x)^2 * 65536 / 729``, peak at 0.75, K = 0.12.
* Blacks: ``(1 - x)^4``, largest at 0, K = 0.2. A positive value lifts black.
  A negative value takes the darkest tones to black.
* Whites: ``x^4``, largest at 1, K = 0.2. A positive value takes the
  brightest tones to white. A negative value lowers white.

``K`` times the largest slope of its bump is below 1 for every slider
(0.78, 0.46, 0.78, 0.8, 0.8), so each step keeps the tone order. The clamp
also keeps the order. A chain of steps that keep the order also keeps it: the
curve never inverts tones. Each bump is a polynomial, so the curve is smooth
and makes no bands.

The browser twin is ``static/features/edit-quick-tones.js`` and its port in
``browser-native/src/quick_tones.rs``. They use the same arithmetic in the
same order.
"""

from __future__ import annotations

from typing import Mapping, Tuple

import numpy as np


#: These are the saved names, in the order of the interface (brightest first).
QUICK_TONE_NAMES = ("whites", "highlights", "mids", "shadows", "blacks")

#: This is the largest move of each slider at -1 or 1 (see the module text).
STRENGTH = {
    "whites": 0.2,
    "highlights": 0.12,
    "mids": 0.15,
    "shadows": 0.12,
    "blacks": 0.2,
}

QuickTones = Tuple[float, float, float, float, float]

IDENTITY: QuickTones = (0.0, 0.0, 0.0, 0.0, 0.0)


def quick_tone_values(value: object) -> QuickTones:
    """Validate ``output.quick_tones``. Return the five values, -1 to 1.

    The values are in ``QUICK_TONE_NAMES`` order. A missing object or a
    missing name means 0.
    """
    if value is None:
        return IDENTITY
    if not isinstance(value, Mapping):
        raise TypeError("quick tone settings must be an object")
    for name in value:
        if name not in QUICK_TONE_NAMES:
            raise ValueError(f"unknown quick tone slider: {name}")
    result = []
    for name in QUICK_TONE_NAMES:
        raw = value.get(name, 0.0)
        try:
            number = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError, OverflowError):
            raise TypeError(f"the {name} value must be a number") from None
        if not np.isfinite(number):
            raise ValueError(f"the {name} value must be finite")
        result.append(float(min(1.0, max(-1.0, number))))
    return tuple(result)  # type: ignore[return-value]


def quick_tones_are_identity(values: QuickTones) -> bool:
    """Return true when every slider is at 0."""
    return not any(values)


def _clamp01(values: np.ndarray) -> np.ndarray:
    return np.minimum(1.0, np.maximum(0.0, values))


def apply_quick_tones(values: np.ndarray, tones: QuickTones) -> np.ndarray:
    """Return the quick tone curve at ``values`` (0 to 1), in float64.

    Zero sliders skip their step, so the identity returns the input values.
    """
    whites, highlights, mids, shadows, blacks = (float(item) for item in tones)
    v = np.asarray(values, dtype=np.float64)
    if shadows:
        a = STRENGTH["shadows"] * shadows
        x2 = v * v
        u = 1.0 - v
        u2 = u * u
        u6 = u2 * u2 * u2
        v = _clamp01(v + a * (x2 * u6 * 65536.0 / 729.0))
    if mids:
        a = STRENGTH["mids"] * mids
        x2 = v * v
        u = 1.0 - v
        v = _clamp01(v + a * (x2 * (u * u) * 16.0))
    if highlights:
        a = STRENGTH["highlights"] * highlights
        x2 = v * v
        x6 = x2 * x2 * x2
        u = 1.0 - v
        v = _clamp01(v + a * (x6 * (u * u) * 65536.0 / 729.0))
    if blacks:
        a = STRENGTH["blacks"] * blacks
        u = 1.0 - v
        u2 = u * u
        v = _clamp01(v + a * (u2 * u2))
    if whites:
        a = STRENGTH["whites"] * whites
        x2 = v * v
        v = _clamp01(v + a * (x2 * x2))
    return v
