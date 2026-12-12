"""Validated records for Web UI JSON files."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

from ._values import (
    EMPTY_MAPPING,
    boolean,
    extras_from,
    freeze_mapping,
    integer,
    require_mapping,
    text,
    thaw_json,
)
from .requests import EditInput


IMAGE_EDIT_FORMAT = "nkcolor-image-edits-v1"
PRECAL_PRESET_FORMAT = "nkcolor-precalibration-v1"
ROLL_PRECALIBRATION_FORMAT = "nkcolor-roll-precalibration-v1"
SCAN_PRESET_FORMAT = "nkcolor-scan-preset-v1"


@dataclass(frozen=True)
class ImageEditRecord:
    edit: Optional[Mapping[str, object]] = None
    geometry_draft: Optional[Mapping[str, object]] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ImageEditRecord":
        data = require_mapping(value, "image edit")
        if data.get("format") != IMAGE_EDIT_FORMAT:
            raise ValueError("unsupported image edit format")
        edit = data.get("edit")
        draft = data.get("geometry_draft")
        if edit is None and draft is None:
            raise ValueError("image edit needs an edit or geometry draft")
        return cls(
            edit=None if edit is None else freeze_mapping(edit, "image edit values"),
            geometry_draft=(
                None if draft is None else freeze_mapping(draft, "geometry draft")
            ),
            extra_fields=extras_from(data, ("format", "edit", "geometry_draft")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["format"] = IMAGE_EDIT_FORMAT
        if self.edit is not None:
            result["edit"] = thaw_json(self.edit)
        if self.geometry_draft is not None:
            result["geometry_draft"] = thaw_json(self.geometry_draft)
        return result


@dataclass(frozen=True)
class FramePlacementRecord:
    frame: int
    adjustment: int
    rect: Optional[Tuple[int, int, int, int]]
    quarter_turns: int
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "FramePlacementRecord":
        data = require_mapping(value, "frame placement")
        if "frame" not in data or "adjustment" not in data:
            raise ValueError("frame placement needs frame and adjustment")
        raw_rect = data.get("rect")
        rect = None
        if raw_rect is not None:
            if not isinstance(raw_rect, (list, tuple)) or len(raw_rect) != 4:
                raise ValueError("frame placement rect must contain four integers")
            rect = tuple(integer(item, "frame placement rect") for item in raw_rect)
        return cls(
            frame=integer(data["frame"], "frame placement frame"),
            adjustment=integer(data["adjustment"], "frame placement adjustment"),
            rect=rect,  # type: ignore[arg-type]
            quarter_turns=integer(
                data.get("quarter_turns", 3), "frame placement quarter turns"
            ) % 4,
            extra_fields=extras_from(
                data, ("frame", "adjustment", "rect", "quarter_turns")
            ),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "frame": self.frame,
                "adjustment": self.adjustment,
                "rect": None if self.rect is None else list(self.rect),
                "quarter_turns": self.quarter_turns,
            }
        )
        return result


@dataclass(frozen=True)
class SharedStateFileRecord:
    """The shared state file, including its legacy unwrapped form."""

    state: Mapping[str, object]
    wrapped: bool = True
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "SharedStateFileRecord":
        data = require_mapping(value, "shared state file")
        if "state" not in data:
            return cls(
                state=freeze_mapping(data, "legacy shared state"),
                wrapped=False,
            )
        return cls(
            state=freeze_mapping(data["state"], "shared state file value"),
            wrapped=True,
            extra_fields=extras_from(data, ("state",)),
        )

    def to_mapping(self) -> dict:
        state = thaw_json(self.state)
        assert isinstance(state, dict)
        if not self.wrapped:
            return state
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["state"] = state
        return result


def _optional_preset_film(value: object) -> Optional[Mapping[str, object]]:
    if value is None:
        return None
    data = require_mapping(value, "preset film settings")
    film_type = text(data.get("type", "c41"), "film type")
    if film_type not in ("c41", "ecn2"):
        raise ValueError("film type must be c41 or ecn2")
    balance = text(data.get("balance", "daylight"), "film balance")
    if balance not in ("daylight", "tungsten"):
        raise ValueError("film balance must be daylight or tungsten")
    ecn2_development = (
        boolean(data.get("ecn2_development", False), "ecn2_development")
        if film_type == "c41"
        else False
    )
    return freeze_mapping(
        {
            "type": film_type,
            "ecn2_development": ecn2_development,
            "balance": balance,
        },
        "preset film settings",
    )


@dataclass(frozen=True)
class PrecalPresetFileRecord:
    stock: str
    development: str
    edit: EditInput
    film: Optional[Mapping[str, object]] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "PrecalPresetFileRecord":
        data = require_mapping(value, "Pre-calibration preset file")
        if data.get("format") != PRECAL_PRESET_FORMAT:
            raise ValueError("unsupported Pre-calibration preset format")
        stock = text(data.get("stock", ""), "preset stock").strip()
        development = text(data.get("development", ""), "preset development").strip()
        if not stock or not development:
            raise ValueError("preset stock and development must not be blank")
        film = _optional_preset_film(data.get("film"))
        edit_fields = {
            key: item
            for key, item in data.items()
            if key not in ("format", "stock", "development", "film")
        }
        return cls(
            stock=stock,
            development=development,
            edit=EditInput.from_mapping(edit_fields),
            film=film,
        )

    def to_mapping(self) -> dict:
        result = {
            "format": PRECAL_PRESET_FORMAT,
            "stock": self.stock,
            "development": self.development,
        }
        result.update(self.edit.to_mapping())
        if self.film is not None:
            result["film"] = thaw_json(self.film)
        return result


@dataclass(frozen=True)
class ScanPresetFileRecord:
    name: str
    settings: Mapping[str, object]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScanPresetFileRecord":
        data = require_mapping(value, "scan preset file")
        if data.get("format") != SCAN_PRESET_FORMAT:
            raise ValueError("unsupported scan preset format")
        name = text(data.get("name", ""), "scan preset name").strip()
        if not name:
            raise ValueError("scan preset name must not be blank")
        return cls(
            name=name,
            settings=freeze_mapping(data.get("settings", {}), "scan preset settings"),
            extra_fields=extras_from(data, ("format", "name", "settings")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "format": SCAN_PRESET_FORMAT,
                "name": self.name,
                "settings": thaw_json(self.settings),
            }
        )
        return result


@dataclass(frozen=True)
class RollPrecalibrationRecord:
    """One roll's pre-calibration settings, indexed by its project folder."""

    folder: str
    edit: EditInput

    @classmethod
    def from_mapping(cls, value: object) -> "RollPrecalibrationRecord":
        data = require_mapping(value, "roll pre-calibration record")
        if data.get("format") != ROLL_PRECALIBRATION_FORMAT:
            raise ValueError("unsupported roll pre-calibration format")
        folder = text(data.get("folder", ""), "roll pre-calibration folder").strip()
        if not folder:
            raise ValueError("roll pre-calibration folder must not be blank")
        edit_fields = {
            key: item
            for key, item in data.items()
            if key not in ("format", "folder")
        }
        return cls(
            folder=folder,
            edit=EditInput.from_mapping(edit_fields),
        )

    def to_mapping(self) -> dict:
        result = {
            "format": ROLL_PRECALIBRATION_FORMAT,
            "folder": self.folder,
        }
        result.update(self.edit.to_mapping())
        return result
