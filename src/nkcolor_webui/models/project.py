"""Project item records returned by the Web UI API."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional

from ._values import (
    EMPTY_MAPPING,
    boolean,
    extras_from,
    integer,
    optional_integer,
    optional_text,
    require_mapping,
    text,
    thaw_json,
)


_FIELDS = (
    "id",
    "name",
    "active",
    "process",
    "nikon_available",
    "nikon_note",
    "infrared_available",
    "super_fine",
    "monochrome",
    "warning",
    "render_warning",
    "preview",
    "frame",
    "frame_offset",
    "frame_rotation",
    "prepared",
    "cache_ready",
    "cache_error",
    "thumbnail_version",
    "scan_hash",
)


@dataclass(frozen=True)
class ProjectItemApiRecord:
    id: str
    name: str
    active: bool = False
    process: Optional[str] = None
    nikon_available: bool = False
    #: Marks an exact Nikon pipeline that is not validated (2026-11-13)
    nikon_note: Optional[str] = None
    infrared_available: bool = False
    super_fine: bool = False
    #: A black and white negative that ends in the Grayscale mix (2026-11-17)
    monochrome: bool = False
    warning: Optional[str] = None
    #: A problem the render worked around; the frame still renders (2026-11-07)
    render_warning: Optional[str] = None
    preview: bool = False
    frame: Optional[int] = None
    frame_offset: Optional[int] = None
    frame_rotation: Optional[int] = None
    prepared: bool = False
    cache_ready: bool = False
    cache_error: Optional[str] = None
    thumbnail_version: int = 0
    #: The scan pixels' hash. A rescan writes the same file, so it keeps its
    #: ID; the browser keys its pixels and thumbnails on this too (user,
    #: 2026-12-02: "rescanning is a necessary part of the flow")
    scan_hash: Optional[str] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ProjectItemApiRecord":
        data = require_mapping(value, "project item")
        if "id" not in data or "name" not in data:
            raise ValueError("project item needs id and name")
        item_id = text(data["id"], "project item id", empty=False)
        name = text(data["name"], "project item name", empty=False)
        frame = optional_integer(data.get("frame"), "project item frame")
        if frame is not None and frame < 0:
            raise ValueError("project item frame must not be negative")
        frame_rotation = optional_integer(
            data.get("frame_rotation"), "project item frame rotation"
        )
        if frame_rotation is not None and frame_rotation not in range(4):
            raise ValueError("project item frame rotation must be from 0 through 3")
        thumbnail_version = integer(
            data.get("thumbnail_version", 0), "project item thumbnail version"
        )
        if thumbnail_version < 0:
            raise ValueError("project item thumbnail version must not be negative")
        return cls(
            id=item_id,
            name=name,
            active=boolean(data.get("active", False), "project item active"),
            process=optional_text(data.get("process"), "project item process"),
            nikon_available=boolean(
                data.get("nikon_available", False), "project item Nikon availability"
            ),
            nikon_note=optional_text(data.get("nikon_note"), "project item Nikon note"),
            infrared_available=boolean(
                data.get("infrared_available", False),
                "project item infrared availability",
            ),
            super_fine=boolean(data.get("super_fine", False), "project item Super Fine"),
            monochrome=boolean(data.get("monochrome", False), "project item monochrome"),
            warning=optional_text(data.get("warning"), "project item warning"),
            render_warning=optional_text(
                data.get("render_warning"), "project item render warning"
            ),
            preview=boolean(data.get("preview", False), "project item preview"),
            frame=frame,
            frame_offset=optional_integer(
                data.get("frame_offset"), "project item frame offset"
            ),
            frame_rotation=frame_rotation,
            prepared=boolean(data.get("prepared", False), "project item prepared"),
            cache_ready=boolean(
                data.get("cache_ready", False), "project item cache readiness"
            ),
            cache_error=optional_text(
                data.get("cache_error"), "project item cache error"
            ),
            thumbnail_version=thumbnail_version,
            scan_hash=optional_text(data.get("scan_hash"), "project item scan hash"),
            extra_fields=extras_from(data, _FIELDS),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "id": self.id,
                "name": self.name,
                "active": self.active,
                "process": self.process,
                "nikon_available": self.nikon_available,
                "infrared_available": self.infrared_available,
                "warning": self.warning,
                "preview": self.preview,
                "frame": self.frame,
                "frame_offset": self.frame_offset,
                "frame_rotation": self.frame_rotation,
                "prepared": self.prepared,
                "cache_ready": self.cache_ready,
                "cache_error": self.cache_error,
                "thumbnail_version": self.thumbnail_version,
            }
        )
        # Sent only when known, so other items keep their earlier shape
        if self.scan_hash:
            result["scan_hash"] = self.scan_hash
        # Sent only for a scan known to be Super Fine (2026-11-06)
        if self.super_fine:
            result["super_fine"] = True
        # Sent only for a black and white negative (2026-11-17)
        if self.monochrome:
            result["monochrome"] = True
        # Sent only when set, so other items keep their earlier shape
        if self.nikon_note:
            result["nikon_note"] = self.nikon_note
        # Sent only when the render worked around a problem (2026-11-07)
        if self.render_warning:
            result["render_warning"] = self.render_warning
        return result
