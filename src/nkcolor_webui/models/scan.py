"""Scanner frame request records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

from ._values import (
    EMPTY_MAPPING,
    boolean,
    extras_from,
    integer,
    optional_text,
    require_mapping,
    thaw_json,
)


DEFAULT_SCAN_QUARTER_TURNS = 3
_FIELDS = (
    "frame",
    "scan_index",
    "rect",
    "adjustment",
    "quarter_turns",
    "thumbnail",
    "preview",
    "replace_scan_capture_id",
)


def _scanner_rect(value: object) -> Optional[Tuple[int, int, int, int]]:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("scan frame rect must contain top, left, bottom, and right")
    top, left, bottom, right = tuple(integer(item, "scan frame rect") for item in value)
    if min(top, left, bottom, right) < 0:
        raise ValueError("scan frame rect values must not be negative")
    if bottom <= top or right <= left:
        raise ValueError("scan frame rect must have a positive height and width")
    return top, left, bottom, right


def _adjustment(value: object) -> int:
    if isinstance(value, (list, tuple)):
        if not value:
            raise ValueError("scan frame adjustment must not be an empty list")
        value = value[-1]
    return integer(value, "scan frame adjustment")


@dataclass(frozen=True)
class ScanFrameRequest:
    frame: int
    scan_index: Optional[int] = None
    rect: Optional[Tuple[int, int, int, int]] = None
    adjustment: int = 0
    quarter_turns: int = DEFAULT_SCAN_QUARTER_TURNS
    thumbnail: bool = False
    preview: bool = False
    replace_scan_capture_id: Optional[str] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScanFrameRequest":
        data = require_mapping(value, "scan frame")
        if "frame" not in data:
            raise ValueError("scan frame needs a frame number")
        frame = integer(data["frame"], "scan frame number")
        if frame < 1:
            raise ValueError("scan frame number must be at least 1")
        scan_index = data.get("scan_index")
        if scan_index in (None, ""):
            scan_index = None
        else:
            scan_index = integer(scan_index, "scan index")
            if scan_index < 0:
                raise ValueError("scan index must be a non-negative integer")
        replacement = optional_text(
            data.get("replace_scan_capture_id"), "replacement scan capture id"
        )
        if replacement == "":
            replacement = None
        return cls(
            frame=frame,
            scan_index=scan_index,
            rect=_scanner_rect(data.get("rect")),
            adjustment=_adjustment(data.get("adjustment", 0)),
            quarter_turns=integer(
                data.get("quarter_turns", DEFAULT_SCAN_QUARTER_TURNS),
                "scan frame quarter turns",
            )
            % 4,
            thumbnail=boolean(data.get("thumbnail", False), "scan frame thumbnail"),
            preview=boolean(data.get("preview", False), "scan frame preview"),
            replace_scan_capture_id=replacement,
            extra_fields=extras_from(data, _FIELDS),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "frame": self.frame,
                "rect": None if self.rect is None else list(self.rect),
                "adjustment": self.adjustment,
                "quarter_turns": self.quarter_turns,
                "thumbnail": self.thumbnail,
                "preview": self.preview,
                "replace_scan_capture_id": self.replace_scan_capture_id,
            }
        )
        if self.scan_index is not None:
            result["scan_index"] = self.scan_index
        return result
