"""Validated JSON responses for calculation and service routes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

from ._values import (
    EMPTY_MAPPING,
    boolean,
    extras_from,
    finite_float,
    freeze_mapping,
    integer,
    optional_text,
    require_mapping,
    text,
    thaw_json,
)
from .operations import (
    EXPORT_BIT_DEPTHS,
    EXPORT_FORMAT_ERROR,
    EXPORT_FORMATS,
    FRAME_LIGHTS,
    RollFilmRequest,
)
from .project import ProjectItemApiRecord
from .requests import EditInput
from .shared_state import SharedStateEnvelope


def _finite_values(value: object, name: str, length: Optional[int] = None) -> Tuple[float, ...]:
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list")
    if length is not None and len(value) != length:
        raise ValueError(f"{name} must contain {length} values")
    return tuple(finite_float(item, name) for item in value)


def _integer_values(value: object, name: str, length: int) -> Tuple[int, ...]:
    if not isinstance(value, (list, tuple)) or len(value) != length:
        raise ValueError(f"{name} must contain {length} values")
    return tuple(integer(item, name) for item in value)


def _points(
    value: object, name: str, *, length: Optional[int] = None
) -> Tuple[Tuple[float, float], ...]:
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list")
    if length is not None and len(value) != length:
        raise ValueError(f"{name} must contain {length} points")
    result = tuple(_finite_values(point, f"{name} point", 2) for point in value)
    if not result:
        raise ValueError(f"{name} must contain at least one point")
    return result


@dataclass(frozen=True)
class GeometryResult:
    detected_crop: Tuple[float, ...]
    detected_polygon: Tuple[Tuple[float, float], ...]
    real_crop: Tuple[float, ...]
    safe_crop: Tuple[float, ...]
    movement_crop: Tuple[float, ...]
    buffered_crop: Tuple[float, ...]
    output_shape: Tuple[int, int]
    debug_crop: bool
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "GeometryResult":
        data = require_mapping(value, "geometry result")
        required = (
            "detected_crop",
            "detected_polygon",
            "real_crop",
            "safe_crop",
            "movement_crop",
            "buffered_crop",
            "output_shape",
            "debug_crop",
        )
        if any(name not in data for name in required):
            raise ValueError("geometry result is missing a required field")
        output_shape = _integer_values(data["output_shape"], "geometry output shape", 2)
        if any(item < 1 for item in output_shape):
            raise ValueError("geometry output shape values must be at least 1")
        return cls(
            detected_crop=_finite_values(data["detected_crop"], "detected crop", 4),
            detected_polygon=_points(data["detected_polygon"], "detected polygon", length=4),
            real_crop=_finite_values(data["real_crop"], "real crop", 4),
            safe_crop=_finite_values(data["safe_crop"], "safe crop", 4),
            movement_crop=_finite_values(data["movement_crop"], "movement crop", 4),
            buffered_crop=_finite_values(data["buffered_crop"], "buffered crop", 4),
            output_shape=output_shape,  # type: ignore[arg-type]
            debug_crop=boolean(data["debug_crop"], "geometry debug crop"),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "detected_crop": list(self.detected_crop),
                "detected_polygon": [list(point) for point in self.detected_polygon],
                "real_crop": list(self.real_crop),
                "safe_crop": list(self.safe_crop),
                "movement_crop": list(self.movement_crop),
                "buffered_crop": list(self.buffered_crop),
                "output_shape": list(self.output_shape),
                "debug_crop": self.debug_crop,
            }
        )
        return result


@dataclass(frozen=True)
class PrecalPointResponse:
    """``density``: the point on the density curve's input axis, per
    channel (0 to 1 over the density bounds), after the frame's light and
    film process correction."""

    capture_id: str
    density: Tuple[float, float, float]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "PrecalPointResponse":
        data = require_mapping(value, "pre-calibration point response")
        if "capture_id" not in data or "density" not in data:
            raise ValueError("pre-calibration point response needs capture_id and density")
        return cls(
            capture_id=text(data["capture_id"], "pre-calibration point capture id", empty=False),
            density=_finite_values(data["density"], "pre-calibration point density", 3),  # type: ignore[arg-type]
            extra_fields=extras_from(data, ("capture_id", "density")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({"capture_id": self.capture_id, "density": list(self.density)})
        return result


@dataclass(frozen=True)
class PixelProbeResponse:
    capture_id: str
    density: Tuple[float, float, float]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "PixelProbeResponse":
        data = require_mapping(value, "pixel probe response")
        if "capture_id" not in data or "density" not in data:
            raise ValueError("pixel probe response needs capture_id and density")
        return cls(
            capture_id=text(data["capture_id"], "pixel probe capture id", empty=False),
            density=_finite_values(data["density"], "pixel probe density", 3),  # type: ignore[arg-type]
            extra_fields=extras_from(data, ("capture_id", "density")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({"capture_id": self.capture_id, "density": list(self.density)})
        return result


@dataclass(frozen=True)
class BuilderViewResponse:
    channel: str
    characteristic: Tuple[Tuple[float, float], ...]
    intermediate: Tuple[Tuple[float, float], ...]
    final: Tuple[Tuple[float, float], ...]
    exposure: int
    values: Tuple[float, ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "BuilderViewResponse":
        data = require_mapping(value, "builder response")
        required = ("channel", "characteristic", "intermediate", "final", "exposure", "values")
        if any(name not in data for name in required):
            raise ValueError("builder response is missing a required field")
        channel = text(data["channel"], "builder response channel")
        if channel not in ("red", "green", "blue"):
            raise ValueError("builder response channel must be red, green, or blue")
        exposure = integer(data["exposure"], "builder response exposure")
        if exposure < 1:
            raise ValueError("builder response exposure must be at least 1")
        values = _finite_values(data["values"], "builder response values")
        if not values:
            raise ValueError("builder response values must not be empty")
        characteristic = _points(data["characteristic"], "builder characteristic")
        if len(characteristic) < 2:
            raise ValueError("builder characteristic must contain at least two points")
        return cls(
            channel=channel,
            characteristic=characteristic,
            intermediate=_points(data["intermediate"], "builder intermediate", length=257),
            final=_points(data["final"], "builder final", length=257),
            exposure=exposure,
            values=values,
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "channel": self.channel,
                "characteristic": [list(point) for point in self.characteristic],
                "intermediate": [list(point) for point in self.intermediate],
                "final": [list(point) for point in self.final],
                "exposure": self.exposure,
                "values": list(self.values),
            }
        )
        return result


@dataclass(frozen=True)
class LevelCounts:
    horizontal: int
    vertical: int

    @classmethod
    def from_mapping(cls, value: object) -> "LevelCounts":
        data = require_mapping(value, "level counts")
        if "horizontal" not in data or "vertical" not in data:
            raise ValueError("level counts need horizontal and vertical values")
        horizontal = integer(data["horizontal"], "horizontal level count")
        vertical = integer(data["vertical"], "vertical level count")
        if horizontal < 0 or vertical < 0:
            raise ValueError("level counts must not be negative")
        return cls(horizontal=horizontal, vertical=vertical)

    def to_mapping(self) -> dict:
        return {"horizontal": self.horizontal, "vertical": self.vertical}


@dataclass(frozen=True)
class LevelResponse:
    correction: float
    counts: Optional[LevelCounts] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "LevelResponse":
        data = require_mapping(value, "level response")
        if "correction" not in data:
            raise ValueError("level response needs a correction")
        return cls(
            correction=finite_float(data["correction"], "level correction"),
            counts=None if "counts" not in data else LevelCounts.from_mapping(data["counts"]),
            extra_fields=extras_from(data, ("correction", "counts")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["correction"] = self.correction
        if self.counts is not None:
            result["counts"] = self.counts.to_mapping()
        return result


@dataclass(frozen=True)
class PrecalPresetItem:
    id: str
    stock: str
    development: str
    edit: EditInput
    built_in: bool
    format: Optional[str] = None
    film: Optional[RollFilmRequest] = None

    @classmethod
    def from_mapping(cls, value: object) -> "PrecalPresetItem":
        data = require_mapping(value, "Pre-calibration preset item")
        required = ("id", "stock", "development", "built_in")
        if any(name not in data for name in required):
            raise ValueError("Pre-calibration preset item is missing a required field")
        raw_film = data.get("film")
        film = None if raw_film is None else RollFilmRequest.from_mapping(raw_film)
        return cls(
            id=text(data["id"], "Pre-calibration preset id", empty=False),
            stock=text(data["stock"], "Pre-calibration stock", empty=False),
            development=text(data["development"], "Pre-calibration development", empty=False),
            edit=EditInput.from_mapping(
                {
                    key: item
                    for key, item in data.items()
                    if key not in ("id", "stock", "development", "built_in", "format", "film")
                }
            ),
            built_in=boolean(data["built_in"], "Pre-calibration built-in flag"),
            format=optional_text(data.get("format"), "Pre-calibration preset format"),
            film=film,
        )

    def to_mapping(self) -> dict:
        result = self.edit.to_mapping()
        result.update(
            {
                "id": self.id,
                "stock": self.stock,
                "development": self.development,
                "built_in": self.built_in,
            }
        )
        if self.format is not None:
            result["format"] = self.format
        if self.film is not None:
            result["film"] = self.film.to_mapping()
        return result


@dataclass(frozen=True)
class PrecalPresetListResponse:
    presets: Tuple[PrecalPresetItem, ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "PrecalPresetListResponse":
        data = require_mapping(value, "Pre-calibration preset list")
        raw = data.get("presets")
        if not isinstance(raw, list):
            raise TypeError("Pre-calibration presets must be a list")
        return cls(
            presets=tuple(PrecalPresetItem.from_mapping(item) for item in raw),
            extra_fields=extras_from(data, ("presets",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["presets"] = [item.to_mapping() for item in self.presets]
        return result


@dataclass(frozen=True)
class RollNegativeStatusResponse:
    available: bool
    measured: bool
    state: str
    image_count: int
    measured_image_count: int
    base_frames: Tuple[int, int, int]
    revision: int
    message: str
    film: Tuple[bool, bool, str, str] = (False, False, "nikon_c41", "off")

    @classmethod
    def from_mapping(cls, value: object) -> "RollNegativeStatusResponse":
        data = require_mapping(value, "roll negative status")
        required = (
            "available", "measured", "state", "image_count",
            "measured_image_count", "base_frames", "revision", "message", "film",
        )
        if any(name not in data for name in required):
            raise ValueError("roll negative status is missing a required field")
        state = text(data["state"], "roll measurement state")
        if state not in ("idle", "queued", "measuring", "ready", "failed"):
            raise ValueError("roll measurement state is invalid")
        frames = tuple(integer(v, "roll base frame count") for v in data["base_frames"])
        if len(frames) != 3:
            raise ValueError("roll base frame counts need three channels")
        return cls(
            available=boolean(data["available"], "roll measurement availability"),
            measured=boolean(data["measured"], "roll measured"),
            state=state,
            image_count=integer(data["image_count"], "roll image count"),
            measured_image_count=integer(data["measured_image_count"], "roll measured image count"),
            base_frames=frames,
            revision=integer(data["revision"], "roll measurement revision"),
            message=text(data["message"], "roll measurement message"),
            film=_film(data["film"]),
        )

    def to_mapping(self) -> dict:
        return {
            "available": self.available,
            "measured": self.measured,
            "state": self.state,
            "image_count": self.image_count,
            "measured_image_count": self.measured_image_count,
            "base_frames": list(self.base_frames),
            "revision": self.revision,
            "message": self.message,
            "film": {
                "align_base": self.film[0],
                "anchor_black": self.film[1],
                "slopes": self.film[2],
                "light_balance": self.film[3],
            },
        }


def _film(value: object) -> Tuple[bool, bool, str, str]:
    parsed = RollFilmRequest.from_mapping(value)
    return parsed.align_base, parsed.anchor_black, parsed.slopes, parsed.light_balance


@dataclass(frozen=True)
class RollAnalysisStatusResponse:
    """The roll analysis state, each frame's light, and the neutralize result."""

    available: bool
    state: str
    task: str
    image_count: int
    analyzed: bool
    frames: Tuple[Mapping[str, object], ...]
    result: Optional[Mapping[str, object]]
    message: str
    test_charts: Tuple[Mapping[str, object], ...] = ()
    chart_greys: int = 0
    grey_picks: int = 0
    # True while the test chart chain runs: analysis if needed, then neutralize
    from_charts: bool = False

    @classmethod
    def from_mapping(cls, value: object) -> "RollAnalysisStatusResponse":
        data = require_mapping(value, "roll analysis status")
        required = ("available", "state", "task", "image_count", "analyzed", "frames", "result", "message")
        if any(name not in data for name in required):
            raise ValueError("roll analysis status is missing a required field")
        state = text(data["state"], "roll analysis state")
        if state not in ("idle", "queued", "running", "failed"):
            raise ValueError("roll analysis state is invalid")
        task = text(data["task"], "roll analysis task")
        if task not in ("", "collect", "neutralize"):
            raise ValueError("roll analysis task is invalid")
        if not isinstance(data["frames"], (list, tuple)):
            raise ValueError("roll analysis frames must be a list")
        frames = []
        for frame in data["frames"]:
            source = require_mapping(frame, "roll analysis frame")
            for name in ("light", "detected"):
                if source.get(name) not in FRAME_LIGHTS:
                    raise ValueError(f"roll analysis frame {name} is invalid")
            frames.append(freeze_mapping({
                "capture_id": text(source.get("capture_id"), "roll analysis frame capture id"),
                "light": source["light"],
                "detected": source["detected"],
                "warmth": finite_float(source.get("warmth"), "roll analysis frame warmth"),
            }, "roll analysis frame"))
        result = data["result"]
        if result is not None:
            source = require_mapping(result, "roll analysis result")
            # The roll's grey path is absent when no frame went into the
            # Neutralize (only picked greys or test chart greys): the curves
            # come from those greys alone. A status that rejected that result
            # never reached the browser, so the Neutralize never finished
            # there (2026-11-25, one picked grey on the 500T London roll).
            for name in ("green", "red", "blue", "share"):
                if name not in source:
                    continue
                values = source.get(name)
                if not isinstance(values, (list, tuple)):
                    raise ValueError(f"roll analysis {name} must be a list")
                for item in values:
                    finite_float(item, f"roll analysis {name}")
            result = freeze_mapping(source, "roll analysis result")
        charts = []
        for chart in data.get("test_charts", ()) or ():
            source = require_mapping(chart, "test chart")
            text(source.get("capture_id"), "test chart capture id")
            for patch in source.get("patches", ()):
                if require_mapping(patch, "test chart patch").get("kind") not in (
                    "grey", "color", "red", "green", "blue"
                ):
                    raise ValueError("test chart patch kind is invalid")
            charts.append(freeze_mapping(source, "test chart"))
        return cls(
            test_charts=tuple(charts),
            chart_greys=integer(data.get("chart_greys", 0), "test chart grey count"),
            grey_picks=integer(data.get("grey_picks", 0), "picked grey count"),
            from_charts=boolean(data.get("from_charts", False), "roll analysis test chart chain"),
            available=boolean(data["available"], "roll analysis availability"),
            state=state,
            task=task,
            image_count=integer(data["image_count"], "roll analysis image count"),
            analyzed=boolean(data["analyzed"], "roll analysis completeness"),
            frames=tuple(frames),
            result=result,
            message=text(data["message"], "roll analysis message"),
        )

    def to_mapping(self) -> dict:
        return {
            "available": self.available,
            "state": self.state,
            "task": self.task,
            "image_count": self.image_count,
            "analyzed": self.analyzed,
            "frames": [thaw_json(frame) for frame in self.frames],
            "result": None if self.result is None else thaw_json(self.result),
            "message": self.message,
            "test_charts": [thaw_json(chart) for chart in self.test_charts],
            "chart_greys": self.chart_greys,
            "grey_picks": self.grey_picks,
            "from_charts": self.from_charts,
        }


@dataclass(frozen=True)
class ScanPresetItem:
    id: str
    format: str
    name: str
    settings: Mapping[str, object]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScanPresetItem":
        data = require_mapping(value, "scan preset item")
        required = ("id", "format", "name", "settings")
        if any(name not in data for name in required):
            raise ValueError("scan preset item is missing a required field")
        format_name = text(data["format"], "scan preset format")
        if format_name != "nkcolor-scan-preset-v1":
            raise ValueError("scan preset format must be nkcolor-scan-preset-v1")
        return cls(
            id=text(data["id"], "scan preset id", empty=False),
            format=format_name,
            name=text(data["name"], "scan preset name", empty=False),
            settings=freeze_mapping(data["settings"], "scan preset settings"),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "id": self.id,
                "format": self.format,
                "name": self.name,
                "settings": thaw_json(self.settings),
            }
        )
        return result


@dataclass(frozen=True)
class ScanPresetListResponse:
    presets: Tuple[ScanPresetItem, ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScanPresetListResponse":
        data = require_mapping(value, "scan preset list")
        raw = data.get("presets")
        if not isinstance(raw, list):
            raise TypeError("scan presets must be a list")
        return cls(
            presets=tuple(ScanPresetItem.from_mapping(item) for item in raw),
            extra_fields=extras_from(data, ("presets",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["presets"] = [item.to_mapping() for item in self.presets]
        return result


@dataclass(frozen=True)
class ScanNameSuggestionResponse:
    starting_index: int
    example: str
    matches: Tuple[str, ...]

    @classmethod
    def from_mapping(cls, value: object) -> "ScanNameSuggestionResponse":
        data = require_mapping(value, "scan name suggestion")
        raw_matches = data.get("matches")
        if not isinstance(raw_matches, list):
            raise TypeError("scan name suggestion matches must be a list")
        starting_index = integer(
            data.get("starting_index"), "scan name suggestion starting index"
        )
        if starting_index < 0:
            raise ValueError("scan name suggestion starting index must not be negative")
        return cls(
            starting_index=starting_index,
            example=text(data.get("example"), "scan name suggestion example"),
            matches=tuple(
                text(item, "scan name suggestion match", empty=False)
                for item in raw_matches
            ),
        )

    def to_mapping(self) -> dict:
        return {
            "starting_index": self.starting_index,
            "example": self.example,
            "matches": list(self.matches),
        }


@dataclass(frozen=True)
class ScannerCapabilitiesResponse:
    vendor: str
    product: str
    revision: str
    model: Optional[str]
    x_dpi_range: Tuple[int, int]
    y_dpi_range: Tuple[int, int]
    optical_dpi: int
    max_frames: int
    thumbnail_dpi: Tuple[int, int]
    focus_range: Tuple[int, int]
    max_samples: int
    framing: str
    thumbnail: bool
    multi_line: bool
    eject: bool
    autofocus: bool
    hardware_metering: bool
    interleavings: Tuple[str, ...]
    x_boundary: int
    y_boundary: int
    exposure_range: Tuple[int, int]
    exact_nikon: bool
    nikon_cms: bool
    nikon_negative_meter: bool
    nkscan_dust: bool
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScannerCapabilitiesResponse":
        data = require_mapping(value, "scanner capabilities")
        fields = (
            "vendor", "product", "revision", "model", "x_dpi_range", "y_dpi_range",
            "optical_dpi", "max_frames", "thumbnail_dpi", "focus_range", "max_samples",
            "framing", "thumbnail", "multi_line", "eject", "autofocus",
            "hardware_metering", "interleavings", "x_boundary", "y_boundary",
            "exposure_range", "exact_nikon", "nikon_cms", "nikon_negative_meter",
            "nkscan_dust",
        )
        if any(name not in data for name in fields):
            raise ValueError("scanner capabilities are missing a required field")
        interleavings = data["interleavings"]
        if not isinstance(interleavings, (list, tuple)):
            raise TypeError("scanner interleavings must be a list")
        result = cls(
            vendor=text(data["vendor"], "scanner vendor"),
            product=text(data["product"], "scanner product"),
            revision=text(data["revision"], "scanner revision"),
            model=optional_text(data["model"], "scanner model"),
            x_dpi_range=_integer_values(data["x_dpi_range"], "scanner x dpi range", 2),  # type: ignore[arg-type]
            y_dpi_range=_integer_values(data["y_dpi_range"], "scanner y dpi range", 2),  # type: ignore[arg-type]
            optical_dpi=integer(data["optical_dpi"], "scanner optical dpi"),
            max_frames=integer(data["max_frames"], "scanner maximum frames"),
            thumbnail_dpi=_integer_values(data["thumbnail_dpi"], "scanner thumbnail dpi", 2),  # type: ignore[arg-type]
            focus_range=_integer_values(data["focus_range"], "scanner focus range", 2),  # type: ignore[arg-type]
            max_samples=integer(data["max_samples"], "scanner maximum samples"),
            framing=text(data["framing"], "scanner framing"),
            thumbnail=boolean(data["thumbnail"], "scanner thumbnail support"),
            multi_line=boolean(data["multi_line"], "scanner multi-line support"),
            eject=boolean(data["eject"], "scanner eject support"),
            autofocus=boolean(data["autofocus"], "scanner autofocus support"),
            hardware_metering=boolean(data["hardware_metering"], "scanner hardware metering"),
            interleavings=tuple(text(item, "scanner interleaving") for item in interleavings),
            x_boundary=integer(data["x_boundary"], "scanner x boundary"),
            y_boundary=integer(data["y_boundary"], "scanner y boundary"),
            exposure_range=_integer_values(data["exposure_range"], "scanner exposure range", 2),  # type: ignore[arg-type]
            exact_nikon=boolean(data["exact_nikon"], "exact Nikon support"),
            nikon_cms=boolean(data["nikon_cms"], "Nikon CMS support"),
            nikon_negative_meter=boolean(data["nikon_negative_meter"], "Nikon negative meter support"),
            nkscan_dust=boolean(data["nkscan_dust"], "nkscan dust support"),
            extra_fields=extras_from(data, fields),
        )
        if min(result.x_dpi_range + result.y_dpi_range + result.thumbnail_dpi + result.focus_range + result.exposure_range) < 0:
            raise ValueError("scanner capability ranges must not contain negative values")
        if min(result.optical_dpi, result.max_frames, result.max_samples, result.x_boundary, result.y_boundary) < 0:
            raise ValueError("scanner capability values must not be negative")
        return result

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "vendor": self.vendor,
                "product": self.product,
                "revision": self.revision,
                "model": self.model,
                "x_dpi_range": list(self.x_dpi_range),
                "y_dpi_range": list(self.y_dpi_range),
                "optical_dpi": self.optical_dpi,
                "max_frames": self.max_frames,
                "thumbnail_dpi": list(self.thumbnail_dpi),
                "focus_range": list(self.focus_range),
                "max_samples": self.max_samples,
                "framing": self.framing,
                "thumbnail": self.thumbnail,
                "multi_line": self.multi_line,
                "eject": self.eject,
                "autofocus": self.autofocus,
                "hardware_metering": self.hardware_metering,
                "interleavings": list(self.interleavings),
                "x_boundary": self.x_boundary,
                "y_boundary": self.y_boundary,
                "exposure_range": list(self.exposure_range),
                "exact_nikon": self.exact_nikon,
                "nikon_cms": self.nikon_cms,
                "nikon_negative_meter": self.nikon_negative_meter,
                "nkscan_dust": self.nkscan_dust,
            }
        )
        return result


@dataclass(frozen=True)
class ScannerPreviewResponse:
    image: str
    shape: Tuple[int, int, int]
    capture_id: str
    library: Tuple[ProjectItemApiRecord, ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScannerPreviewResponse":
        data = require_mapping(value, "scanner preview response")
        required = ("image", "shape", "capture_id", "library")
        if any(name not in data for name in required):
            raise ValueError("scanner preview response is missing a required field")
        raw_library = data["library"]
        if not isinstance(raw_library, list):
            raise TypeError("scanner preview library must be a list")
        shape = _integer_values(data["shape"], "scanner preview shape", 3)
        if shape[0] < 1 or shape[1] < 1 or shape[2] != 3:
            raise ValueError("scanner preview shape must be positive RGB dimensions")
        return cls(
            image=text(data["image"], "scanner preview image", empty=False),
            shape=shape,  # type: ignore[arg-type]
            capture_id=text(data["capture_id"], "scanner preview capture id", empty=False),
            library=tuple(ProjectItemApiRecord.from_mapping(item) for item in raw_library),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "image": self.image,
                "shape": list(self.shape),
                "capture_id": self.capture_id,
                "library": [item.to_mapping() for item in self.library],
            }
        )
        return result


@dataclass(frozen=True)
class ExportedFileRecord:
    id: str
    path: str
    width: int
    height: int
    bit_depth: int
    format: str
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ExportedFileRecord":
        data = require_mapping(value, "exported file")
        required = ("id", "path", "width", "height", "bit_depth", "format")
        if any(name not in data for name in required):
            raise ValueError("exported file is missing a required field")
        width = integer(data["width"], "exported width")
        height = integer(data["height"], "exported height")
        bit_depth = integer(data["bit_depth"], "exported bit depth")
        format_name = text(data["format"], "exported format").lower()
        if width < 1 or height < 1:
            raise ValueError("exported dimensions must be positive")
        if bit_depth not in EXPORT_BIT_DEPTHS:
            raise ValueError("exported bit depth must be 8, 10, 12, or 16")
        if format_name not in EXPORT_FORMATS:
            raise ValueError("exported " + EXPORT_FORMAT_ERROR[len("export "):])
        return cls(
            id=text(data["id"], "exported capture id", empty=False),
            path=text(data["path"], "exported path", empty=False),
            width=width,
            height=height,
            bit_depth=bit_depth,
            format=format_name,
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "id": self.id,
                "path": self.path,
                "width": self.width,
                "height": self.height,
                "bit_depth": self.bit_depth,
                "format": self.format,
            }
        )
        return result


@dataclass(frozen=True)
class ExportUploadRecord:
    id: str
    capture_id: str
    name: str
    kind: str
    status: str
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ExportUploadRecord":
        data = require_mapping(value, "export upload")
        required = ("id", "capture_id", "name", "kind", "status")
        if any(name not in data for name in required):
            raise ValueError("export upload is missing a required field")
        kind = text(data["kind"], "export upload kind")
        if kind not in ("export", "raw"):
            raise ValueError("export upload kind must be export or raw")
        return cls(
            id=text(data["id"], "export upload id", empty=False),
            capture_id=text(data["capture_id"], "export upload capture id", empty=False),
            name=text(data["name"], "export upload name", empty=False),
            kind=kind,
            status=text(data["status"], "export upload status"),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "id": self.id,
                "capture_id": self.capture_id,
                "name": self.name,
                "kind": self.kind,
                "status": self.status,
            }
        )
        return result


@dataclass(frozen=True)
class ExportResponse:
    folder: str
    files: Tuple[ExportedFileRecord, ...]
    uploads: Tuple[ExportUploadRecord, ...] = ()
    album: Optional[Mapping[str, object]] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ExportResponse":
        data = require_mapping(value, "export response")
        if "folder" not in data or "files" not in data:
            raise ValueError("export response needs folder and files")
        raw_files = data["files"]
        raw_uploads = data.get("uploads", [])
        if not isinstance(raw_files, list):
            raise TypeError("export response files must be a list")
        if not isinstance(raw_uploads, list):
            raise TypeError("export response uploads must be a list")
        raw_album = data.get("album")
        album = None if raw_album is None else freeze_mapping(raw_album, "export album")
        return cls(
            folder=text(data["folder"], "export folder", empty=False),
            files=tuple(ExportedFileRecord.from_mapping(item) for item in raw_files),
            uploads=tuple(ExportUploadRecord.from_mapping(item) for item in raw_uploads),
            album=album,
            extra_fields=extras_from(data, ("folder", "files", "uploads", "album")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "folder": self.folder,
                "files": [item.to_mapping() for item in self.files],
                "uploads": [item.to_mapping() for item in self.uploads],
                "album": None if self.album is None else thaw_json(self.album),
            }
        )
        return result


@dataclass(frozen=True)
class ExportCancelResponse:
    state: str = "cancelling"
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ExportCancelResponse":
        data = require_mapping(value, "export-cancel response")
        if "state" not in data:
            raise ValueError("export-cancel response needs state")
        state = text(data["state"], "export-cancel state")
        if state not in ("cancelling", "idle"):
            raise ValueError("export-cancel state must be cancelling or idle")
        return cls(state=state, extra_fields=extras_from(data, ("state",)))

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["state"] = self.state
        return result


@dataclass(frozen=True)
class ScannerEjectResponse:
    shared_state: SharedStateEnvelope
    message: str

    @classmethod
    def from_mapping(cls, value: object) -> "ScannerEjectResponse":
        data = require_mapping(value, "scanner eject response")
        if "message" not in data:
            raise ValueError("scanner eject response needs a message")
        return cls(
            shared_state=SharedStateEnvelope.from_mapping(
                {key: item for key, item in data.items() if key != "message"}
            ),
            message=text(data["message"], "scanner eject message"),
        )

    def to_mapping(self) -> dict:
        result = self.shared_state.to_mapping()
        result["message"] = self.message
        return result


@dataclass(frozen=True)
class ScannerCalibrateResponse:
    shared_state: SharedStateEnvelope
    message: str

    @classmethod
    def from_mapping(cls, value: object) -> "ScannerCalibrateResponse":
        data = require_mapping(value, "scanner calibrate response")
        if "message" not in data:
            raise ValueError("scanner calibrate response needs a message")
        return cls(
            shared_state=SharedStateEnvelope.from_mapping(
                {key: item for key, item in data.items() if key != "message"}
            ),
            message=text(data["message"], "scanner calibrate message"),
        )

    def to_mapping(self) -> dict:
        result = self.shared_state.to_mapping()
        result["message"] = self.message
        return result
