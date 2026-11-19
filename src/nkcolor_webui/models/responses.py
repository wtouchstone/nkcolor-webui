"""Validated JSON responses at the Web UI HTTP boundary."""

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
from .project import ProjectItemApiRecord
from .scanner_state import ScanJobState, WorkQueueState


def _mapping_list(value: object, name: str) -> Tuple[Mapping[str, object], ...]:
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list")
    return tuple(freeze_mapping(item, f"{name} item") for item in value)


def _library(value: object) -> Tuple[ProjectItemApiRecord, ...]:
    if not isinstance(value, (list, tuple)):
        raise TypeError("library must be a list")
    return tuple(ProjectItemApiRecord.from_mapping(item) for item in value)


def _named_paths(value: object, name: str) -> Tuple[Mapping[str, object], ...]:
    items = _mapping_list(value, name)
    for item in items:
        if "name" not in item or "path" not in item:
            raise ValueError(f"{name} items need name and path")
        text(item["name"], f"{name} item name")
        text(item["path"], f"{name} item path")
    return items


def _optional_boolean(value: object, name: str) -> Optional[bool]:
    if value is None:
        return None
    return boolean(value, name)


@dataclass(frozen=True)
class StatusResponse:
    capture: Optional[str]
    active_capture_id: Optional[str]
    library: Tuple[ProjectItemApiRecord, ...]
    editor: bool
    cms_supported: bool
    nikon_available: bool
    autocrop: Optional[Mapping[str, object]]
    nkscan_version: Optional[str]
    dust_drivers: Mapping[str, object]
    direct_scanner: bool
    devices: Tuple[Mapping[str, object], ...]
    job: ScanJobState
    render: Mapping[str, object]
    work: WorkQueueState
    project_path: Optional[str]
    export_formats: Mapping[str, object]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "StatusResponse":
        data = require_mapping(value, "status response")
        required = (
            "capture",
            "active_capture_id",
            "library",
            "editor",
            "cms_supported",
            "nikon_available",
            "autocrop",
            "nkscan_version",
            "dust_drivers",
            "direct_scanner",
            "devices",
            "job",
            "render",
            "work",
            "project_path",
            "export_formats",
        )
        if any(name not in data for name in required):
            raise ValueError("status response is missing a required field")
        autocrop = data["autocrop"]
        return cls(
            capture=optional_text(data["capture"], "status capture"),
            active_capture_id=optional_text(
                data["active_capture_id"], "status active capture id"
            ),
            library=_library(data["library"]),
            editor=boolean(data["editor"], "status editor"),
            cms_supported=boolean(data["cms_supported"], "status CMS support"),
            nikon_available=boolean(
                data["nikon_available"], "status Nikon availability"
            ),
            autocrop=(
                None
                if autocrop is None
                else freeze_mapping(autocrop, "status autocrop")
            ),
            nkscan_version=optional_text(
                data["nkscan_version"], "status nkscan version"
            ),
            dust_drivers=freeze_mapping(data["dust_drivers"], "status dust drivers"),
            direct_scanner=boolean(data["direct_scanner"], "status direct scanner"),
            devices=_mapping_list(data["devices"], "status devices"),
            job=ScanJobState.from_mapping(data["job"]),
            render=freeze_mapping(data["render"], "status render activity"),
            work=WorkQueueState.from_mapping(data["work"]),
            project_path=optional_text(data["project_path"], "status project path"),
            export_formats=freeze_mapping(
                data["export_formats"], "status export formats"
            ),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "capture": self.capture,
                "active_capture_id": self.active_capture_id,
                "library": [item.to_mapping() for item in self.library],
                "editor": self.editor,
                "cms_supported": self.cms_supported,
                "nikon_available": self.nikon_available,
                "autocrop": None if self.autocrop is None else thaw_json(self.autocrop),
                "nkscan_version": self.nkscan_version,
                "dust_drivers": thaw_json(self.dust_drivers),
                "direct_scanner": self.direct_scanner,
                "devices": [thaw_json(item) for item in self.devices],
                "job": self.job.to_mapping(),
                "render": thaw_json(self.render),
                "work": self.work.to_mapping(),
                "project_path": self.project_path,
                "export_formats": thaw_json(self.export_formats),
            }
        )
        return result


@dataclass(frozen=True)
class FolderBrowseResponse:
    path: str
    parent: Optional[str]
    folders: Tuple[Mapping[str, object], ...]
    breadcrumbs: Tuple[Mapping[str, object], ...]
    places: Tuple[Mapping[str, object], ...]
    writable: bool
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "FolderBrowseResponse":
        data = require_mapping(value, "folder response")
        required = ("path", "parent", "folders", "breadcrumbs", "places", "writable")
        if any(name not in data for name in required):
            raise ValueError("folder response is missing a required field")
        return cls(
            path=text(data["path"], "folder path", empty=False),
            parent=optional_text(data["parent"], "folder parent"),
            folders=_named_paths(data["folders"], "folders"),
            breadcrumbs=_named_paths(data["breadcrumbs"], "breadcrumbs"),
            places=_named_paths(data["places"], "places"),
            writable=boolean(data["writable"], "folder writable"),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "path": self.path,
                "parent": self.parent,
                "folders": [thaw_json(item) for item in self.folders],
                "breadcrumbs": [thaw_json(item) for item in self.breadcrumbs],
                "places": [thaw_json(item) for item in self.places],
                "writable": self.writable,
            }
        )
        return result


@dataclass(frozen=True)
class DebugLogResponse:
    path: str
    server_log_path: Optional[str]
    lines: Tuple[str, ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "DebugLogResponse":
        data = require_mapping(value, "debug-log response")
        required = ("path", "server_log_path", "lines")
        if any(name not in data for name in required):
            raise ValueError("debug-log response needs path, server_log_path, and lines")
        lines = data["lines"]
        if not isinstance(lines, (list, tuple)):
            raise TypeError("debug-log lines must be a list")
        return cls(
            path=text(data["path"], "debug-log path"),
            server_log_path=optional_text(
                data["server_log_path"], "server log path"
            ),
            lines=tuple(text(line, "debug-log line") for line in lines),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "path": self.path,
                "server_log_path": self.server_log_path,
                "lines": list(self.lines),
            }
        )
        return result


def _density_bounds(value: object) -> Tuple[Tuple[float, float], ...]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError("histogram bounds must contain three channel ranges")
    result = []
    for item in value:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("each histogram bound must contain low and high")
        low = finite_float(item[0], "histogram bound")
        high = finite_float(item[1], "histogram bound")
        if high <= low:
            raise ValueError("histogram bound high must be greater than low")
        result.append((low, high))
    return tuple(result)


def _histogram_values(value: object, name: str) -> Tuple[float, ...]:
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} histogram must be a list")
    result = tuple(finite_float(item, f"{name} histogram") for item in value)
    if not result:
        raise ValueError(f"{name} histogram must not be empty")
    return result


@dataclass(frozen=True)
class HistogramResponse:
    capture_id: str
    bounds: Tuple[Tuple[float, float], ...]
    red: Tuple[float, ...]
    green: Tuple[float, ...]
    blue: Tuple[float, ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "HistogramResponse":
        data = require_mapping(value, "histogram response")
        required = ("capture_id", "bounds", "red", "green", "blue")
        if any(name not in data for name in required):
            raise ValueError("histogram response is missing a required field")
        red = _histogram_values(data["red"], "red")
        green = _histogram_values(data["green"], "green")
        blue = _histogram_values(data["blue"], "blue")
        if len(red) != len(green) or len(red) != len(blue):
            raise ValueError("histogram channels must have the same length")
        return cls(
            capture_id=text(data["capture_id"], "histogram capture id", empty=False),
            bounds=_density_bounds(data["bounds"]),
            red=red,
            green=green,
            blue=blue,
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "capture_id": self.capture_id,
                "bounds": [list(item) for item in self.bounds],
                "red": list(self.red),
                "green": list(self.green),
                "blue": list(self.blue),
            }
        )
        return result


@dataclass(frozen=True)
class HistogramPendingResponse:
    capture_id: str
    pending: bool = True
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "HistogramPendingResponse":
        data = require_mapping(value, "pending histogram response")
        if "capture_id" not in data or "pending" not in data:
            raise ValueError("pending histogram response needs capture_id and pending")
        pending = boolean(data["pending"], "histogram pending")
        if not pending:
            raise ValueError("pending histogram response must be pending")
        return cls(
            capture_id=text(data["capture_id"], "histogram capture id", empty=False),
            pending=pending,
            extra_fields=extras_from(data, ("capture_id", "pending")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({"capture_id": self.capture_id, "pending": self.pending})
        return result


@dataclass(frozen=True)
class ScannerStatusResponse:
    media_loaded: Optional[bool]
    busy: bool
    job: ScanJobState
    error: Optional[str] = None
    active_capture_id: Optional[str] = None
    editor: Optional[bool] = None
    library: Optional[Tuple[ProjectItemApiRecord, ...]] = None
    present_optional_fields: Tuple[str, ...] = field(
        default=(), repr=False, compare=False
    )
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScannerStatusResponse":
        data = require_mapping(value, "scanner status response")
        required = ("media_loaded", "busy", "job")
        if any(name not in data for name in required):
            raise ValueError("scanner status response needs media_loaded, busy, and job")
        optional = tuple(
            name
            for name in ("error", "active_capture_id", "editor", "library")
            if name in data
        )
        return cls(
            media_loaded=_optional_boolean(data["media_loaded"], "scanner media loaded"),
            busy=boolean(data["busy"], "scanner busy"),
            job=ScanJobState.from_mapping(data["job"]),
            error=optional_text(data.get("error"), "scanner status error"),
            active_capture_id=optional_text(
                data.get("active_capture_id"), "scanner active capture id"
            ),
            editor=(
                None
                if "editor" not in data
                else boolean(data["editor"], "scanner editor")
            ),
            library=None if "library" not in data else _library(data["library"]),
            present_optional_fields=optional,
            extra_fields=extras_from(data, (*required, *optional)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "media_loaded": self.media_loaded,
                "busy": self.busy,
                "job": self.job.to_mapping(),
            }
        )
        for name in self.present_optional_fields:
            value = getattr(self, name)
            if name == "library" and value is not None:
                value = [item.to_mapping() for item in value]
            result[name] = value
        return result


def _project_response_fields(data: Mapping[str, object], name: str):
    required = ("project_path", "active_capture_id", "library")
    if any(field_name not in data for field_name in required):
        raise ValueError(f"{name} is missing a required field")
    return (
        text(data["project_path"], f"{name} project path", empty=False),
        optional_text(data["active_capture_id"], f"{name} active capture id"),
        _library(data["library"]),
        required,
    )


@dataclass(frozen=True)
class ProjectOpenResponse:
    project_path: str
    active_capture_id: Optional[str]
    library: Tuple[ProjectItemApiRecord, ...]
    #: Counts the open folders of this server. The browser keeps this value
    #: and rejects a later answer that carries an older one.
    project_generation: int = 0
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ProjectOpenResponse":
        data = require_mapping(value, "project-open response")
        path, active, library, required = _project_response_fields(
            data, "project-open response"
        )
        generation = integer(
            data.get("project_generation", 0), "project-open generation"
        )
        return cls(
            path,
            active,
            library,
            generation,
            extras_from(data, (*required, "project_generation")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "project_path": self.project_path,
                "project_generation": self.project_generation,
                "active_capture_id": self.active_capture_id,
                "library": [item.to_mapping() for item in self.library],
            }
        )
        return result


@dataclass(frozen=True)
class LibrarySelectionResponse:
    active_capture_id: str
    cms_supported: bool
    nikon_available: bool
    library: Tuple[ProjectItemApiRecord, ...]
    #: The server's selection change count after this selection.
    active_serial: int = 0
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "LibrarySelectionResponse":
        data = require_mapping(value, "library-selection response")
        required = ("active_capture_id", "cms_supported", "nikon_available", "library")
        if any(name not in data for name in required):
            raise ValueError("library-selection response is missing a required field")
        return cls(
            active_capture_id=text(
                data["active_capture_id"], "selected capture id", empty=False
            ),
            cms_supported=boolean(data["cms_supported"], "selection CMS support"),
            nikon_available=boolean(
                data["nikon_available"], "selection Nikon availability"
            ),
            library=_library(data["library"]),
            active_serial=integer(data.get("active_serial", 0), "selection active serial"),
            extra_fields=extras_from(data, required + ("active_serial",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "active_capture_id": self.active_capture_id,
                "active_serial": self.active_serial,
                "cms_supported": self.cms_supported,
                "nikon_available": self.nikon_available,
                "library": [item.to_mapping() for item in self.library],
            }
        )
        return result


@dataclass(frozen=True)
class LibraryDeleteResponse:
    deleted: str
    recoverable_from: str
    active_capture_id: Optional[str]
    library: Tuple[ProjectItemApiRecord, ...]
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "LibraryDeleteResponse":
        data = require_mapping(value, "library-delete response")
        required = ("deleted", "recoverable_from", "active_capture_id", "library")
        if any(name not in data for name in required):
            raise ValueError("library-delete response is missing a required field")
        return cls(
            deleted=text(data["deleted"], "deleted capture id", empty=False),
            recoverable_from=text(
                data["recoverable_from"], "recovery path", empty=False
            ),
            active_capture_id=optional_text(
                data["active_capture_id"], "delete active capture id"
            ),
            library=_library(data["library"]),
            extra_fields=extras_from(data, required),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "deleted": self.deleted,
                "recoverable_from": self.recoverable_from,
                "active_capture_id": self.active_capture_id,
                "library": [item.to_mapping() for item in self.library],
            }
        )
        return result


@dataclass(frozen=True)
class TraceStatusResponse:
    """Whether the performance trace is on (``perf_trace``).

    ``level`` is "light" or "full" while it is on. ``ends_at`` is the wall
    time, in seconds since 1970, when its time limit turns it off; it is
    null when the trace has no limit. ``full_available`` tells whether the
    full level can be switched on.
    """

    on: bool
    path: str = ""
    level: str = ""
    ends_at: Optional[float] = None
    full_available: bool = False
    #: The next server start turns the full level on (2026-11-18)
    full_next_start: bool = False

    @classmethod
    def from_mapping(cls, value: object) -> "TraceStatusResponse":
        data = require_mapping(value, "trace status")
        if "on" not in data:
            raise ValueError("trace status needs on")
        level = text(data.get("level", ""), "trace level")
        if level not in ("", "light", "full"):
            raise ValueError("trace level must be light or full")
        ends_at = data.get("ends_at")
        return cls(
            boolean(data["on"], "trace on"),
            text(data.get("path", ""), "trace path"),
            level,
            None if ends_at is None else finite_float(ends_at, "trace end time"),
            boolean(data.get("full_available", False), "trace full level availability"),
            boolean(data.get("full_next_start", False), "trace full level at the next start"),
        )

    def to_mapping(self) -> dict:
        return {
            "on": self.on,
            "path": self.path,
            "level": self.level,
            "ends_at": self.ends_at,
            "full_available": self.full_available,
            "full_next_start": self.full_next_start,
        }


@dataclass(frozen=True)
class ThumbnailEditResponse:
    """The edit a frame list thumbnail renders with, for a browser render.

    ``edit`` is None while the frame is not prepared; the browser then asks
    for the server thumbnail.
    """

    edit: Optional[Mapping[str, object]]

    @classmethod
    def from_mapping(cls, value: object) -> "ThumbnailEditResponse":
        data = require_mapping(value, "thumbnail edit response")
        if "edit" not in data:
            raise ValueError("thumbnail edit response needs edit")
        edit = data["edit"]
        if edit is not None:
            edit = freeze_mapping(require_mapping(edit, "thumbnail edit"))
        return cls(edit)

    def to_mapping(self) -> dict:
        return {"edit": None if self.edit is None else thaw_json(self.edit)}


@dataclass(frozen=True)
class OkResponse:
    ok: bool
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "OkResponse":
        data = require_mapping(value, "OK response")
        if "ok" not in data:
            raise ValueError("OK response needs ok")
        return cls(boolean(data["ok"], "OK response"), extras_from(data, ("ok",)))

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["ok"] = self.ok
        return result


@dataclass(frozen=True)
class ScannerCancelResponse:
    state: str = "cancelling"
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ScannerCancelResponse":
        data = require_mapping(value, "scanner-cancel response")
        if "state" not in data:
            raise ValueError("scanner-cancel response needs state")
        state = text(data["state"], "scanner-cancel state")
        if state != "cancelling":
            raise ValueError("scanner-cancel state must be cancelling")
        return cls(state=state, extra_fields=extras_from(data, ("state",)))

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["state"] = self.state
        return result
