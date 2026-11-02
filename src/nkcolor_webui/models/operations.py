"""Validated requests for presets, client previews, exports, and debug events."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Mapping, Optional, Tuple
from urllib.parse import urlsplit

from ._values import (
    EMPTY_MAPPING,
    boolean,
    extras_from,
    finite_float,
    freeze_json,
    freeze_mapping,
    integer,
    optional_text,
    require_mapping,
    text,
    thaw_json,
)
from .geometry import GeometryState
from .requests import EditInput


DEFAULT_EXPORT_NAME_TEMPLATE = "{{original name}}_edited"
SCAN_PRESET_SETTING_KEYS = (
    "film",
    "format",
    "dpi",
    "previewDpi",
    "samples",
    "superfine",
    "bandingCorrection",
    "irDustRemoval",
    "dustQuality",
    "whiteBalance",
    "lockAe",
    "meter",
    "nikonMeter",
    "focusMode",
    "focusX",
    "focusY",
    "focusPosition",
    "forceAutofocus",
    "exposureR",
    "exposureG",
    "exposureB",
    "lockPipeline",
    "saveThumbnail",
)


@dataclass(frozen=True)
class RollNegativeModeRequest:
    mode: str

    @classmethod
    def from_mapping(cls, value: object) -> "RollNegativeModeRequest":
        data = require_mapping(value, "roll slope mode request")
        if "mode" not in data:
            raise ValueError("roll slope mode request needs mode")
        mode = text(data["mode"], "roll slope mode")
        if mode not in ("off", "roll"):
            raise ValueError("roll slope mode must be off or roll")
        return cls(mode=mode)

    def to_mapping(self) -> dict:
        return {"mode": self.mode}


@dataclass(frozen=True)
class RollFrameLightRequest:
    """The user's light for one analyzed frame (user request, 2026-10-29)."""

    capture_id: str
    light: str

    @classmethod
    def from_mapping(cls, value: object) -> "RollFrameLightRequest":
        data = require_mapping(value, "roll frame light request")
        if "capture_id" not in data or "light" not in data:
            raise ValueError("roll frame light request needs capture_id and light")
        light = text(data["light"], "roll frame light")
        if light not in ("daylight", "tungsten"):
            raise ValueError("roll frame light must be daylight or tungsten")
        return cls(capture_id=text(data["capture_id"], "roll frame capture id"), light=light)

    def to_mapping(self) -> dict:
        return {"capture_id": self.capture_id, "light": self.light}


@dataclass(frozen=True)
class RollFrameChartRequest:
    """The user's answer to whether one analyzed frame shows a color chart."""

    capture_id: str
    chart: bool

    @classmethod
    def from_mapping(cls, value: object) -> "RollFrameChartRequest":
        data = require_mapping(value, "roll frame chart request")
        if "capture_id" not in data or "chart" not in data:
            raise ValueError("roll frame chart request needs capture_id and chart")
        if not isinstance(data["chart"], bool):
            raise ValueError("roll frame chart must be true or false")
        return cls(capture_id=text(data["capture_id"], "roll frame capture id"), chart=data["chart"])

    def to_mapping(self) -> dict:
        return {"capture_id": self.capture_id, "chart": self.chart}


@dataclass(frozen=True)
class GreyLineRequest:
    """Switch the roll's test chart grey line on or off (user direction, 2026-10-30)."""

    on: bool

    @classmethod
    def from_mapping(cls, value: object) -> "GreyLineRequest":
        data = require_mapping(value, "grey line request")
        if not isinstance(data.get("on"), bool):
            raise ValueError("grey line request needs on: true or false")
        return cls(on=data["on"])

    def to_mapping(self) -> dict:
        return {"on": self.on}


@dataclass(frozen=True)
class TestChartMarksRequest:
    """One frame's hand-marked test chart: 4 corners and patch rectangles."""

    capture_id: str
    corners: Tuple[Tuple[float, float], ...]
    patches: Tuple[Mapping[str, object], ...]
    rect_transform: Optional[Tuple[Tuple[float, float, float], ...]] = None

    __test__ = False  # not a pytest test class

    @classmethod
    def from_mapping(cls, value: object) -> "TestChartMarksRequest":
        data = require_mapping(value, "test chart request")
        if "capture_id" not in data:
            raise ValueError("test chart request needs capture_id")
        corners = []
        for corner in data.get("corners", ()) or ():
            if not isinstance(corner, (list, tuple)) or len(corner) != 2:
                raise ValueError("a test chart corner needs two numbers")
            corners.append(tuple(finite_float(v, "test chart corner") for v in corner))
        if corners and len(corners) != 4:
            raise ValueError("a test chart needs 4 corners")
        patches = []
        for patch in data.get("patches", ()) or ():
            source = require_mapping(patch, "test chart patch")
            kind = text(source.get("kind"), "test chart patch kind")
            if kind not in ("grey", "red", "green", "blue"):
                raise ValueError("a test chart patch must be grey, red, green, or blue")
            rect = source.get("rect")
            if not isinstance(rect, (list, tuple)) or len(rect) != 4:
                raise ValueError("a test chart patch needs a rectangle")
            patches.append({"id": text(source.get("id", ""), "test chart patch id"), "kind": kind,
                            "rect": [finite_float(v, "test chart patch rectangle") for v in rect]})
        matrix = data.get("rect_transform")
        if matrix is not None:
            if not isinstance(matrix, (list, tuple)) or len(matrix) != 3 or any(
                not isinstance(row, (list, tuple)) or len(row) != 3 for row in matrix
            ):
                raise ValueError("a test chart rect transform must be 3 by 3")
            matrix = tuple(tuple(finite_float(v, "test chart rect transform") for v in row) for row in matrix)
        return cls(capture_id=text(data["capture_id"], "test chart capture id"),
                   corners=tuple(corners), patches=tuple(patches), rect_transform=matrix)

    def to_mapping(self) -> dict:
        result = {"capture_id": self.capture_id, "corners": [list(c) for c in self.corners],
                  "patches": [dict(p) for p in self.patches]}
        if self.rect_transform is not None:
            result["rect_transform"] = [list(row) for row in self.rect_transform]
        return result


def _preset_name(value: object, name: str) -> str:
    result = text(value, name).strip()
    if not result:
        raise ValueError(f"{name} must not be blank")
    if not re.sub(r"[^a-z0-9]+", "-", result.lower()).strip("-"):
        raise ValueError(f"{name} has no usable characters")
    return result


@dataclass(frozen=True)
class SavePrecalPresetRequest:
    stock: str
    development: str
    edit: EditInput

    @classmethod
    def from_mapping(cls, value: object) -> "SavePrecalPresetRequest":
        data = require_mapping(value, "Pre-calibration preset")
        return cls(
            stock=_preset_name(data.get("stock", ""), "stock"),
            development=_preset_name(data.get("development", ""), "development"),
            edit=EditInput.from_mapping(
                {key: item for key, item in data.items() if key not in ("stock", "development")}
            ),
        )

    def to_mapping(self) -> dict:
        result = self.edit.to_mapping()
        result.update({"stock": self.stock, "development": self.development})
        return result


@dataclass(frozen=True)
class SaveScanPresetRequest:
    name: str
    settings: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "SaveScanPresetRequest":
        data = require_mapping(value, "scan preset")
        return cls(
            name=_preset_name(data.get("name", ""), "scan preset name"),
            settings=freeze_mapping(data.get("settings", {}), "scan preset settings"),
            extra_fields=extras_from(data, ("name", "settings")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({"name": self.name, "settings": thaw_json(self.settings)})
        return result

    def stored_settings(self) -> dict:
        """Return the settings that the current preset store writes."""
        return {
            key: thaw_json(self.settings[key])
            for key in SCAN_PRESET_SETTING_KEYS
            if key in self.settings
        }


@dataclass(frozen=True)
class FrameOrientationRequest:
    """Turn one scan frame: its pending edit, its preview, its scan, its card."""

    frame: int
    quarter_turns: int

    @classmethod
    def from_mapping(cls, value: object) -> "FrameOrientationRequest":
        data = require_mapping(value, "frame orientation")
        if "frame" not in data or "quarter_turns" not in data:
            raise ValueError("frame orientation needs frame and quarter_turns")
        frame = integer(data["frame"], "frame orientation frame")
        if frame < 1:
            raise ValueError("frame orientation frame must be at least 1")
        return cls(
            frame=frame,
            quarter_turns=integer(data["quarter_turns"], "frame orientation quarter turns") % 4,
        )

    def to_mapping(self) -> dict:
        return {"frame": self.frame, "quarter_turns": self.quarter_turns}


@dataclass(frozen=True)
class ClientPrecalSourceRequest:
    id: str
    geometry: GeometryState = field(default_factory=lambda: GeometryState.from_mapping({}))
    quality: str = "display"
    apply_geometry: bool = True
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalSourceRequest":
        data = require_mapping(value, "client Pre-cal source request")
        if "id" not in data:
            raise ValueError("client Pre-cal source request needs an id")
        item_id = text(data["id"], "client Pre-cal source id", empty=False)
        geometry = GeometryState.from_mapping(data.get("geometry", {}))
        quality = text(data.get("quality", "display"), "client source quality", empty=False)
        if quality not in ("draft", "display", "editor"):
            raise ValueError("client source quality is invalid")
        apply_geometry = boolean(data.get("apply_geometry", True), "client source geometry")
        if apply_geometry and abs(geometry.rotation) >= 0.001:
            raise ValueError("client Pre-cal previews do not support fine rotation")
        return cls(
            id=item_id,
            geometry=geometry,
            quality=quality,
            apply_geometry=apply_geometry,
            extra_fields=extras_from(data, ("id", "geometry", "quality", "apply_geometry")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({
            "id": self.id,
            "geometry": self.geometry.to_mapping(),
            "quality": self.quality,
            "apply_geometry": self.apply_geometry,
        })
        return result


@dataclass(frozen=True)
class ClientPrecalModelRequest:
    id: str
    edit: EditInput
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalModelRequest":
        data = require_mapping(value, "client Pre-cal model request")
        if "id" not in data:
            raise ValueError("client Pre-cal model request needs an id")
        return cls(
            id=text(data["id"], "client Pre-cal model id", empty=False),
            edit=EditInput.from_mapping(data.get("edit", {})),
            extra_fields=extras_from(data, ("id", "edit")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({"id": self.id, "edit": self.edit.to_mapping()})
        return result


@dataclass(frozen=True)
class ClientPrecalReferenceRequest:
    id: str
    edit: EditInput
    quality: str = "display"
    apply_geometry: bool = True

    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalReferenceRequest":
        data = require_mapping(value, "client Pre-cal reference request")
        if "id" not in data:
            raise ValueError("client Pre-cal reference request needs an id")
        quality = text(data.get("quality", "display"), "client reference quality", empty=False)
        if quality not in ("draft", "display", "editor"):
            raise ValueError("client reference quality is invalid")
        return cls(
            id=text(data["id"], "client Pre-cal reference id", empty=False),
            edit=EditInput.from_mapping(data.get("edit", {})),
            quality=quality,
            apply_geometry=boolean(data.get("apply_geometry", True), "client reference geometry"),
        )

    def to_mapping(self) -> dict:
        return {
            "id": self.id,
            "edit": self.edit.to_mapping(),
            "quality": self.quality,
            "apply_geometry": self.apply_geometry,
        }


@dataclass(frozen=True)
class ExportItemRequest:
    id: str
    edit: EditInput
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ExportItemRequest":
        data = require_mapping(value, "export item")
        if "id" not in data:
            raise ValueError("export item needs an id")
        return cls(
            id=text(data["id"], "export item id", empty=False),
            edit=EditInput.from_mapping(data.get("edit", {})),
            extra_fields=extras_from(data, ("id", "edit")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({"id": self.id, "edit": self.edit.to_mapping()})
        return result


def _validate_immich_url(value: str) -> None:
    parsed = urlsplit(value.strip().rstrip("/"))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Immich server URL must start with http:// or https://")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError(
            "Immich server URL must not contain credentials, a query, or a fragment"
        )


@dataclass(frozen=True)
class ExportUploadSettings:
    destination: str = "none"
    server_url: str = ""
    api_key: str = ""
    raw_scans: bool = False
    create_album: bool = False
    album_name: str = ""
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ExportUploadSettings":
        data = require_mapping(value, "upload settings")
        destination = text(data.get("destination", "none"), "upload destination").lower()
        if destination not in ("none", "immich"):
            raise ValueError("unknown upload destination")
        server_url = text(data.get("server_url", ""), "Immich server URL").strip()
        api_key = text(data.get("api_key", ""), "Immich API key").strip()
        raw_scans = boolean(data.get("raw_scans", False), "raw scan upload")
        create_album = boolean(data.get("create_album", False), "create album")
        album_name = text(data.get("album_name", ""), "Immich album name").strip()
        if destination == "immich":
            _validate_immich_url(server_url)
            if not api_key:
                raise ValueError("Immich API key is required")
            if create_album and not album_name:
                raise ValueError("enter an Immich album name")
        return cls(
            destination=destination,
            server_url=server_url,
            api_key=api_key,
            raw_scans=raw_scans,
            create_album=create_album,
            album_name=album_name,
            extra_fields=extras_from(
                data,
                (
                    "destination",
                    "server_url",
                    "api_key",
                    "raw_scans",
                    "create_album",
                    "album_name",
                ),
            ),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "destination": self.destination,
                "server_url": self.server_url,
                "api_key": self.api_key,
                "raw_scans": self.raw_scans,
                "create_album": self.create_album,
                "album_name": self.album_name,
            }
        )
        return result


def _export_name_template(value: object) -> str:
    result = text(value, "export name template")[:240]
    names = {match.group(1).strip() for match in re.finditer(r"{{\s*([^{}]+?)\s*}}", result)}
    unknown = names - {"original name", "index", "frame"}
    if unknown:
        raise ValueError(f"unknown filename placeholder: {{{{{sorted(unknown)[0]}}}}}")
    return result


@dataclass(frozen=True)
class ExportRequest:
    items: Tuple[ExportItemRequest, ...]
    folder: str = ""
    format: str = "tiff"
    bit_depth: int = 16
    name_template: str = DEFAULT_EXPORT_NAME_TEMPLATE
    upload: ExportUploadSettings = field(
        default_factory=lambda: ExportUploadSettings.from_mapping({})
    )
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ExportRequest":
        data = require_mapping(value, "export request")
        format_name = text(data.get("format", "tiff"), "export format").lower()
        if format_name not in ("tiff", "png", "jxl"):
            raise ValueError("export format must be TIFF, PNG, or JPEG XL")
        bit_depth = integer(data.get("bit_depth", 16), "export bit depth")
        if bit_depth not in (8, 16):
            raise ValueError("export bit depth must be 8 or 16")
        raw_items = data.get("items", [])
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError("select at least one image to export")
        if len(raw_items) > 200:
            raise ValueError("export at most 200 images at one time")
        return cls(
            items=tuple(ExportItemRequest.from_mapping(item) for item in raw_items),
            folder=text(data.get("folder", ""), "export folder").strip(),
            format=format_name,
            bit_depth=bit_depth,
            name_template=_export_name_template(
                data.get("name_template", DEFAULT_EXPORT_NAME_TEMPLATE)
            ),
            upload=ExportUploadSettings.from_mapping(data.get("upload", {})),
            extra_fields=extras_from(
                data, ("items", "folder", "format", "bit_depth", "name_template", "upload")
            ),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "items": [item.to_mapping() for item in self.items],
                "folder": self.folder,
                "format": self.format,
                "bit_depth": self.bit_depth,
                "name_template": self.name_template,
                "upload": self.upload.to_mapping(),
            }
        )
        return result


@dataclass(frozen=True)
class DebugEventRequest:
    event: str = "browser.event"
    details: object = None
    client_id: str = ""
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "DebugEventRequest":
        data = require_mapping(value, "debug event")
        return cls(
            event=text(data.get("event", "browser.event"), "debug event name"),
            details=freeze_json(data.get("details"), "debug event details"),
            client_id=text(data.get("client_id", ""), "debug client id"),
            extra_fields=extras_from(data, ("event", "details", "client_id")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "event": self.event,
                "details": thaw_json(self.details),
                "client_id": self.client_id,
            }
        )
        return result


@dataclass(frozen=True)
class ScannerCapabilitiesRequest:
    device: str = ""
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScannerCapabilitiesRequest":
        data = require_mapping(value, "scanner capabilities request")
        return cls(
            device=text(data.get("device", ""), "scanner device"),
            extra_fields=extras_from(data, ("device",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["device"] = self.device
        return result
