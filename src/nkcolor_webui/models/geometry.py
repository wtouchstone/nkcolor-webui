"""Saved crop and orientation state."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Tuple

from ._values import (
    EMPTY_MAPPING,
    boolean,
    extras_from,
    finite_float,
    integer,
    numeric_quad,
    require_mapping,
    thaw_json,
)


DEFAULT_CROP = (0.0, 0.0, 1.0, 1.0)
_FIELDS = (
    "quarter_turns",
    "flip_horizontal",
    "flip_vertical",
    "rotation",
    "crop",
    "crop_modified",
    "autocrop",
    "autocrop_buffer",
    "debug_crop",
)


@dataclass(frozen=True)
class GeometryState:
    quarter_turns: int = 0
    flip_horizontal: bool = False
    flip_vertical: bool = False
    rotation: float = 0.0
    crop: Tuple[float, float, float, float] = DEFAULT_CROP
    crop_modified: bool = False
    autocrop: bool = True
    autocrop_buffer: float = 0.0
    debug_crop: bool = False
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "GeometryState":
        data = require_mapping(value, "geometry")
        crop = numeric_quad(data.get("crop", DEFAULT_CROP), "geometry.crop")
        left, top, right, bottom = crop
        if not all(0.0 <= item <= 1.0 for item in crop):
            raise ValueError("geometry.crop values must be from 0 through 1")
        if right <= left or bottom <= top:
            raise ValueError("geometry.crop must have a positive width and height")
        rotation = finite_float(data.get("rotation", 0.0), "geometry.rotation")
        if rotation < -45.0 or rotation > 45.0:
            raise ValueError("geometry.rotation must be from -45 through 45")
        buffer_pixels = finite_float(
            data.get("autocrop_buffer", 0.0), "geometry.autocrop_buffer"
        )
        if buffer_pixels < 0.0 or buffer_pixels > 1000.0:
            raise ValueError("geometry.autocrop_buffer must be from 0 through 1000")
        return cls(
            quarter_turns=integer(
                data.get("quarter_turns", 0), "geometry.quarter_turns"
            )
            % 4,
            flip_horizontal=boolean(
                data.get("flip_horizontal", False), "geometry.flip_horizontal"
            ),
            flip_vertical=boolean(
                data.get("flip_vertical", False), "geometry.flip_vertical"
            ),
            rotation=rotation,
            crop=crop,
            crop_modified=boolean(
                data.get("crop_modified", False), "geometry.crop_modified"
            ),
            autocrop=boolean(data.get("autocrop", True), "geometry.autocrop"),
            autocrop_buffer=buffer_pixels,
            debug_crop=boolean(data.get("debug_crop", False), "geometry.debug_crop"),
            extra_fields=extras_from(data, _FIELDS),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "quarter_turns": self.quarter_turns,
                "flip_horizontal": self.flip_horizontal,
                "flip_vertical": self.flip_vertical,
                "rotation": self.rotation,
                "crop": list(self.crop),
                "crop_modified": self.crop_modified,
                "autocrop": self.autocrop,
                "autocrop_buffer": self.autocrop_buffer,
                "debug_crop": self.debug_crop,
            }
        )
        return result

