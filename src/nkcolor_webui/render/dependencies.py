"""Immutable keys for each stage of the image render path."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Hashable, Mapping, Tuple

import numpy as np

from nkcolor.nikon import EditSettings
from ..models.geometry import GeometryState
from ..output_edit import OutputSettings


def _curve(value) -> tuple:
    # Tone curve points are (x, y); Nikon hue points are (x, v, w).
    return tuple(tuple(float(item) for item in point) for point in value)


def _array_tuple(value: np.ndarray) -> tuple:
    return tuple(float(item) for item in np.asarray(value).reshape(-1))


def _canonical(value: object) -> Hashable:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("cache-key numbers must be finite")
        return value
    if isinstance(value, Mapping):
        return tuple(sorted((str(key), _canonical(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_canonical(item) for item in value)
    if isinstance(value, np.generic):
        return _canonical(value.item())
    raise TypeError(f"unsupported cache-key value: {type(value).__name__}")


@dataclass(frozen=True)
class SourceKey:
    capture_id: str
    revision: str
    quality: str

    def __post_init__(self) -> None:
        if not str(self.capture_id):
            raise ValueError("the source capture ID must not be empty")
        if not str(self.revision):
            raise ValueError("the source revision must not be empty")
        if self.quality not in ("draft", "display", "editor", "full"):
            raise ValueError("unknown source quality")


@dataclass(frozen=True)
class PrecalibrationKey:
    source: SourceKey
    infrared_dust: str
    curves: Tuple[tuple, tuple, tuple]
    matrix: tuple
    density_bounds: object
    analysis_rect: object
    inversion_balance: object = None
    #: The LS-5000 black mode (``nkcolor.nikon.ls5000_black``); "off" is Nikon's.
    ls5000_black: str = "off"
    #: Shadow colour roll-off toward grey near film base; False is Nikon's.
    shadow_rolloff: bool = False
    #: Explicit optical full-image dust detection; False does not auto-detect.
    optical_dust_detect: bool = False
    #: Selectable optical dust auto-detector ("heuristic" or "ml").
    optical_dust_model: str = "ml"
    #: Painted dust strokes: ((points), size, erase) each; () paints nothing.
    dust_strokes: object = ()

    @classmethod
    def from_payload(cls, source: SourceKey, payload: Mapping[str, object]):
        settings = EditSettings.from_mapping(payload)
        return cls(
            source=source,
            infrared_dust=settings.infrared_dust,
            optical_dust_detect=settings.optical_dust_detect,
            optical_dust_model=settings.optical_dust_model,
            dust_strokes=tuple(
                (
                    tuple(stroke["points"]),
                    stroke["size"],
                    stroke["erase"],
                    bool(stroke.get("raw", False)),
                    str(stroke.get("polarity", "light")),
                )
                for stroke in settings.dust_strokes
            ),
            curves=tuple(_curve(value) for value in settings.curves),
            matrix=_array_tuple(settings.matrix),
            density_bounds=(
                None
                if settings.density_bounds is None
                else _array_tuple(settings.density_bounds)
            ),
            analysis_rect=settings.analysis_rect,
            inversion_balance=settings.inversion_balance,
            ls5000_black=settings.ls5000_black,
            shadow_rolloff=settings.shadow_rolloff,
        )


@dataclass(frozen=True)
class InversionKey:
    precalibration: PrecalibrationKey
    highlight_recovery: bool
    recovery_geometry: object

    @classmethod
    def from_payload(
        cls,
        precalibration: PrecalibrationKey,
        payload: Mapping[str, object],
    ):
        settings = EditSettings.from_mapping(payload)
        recovery_geometry = None
        if settings.highlight_recovery:
            geometry = GeometryState.from_mapping(payload.get("geometry", {}))
            recovery_geometry = (
                geometry.quarter_turns,
                geometry.flip_horizontal,
                geometry.flip_vertical,
                geometry.rotation,
                geometry.crop,
                geometry.crop_modified,
                geometry.autocrop,
                geometry.autocrop_buffer,
            )
        return cls(
            precalibration=precalibration,
            highlight_recovery=settings.highlight_recovery,
            recovery_geometry=recovery_geometry,
        )


@dataclass(frozen=True)
class DragKey:
    inversion: InversionKey
    gem: int
    roc: int

    @classmethod
    def from_payload(cls, inversion: InversionKey, payload: Mapping[str, object]):
        settings = EditSettings.from_mapping(payload)
        return cls(
            inversion=inversion,
            gem=int(settings.enhancement.gem),
            roc=int(settings.enhancement.roc),
        )


@dataclass(frozen=True)
class DeeKey:
    drag: DragKey
    settings: tuple

    @classmethod
    def from_payload(cls, drag: DragKey, payload: Mapping[str, object]):
        settings = EditSettings.from_mapping(payload)
        return cls(drag=drag, settings=settings.enhancement.dee.cache_key())


@dataclass(frozen=True)
class CmsKey:
    dee: DeeKey
    enabled: bool

    @classmethod
    def from_payload(cls, dee: DeeKey, payload: Mapping[str, object]):
        settings = EditSettings.from_mapping(payload)
        return cls(dee=dee, enabled=settings.cms)


@dataclass(frozen=True)
class FringeKey:
    """The colour fringe correction after CMS (Edit, Lens correction,
    2026-11-11): the token of the measurement it applies."""

    cms: CmsKey
    measurement: str


def after_cms(cms: CmsKey, payload: Mapping[str, object]):
    """The key of the picture before the output edits: ``cms`` itself, or a
    ``FringeKey`` on it when the payload carries a colour fringe measurement.
    Without one, every key stays as it was before the correction existed."""
    token = payload.get("_fringe")
    return FringeKey(cms=cms, measurement=str(token)) if token else cms


@dataclass(frozen=True)
class OutputKey:
    #: The key of the picture the output edits start from: a ``CmsKey``, or
    #: a ``FringeKey`` when the colour fringe correction is on.
    cms: object
    apply_output: bool
    settings: object

    @classmethod
    def from_payload(
        cls,
        cms,
        payload: Mapping[str, object],
        *,
        apply_output: bool,
    ):
        if not apply_output:
            return cls(cms=cms, apply_output=False, settings=None)
        output = OutputSettings.from_mapping(payload.get("output", {}))
        settings = (
            tuple(_curve(value) for value in output.tone_curves),
            output.brightness,
            output.contrast,
            _array_tuple(output.color_balance),
            output.temperature,
            output.luminance,
            output.saturation,
            output.vibrance,
            output.hue,
            tuple(_curve(value) for value in output.lch_curves),
            _array_tuple(output.grading),
            output.hue_offset,
        )
        if output.curve_gamma != (1.0, 1.0, 1.0, 1.0):
            # Only a changed gamma extends the key, so older keys stay valid.
            settings += (output.curve_gamma,)
        if output.hsl.any():
            # Only set HSL values extend the key, so older keys stay valid.
            settings += (("hsl", _array_tuple(output.hsl)),)
        if any(output.quick_tones):
            # Only set quick tone sliders extend the key, so older keys stay valid.
            settings += (("quick_tones", output.quick_tones),)
        if payload.get("highlight_recovery"):
            try:
                knee = float(payload.get("highlight_recovery_knee", 0.90))
            except (TypeError, ValueError):
                knee = 0.90
            knee = max(0.50, min(0.95, knee))
            if abs(knee - 0.90) > 1e-6:
                settings += (("highlight_recovery_knee", round(knee, 4)),)
        return cls(cms=cms, apply_output=True, settings=settings)


@dataclass(frozen=True)
class GeometryKey:
    output: OutputKey
    settings: tuple

    @classmethod
    def from_payload(cls, output: OutputKey, payload: Mapping[str, object]):
        geometry = GeometryState.from_mapping(payload.get("geometry", {}))
        return cls(
            output=output,
            settings=(
                geometry.quarter_turns,
                geometry.flip_horizontal,
                geometry.flip_vertical,
                geometry.rotation,
                geometry.crop,
                geometry.crop_modified,
                geometry.autocrop,
                geometry.autocrop_buffer,
                geometry.debug_crop,
            ),
        )


@dataclass(frozen=True)
class EncodeKey:
    geometry: GeometryKey
    format: str
    options: Hashable

    @classmethod
    def from_options(
        cls,
        geometry: GeometryKey,
        *,
        format: str,
        options: Mapping[str, object],
    ):
        normalized = str(format).strip().lower()
        if not normalized:
            raise ValueError("the encode format must not be empty")
        if not isinstance(options, Mapping):
            raise TypeError("encode options must be an object")
        return cls(geometry=geometry, format=normalized, options=_canonical(options))


__all__ = (
    "SourceKey",
    "PrecalibrationKey",
    "InversionKey",
    "DragKey",
    "DeeKey",
    "CmsKey",
    "FringeKey",
    "after_cms",
    "OutputKey",
    "GeometryKey",
    "EncodeKey",
)
