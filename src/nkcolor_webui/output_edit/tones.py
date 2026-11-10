"""Output curve, brightness, contrast, and RGB balance tables."""

from __future__ import annotations

from typing import Optional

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


def _evaluate_tone_curve(values: np.ndarray, points, gamma: float = 1.0) -> np.ndarray:
    """Keep legacy identity rounding independent of added straight points."""
    selected = identity_curve() if is_identity_curve(points) else points
    result = evaluate_curve_exact(values, selected)
    return apply_curve_gamma(result, values, points, gamma)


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
