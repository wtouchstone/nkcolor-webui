"""Validated requests used by the edit and geometry API routes."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Mapping, Optional, Tuple

import numpy as np

from nkcolor.nikon.edit import EditSettings

from ..output_edit import OutputSettings

from ._values import (
    EMPTY_MAPPING,
    boolean,
    extras_from,
    finite_float,
    freeze_mapping,
    integer,
    require_mapping,
    text,
    thaw_json,
)
from .geometry import GeometryState


def _readonly_edit_settings(settings: EditSettings) -> EditSettings:
    for value in (
        settings.matrix,
        settings.density_bounds,
    ):
        if isinstance(value, np.ndarray):
            value.setflags(write=False)
    return settings


@dataclass(frozen=True)
class EditInput:
    """One edit payload and the matching validated nkcolor settings."""

    settings: EditSettings
    fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "EditInput":
        data = require_mapping(value, "edit")
        settings = _readonly_edit_settings(EditSettings.from_mapping(data))
        # nkcolor ignores output edits; the output-edit stage validates them.
        OutputSettings.from_edit(data)
        return cls(settings=settings, fields=freeze_mapping(data, "edit"))

    def to_mapping(self) -> dict:
        result = thaw_json(self.fields)
        assert isinstance(result, dict)
        return result


_RENDER_FIELDS = (
    "quality",
    "preview_resolution",
    "edit_preview_pixels",
    "client_geometry",
    "geometry",
)


@dataclass(frozen=True)
class RenderRequest:
    edit: EditInput
    quality: str = "draft"
    preview_resolution: str = "fast"
    edit_preview_pixels: int = 1800
    client_geometry: bool = False
    geometry: GeometryState = field(default_factory=lambda: GeometryState.from_mapping({}))

    @classmethod
    def from_mapping(cls, value: object) -> "RenderRequest":
        data = require_mapping(value, "render request")
        quality = text(data.get("quality", "draft"), "render quality")
        if quality not in ("draft", "display", "editor"):
            raise ValueError("render quality must be draft, display, or editor")
        preview_resolution = text(
            data.get("preview_resolution", "fast"), "preview resolution"
        )
        if preview_resolution not in ("fast", "full"):
            raise ValueError("preview resolution must be fast or full")
        preview_pixels = integer(
            data.get("edit_preview_pixels", 1800), "edit preview pixels"
        )
        if preview_pixels < 280 or preview_pixels > 2400:
            raise ValueError("edit preview pixels must be from 280 through 2400")
        edit_data = {key: item for key, item in data.items() if key not in _RENDER_FIELDS}
        return cls(
            edit=EditInput.from_mapping(edit_data),
            quality=quality,
            preview_resolution=preview_resolution,
            edit_preview_pixels=preview_pixels,
            client_geometry=boolean(
                data.get("client_geometry", False), "client geometry"
            ),
            geometry=GeometryState.from_mapping(data.get("geometry", {})),
        )

    def to_mapping(self) -> dict:
        result = self.edit.to_mapping()
        result.update(
            {
                "quality": self.quality,
                "preview_resolution": self.preview_resolution,
                "edit_preview_pixels": self.edit_preview_pixels,
                "client_geometry": self.client_geometry,
                "geometry": self.geometry.to_mapping(),
            }
        )
        return result


def _point(value: object, name: str) -> Tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{name} must contain x and y")
    x, y = (finite_float(item, name) for item in value)
    if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
        raise ValueError(f"{name} must be inside the image")
    return x, y


def _density_bounds(value: object) -> Tuple[Tuple[float, float], ...]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError("density bounds must contain three channel pairs")
    result = []
    for pair in value:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("each density bound must contain a low and high value")
        low, high = (finite_float(item, "density bounds") for item in pair)
        if high <= low:
            raise ValueError("each density bound must have a low value below its high value")
        result.append((low, high))
    return tuple(result)


@dataclass(frozen=True)
class PrecalPointRequest:
    """One point of a Pre-calibration card (user request, 2026-11-23): the
    hover readout on the density curve, and the grey dropper (``grey``)."""

    capture_id: str
    point: Tuple[float, float]
    density_bounds: Tuple[Tuple[float, float], ...]
    grey: bool = False
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "PrecalPointRequest":
        data = require_mapping(value, "pre-calibration point request")
        for name in ("capture_id", "point", "density_bounds"):
            if name not in data:
                raise ValueError(f"pre-calibration point request needs {name.replace('_', ' ')}")
        grey = data.get("grey", False)
        if not isinstance(grey, bool):
            raise ValueError("pre-calibration point grey must be true or false")
        capture_id = data["capture_id"]
        if not isinstance(capture_id, str) or not capture_id:
            raise ValueError("pre-calibration point request needs capture id")
        return cls(
            capture_id=capture_id,
            point=_point(data["point"], "pre-calibration point"),
            density_bounds=_density_bounds(data["density_bounds"]),
            grey=grey,
            extra_fields=extras_from(data, ("capture_id", "point", "density_bounds", "grey")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({
            "capture_id": self.capture_id,
            "point": list(self.point),
            "density_bounds": [list(pair) for pair in self.density_bounds],
            "grey": self.grey,
        })
        return result


@dataclass(frozen=True)
class PixelProbeRequest:
    point: Tuple[float, float]
    geometry: GeometryState
    density_bounds: Tuple[Tuple[float, float], ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "PixelProbeRequest":
        data = require_mapping(value, "pixel probe request")
        if "point" not in data:
            raise ValueError("pixel probe request needs a point")
        if "geometry" not in data:
            raise ValueError("pixel probe request needs geometry")
        if "density_bounds" not in data:
            raise ValueError("pixel probe request needs density bounds")
        return cls(
            point=_point(data["point"], "pixel probe point"),
            geometry=GeometryState.from_mapping(data["geometry"]),
            density_bounds=_density_bounds(data["density_bounds"]),
            extra_fields=extras_from(data, ("point", "geometry", "density_bounds")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "point": list(self.point),
                "geometry": self.geometry.to_mapping(),
                "density_bounds": [list(pair) for pair in self.density_bounds],
            }
        )
        return result


@dataclass(frozen=True)
class BuilderViewRequest:
    edit: EditInput
    channel: int = 0

    @classmethod
    def from_mapping(cls, value: object) -> "BuilderViewRequest":
        data = require_mapping(value, "builder request")
        channel = integer(data.get("channel", 0), "builder channel")
        if channel not in range(3):
            raise ValueError("builder channel must be from 0 through 2")
        return cls(
            edit=EditInput.from_mapping(
                {key: item for key, item in data.items() if key != "channel"}
            ),
            channel=channel,
        )

    def to_mapping(self) -> dict:
        result = self.edit.to_mapping()
        result["channel"] = self.channel
        return result


def _line(value: object, name: str) -> Tuple[float, float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(f"{name} must contain two points")
    result = tuple(finite_float(item, name) for item in value)
    return result  # type: ignore[return-value]


@dataclass(frozen=True)
class LevelRequest:
    mode: str
    line: Optional[Tuple[float, float, float, float]] = None
    lines: Tuple[Tuple[float, float, float, float], ...] = ()
    center_x: Optional[float] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "LevelRequest":
        data = require_mapping(value, "level request")
        mode = text(data.get("mode", ""), "level mode")
        if mode not in ("horizontal", "vertical", "guided"):
            raise ValueError("level mode must be horizontal, vertical, or guided")
        line = _line(data.get("line"), "level line") if mode == "horizontal" else None
        if line is not None and line[0] == line[2] and line[1] == line[3]:
            raise ValueError("level line is too short")
        lines: Tuple[Tuple[float, float, float, float], ...] = ()
        center_x = None
        if mode in ("vertical", "guided"):
            raw_lines = data.get("lines")
            if not isinstance(raw_lines, (list, tuple)) or not raw_lines:
                raise ValueError("level lines must contain at least one line")
            lines = tuple(_line(item, "level line") for item in raw_lines)
            center_x = finite_float(data.get("center_x"), "level center x")
            if mode == "vertical" and not any(abs(item[3] - item[1]) >= 2.0 for item in lines):
                raise ValueError("level lines need at least one vertical guide")
            if mode == "guided" and not any(
                math.hypot(item[2] - item[0], item[3] - item[1]) >= 2.0
                for item in lines
            ):
                raise ValueError("level lines need at least one usable guide")
        return cls(
            mode=mode,
            line=line,
            lines=lines,
            center_x=center_x,
            extra_fields=extras_from(data, ("mode", "line", "lines", "center_x")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["mode"] = self.mode
        if self.line is not None:
            result["line"] = list(self.line)
        if self.lines:
            result["lines"] = [list(line) for line in self.lines]
        if self.center_x is not None:
            result["center_x"] = self.center_x
        return result
