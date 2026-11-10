"""Settings for edits applied after the post-CMS positive RGB image exists."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Tuple

import numpy as np

from .curves import (
    Curve,
    HueCurve,
    hue_identity_curve,
    identity_curve,
    normalize_curve,
    normalize_gamma,
    normalize_hue_curve,
)
from .hsl import hsl_values
from .quick_tones import IDENTITY as QUICK_TONES_IDENTITY, QuickTones, quick_tone_values


TONE_CHANNELS = ("master", "red", "green", "blue")


def _clamped(value: object, name: str, low: float, high: float) -> float:
    try:
        result = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        raise TypeError(f"{name} must be a number") from None
    if not np.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return float(np.clip(result, low, high))


@dataclass(frozen=True)
class OutputSettings:
    """Validated controls that operate on a 16-bit positive RGB image."""

    tone_curves: Tuple[Curve, Curve, Curve, Curve]
    brightness: float
    contrast: float
    color_balance: np.ndarray
    temperature: float
    luminance: float
    saturation: float
    vibrance: float
    hue: float
    lch_curves: Tuple[Curve, Curve, HueCurve]
    grading: np.ndarray
    # Nikon's master hue offset O (docs/research/32-nikon-hue-editor.md): every
    # hue turns by -O / 2 turns. From -1 to 1.
    hue_offset: float = 0.0
    # Nikon Scan's Curves gamma for master, red, green, and blue. 1 leaves the
    # curve unchanged. From 0.45 to 3.0 (``NikonScan4.ds`` MakeLut 0x10112cc5).
    curve_gamma: Tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    # Per-color hue, saturation, and luminance (``hsl.HSL_COLORS`` order),
    # each from -1 to 1. See ``hsl.py``.
    hsl: np.ndarray = field(
        default_factory=lambda: np.zeros((8, 3), dtype=np.float32)
    )
    # These are the quick tone sliders (``quick_tones.py``): whites,
    # highlights, mids, shadows, and blacks, each from -1 to 1. All 0 leaves
    # the image unchanged.
    quick_tones: QuickTones = QUICK_TONES_IDENTITY

    @classmethod
    def from_mapping(cls, value: Mapping[str, object]) -> "OutputSettings":
        """Validate the ``output`` object of a saved edit."""
        if not isinstance(value, Mapping):
            raise TypeError("output settings must be an object")
        raw_curves = value.get("curves", {})
        if not isinstance(raw_curves, Mapping):
            raise TypeError("output curves must be an object")
        tone_curves = tuple(
            normalize_curve(raw_curves.get(name, identity_curve()))
            for name in TONE_CHANNELS
        )
        raw_gamma = value.get("curve_gamma", {})
        if not isinstance(raw_gamma, Mapping):
            raise TypeError("curve gamma must be an object")
        curve_gamma = tuple(
            normalize_gamma(raw_gamma.get(name, 1.0), f"{name} curve gamma")
            for name in TONE_CHANNELS
        )
        raw_lch = value.get("lch", {})
        if not isinstance(raw_lch, Mapping):
            raise TypeError("LCH settings must be an object")
        raw_hue = raw_lch.get("hue", hue_identity_curve())
        if tuple(tuple(float(item) for item in point) for point in raw_hue) == identity_curve():
            raw_hue = hue_identity_curve()
        lch_curves = (
            normalize_curve(raw_lch.get("lightness", identity_curve())),
            normalize_curve(raw_lch.get("chroma", identity_curve())),
            normalize_hue_curve(raw_hue),
        )
        raw_grading = value.get("grading", {})
        if not isinstance(raw_grading, Mapping):
            raise TypeError("color grading must be an object")
        grading = np.asarray(
            [
                raw_grading.get(name, (0.0, 0.0))
                for name in ("shadows", "midtones", "highlights")
            ],
            dtype=np.float32,
        ).reshape(3, 2)
        grading[:, 0] = np.mod(grading[:, 0], 360.0)
        grading[:, 1] = np.clip(grading[:, 1], 0.0, 1.0)
        color_balance = np.asarray(
            value.get("balance", (0.0, 0.0, 0.0)), dtype=np.float32
        ).reshape(3)
        color_balance = np.clip(color_balance, -1.0, 1.0)
        if not np.isfinite(color_balance).all() or not np.isfinite(grading).all():
            raise ValueError("output edit values must be finite")
        color_balance.setflags(write=False)
        grading.setflags(write=False)
        hsl = hsl_values(value.get("hsl"))
        hsl.setflags(write=False)
        return cls(
            tone_curves=tone_curves,  # type: ignore[arg-type]
            brightness=_clamped(value.get("brightness", 0.0), "brightness", -1.0, 1.0),
            contrast=_clamped(value.get("contrast", 0.0), "contrast", -1.0, 1.0),
            color_balance=color_balance,
            temperature=_clamped(value.get("temperature", 0.0), "temperature", -1.0, 1.0),
            luminance=_clamped(value.get("luminance", 0.0), "luminance", -1.0, 1.0),
            saturation=_clamped(value.get("saturation", 0.0), "saturation", -1.0, 1.0),
            vibrance=_clamped(value.get("vibrance", 0.0), "vibrance", -1.0, 1.0),
            hue=_clamped(value.get("hue", 0.0), "hue", -1.0, 1.0),
            lch_curves=lch_curves,  # type: ignore[arg-type]
            grading=grading,
            hue_offset=_clamped(raw_lch.get("hue_offset", 0.0), "hue offset", -1.0, 1.0),
            curve_gamma=curve_gamma,  # type: ignore[arg-type]
            hsl=hsl,
            quick_tones=quick_tone_values(value.get("quick_tones")),
        )

    @classmethod
    def from_edit(cls, edit: Mapping[str, object]) -> "OutputSettings":
        """Validate the ``output`` object inside one complete edit payload."""
        if not isinstance(edit, Mapping):
            raise TypeError("edit settings must be an object")
        output = edit.get("output", {})
        if not isinstance(output, Mapping):
            raise ValueError("output must be an object")
        return cls.from_mapping(output)


def coerce_output_settings(value: object) -> OutputSettings:
    """Accept validated settings or an ``output`` mapping."""
    if isinstance(value, OutputSettings):
        return value
    if isinstance(value, Mapping):
        return OutputSettings.from_mapping(value)
    raise TypeError("output settings must be OutputSettings or an output object")
