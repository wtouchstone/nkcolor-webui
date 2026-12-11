"""Output curve, brightness, contrast, and RGB balance tables."""

from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

from .balance import temperature_balance
from .curves import (
    apply_curve_gamma,
    evaluate_curve_exact,
    identity_curve,
    is_identity_curve,
)
from .quick_tones import apply_quick_tones, quick_tones_are_identity
from .settings import OutputSettings


FS16 = 65535
HDR_TABLE_MAX = 4.0


def _evaluate_tone_curve(values: np.ndarray, points, gamma: float = 1.0) -> np.ndarray:
    """Keep legacy identity rounding independent of added straight points."""
    selected = identity_curve() if is_identity_curve(points) else points
    result = evaluate_curve_exact(values, selected)
    return apply_curve_gamma(result, values, points, gamma)


def _evaluate_tone_curve_ext(values: np.ndarray, points, gamma: float = 1.0) -> np.ndarray:
    """Evaluate a tone curve with smooth linear extrapolation past its top
    anchor so highlights > 1.0 are never hard-clipped before the final shoulder."""
    selected = identity_curve() if is_identity_curve(points) else points
    pts = np.asarray(selected, dtype=np.float64)
    x_top, y_top = float(pts[-1, 0]), float(pts[-1, 1])
    clamped = np.minimum(np.maximum(values, 0.0), 1.0).astype(np.float32)
    base = evaluate_curve_exact(clamped, selected).astype(np.float64)
    if gamma != 1.0:
        base = apply_curve_gamma(base.astype(np.float32), clamped, points, gamma).astype(np.float64)
    eps = min(0.02, (x_top - float(pts[0, 0])) * 0.25)
    if eps > 1e-6:
        probe = np.array([x_top - eps], dtype=np.float32)
        y_prev = float(evaluate_curve_exact(probe, selected)[0])
        if gamma != 1.0:
            y_prev = float(
                apply_curve_gamma(
                    np.array([y_prev], dtype=np.float32), probe, points, gamma
                )[0]
            )
        slope = max(0.0, (y_top - y_prev) / eps)
        base = np.where(values > x_top, y_top + (values - x_top) * slope, base)
    return np.maximum(base, 0.0)


def _apply_quick_tones_ext(values: np.ndarray, quick_tones) -> np.ndarray:
    """Apply quick tone sliders without clipping values above 1.0 (Whites
    continues smoothly above 1.0 and excess over 1.0 is preserved)."""
    whites, highlights, mids, shadows, blacks = (float(x) for x in quick_tones)
    vc = np.clip(values, 0.0, 1.0)
    over = np.maximum(values - 1.0, 0.0)
    if shadows != 0.0:
        vc = np.clip(vc + 0.12 * shadows * (vc * vc) * ((1.0 - vc) ** 6) * (65536.0 / 729.0), 0.0, 1.0)
    if mids != 0.0:
        vc = np.clip(vc + 0.15 * mids * (vc * vc) * ((1.0 - vc) ** 2) * 16.0, 0.0, 1.0)
    if highlights != 0.0:
        vc = np.clip(vc + 0.12 * highlights * (vc ** 6) * ((1.0 - vc) ** 2) * (65536.0 / 729.0), 0.0, 1.0)
    if blacks != 0.0:
        vc = np.clip(vc + 0.2 * blacks * ((1.0 - vc) ** 4), 0.0, 1.0)
    if whites != 0.0:
        vc = np.maximum(0.0, vc + 0.2 * whites * (vc ** 4))
    return vc + over


def build_hdr_tone_tables(
    settings: OutputSettings,
) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Build unclipped float32 tone tables over `[0.0, HDR_TABLE_MAX]` plus
    per-channel top slopes for single-shoulder post-output highlight recovery."""
    curves_are_identity = all(
        is_identity_curve(curve) for curve in settings.tone_curves
    ) and all(gamma == 1.0 for gamma in settings.curve_gamma)
    if (
        curves_are_identity
        and settings.brightness == 0.0
        and settings.contrast == 0.0
        and not np.any(settings.color_balance)
        and settings.temperature == 0.0
        and quick_tones_are_identity(settings.quick_tones)
    ):
        return None

    step = HDR_TABLE_MAX / float(FS16)
    inputs = np.arange(FS16 + 1, dtype=np.float64) * step
    quick_tones_on = not quick_tones_are_identity(settings.quick_tones)
    tables = np.empty((3, FS16 + 1), dtype=np.float32)
    top_slopes = np.empty(3, dtype=np.float32)
    effective_balance = settings.color_balance + temperature_balance(settings.temperature)
    master = settings.tone_curves[0]
    master_gamma = settings.curve_gamma[0]
    for channel in range(3):
        values = _evaluate_tone_curve_ext(
            inputs, settings.tone_curves[channel + 1], settings.curve_gamma[channel + 1]
        )
        exponent = float(2.0 ** (-float(effective_balance[channel])))
        if exponent != 1.0:
            values = np.power(np.maximum(values, 0.0), exponent)
        values = _evaluate_tone_curve_ext(values, master, master_gamma)
        if settings.contrast != 0.0:
            original = values
            factor = 1.0 + float(settings.contrast)
            adjusted = (original - 0.5) * factor + 0.5
            values = np.minimum(adjusted, 0.1 * original + 0.9)
        if settings.brightness != 0.0:
            values = np.power(
                np.maximum(values, 0.0),
                float(2.0 ** (-float(settings.brightness))),
            )
        if quick_tones_on:
            values = _apply_quick_tones_ext(values, settings.quick_tones)
        values = np.maximum(values, 0.0)
        tables[channel] = values.astype(np.float32)
        top_slopes[channel] = np.float32(
            max(0.0, float(values[-1] - values[-2]) / step)
        )
    return tables, top_slopes


def build_tone_tables(settings: OutputSettings) -> Optional[np.ndarray]:
    curves_are_identity = all(
        is_identity_curve(curve) for curve in settings.tone_curves
    ) and all(gamma == 1.0 for gamma in settings.curve_gamma)
    if (
        curves_are_identity
        and settings.brightness == 0.0
        and settings.contrast == 0.0
        and not np.any(settings.color_balance)
        and settings.temperature == 0.0
        and quick_tones_are_identity(settings.quick_tones)
    ):
        return None

    inputs = np.arange(FS16 + 1, dtype=np.float32) / FS16
    # The quick tone sliders run last, on the result of every other step, so
    # Whites and Blacks move the ends of the image that the user sees. The
    # per-channel curves still see the scan values that Auto black and Auto
    # white measure. With every slider at 0 this step is skipped, so the
    # tables stay exactly as they were before the sliders existed.
    quick_tones_on = not quick_tones_are_identity(settings.quick_tones)
    tables = np.empty((3, FS16 + 1), dtype=np.uint16)
    effective_balance = settings.color_balance + temperature_balance(settings.temperature)
    master = settings.tone_curves[0]
    master_gamma = settings.curve_gamma[0]
    for channel in range(3):
        values = _evaluate_tone_curve(
            inputs, settings.tone_curves[channel + 1], settings.curve_gamma[channel + 1]
        )
        exponent = np.float32(2.0 ** (-float(effective_balance[channel])))
        if exponent != 1.0:
            values = np.power(np.clip(values, 0.0, 1.0), exponent)
        values = _evaluate_tone_curve(values, master, master_gamma)
        if settings.contrast != 0.0:
            original = values
            factor = np.float32(1.0 + settings.contrast)
            adjusted = (original - np.float32(0.5)) * factor + np.float32(0.5)
            values = np.minimum(
                adjusted, np.float32(0.1) * original + np.float32(0.9)
            )
        if settings.brightness != 0.0:
            values = np.power(
                np.clip(values, 0.0, 1.0),
                np.float32(2.0 ** (-settings.brightness)),
            )
        if quick_tones_on:
            values = apply_quick_tones(
                np.clip(values, 0.0, 1.0), settings.quick_tones
            ).astype(np.float32)
        tables[channel] = np.rint(np.clip(values, 0.0, 1.0) * FS16).astype(
            np.uint16
        )
    return tables
