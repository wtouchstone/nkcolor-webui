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
# One list for the request model and the preset store (2026-11-21)
from ..presets import SCAN_SETTING_KEYS as SCAN_PRESET_SETTING_KEYS  # noqa: E402


#: A frame's light (user direction, 2026-11-18): four lights, or exclude
#: from Neutralize.
FRAME_LIGHTS = ("daylight", "tungsten", "flash", "overcast", "exclude")
#: The lights Neutralize can take frames from.
NEUTRALIZE_INPUTS = ("daylight", "tungsten", "flash", "overcast", "charts", "greys")


@dataclass(frozen=True)
class RollFilmRequest:
    """The roll's outcome-based pre-calibration settings."""

    align_base: bool
    anchor_black: bool
    slopes: str
    light_balance: str

    @classmethod
    def from_mapping(cls, value: object) -> "RollFilmRequest":
        data = require_mapping(value, "roll film request")
        if any(k in data for k in ("align_base", "anchor_black", "slopes", "light_balance")):
            align_base = boolean(data.get("align_base", False), "align film base")
            anchor_black = boolean(data.get("anchor_black", False), "anchor black point")
            slopes = text(data.get("slopes", "nikon_c41"), "channel slopes")
            if slopes not in ("nikon_c41", "ecn2", "measured"):
                raise ValueError("channel slopes must be nikon_c41, ecn2 or measured")
            light_balance = text(data.get("light_balance", "off"), "film light balance")
            if light_balance not in ("off", "daylight", "tungsten"):
                raise ValueError("film light balance must be off, daylight or tungsten")
            return cls(
                align_base=align_base,
                anchor_black=anchor_black,
                slopes=slopes,
                light_balance=light_balance,
            )
        if any(name not in data for name in ("type", "ecn2_development", "balance")):
            raise ValueError("roll film request needs align_base, anchor_black, slopes and light_balance")
        film_type = text(data["type"], "film type")
        if film_type not in ("c41", "ecn2"):
            raise ValueError("film type must be c41 or ecn2")
        balance = text(data["balance"], "film balance")
        if balance not in ("daylight", "tungsten"):
            raise ValueError("film balance must be daylight or tungsten")
        ecn2_dev = boolean(data["ecn2_development"], "developed in ECN-2") if film_type == "c41" else False
        return cls(
            align_base=film_type == "ecn2" or ecn2_dev,
            anchor_black=False,
            slopes="ecn2" if film_type == "ecn2" else "nikon_c41",
            light_balance=balance if (film_type == "ecn2" or ecn2_dev or balance != "daylight") else "off",
        )

    def to_mapping(self) -> dict:
        return {
            "align_base": self.align_base,
            "anchor_black": self.anchor_black,
            "slopes": self.slopes,
            "light_balance": self.light_balance,
        }


@dataclass(frozen=True)
class RollFrameLightRequest:
    """The user's light for one analyzed frame (user request, 2026-10-29;
    five lights, 2026-11-18)."""

    capture_id: str
    light: str

    @classmethod
    def from_mapping(cls, value: object) -> "RollFrameLightRequest":
        data = require_mapping(value, "roll frame light request")
        if "capture_id" not in data or "light" not in data:
            raise ValueError("roll frame light request needs capture_id and light")
        light = text(data["light"], "roll frame light")
        if light not in FRAME_LIGHTS:
            raise ValueError("roll frame light must be daylight, tungsten, flash, overcast or exclude")
        return cls(capture_id=text(data["capture_id"], "roll frame capture id"), light=light)

    def to_mapping(self) -> dict:
        return {"capture_id": self.capture_id, "light": self.light}


@dataclass(frozen=True)
class GreyPickRequest:
    """One spot of a Pre-calibration card the user marks as grey (user
    direction, 2026-11-23): 0 to 1 of the card's picture."""

    capture_id: str
    point: Tuple[float, float]

    @classmethod
    def from_mapping(cls, value: object) -> "GreyPickRequest":
        data = require_mapping(value, "picked grey request")
        if "capture_id" not in data or "point" not in data:
            raise ValueError("picked grey request needs capture_id and point")
        point = data["point"]
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("picked grey point must contain x and y")
        x, y = (finite_float(item, "picked grey point") for item in point)
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError("picked grey point must be inside the image")
        return cls(capture_id=text(data["capture_id"], "picked grey capture id"), point=(x, y))

    def to_mapping(self) -> dict:
        return {"capture_id": self.capture_id, "point": list(self.point)}


@dataclass(frozen=True)
class BandingCorrectionRequest:
    """Switch per-frame banding correction for one image (Edit tab, 2026-11-03)."""

    capture_id: str
    enabled: bool

    @classmethod
    def from_mapping(cls, value: object) -> "BandingCorrectionRequest":
        data = require_mapping(value, "banding correction request")
        capture_id = data.get("capture_id")
        if not isinstance(capture_id, str) or not capture_id:
            raise ValueError("banding correction request needs a capture_id")
        if not isinstance(data.get("enabled"), bool):
            raise ValueError("banding correction request needs enabled: true or false")
        return cls(capture_id=capture_id, enabled=data["enabled"])

    def to_mapping(self) -> dict:
        return {"capture_id": self.capture_id, "enabled": self.enabled}


@dataclass(frozen=True)
class BandingCorrectionResponse:
    """The image's banding correction after a switch."""

    capture_id: str
    banding_correction: bool

    @classmethod
    def from_mapping(cls, value: object) -> "BandingCorrectionResponse":
        data = require_mapping(value, "banding correction response")
        return cls(
            capture_id=str(data["capture_id"]),
            banding_correction=bool(data["banding_correction"]),
        )

    def to_mapping(self) -> dict:
        return {"capture_id": self.capture_id, "banding_correction": self.banding_correction}


@dataclass(frozen=True)
class NeutralizeRequest:
    """What goes into Auto neutralize (user direction, 2026-11-03): the roll's
    frames by light (daylight, tungsten, flash, overcast; 2026-11-18), and
    its test chart greys, and the user's picked greys (2026-11-23)."""

    daylight: bool = True
    tungsten: bool = False
    charts: bool = True
    flash: bool = False
    overcast: bool = False
    greys: bool = False

    @classmethod
    def from_mapping(cls, value: object) -> "NeutralizeRequest":
        data = require_mapping(value, "neutralize request")
        values = {}
        for name in NEUTRALIZE_INPUTS:
            if name in data:
                if not isinstance(data[name], bool):
                    raise ValueError(f"neutralize {name} must be true or false")
                values[name] = data[name]
        unknown = set(data) - set(NEUTRALIZE_INPUTS)
        if unknown:
            raise ValueError(f"unknown neutralize fields: {', '.join(sorted(unknown))}")
        return cls(**values)

    def to_mapping(self) -> dict:
        return {name: getattr(self, name) for name in NEUTRALIZE_INPUTS}


@dataclass(frozen=True)
class TestChartMarksRequest:
    """One frame's test chart: 4 corners, and the patches to keep.

    ``patches`` None asks the server to find the patches inside the corners
    (user direction, 2026-11-03). A list keeps only those saved patches, as
    when the user removes one.
    """

    capture_id: str
    corners: Tuple[Tuple[float, float], ...]
    patches: Optional[Tuple[Mapping[str, object], ...]]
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
        patches = None if data.get("patches") is None else []
        for patch in data.get("patches") or ():
            source = require_mapping(patch, "test chart patch")
            kind = text(source.get("kind"), "test chart patch kind")
            if kind not in ("grey", "color", "red", "green", "blue"):
                raise ValueError("a test chart patch must be grey, color, red, green, or blue")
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
                   corners=tuple(corners), patches=None if patches is None else tuple(patches),
                   rect_transform=matrix)

    def to_mapping(self) -> dict:
        result = {"capture_id": self.capture_id, "corners": [list(c) for c in self.corners]}
        if self.patches is not None:
            result["patches"] = [dict(p) for p in self.patches]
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
    film: Optional[RollFilmRequest] = None

    @classmethod
    def from_mapping(cls, value: object) -> "SavePrecalPresetRequest":
        data = require_mapping(value, "Pre-calibration preset")
        raw_film = data.get("film")
        film = None if raw_film is None else RollFilmRequest.from_mapping(raw_film)
        return cls(
            stock=_preset_name(data.get("stock", ""), "stock"),
            development=_preset_name(data.get("development", ""), "development"),
            edit=EditInput.from_mapping(
                {
                    key: item
                    for key, item in data.items()
                    if key not in ("stock", "development", "film")
                }
            ),
            film=film,
        )

    def to_mapping(self) -> dict:
        result = self.edit.to_mapping()
        result.update({"stock": self.stock, "development": self.development})
        if self.film is not None:
            result["film"] = self.film.to_mapping()
        return result


@dataclass(frozen=True)
class DeletePrecalPresetRequest:
    id: str

    @classmethod
    def from_mapping(cls, value: object) -> "DeletePrecalPresetRequest":
        data = require_mapping(value, "delete pre-calibration preset request")
        preset_id = text(data.get("id", ""), "preset id", empty=False).strip()
        if not preset_id:
            raise ValueError("preset id must not be blank")
        return cls(id=preset_id)

    def to_mapping(self) -> dict:
        return {"id": self.id}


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
    quality: str = "thumbnail"
    apply_geometry: bool = True
    max_pixels: Optional[int] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalSourceRequest":
        data = require_mapping(value, "client Pre-cal source request")
        if "id" not in data:
            raise ValueError("client Pre-cal source request needs an id")
        item_id = text(data["id"], "client Pre-cal source id", empty=False)
        geometry = GeometryState.from_mapping(data.get("geometry", {}))
        quality = text(data.get("quality", "thumbnail"), "client source quality", empty=False)
        # "full" is the whole scan, for the Full detail preview in the browser.
        if quality not in ("thumbnail", "editor", "full"):
            raise ValueError("client source quality is invalid")
        apply_geometry = boolean(data.get("apply_geometry", True), "client source geometry")
        if apply_geometry and quality == "full":
            raise ValueError("the full client source has no geometry")
        max_pixels = None
        if data.get("max_pixels") is not None:
            max_pixels = integer(data["max_pixels"], "client source max pixels")
            if quality == "full":
                raise ValueError("the full client source cannot set max pixels")
            if max_pixels < 1 or max_pixels > 2400:
                raise ValueError("client source max pixels must be from 1 through 2400")
        return cls(
            id=item_id,
            geometry=geometry,
            quality=quality,
            apply_geometry=apply_geometry,
            max_pixels=max_pixels,
            extra_fields=extras_from(
                data, ("id", "geometry", "quality", "apply_geometry", "max_pixels")
            ),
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
        if self.max_pixels is not None:
            result["max_pixels"] = self.max_pixels
        return result


@dataclass(frozen=True)
class ClientPrecalModelRequest:
    id: str
    edit: EditInput
    unclipped_highlight: bool = False
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalModelRequest":
        data = require_mapping(value, "client Pre-cal model request")
        if "id" not in data:
            raise ValueError("client Pre-cal model request needs an id")
        return cls(
            id=text(data["id"], "client Pre-cal model id", empty=False),
            edit=EditInput.from_mapping(data.get("edit", {})),
            unclipped_highlight=boolean(
                data.get("unclipped_highlight", False),
                "client Pre-cal unclipped highlight",
            ),
            extra_fields=extras_from(data, ("id", "edit", "unclipped_highlight")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({"id": self.id, "edit": self.edit.to_mapping()})
        if self.unclipped_highlight:
            result["unclipped_highlight"] = True
        return result


@dataclass(frozen=True)
class ClientPrecalReferenceRequest:
    id: str
    edit: EditInput
    quality: str = "thumbnail"
    apply_geometry: bool = True
    max_pixels: Optional[int] = None

    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalReferenceRequest":
        data = require_mapping(value, "client Pre-cal reference request")
        if "id" not in data:
            raise ValueError("client Pre-cal reference request needs an id")
        quality = text(data.get("quality", "thumbnail"), "client reference quality", empty=False)
        if quality not in ("thumbnail", "editor", "full"):
            raise ValueError("client reference quality is invalid")
        max_pixels = None
        if data.get("max_pixels") is not None:
            max_pixels = integer(data["max_pixels"], "client reference max pixels")
            if quality == "full":
                raise ValueError("the full client reference cannot set max pixels")
            if max_pixels < 1 or max_pixels > 2400:
                raise ValueError("client reference max pixels must be from 1 through 2400")
        return cls(
            id=text(data["id"], "client Pre-cal reference id", empty=False),
            edit=EditInput.from_mapping(data.get("edit", {})),
            quality=quality,
            apply_geometry=boolean(data.get("apply_geometry", True), "client reference geometry"),
            max_pixels=max_pixels,
        )

    def to_mapping(self) -> dict:
        result = {
            "id": self.id,
            "edit": self.edit.to_mapping(),
            "quality": self.quality,
            "apply_geometry": self.apply_geometry,
        }
        if self.max_pixels is not None:
            result["max_pixels"] = self.max_pixels
        return result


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
class ExportFormat:
    """One export file type: its name, extension, and bit depths, default first."""

    label: str
    extension: str
    bit_depths: Tuple[int, ...]


EXPORT_FORMATS: Mapping[str, ExportFormat] = {
    "tiff": ExportFormat("TIFF", ".tiff", (16, 8)),
    "png": ExportFormat("PNG", ".png", (16, 8)),
    "jxl": ExportFormat("JPEG XL", ".jxl", (16, 8)),
    "jpeg": ExportFormat("JPEG", ".jpg", (8,)),
    "webp": ExportFormat("WebP", ".webp", (8,)),
    "avif": ExportFormat("AVIF", ".avif", (10, 12, 8)),
}
EXPORT_FORMAT_ERROR = "export format must be TIFF, PNG, JPEG XL, JPEG, WebP, or AVIF"
EXPORT_BIT_DEPTHS = (8, 10, 12, 16)

_CHROMA = ("444", "422", "420")
#: Each format's encoder settings: (kind, allowed values or range, default).
#: Effort is always "higher is slower and smaller", whatever the encoder calls it.
EXPORT_ENCODING_SETTINGS: Mapping[str, Mapping[str, tuple]] = {
    "tiff": {"compression": ("choice", ("deflate", "lzw", "zstd", "none"), "deflate")},
    "png": {"level": ("integer", (0, 9), 3)},
    "jxl": {
        # Distance 0 is lossless; the browser ticks Lossless there (2026-11-06)
        "lossless": ("boolean", None, True),
        "distance": ("number", (0.0, 25.0), 1.0),
        "effort": ("integer", (1, 10), 7),
    },
    "jpeg": {"quality": ("integer", (1, 100), 92), "chroma": ("choice", _CHROMA, "444")},
    "webp": {
        "lossless": ("boolean", None, False),
        "quality": ("integer", (1, 100), 90),
        "effort": ("integer", (0, 6), 4),
    },
    "avif": {
        "lossless": ("boolean", None, False),
        "quality": ("integer", (0, 100), 80),
        "effort": ("integer", (0, 10), 4),
        "chroma": ("choice", _CHROMA, "444"),
    },
}


def _bit_depth_text(depths: Tuple[int, ...]) -> str:
    ordered = [str(depth) for depth in sorted(depths)]
    if len(ordered) == 1:
        return ordered[0]
    if len(ordered) == 2:
        return f"{ordered[0]} or {ordered[1]}"
    return ", ".join(ordered[:-1]) + f", or {ordered[-1]}"


#: The export colour choices: RGB, or Nikon Scan's Grayscale (2026-11-13)
EXPORT_COLORS = ("rgb", "gray")


def _export_color(value: object) -> str:
    color = text(value, "export colour").lower()
    if color not in EXPORT_COLORS:
        raise ValueError("export colour must be rgb or gray")
    return color


def export_bit_depth(format_name: str, value: object) -> int:
    """Validate one export bit depth against what the format can write."""
    depths = EXPORT_FORMATS[format_name].bit_depths
    if value is None:
        return depths[0]
    bit_depth = integer(value, "export bit depth")
    if bit_depth not in depths:
        raise ValueError(
            f"{EXPORT_FORMATS[format_name].label} export bit depth must be "
            f"{_bit_depth_text(depths)}"
        )
    return bit_depth


@dataclass(frozen=True)
class ExportEncoding:
    """Validated encoder settings for one export format, with defaults filled in."""

    format: str
    settings: Mapping[str, object]

    @classmethod
    def from_mapping(cls, format_name: str, value: object) -> "ExportEncoding":
        known = EXPORT_ENCODING_SETTINGS[format_name]
        data = require_mapping({} if value is None else value, "export encoding")
        label = EXPORT_FORMATS[format_name].label
        unknown = sorted(set(data) - set(known))
        if unknown:
            raise ValueError(f"{label} export has no setting named {unknown[0]}")
        settings = {}
        for name, (kind, allowed, default) in known.items():
            raw = data.get(name, default)
            title = f"{label} {name}"
            if kind == "boolean":
                settings[name] = boolean(raw, title)
            elif kind == "choice":
                choice = text(raw, title).lower()
                if choice not in allowed:
                    raise ValueError(f"{title} must be one of {', '.join(allowed)}")
                settings[name] = choice
            else:
                number = integer(raw, title) if kind == "integer" else finite_float(raw, title)
                low, high = allowed
                if not low <= number <= high:
                    raise ValueError(f"{title} must be from {low} to {high}")
                settings[name] = number
        return cls(format=format_name, settings=freeze_mapping(settings, "export encoding"))

    def __getitem__(self, name: str) -> object:
        return self.settings[name]

    def to_mapping(self) -> dict:
        return dict(self.settings)


@dataclass(frozen=True)
class ExportRequest:
    items: Tuple[ExportItemRequest, ...]
    folder: str = ""
    format: str = "tiff"
    bit_depth: int = 16
    #: ``rgb``, or ``gray`` for Nikon Scan's Grayscale (2026-11-13)
    color: str = "rgb"
    name_template: str = DEFAULT_EXPORT_NAME_TEMPLATE
    upload: ExportUploadSettings = field(
        default_factory=lambda: ExportUploadSettings.from_mapping({})
    )
    encoding: ExportEncoding = field(
        default_factory=lambda: ExportEncoding.from_mapping("tiff", {})
    )
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ExportRequest":
        data = require_mapping(value, "export request")
        format_name = text(data.get("format", "tiff"), "export format").lower()
        if format_name not in EXPORT_FORMATS:
            raise ValueError(EXPORT_FORMAT_ERROR)
        bit_depth = export_bit_depth(format_name, data.get("bit_depth"))
        encoding = ExportEncoding.from_mapping(format_name, data.get("encoding"))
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
            color=_export_color(data.get("color", "rgb")),
            name_template=_export_name_template(
                data.get("name_template", DEFAULT_EXPORT_NAME_TEMPLATE)
            ),
            upload=ExportUploadSettings.from_mapping(data.get("upload", {})),
            encoding=encoding,
            extra_fields=extras_from(
                data,
                (
                    "items",
                    "folder",
                    "format",
                    "bit_depth",
                    "color",
                    "name_template",
                    "upload",
                    "encoding",
                ),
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
                "color": self.color,
                "name_template": self.name_template,
                "upload": self.upload.to_mapping(),
                "encoding": self.encoding.to_mapping(),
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
class TraceEventsRequest:
    """Browser events for the performance trace (``perf_trace``)."""

    events: Tuple[Mapping[str, object], ...] = ()

    @classmethod
    def from_mapping(cls, value: object) -> "TraceEventsRequest":
        data = require_mapping(value, "trace events")
        events = data.get("events", ())
        if not isinstance(events, (list, tuple)):
            raise ValueError("trace events must be a list")
        return cls(tuple(
            require_mapping(item, "trace event") for item in events[:5000]
        ))

    def to_mapping(self) -> dict:
        return {"events": [dict(item) for item in self.events]}


#: The longest time limit a trace switch can ask for, in minutes.
TRACE_MAX_MINUTES = 24 * 60


@dataclass(frozen=True)
class TraceSwitchRequest:
    """Turn the trace on or off while the server runs (user request, 2026-11-10).

    ``level`` is "light" or "full". ``minutes`` is the time limit; without
    it, the trace uses its default limit (``perf_trace.DEFAULT_MINUTES``).
    """

    on: bool
    level: str = "light"
    minutes: Optional[int] = None

    @classmethod
    def from_mapping(cls, value: object) -> "TraceSwitchRequest":
        data = require_mapping(value, "trace switch")
        if "on" not in data:
            raise ValueError("trace switch needs on")
        unknown = sorted(set(data) - {"on", "level", "minutes"})
        if unknown:
            raise ValueError(f"trace switch does not accept {', '.join(unknown)}")
        level = text(data.get("level", "light"), "trace level")
        if level not in ("light", "full"):
            raise ValueError("trace level must be light or full")
        minutes = data.get("minutes")
        if minutes is not None:
            minutes = integer(minutes, "trace minutes")
            if not 1 <= minutes <= TRACE_MAX_MINUTES:
                raise ValueError(f"trace minutes must be from 1 to {TRACE_MAX_MINUTES}")
        return cls(on=boolean(data["on"], "trace on"), level=level, minutes=minutes)

    def to_mapping(self) -> dict:
        result: dict = {"on": self.on, "level": self.level}
        if self.minutes is not None:
            result["minutes"] = self.minutes
        return result


@dataclass(frozen=True)
class ServerRestartRequest:
    """Request a clean server restart so a staged build can take over."""

    force: bool = False

    @classmethod
    def from_mapping(cls, value: object) -> "ServerRestartRequest":
        data = require_mapping(value, "server restart request")
        unknown = sorted(set(data) - {"force"})
        if unknown:
            raise ValueError(f"server restart request does not accept {', '.join(unknown)}")
        return cls(force=boolean(data.get("force", False), "server restart force"))

    def to_mapping(self) -> dict:
        return {"force": self.force}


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
