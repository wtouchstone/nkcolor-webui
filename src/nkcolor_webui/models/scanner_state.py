"""Validated scanner request and progress records."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Mapping, Optional, Tuple

from ._values import (
    EMPTY_MAPPING,
    boolean,
    extras_from,
    finite_float,
    freeze_mapping,
    integer,
    numeric_quad,
    optional_text,
    require_mapping,
    text,
    thaw_json,
)
from .scan import DEFAULT_SCAN_QUARTER_TURNS, ScanFrameRequest


FILMS = ("positive", "negative", "kodachrome", "mono")
FORMATS = ("", "135", "half", "IX240", "16", "645", "66", "67", "68", "69")
IR_DUST_MODES = ("during_scan", "after_scan", "optical_ml", "none")
DUST_QUALITIES = ("normal", "fine")
WHITE_BALANCE_MODES = ("default", "unlocked", "locked")
FOCUS_MODES = ("default", "point", "position")

_SCAN_FIELDS = (
    "ui_scanner",
    "device",
    "scanner_model",
    "scan_folder",
    "name_prefix",
    "name_digits",
    "name_suffix",
    "starting_index",
    "overwrite_existing",
    "film",
    "format",
    "frame_items",
    "frame_table_items",
    "dpi",
    "preview_dpi",
    "overscan",
    "full_width",
    "samples",
    "superfine",
    "ir_dust_removal",
    "dust_quality",
    "optical_dust_detect",
    "optical_capture_ir",
    "dust_driver",
    "preview_dust",
    "infrared",
    "clean",
    "white_balance",
    "lock_ae",
    "meter",
    "nikon_meter",
    "focus_mode",
    "focus",
    "focus_position",
    "force_autofocus",
    "exposures",
    "nikon_pipeline",
    "no_eject",
    "cms",
    "frame",
    "frame_number",
    "frame_rect",
    "frame_adjustment",
    "quarter_turns",
)


def _bounded_integer(value: object, name: str, low: int, high: int) -> int:
    result = integer(value, name)
    if result < low or result > high:
        raise ValueError(f"{name} must be from {low} through {high}")
    return result


def _optional_bounded_integer(
    value: object, name: str, low: int, high: int
) -> Optional[int]:
    if value in (None, ""):
        return None
    return _bounded_integer(value, name, low, high)


def _choice(value: object, name: str, choices: Tuple[str, ...]) -> str:
    result = text(value, name)
    if result not in choices:
        raise ValueError(f"unsupported {name}")
    return result


def _film_format(value: object) -> str:
    result = str(value)
    if result in FORMATS:
        return result
    try:
        numeric = float(result)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("unsupported scan format") from None
    if not math.isfinite(numeric):
        raise ValueError("scan format must be finite")
    return result


def _mapping_list(value: object, name: str) -> Tuple[Mapping[str, object], ...]:
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list")
    return tuple(freeze_mapping(item, f"{name} item") for item in value)


def _scan_frames(value: object) -> Tuple[ScanFrameRequest, ...]:
    if not isinstance(value, (list, tuple)):
        raise TypeError("scan frame items must be a list")
    result = tuple(ScanFrameRequest.from_mapping(item) for item in value)
    frames = [item.frame for item in result]
    if len(frames) != len(set(frames)):
        raise ValueError("scan frame numbers must be unique")
    return result


def _focus(value: object) -> Tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("scan focus must contain x and y")
    result = tuple(finite_float(item, "scan focus") for item in value)
    if any(item < 0.0 or item > 1.0 for item in result):
        raise ValueError("scan focus values must be from 0 through 1")
    return result  # type: ignore[return-value]


def _exposures(value: object) -> Optional[Tuple[int, int, int]]:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError("scan exposures must contain red, green, and blue")
    return tuple(
        _bounded_integer(item, "scan exposure", 1, 0xFFFFFFFF) for item in value
    )  # type: ignore[return-value]


@dataclass(frozen=True)
class ScanSettings:
    ui_scanner: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)
    device: str = ""
    scanner_model: str = ""
    scan_folder: str = ""
    name_prefix: str = ""
    name_digits: int = 3
    name_suffix: str = ""
    starting_index: int = 1
    overwrite_existing: bool = False
    film: str = "negative"
    format: str = ""
    frame_items: Tuple[ScanFrameRequest, ...] = ()
    frame_table_items: Tuple[Mapping[str, object], ...] = ()
    dpi: Optional[int] = None
    preview_dpi: int = 500
    overscan: int = 0
    full_width: bool = False
    samples: int = 1
    superfine: bool = False
    ir_dust_removal: str = "during_scan"
    dust_quality: str = "normal"
    optical_dust_detect: bool = False
    optical_capture_ir: bool = False
    white_balance: str = "default"
    lock_ae: bool = False
    meter: bool = True
    nikon_meter: bool = True
    focus_mode: str = "default"
    focus: Tuple[float, float] = (0.5, 0.5)
    focus_position: int = 0
    force_autofocus: bool = False
    exposures: Optional[Tuple[int, int, int]] = None
    nikon_pipeline: bool = True
    no_eject: bool = True
    cms: bool = True
    frame: Optional[int] = None
    frame_number: Optional[int] = None
    frame_rect: Optional[Tuple[float, float, float, float]] = None
    frame_adjustment: int = 0
    quarter_turns: int = DEFAULT_SCAN_QUARTER_TURNS
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScanSettings":
        data = require_mapping(value, "scan settings")
        frame = _optional_bounded_integer(data.get("frame"), "preview frame", 0, 65534)
        frame_number = _optional_bounded_integer(
            data.get("frame_number"), "source frame", 1, 65535
        )
        rect = None
        if data.get("frame_rect") is not None:
            rect = numeric_quad(data["frame_rect"], "preview frame rectangle")
            top, left, bottom, right = rect
            if min(rect) < 0 or bottom <= top or right <= left:
                raise ValueError("preview frame rectangle must have positive bounds")
        legacy_driver = str(data.get("dust_driver", "")).lower()
        has_legacy_ir_mode = any(
            key in data for key in ("dust_driver", "infrared", "clean")
        )
        default_ir_mode = "during_scan"
        if has_legacy_ir_mode:
            default_ir_mode = (
                "during_scan"
                if legacy_driver in ("nkscan", "openice") or data.get("clean") is True
                else "after_scan"
                if data.get("infrared") is True
                else "none"
            )
        return cls(
            ui_scanner=freeze_mapping(data.get("ui_scanner", {}), "scanner UI state"),
            device=text(data.get("device", ""), "scanner device"),
            scanner_model=text(data.get("scanner_model", ""), "scanner model"),
            scan_folder=text(data.get("scan_folder", ""), "scan folder"),
            name_prefix=text(data.get("name_prefix", ""), "scan name prefix"),
            name_digits=_bounded_integer(data.get("name_digits", 3), "scan name digits", 1, 12),
            name_suffix=text(data.get("name_suffix", ""), "scan name suffix"),
            starting_index=_bounded_integer(data.get("starting_index", 1), "scan starting index", 0, 0x7FFFFFFF),
            overwrite_existing=boolean(data.get("overwrite_existing", False), "scan overwrite existing"),
            film=_choice(data.get("film", "negative"), "film type", FILMS),
            format=_film_format(data.get("format", "")),
            frame_items=_scan_frames(data.get("frame_items", [])),
            frame_table_items=_mapping_list(
                data.get("frame_table_items", []), "scan frame table"
            ),
            dpi=_optional_bounded_integer(data.get("dpi"), "scan dpi", 1, 65535),
            preview_dpi=_bounded_integer(
                data.get("preview_dpi", 500), "preview dpi", 1, 65535
            ),
            overscan=_bounded_integer(
                data.get("overscan", 0), "scan overscan", 0, 0xFFFFFFFF
            ),
            full_width=boolean(data.get("full_width", False), "scan full width"),
            samples=_bounded_integer(data.get("samples", 1), "scan samples", 1, 16),
            superfine=boolean(data.get("superfine", False), "scan superfine"),
            ir_dust_removal=_choice(
                data.get("ir_dust_removal", default_ir_mode),
                "IR dust-removal mode",
                IR_DUST_MODES,
            ),
            dust_quality=_choice(
                data.get("dust_quality", "normal"), "dust quality", DUST_QUALITIES
            ),
            optical_dust_detect=boolean(
                data.get("optical_dust_detect", False), "optical dust detection"
            ),
            optical_capture_ir=boolean(
                data.get("optical_capture_ir", False), "optical capture IR"
            ),
            white_balance=_choice(
                data.get("white_balance", "default"),
                "white-balance mode",
                WHITE_BALANCE_MODES,
            ),
            lock_ae=boolean(data.get("lock_ae", False), "scan exposure lock"),
            meter=boolean(data.get("meter", True), "scan meter"),
            nikon_meter=boolean(data.get("nikon_meter", True), "Nikon meter"),
            focus_mode=_choice(
                data.get("focus_mode", "default"), "focus mode", FOCUS_MODES
            ),
            focus=_focus(data.get("focus", (0.5, 0.5))),
            focus_position=_bounded_integer(
                data.get("focus_position", 0), "focus position", 0, 65535
            ),
            force_autofocus=boolean(
                data.get("force_autofocus", False), "forced autofocus"
            ),
            exposures=_exposures(data.get("exposures")),
            nikon_pipeline=boolean(
                data.get("nikon_pipeline", True), "Nikon pipeline"
            ),
            no_eject=boolean(data.get("no_eject", True), "no-eject setting"),
            cms=boolean(data.get("cms", True), "Nikon CMS"),
            frame=frame,
            frame_number=frame_number,
            frame_rect=rect,
            frame_adjustment=integer(
                data.get("frame_adjustment", 0), "preview frame adjustment"
            ),
            quarter_turns=integer(
                data.get("quarter_turns", DEFAULT_SCAN_QUARTER_TURNS),
                "preview quarter turns",
            )
            % 4,
            extra_fields=extras_from(data, _SCAN_FIELDS),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "ui_scanner": thaw_json(self.ui_scanner),
                "device": self.device,
                "scanner_model": self.scanner_model,
                "scan_folder": self.scan_folder,
                "name_prefix": self.name_prefix,
                "name_digits": self.name_digits,
                "name_suffix": self.name_suffix,
                "starting_index": self.starting_index,
                "overwrite_existing": self.overwrite_existing,
                "film": self.film,
                "format": self.format,
                "frame_items": [item.to_mapping() for item in self.frame_items],
                "frame_table_items": [thaw_json(item) for item in self.frame_table_items],
                "dpi": self.dpi,
                "preview_dpi": self.preview_dpi,
                "overscan": self.overscan,
                "full_width": self.full_width,
                "samples": self.samples,
                "superfine": self.superfine,
                "ir_dust_removal": self.ir_dust_removal,
                "dust_quality": self.dust_quality,
                "optical_dust_detect": self.optical_dust_detect,
                "optical_capture_ir": self.optical_capture_ir,
                "white_balance": self.white_balance,
                "lock_ae": self.lock_ae,
                "meter": self.meter,
                "nikon_meter": self.nikon_meter,
                "focus_mode": self.focus_mode,
                "focus": list(self.focus),
                "focus_position": self.focus_position,
                "force_autofocus": self.force_autofocus,
                "exposures": None if self.exposures is None else list(self.exposures),
                "nikon_pipeline": self.nikon_pipeline,
                "no_eject": self.no_eject,
                "cms": self.cms,
                "frame": self.frame,
                "frame_number": self.frame_number,
                "frame_rect": None if self.frame_rect is None else list(self.frame_rect),
                "frame_adjustment": self.frame_adjustment,
                "quarter_turns": self.quarter_turns,
            }
        )
        return result


def _optional_mapping(value: object, name: str) -> Optional[Mapping[str, object]]:
    if value is None:
        return None
    return freeze_mapping(value, name)


def _optional_string_list(value: object, name: str) -> Optional[Tuple[str, ...]]:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list")
    return tuple(text(item, f"{name} item") for item in value)


@dataclass(frozen=True)
class ScanJobState:
    state: str
    items: Tuple[Mapping[str, object], ...] = ()
    kind: Optional[str] = None
    transient: Optional[bool] = None
    log: Optional[Tuple[str, ...]] = None
    error: Optional[str] = None
    result: Optional[Mapping[str, object]] = None
    captures: Optional[Tuple[str, ...]] = None
    project: Optional[str] = None
    session: Optional[str] = None
    command: Optional[Tuple[str, ...]] = None
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScanJobState":
        data = require_mapping(value, "scan job state")
        if "state" not in data:
            raise ValueError("scan job state needs a state")
        return cls(
            state=text(data["state"], "scan job state", empty=False),
            items=_mapping_list(data.get("items", []), "scan job items"),
            kind=optional_text(data.get("kind"), "scan job kind"),
            transient=(
                None
                if "transient" not in data
                else boolean(data["transient"], "scan job transient")
            ),
            log=_optional_string_list(data.get("log"), "scan job log"),
            error=optional_text(data.get("error"), "scan job error"),
            result=_optional_mapping(data.get("result"), "scan job result"),
            captures=_optional_string_list(data.get("captures"), "scan job captures"),
            project=optional_text(data.get("project"), "scan job project"),
            session=optional_text(data.get("session"), "scan job session"),
            command=_optional_string_list(data.get("command"), "scan job command"),
            extra_fields=extras_from(
                data,
                (
                    "state",
                    "items",
                    "kind",
                    "transient",
                    "log",
                    "error",
                    "result",
                    "captures",
                    "project",
                    "session",
                    "command",
                ),
            ),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "state": self.state,
                "items": [thaw_json(item) for item in self.items],
            }
        )
        for name, value in (
            ("kind", self.kind),
            ("transient", self.transient),
            ("error", self.error),
            ("project", self.project),
            ("session", self.session),
        ):
            if value is not None:
                result[name] = value
        if self.log is not None:
            result["log"] = list(self.log)
        if self.result is not None:
            result["result"] = thaw_json(self.result)
        if self.captures is not None:
            result["captures"] = list(self.captures)
        if self.command is not None:
            result["command"] = list(self.command)
        return result


@dataclass(frozen=True)
class WorkQueueState:
    workers: int
    active: Tuple[Mapping[str, object], ...]
    queued: Tuple[Mapping[str, object], ...]
    queued_count: int
    failed: Tuple[Mapping[str, object], ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "WorkQueueState":
        data = require_mapping(value, "work queue state")
        required = ("workers", "active", "queued", "queued_count", "failed")
        if any(name not in data for name in required):
            raise ValueError("work queue state needs workers, active, queued, queued_count, and failed")
        workers = integer(data["workers"], "work queue workers")
        queued_count = integer(data["queued_count"], "work queue queued count")
        if workers < 1:
            raise ValueError("work queue workers must be at least 1")
        if queued_count < 0:
            raise ValueError("work queue queued count must not be negative")
        return cls(
            workers=workers,
            active=_mapping_list(data["active"], "active work"),
            queued=_mapping_list(data["queued"], "queued work"),
            queued_count=queued_count,
            failed=_mapping_list(data["failed"], "failed work"),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "workers": self.workers,
                "active": [thaw_json(item) for item in self.active],
                "queued": [thaw_json(item) for item in self.queued],
                "queued_count": self.queued_count,
                "failed": [thaw_json(item) for item in self.failed],
            }
        )
        return result
