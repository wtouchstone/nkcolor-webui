"""Curve validation and evaluation for the output-edit stage.

Normal curves (tone, LCH lightness and chroma) use the monotone cubic that the
browser curve editor also uses. Hue curves use Nikon Scan's raised-cosine ring
(docs/research/32-nikon-hue-editor.md). Each tone curve also has Nikon's
gamma: see ``apply_curve_gamma``.
"""

from __future__ import annotations

from typing import Iterable, Sequence, Tuple

import numpy as np

from .native import native_kernels


Curve = Tuple[Tuple[float, float], ...]
HueCurve = Tuple[Tuple[float, float, float], ...]

# Width given to a point read from the old (x, y) hue format, which had no
# width. Its Gaussian (sigma 0.075) reached about this far.
LEGACY_HUE_WIDTH = 0.15

# Nikon Scan's Curves gamma limits (NikonScan4.ds, Curves dialog).
GAMMA_MIN = 0.45
GAMMA_MAX = 3.0


def identity_curve() -> Curve:
    """Return the normal curve that leaves every value unchanged."""
    return ((0.0, 0.0), (1.0, 1.0))


def hue_identity_curve() -> HueCurve:
    """Return the hue curve that applies no hue shift: Nikon's empty curve."""
    return ()


def is_identity_curve(points: Curve) -> bool:
    """Return true for any exact diagonal, including added straight points."""
    return (
        len(points) >= 2
        and points[0] == (0.0, 0.0)
        and points[-1] == (1.0, 1.0)
        and all(x == y for x, y in points)
    )


def is_hue_identity_curve(points: HueCurve) -> bool:
    """Return true when no point moves its hue."""
    return all(point[1] == 0.0 for point in points)


def normalize_curve(points: Iterable[Sequence[float]]) -> Curve:
    """Validate one arbitrary-length curve with nondecreasing output."""
    curve = tuple((float(point[0]), float(point[1])) for point in points)
    if len(curve) < 2:
        raise ValueError("a curve needs at least two points")
    values = np.asarray(curve, dtype=np.float64)
    if not np.isfinite(values).all():
        raise ValueError("curve points must be finite")
    if np.any(values < 0.0) or np.any(values > 1.0):
        raise ValueError("curve points must be between 0 and 1")
    if np.any(np.diff(values[:, 0]) <= 0.0):
        raise ValueError("curve input positions must increase")
    if np.any(np.diff(values[:, 1]) < 0.0):
        raise ValueError("curve output values must not decrease")
    return curve


def normalize_hue_curve(points: Iterable[Sequence[float]]) -> HueCurve:
    """Validate Nikon hue points ``(x, v, w)``, sorted by ``x``.

    ``x`` is the input hue in turns (0 to 1, Nikon's Lch hue code / 65536).
    ``v`` is the point height: the output hue moves by ``v / 2`` turns, so
    ``v`` runs from -1 to 1 (+-180 degrees). ``w`` is the point's half-width in
    turns, 0 to 0.5. The points form a ring; there are no end points
    (``NikonScan4.ds`` ``CNkHueChannel``, docs/research/32-nikon-hue-editor.md).

    The old format stored ``(x, y)`` pairs with end points at (0, 0.5) and
    (1, 0.5). It is read with ``v = 2 (y - 0.5)`` and ``w = LEGACY_HUE_WIDTH``.
    """
    raw = [tuple(float(item) for item in point) for point in points]
    if raw and all(len(point) == 2 for point in raw):
        if raw[0] == (0.0, 0.5) and raw[-1] == (1.0, 0.5):
            raw = raw[1:-1]
        raw = [(x, 2.0 * (y - 0.5), LEGACY_HUE_WIDTH) for x, y in raw]
    if any(len(point) != 3 for point in raw):
        raise ValueError("hue points must have position, height, and width")
    curve = tuple(sorted(raw))
    if not curve:
        return ()
    values = np.asarray(curve, dtype=np.float64)
    if not np.isfinite(values).all():
        raise ValueError("hue points must be finite")
    if np.any(values[:, 0] < 0.0) or np.any(values[:, 0] >= 1.0):
        raise ValueError("hue point positions must be from 0 to below 1")
    if np.any(np.abs(values[:, 1]) > 1.0):
        raise ValueError("hue point heights must be from -1 to 1")
    if np.any(values[:, 2] < 0.0) or np.any(values[:, 2] > 0.5):
        raise ValueError("hue point widths must be from 0 to 0.5")
    if np.any(np.diff(values[:, 0]) <= 0.0):
        raise ValueError("hue point positions must differ")
    return curve


def hue_curve_shift(values: np.ndarray, points: Iterable[Sequence[float]]) -> np.ndarray:
    """Nikon's hue curve height ``s`` at each input hue (``NikonScan4.ds:0x1010c2a0``).

    Each point is a raised-cosine bump of height ``v`` and half-width ``w``.
    Only the two points around a hue shape it. Where both bumps reach, each is
    squeezed to end at the other point, so the curve passes through every
    point. The points form a ring: before the first point the previous point
    is the last at ``x - 1``; after the last point the next is the first at
    ``x + 1``.
    """
    curve = normalize_hue_curve(points)
    x = np.asarray(values, dtype=np.float64)
    if not curve:
        return np.zeros_like(x)
    table = np.asarray(curve, dtype=np.float64)
    n = len(table)
    below = np.searchsorted(table[:, 0], x, side="right") - 1
    previous = np.where(below < 0, n - 1, below)
    following = np.where(below + 1 >= n, 0, below + 1)
    px = table[previous, 0] - (below < 0)
    qx = table[following, 0] + (below + 1 >= n)
    pv, pw = table[previous, 1], table[previous, 2]
    qv, qw = table[following, 1], table[following, 2]
    dp, dq = x - px, qx - x
    reach_p, reach_q = dp < pw, dq < qw
    with np.errstate(divide="ignore", invalid="ignore"):
        only_p = pv * (1.0 - np.cos(np.pi * (pw - dp) / pw)) / 2.0
        only_q = qv * (1.0 - np.cos(np.pi * (qw - dq) / qw)) / 2.0
        a = np.maximum(px, qx - qw)
        b = np.minimum(qx, px + pw)
        kp = np.pi * (pw - (a - px)) / pw / (b - a)
        kq = np.pi * (qw - (qx - b)) / qw / (b - a)
        both = (pv * (1.0 - np.cos((b - x) * kp)) / 2.0
                + qv * (1.0 - np.cos((x - a) * kq)) / 2.0)
    return np.select(
        [reach_p & reach_q, reach_p, reach_q],
        [both, only_p, only_q],
        default=0.0,
    )


def hue_curve_table(points: Iterable[Sequence[float]], offset: float = 0.0) -> np.ndarray:
    """Nikon's 65,536-entry hue table (``NikonScan4.ds:0x1010c637``).

    Entry ``k`` maps input hue ``k / 65536`` to
    ``trunc(65536 * fmod(x + (s - offset) / 2 + 2, 1) + 0.5)``, stored as
    uint16 so that 65536 wraps to 0.
    """
    x = np.arange(65536, dtype=np.float64) / 65536.0
    out = np.fmod(x + (hue_curve_shift(x, points) - offset) / 2.0 + 2.0, 1.0)
    return (np.trunc(65536.0 * out + 0.5).astype(np.int64) & 0xFFFF).astype(np.uint16)


def _slopes(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    if len(x) == 2:
        slope = (y[1] - y[0]) / (x[1] - x[0])
        return np.asarray((slope, slope), dtype=np.float32)
    # The float() casts keep the float64 arithmetic that NumPy 1.24 gave
    # these float32 scalars with Python float literals. NumPy 2 keeps such
    # operations in float32 (NEP 50), and the native kernel, which the
    # server runs, computes in float64 (2026-11-11).
    h = np.diff(x)
    delta = np.diff(y) / h
    result = np.zeros_like(x)
    for index in range(1, len(x) - 1):
        if delta[index - 1] * delta[index] > 0.0:
            left = 2.0 * float(h[index]) + float(h[index - 1])
            right = float(h[index]) + 2.0 * float(h[index - 1])
            result[index] = (left + right) / (
                left / float(delta[index - 1]) + right / float(delta[index])
            )

    def endpoint(h0, h1, d0, d1) -> float:
        value = ((2.0 * float(h0) + float(h1)) * float(d0) - float(h0 * d1)) / float(h0 + h1)
        if np.sign(value) != np.sign(d0):
            return 0.0
        if np.sign(d0) != np.sign(d1) and abs(value) > abs(3.0 * float(d0)):
            return 3.0 * float(d0)
        return value

    result[0] = endpoint(h[0], h[1], delta[0], delta[1])
    result[-1] = endpoint(h[-1], h[-2], delta[-1], delta[-2])
    return result


def _evaluate_curve_python(values: np.ndarray, points: Curve) -> np.ndarray:
    xy = np.asarray(points, dtype=np.float32)
    x, y = xy[:, 0], xy[:, 1]
    slopes = _slopes(x, y)
    segment = np.searchsorted(x, values, side="right") - 1
    segment = np.clip(segment, 0, len(x) - 2)
    x0 = x[segment]
    width = x[segment + 1] - x0
    t = (values - x0) / width
    t2 = t * t
    t3 = t2 * t
    result = (
        (2.0 * t3 - 3.0 * t2 + 1.0) * y[segment]
        + (t3 - 2.0 * t2 + t) * width * slopes[segment]
        + (-2.0 * t3 + 3.0 * t2) * y[segment + 1]
        + (t3 - t2) * width * slopes[segment + 1]
    )
    return np.where(values <= x[0], y[0], np.where(values >= x[-1], y[-1], result))


def evaluate_curve_python(
    values: np.ndarray, points: Iterable[Sequence[float]]
) -> np.ndarray:
    """Evaluate a normal curve with the Python reference path."""
    curve = normalize_curve(points)
    source = np.asarray(values)
    if is_identity_curve(curve):
        return source
    return _evaluate_curve_python(source, curve)


def evaluate_curve_exact(
    values: np.ndarray, points: Iterable[Sequence[float]]
) -> np.ndarray:
    """Run the curve calculation, including for identity curves.

    The native kernel runs. The Python reference runs only when a test
    selects it (``nkcolor.native_core``).
    """
    curve = normalize_curve(points)
    source = np.asarray(values)
    native = native_kernels("curve")
    if native is not None:
        return native.curve_f32(source, curve)
    return _evaluate_curve_python(source, curve)


def normalize_gamma(value: object, name: str = "curve gamma") -> float:
    """Validate one Curves gamma and clamp it to Nikon's 0.45 to 3.0 range."""
    try:
        result = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        raise TypeError(f"{name} must be a number") from None
    if not np.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return float(np.clip(result, GAMMA_MIN, GAMMA_MAX))


def apply_curve_gamma(
    curve_values: np.ndarray,
    inputs: np.ndarray,
    points: Curve,
    gamma: float,
) -> np.ndarray:
    """Add Nikon Scan's Curves gamma to curve values (``NikonScan4.ds`` MakeLut).

    For an input ``x`` strictly between the black and white points,
    ``n = (x - P0.x) / (Plast.x - P0.x)`` and the gamma adds
    ``n ** (1 / gamma) - n`` to the curve value (0x10112cc5). Nikon adds it
    between the output black and white points: it clamps the value to 0 to 1
    and then applies the output range (0x10112d5f to 0x10112db5). Here the
    output black and white points are ``P0.y`` and ``Plast.y``, so the value
    is scaled into that range and back. With the output points at 0 and 1 the
    value is ``spline(x) + n ** (1 / gamma) - n``, clamped to 0 to 1. A gamma
    of 1 returns ``curve_values`` unchanged.
    """
    if gamma == 1.0:
        return curve_values
    low, high = points[0][0], points[-1][0]
    bottom, top = float(points[0][1]), float(points[-1][1])
    x = np.asarray(inputs, dtype=np.float64)
    inside = (x > low) & (x < high)
    values = np.asarray(curve_values, dtype=np.float64)
    if top == bottom:
        return np.clip(values, 0.0, 1.0).astype(np.float32)
    n = np.where(inside, (x - low) / (high - low), 0.0)
    bump = np.power(n, 1.0 / gamma) - n
    normal = np.clip((values - bottom) / (top - bottom) + bump, 0.0, 1.0)
    values = np.where(inside, bottom + (top - bottom) * normal, values)
    return np.clip(values, 0.0, 1.0).astype(np.float32)


def midpoint_input(points: Curve, gamma: float) -> float:
    """Return the grey triangle's input position (``NikonScan4.ds`` 0x1010cd40).

    The triangle sits at ``P0.x + (Plast.x - P0.x) * 0.5 ** gamma``, so it
    moves with the black and white points.
    """
    low, high = points[0][0], points[-1][0]
    return low + (high - low) * 0.5 ** gamma


def gamma_for_midpoint(points: Curve, x: float) -> float:
    """Return the gamma for a triangle dragged to input ``x`` (0x10110bd0).

    ``m`` is the triangle's fraction between the black and white points and
    ``gamma = ln(m) / ln(0.5)``, clamped to Nikon's limits.
    """
    low, high = points[0][0], points[-1][0]
    fraction = (float(x) - low) / (high - low)
    lowest = 0.5 ** GAMMA_MAX
    highest = 0.5 ** GAMMA_MIN
    fraction = min(highest, max(lowest, fraction))
    return normalize_gamma(np.log(fraction) / np.log(0.5))
