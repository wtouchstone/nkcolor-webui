"""Validated query strings and non-JSON response metadata for Web UI routes."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from typing import Mapping, Optional, Tuple

from ._values import (
    EMPTY_MAPPING,
    extras_from,
    finite_float,
    freeze_mapping,
    integer,
    require_mapping,
    text,
    thaw_json,
)


STATIC_ASSETS = (
    "app.js",
    "api-client.js",
    "api-models.js",
    "browser-resources.js",
    "browser-state.js",
    "curve-editor.js",
    "density-curves.js",
    "hue-curve.js",
    "frame-card.js",
    "glyphs.js",
    "features/preferences.js",
    "features/export.js",
    "features/edit.js",
    "features/edit-preview.js",
    "features/edit-render.js",
    "features/edit-color.js",
    "features/saved-edit-state.js",
    "features/session-document.js",
    "features/workspace-state.js",
    "features/frame-list-coordinator.js",
    "features/application-startup.js",
    "features/scan-workspace.js",
    "features/edit-workspace.js",
    "features/edit-pixels.js",
    "features/edit-viewport.js",
    "features/edit-geometry.js",
    "features/edit-heal.js",
    "features/dust-tile-engine.js",
    "features/dust-mode.js",
    "features/frame-library.js",
    "features/precalibration-client.js",
    "features/banding.js",
    "features/edit-hsl.js",
    "features/edit-quick-tones.js",
    "features/edit-lens-correction.js",
    "features/roll-analysis.js",
    "features/test-chart-identifier.js",
    "features/precalibration.js",
    "features/roll-negative.js",
    "features/project.js",
    "features/scan.js",
    "features/scan-frames.js",
    "features/session.js",
    "features/shell.js",
    "image-thumbnail.js",
    "histogram-view.js",
    "latest-request.js",
    "precal-worker.js",
    "perf-trace.js",
    "nkcolor-native.wasm",
    "native-math.js",
    "gpu-math.js",
    "range-control.js",
    "rectangle-tool.js",
    "scrub-number.js",
    "styles/index.css",
    "styles/variables.css",
    "styles/layout.css",
    "styles/components.css",
    "styles/feature-scan.css",
    "styles/feature-precalibration.css",
    "styles/feature-edit.css",
    "styles/responsive.css",
    "styles/layout-overrides.css",
    "styles/components-overrides.css",
    "styles/feature-scan-overrides.css",
    "styles/feature-precalibration-overrides.css",
    "styles/feature-edit-overrides.css",
    "styles/feature-export.css",
    "styles/feature-preferences.css",
    "styles/responsive-overrides.css",
    "image-viewport.js",
    "crop-geometry.js",
    "nikon-evidence.js",
    "frame-status.js",
    "features/hotkeys.js",
)
IMMUTABLE_CACHE = "private, max-age=31536000, immutable"


def _query(value: object, name: str) -> Mapping[str, object]:
    return require_mapping(value, name)


def _query_text(data: Mapping[str, object], key: str, name: str) -> str:
    return text(data.get(key, ""), name)


@dataclass(frozen=True)
class EmptyRequest:
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "EmptyRequest":
        return cls(freeze_mapping(value, "request query"))

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        return result


@dataclass(frozen=True)
class RootQuery:
    token: str = ""
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "RootQuery":
        data = _query(value, "root query")
        return cls(
            token=_query_text(data, "token", "root token"),
            extra_fields=extras_from(data, ("token",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        result["token"] = self.token
        return result


@dataclass(frozen=True)
class StaticAssetQuery:
    name: str
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "StaticAssetQuery":
        data = _query(value, "static asset request")
        if "name" not in data:
            raise ValueError("static asset request needs a name")
        name = text(data["name"], "static asset name", empty=False)
        if name not in STATIC_ASSETS:
            raise ValueError("static asset name is not served")
        return cls(name=name, extra_fields=extras_from(data, ("name",)))

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        result["name"] = self.name
        return result


@dataclass(frozen=True)
class FolderBrowseQuery:
    path: str = ""
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "FolderBrowseQuery":
        data = _query(value, "folder query")
        return cls(
            path=_query_text(data, "path", "folder path"),
            extra_fields=extras_from(data, ("path",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        result["path"] = self.path
        return result


@dataclass(frozen=True)
class ScannerStatusQuery:
    device: str = ""
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScannerStatusQuery":
        data = _query(value, "scanner-status query")
        return cls(
            device=_query_text(data, "device", "scanner device"),
            extra_fields=extras_from(data, ("device",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        result["device"] = self.device
        return result


@dataclass(frozen=True)
class _VersionQuery:
    version: str = ""
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def _from_mapping(cls, value: object, name: str) -> "_VersionQuery":
        data = _query(value, name)
        return cls(
            version=_query_text(data, "v", f"{name} version"),
            extra_fields=extras_from(data, ("v",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        result["v"] = self.version
        return result


@dataclass(frozen=True)
class AnalysisImageQuery(_VersionQuery):
    @classmethod
    def from_mapping(cls, value: object) -> "AnalysisImageQuery":
        result = cls._from_mapping(value, "analysis-image query")
        return cls(result.version, result.extra_fields)


@dataclass(frozen=True)
class ScannerStripThumbnailQuery(_VersionQuery):
    @classmethod
    def from_mapping(cls, value: object) -> "ScannerStripThumbnailQuery":
        result = cls._from_mapping(value, "scanner-strip query")
        return cls(result.version, result.extra_fields)


@dataclass(frozen=True)
class LibraryThumbnailQuery:
    id: str
    version: str = ""
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "LibraryThumbnailQuery":
        data = _query(value, "library-thumbnail query")
        if "id" not in data:
            raise ValueError("library-thumbnail query needs an id")
        return cls(
            id=text(data["id"], "library-thumbnail id", empty=False),
            version=_query_text(data, "v", "library-thumbnail version"),
            extra_fields=extras_from(data, ("id", "v")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        result.update({"id": self.id, "v": self.version})
        return result


@dataclass(frozen=True)
class EditedThumbnailQuery(LibraryThumbnailQuery):
    """``nikon_balance`` "1" or "0" sets Nikon's color balance on or off
    for this thumbnail over the frame's own setting: the Pre-calibration
    preview (2026-11-27). Without it the saved edit decides. The saved edit
    does not change."""

    @classmethod
    def from_mapping(cls, value: object) -> "EditedThumbnailQuery":
        result = LibraryThumbnailQuery.from_mapping(value)
        view = result.extra_fields.get("nikon_balance")
        if view is not None and view not in ("0", "1"):
            raise ValueError("library-thumbnail nikon_balance must be 0 or 1")
        return cls(result.id, result.version, result.extra_fields)

    @property
    def nikon_balance(self) -> Optional[bool]:
        view = self.extra_fields.get("nikon_balance")
        return None if view is None else view == "1"


#: The smallest long side a reduced negative download may ask for.
MIN_NEGATIVE_SIDE = 256


@dataclass(frozen=True)
class NegativeDownloadQuery:
    """One library negative as its packed TIFF, for troubleshooting.

    ``max_side`` asks for a reduced copy whose long side is at most that many
    pixels. Zero, the default, sends the file as stored.
    """

    id: str
    max_side: int = 0
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "NegativeDownloadQuery":
        data = _query(value, "negative download query")
        if "id" not in data:
            raise ValueError("negative download query needs an id")
        max_side = integer(data.get("max_side", 0), "negative download max_side")
        if max_side != 0 and max_side < MIN_NEGATIVE_SIDE:
            raise ValueError(
                f"negative download max_side must be 0 or at least {MIN_NEGATIVE_SIDE}"
            )
        return cls(
            id=text(data["id"], "negative download id", empty=False),
            max_side=max_side,
            extra_fields=extras_from(data, ("id", "max_side")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        result.update({"id": self.id, "max_side": self.max_side})
        return result

#: Lines in a log tail when the request does not name a number.
LOG_TAIL_DEFAULT_LINES = 200
#: The most lines one log tail holds. A larger request gets this many.
LOG_TAIL_MAX_LINES = 5000


@dataclass(frozen=True)
class LogTailQuery:
    """The end of the server log or the trace, as text (user request, 2026-11-10).

    ``lines`` is the number of lines, up to ``LOG_TAIL_MAX_LINES``. ``since``
    is the byte offset that an earlier reply gave in its
    ``X-Nkcolor-Log-Offset`` header; the reply then holds the lines written
    after it. The route chooses the file: a request cannot name one, so any
    other field is an error.
    """

    lines: int = LOG_TAIL_DEFAULT_LINES
    since: Optional[int] = None

    @classmethod
    def from_mapping(cls, value: object) -> "LogTailQuery":
        data = _query(value, "log tail query")
        unknown = sorted(set(data) - {"lines", "since"})
        if unknown:
            raise ValueError(f"log tail query does not accept {', '.join(unknown)}")
        lines = integer(data.get("lines", LOG_TAIL_DEFAULT_LINES), "log tail lines")
        if lines < 1:
            raise ValueError("log tail lines must be at least 1")
        since = data.get("since")
        since = None if since in (None, "") else integer(since, "log tail since")
        if since is not None and since < 0:
            raise ValueError("log tail since must not be negative")
        return cls(lines=min(lines, LOG_TAIL_MAX_LINES), since=since)

    def to_mapping(self) -> dict:
        result: dict = {"lines": self.lines}
        if self.since is not None:
            result["since"] = self.since
        return result


@dataclass(frozen=True)
class TestChartImageQuery(LibraryThumbnailQuery):
    """One frame's large render for marking its test chart.

    ``view`` "frame" is the whole frame, for clicking the chart's corners;
    "chart" is the chart cropped and straightened from its saved corners.
    """

    view: str = "frame"

    __test__ = False  # not a pytest test class

    @classmethod
    def from_mapping(cls, value: object) -> "TestChartImageQuery":
        data = _query(value, "test chart image query")
        view = _query_text(data, "view", "test chart image view") or "frame"
        if view not in ("frame", "chart"):
            raise ValueError("test chart image view must be frame or chart")
        rest = {key: item for key, item in data.items() if key != "view"}
        result = LibraryThumbnailQuery.from_mapping(rest)
        return cls(result.id, result.version, result.extra_fields, view)

    def to_mapping(self) -> dict:
        result = LibraryThumbnailQuery.to_mapping(self)
        result["view"] = self.view
        return result


def _header_map(value: object, name: str) -> Mapping[str, object]:
    data = require_mapping(value, name)
    lowered = {}
    for key in data:
        lowered_key = key.lower()
        if lowered_key in lowered:
            raise ValueError(f"{name} has duplicate header {key}")
        lowered[lowered_key] = key
    return data


def _header(data: Mapping[str, object], name: str, *, required: bool = True) -> Optional[str]:
    matches = [key for key in data if key.lower() == name.lower()]
    if not matches:
        if required:
            raise ValueError(f"response metadata needs {name}")
        return None
    return text(data[matches[0]], f"response header {name}", empty=False)


def _standard_headers(value: object, name: str, content_types) -> Mapping[str, object]:
    data = _header_map(value, name)
    content_type = _header(data, "Content-Type")
    if content_type not in content_types:
        raise ValueError(f"{name} has the wrong Content-Type")
    length = integer(_header(data, "Content-Length"), f"{name} Content-Length")
    if length < 0:
        raise ValueError(f"{name} Content-Length must not be negative")
    cache = _header(data, "Cache-Control")
    if cache not in ("no-store", IMMUTABLE_CACHE):
        raise ValueError(f"{name} has an unsupported Cache-Control value")
    return freeze_mapping(data, name)


@dataclass(frozen=True)
class _ResponseMetadata:
    headers: Mapping[str, object]

    def to_mapping(self) -> dict:
        result = thaw_json(self.headers)
        assert isinstance(result, dict)
        return result


@dataclass(frozen=True)
class HtmlResponseMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "HtmlResponseMetadata":
        headers = _standard_headers(value, "HTML response", ("text/html; charset=utf-8",))
        cookie = _header(headers, "Set-Cookie", required=False)
        if cookie is not None and "SameSite=Strict" not in cookie:
            raise ValueError("HTML response cookie must use SameSite=Strict")
        return cls(headers)


@dataclass(frozen=True)
class StaticResponseMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "StaticResponseMetadata":
        return cls(
            _standard_headers(
                value,
                "static response",
                ("text/javascript; charset=utf-8", "text/css; charset=utf-8", "application/wasm"),
            )
        )


@dataclass(frozen=True)
class TextResponseMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "TextResponseMetadata":
        return cls(_standard_headers(value, "text response", ("text/plain; charset=utf-8",)))


@dataclass(frozen=True)
class JsonResponseMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "JsonResponseMetadata":
        return cls(_standard_headers(value, "JSON response", ("application/json",)))


@dataclass(frozen=True)
class TiffResponseMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "TiffResponseMetadata":
        headers = _standard_headers(value, "TIFF response", ("image/tiff",))
        disposition = _header(headers, "Content-Disposition")
        if not str(disposition).startswith("attachment; filename="):
            raise ValueError("TIFF response must be an attachment with a file name")
        return cls(headers)

def _csv_numbers(value: str, count: int, name: str) -> Tuple[float, ...]:
    parts = value.split(",")
    if len(parts) != count:
        raise ValueError(f"{name} must contain {count} numbers")
    result = tuple(finite_float(item, name) for item in parts)
    return result


def _json_header(value: str, name: str):
    try:
        return json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        raise ValueError(f"{name} must contain JSON") from None


def _positive_shape(value: object, name: str, lengths) -> Tuple[int, ...]:
    if not isinstance(value, (list, tuple)) or len(value) not in lengths:
        shown = " or ".join(str(item) for item in lengths)
        raise ValueError(f"{name} must contain {shown} dimensions")
    shape = tuple(integer(item, name) for item in value)
    if any(item <= 0 for item in shape):
        raise ValueError(f"{name} dimensions must be positive")
    return shape


def _normalized_rect(value: object, name: str) -> Tuple[float, float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(f"{name} must contain four values")
    rect = tuple(finite_float(item, name) for item in value)
    if any(item < 0 or item > 1 for item in rect) or rect[2] <= rect[0] or rect[3] <= rect[1]:
        raise ValueError(f"{name} must be an ordered normalized rectangle")
    return rect  # type: ignore[return-value]


@dataclass(frozen=True)
class JpegResponseMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "JpegResponseMetadata":
        headers = _standard_headers(value, "JPEG response", ("image/jpeg",))
        capture = _header(headers, "X-Nkcolor-Capture-Id", required=False)
        analysis_shape = _header(headers, "X-Nkcolor-Analysis-Shape", required=False)
        analysis_rect = _header(headers, "X-Nkcolor-Analysis-Rect", required=False)
        analysis_present = (capture is not None, analysis_shape is not None, analysis_rect is not None)
        if any(analysis_present[1:]) and not all(analysis_present):
            raise ValueError("analysis JPEG metadata needs capture id, shape, and rectangle")
        if analysis_shape is not None:
            _positive_shape(_json_header(analysis_shape, "analysis shape"), "analysis shape", (2,))
            _normalized_rect(_json_header(analysis_rect, "analysis rectangle"), "analysis rectangle")

        render_ms = _header(headers, "X-Nkcolor-Render-Ms", required=False)
        quality = _header(headers, "X-Nkcolor-Quality", required=False)
        shape = _header(headers, "X-Nkcolor-Shape", required=False)
        server_timing = _header(headers, "Server-Timing", required=False)
        render_present = (render_ms is not None, quality is not None, shape is not None, server_timing is not None)
        if any(render_present) and not all(render_present):
            raise ValueError("rendered JPEG metadata needs render time, quality, shape, and Server-Timing")
        if render_ms is not None:
            if finite_float(render_ms, "JPEG render time") < 0:
                raise ValueError("JPEG render time must not be negative")
            _positive_shape(_csv_numbers(shape, 3, "JPEG shape"), "JPEG shape", (3,))
        return cls(headers)


def _render_common(headers: Mapping[str, object], name: str) -> None:
    render_ms = finite_float(_header(headers, "X-Nkcolor-Render-Ms"), f"{name} render time")
    if render_ms < 0:
        raise ValueError(f"{name} render time must not be negative")
    _header(headers, "X-Nkcolor-Quality")


@dataclass(frozen=True)
class PngResponseMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "PngResponseMetadata":
        headers = _standard_headers(value, "PNG response", ("image/png",))
        if (
            _header(headers, "X-Nkcolor-Render-Ms", required=False) is None
            and _header(headers, "X-Nkcolor-Quality", required=False) is None
            and _header(headers, "X-Nkcolor-Exposures", required=False) is None
        ):
            return cls(headers)
        _render_common(headers, "PNG")
        exposures = _csv_numbers(_header(headers, "X-Nkcolor-Exposures"), 3, "PNG exposures")
        if any(item <= 0 for item in exposures):
            raise ValueError("PNG exposures must be positive")
        crop = _json_header(_header(headers, "X-Nkcolor-Crop"), "PNG crop")
        crop = require_mapping(crop, "PNG crop")
        required = (
            "detected_crop",
            "detected_polygon",
            "real_crop",
            "safe_crop",
            "movement_crop",
            "buffered_crop",
            "debug_crop",
        )
        if any(key not in crop for key in required):
            raise ValueError("PNG crop metadata is missing a required field")
        for key in ("detected_crop", "real_crop", "safe_crop", "movement_crop", "buffered_crop"):
            _normalized_rect(crop[key], f"PNG crop {key}")
        polygon = crop["detected_polygon"]
        if not isinstance(polygon, (list, tuple)) or len(polygon) < 3:
            raise ValueError("PNG detected polygon needs at least three points")
        for point in polygon:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise ValueError("PNG detected polygon points need x and y")
            tuple(finite_float(item, "PNG detected polygon") for item in point)
        if not isinstance(crop["debug_crop"], bool):
            raise TypeError("PNG debug crop must be a boolean")
        return cls(headers)


def _native_bits(headers: Mapping[str, object], name: str) -> int:
    result = integer(_header(headers, "X-Nkcolor-Native-Bits"), f"{name} native bits")
    if result < 1 or result > 16:
        raise ValueError(f"{name} native bits must be from 1 through 16")
    return result


@dataclass(frozen=True)
class ClientPrecalSourceBinaryMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalSourceBinaryMetadata":
        headers = _standard_headers(value, "client Pre-cal source response", ("application/octet-stream",))
        shape = _positive_shape(
            _csv_numbers(_header(headers, "X-Nkcolor-Shape"), 3, "client source shape"),
            "client source shape",
            (3,),
        )
        if shape[2] != 3:
            raise ValueError("client source shape must have three channels")
        _native_bits(headers, "client source")
        exposures = _csv_numbers(
            _header(headers, "X-Nkcolor-Captured-Exposures"), 3, "captured exposures"
        )
        if any(item <= 0 for item in exposures):
            raise ValueError("captured exposures must be positive")
        return cls(headers)


@dataclass(frozen=True)
class ClientPrecalContextBinaryMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalContextBinaryMetadata":
        headers = _standard_headers(value, "client Pre-cal context response", ("application/octet-stream",))
        shape = _positive_shape(
            _csv_numbers(_header(headers, "X-Nkcolor-Shape"), 3, "client meter shape"),
            "client meter shape",
            (3,),
        )
        if shape[2] != 3:
            raise ValueError("client meter shape must have three channels")
        _native_bits(headers, "client context")
        text(_header(headers, "X-Nkcolor-Profile"), "client profile", empty=False)
        variant = integer(_header(headers, "X-Nkcolor-Variant"), "client builder variant")
        if variant not in (0, 1):
            raise ValueError("client builder variant is invalid")
        _csv_numbers(_header(headers, "X-Nkcolor-Analysis-Rect"), 4, "analysis rectangle")
        for name in ("Startup-Exposures", "Meter-Exposures"):
            values = _csv_numbers(_header(headers, f"X-Nkcolor-{name}"), 3, name)
            if any(item <= 0 for item in values):
                raise ValueError(f"{name} must be positive")
        if integer(_header(headers, "X-Nkcolor-Exposure-Bits"), "exposure precision") not in (32, 64):
            raise ValueError("exposure precision must be 32 or 64 bits")
        _csv_numbers(_header(headers, "X-Nkcolor-Reference"), 3, "density reference")
        spans = _csv_numbers(_header(headers, "X-Nkcolor-Span"), 3, "density span")
        if any(item <= 0 for item in spans):
            raise ValueError("density spans must be positive")
        for name in ("Monochrome", "Cms-Supported"):
            if _header(headers, f"X-Nkcolor-{name}") not in ("0", "1"):
                raise ValueError(f"X-Nkcolor-{name} must be 0 or 1")
        return cls(headers)


@dataclass(frozen=True)
class ClientPrecalAssetsBinaryMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalAssetsBinaryMetadata":
        headers = _standard_headers(value, "client Pre-cal assets response", ("application/octet-stream",))
        text(_header(headers, "X-Nkcolor-Profile"), "client profile", empty=False)
        lengths = _csv_numbers(_header(headers, "X-Nkcolor-Part-Lengths"), 4, "asset lengths")
        if any(item <= 0 or int(item) != item for item in lengths):
            raise ValueError("client asset lengths must be positive integers")
        return cls(headers)


@dataclass(frozen=True)
class ClientCml4AssetsBinaryMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "ClientCml4AssetsBinaryMetadata":
        headers = _standard_headers(value, "client CML4 assets response", ("application/octet-stream",))
        if _header(headers, "X-Nkcolor-CML4") != "1":
            raise ValueError("client CML4 assets must identify the CML4 package")
        text(_header(headers, "X-Nkcolor-Profile"), "client profile", empty=False)
        lengths = _csv_numbers(_header(headers, "X-Nkcolor-Part-Lengths"), 9, "CML4 asset lengths")
        if any(item <= 0 or int(item) != item for item in lengths):
            raise ValueError("CML4 asset lengths must be positive integers")
        return cls(headers)


@dataclass(frozen=True)
class ClientPrecalReferenceBinaryMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalReferenceBinaryMetadata":
        headers = _standard_headers(value, "client Pre-cal reference response", ("application/octet-stream",))
        shape = _positive_shape(
            _csv_numbers(_header(headers, "X-Nkcolor-Shape"), 3, "client reference shape"),
            "client reference shape",
            (3,),
        )
        if shape[2] != 4:
            raise ValueError("client reference shape must have four channels")
        if integer(_header(headers, "X-Nkcolor-Table-Bytes"), "client table bytes") <= 0:
            raise ValueError("client table bytes must be positive")
        return cls(headers)


@dataclass(frozen=True)
class ClientPrecalModelBinaryMetadata(_ResponseMetadata):
    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalModelBinaryMetadata":
        headers = _standard_headers(value, "client Pre-cal model response", ("application/octet-stream",))
        _native_bits(headers, "client model")
        selected = _csv_numbers(
            _header(headers, "X-Nkcolor-Selected-Exposures"), 3, "selected exposures"
        )
        if any(item <= 0 for item in selected):
            raise ValueError("selected exposures must be positive")
        _csv_numbers(_header(headers, "X-Nkcolor-Final-Reference"), 3, "final reference")
        bounds = _json_header(_header(headers, "X-Nkcolor-Density-Bounds"), "density bounds")
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 3:
            raise ValueError("density bounds must contain three channel pairs")
        for pair in bounds:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ValueError("each density bound must contain low and high")
            low, high = (finite_float(item, "density bounds") for item in pair)
            if high <= low:
                raise ValueError("density bound high must be greater than low")
        table_length = integer(_header(headers, "X-Nkcolor-Table-Length"), "table length")
        if table_length <= 0:
            raise ValueError("table length must be positive")
        # The browser's pixel steps of the frame (``app.client_precalibration_model``)
        table_bytes = _header(headers, "X-Nkcolor-Table-Bytes", required=False)
        if table_bytes is not None and integer(table_bytes, "table bytes") < 0:
            raise ValueError("table bytes must not be negative")
        span = _header(headers, "X-Nkcolor-Span", required=False)
        if span is not None and any(item <= 0 for item in _csv_numbers(span, 3, "span")):
            raise ValueError("the span must be positive")
        bits = _header(headers, "X-Nkcolor-Exposure-Bits", required=False)
        if bits is not None and integer(bits, "exposure bits") not in (32, 64):
            raise ValueError("exposure bits must be 32 or 64")
        rolloff = _header(headers, "X-Nkcolor-Rolloff", required=False)
        if rolloff is not None:
            values = [finite_float(item, "shadow roll-off") for item in rolloff.split(",")]
            if len(values) < 9 or len(values) != 9 + 2 * sum(int(item) for item in values[:3]):
                raise ValueError("the shadow roll-off values do not fit their counts")
        light = _header(headers, "X-Nkcolor-Light-Key", required=False)
        if light is not None:
            text(light, "film process tables key", empty=False)
        headroom = _header(headers, "X-Nkcolor-Highlight-Headroom", required=False)
        if headroom is not None and finite_float(headroom, "highlight white point") <= 0:
            raise ValueError("the highlight white point must be positive")
        return cls(headers)


@dataclass(frozen=True)
class ClientPrecalLightBinaryMetadata(_ResponseMetadata):
    """One frame's film process tables for the browser (3 by 65536, uint16)."""

    @classmethod
    def from_mapping(cls, value: object) -> "ClientPrecalLightBinaryMetadata":
        headers = _standard_headers(value, "client film process tables response", ("application/octet-stream",))
        text(_header(headers, "X-Nkcolor-Light-Key"), "film process tables key", empty=False)
        return cls(headers)
