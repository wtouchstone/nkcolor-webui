"""Request and response envelopes for shared Web UI state."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

from ._values import (
    EMPTY_MAPPING,
    extras_from,
    freeze_mapping,
    integer,
    optional_text,
    require_mapping,
    text,
    thaw_json,
)
from .project import ProjectItemApiRecord


_UPDATE_FIELDS = ("server_id", "author", "base_revision", "base_state", "state")
_RESPONSE_FIELDS = (
    "server_id",
    "revision",
    "author",
    "state",
    "project_path",
    "project_generation",
    "active_capture_id",
    "active_serial",
    "library",
    "job",
    "render",
    "work",
)


@dataclass(frozen=True)
class SharedStateUpdateEnvelope:
    server_id: str = ""
    author: str = ""
    base_revision: int = -1
    base_state: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)
    state: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "SharedStateUpdateEnvelope":
        data = require_mapping(value, "shared-state update")
        revision = integer(data.get("base_revision", -1), "shared-state base revision")
        if revision < -1:
            raise ValueError("shared-state base revision must be at least -1")
        return cls(
            server_id=text(data.get("server_id", ""), "shared-state server id").strip(),
            author=text(data.get("author", ""), "shared-state author")[:100],
            base_revision=revision,
            base_state=freeze_mapping(data.get("base_state", {}), "shared base state"),
            state=freeze_mapping(data.get("state", {}), "shared state"),
            extra_fields=extras_from(data, _UPDATE_FIELDS),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "server_id": self.server_id,
                "author": self.author,
                "base_revision": self.base_revision,
                "base_state": thaw_json(self.base_state),
                "state": thaw_json(self.state),
            }
        )
        return result


@dataclass(frozen=True)
class SharedStateEnvelope:
    server_id: str
    revision: int
    state: Mapping[str, object]
    author: str = ""
    project_path: Optional[str] = None
    #: Counts the open folders of this server. A later answer has a larger
    #: value, so a browser can reject an older one that arrives late.
    project_generation: int = 0
    active_capture_id: Optional[str] = None
    #: Counts the selection changes of this server. A browser follows
    #: ``active_capture_id`` only from an answer with a larger count than any
    #: it has seen, so a late answer cannot move it back to an older image.
    active_serial: int = 0
    library: Tuple[ProjectItemApiRecord, ...] = ()
    job: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)
    render: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)
    work: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "SharedStateEnvelope":
        data = require_mapping(value, "shared-state response")
        if "server_id" not in data or "revision" not in data or "state" not in data:
            raise ValueError("shared-state response needs server_id, revision, and state")
        revision = integer(data["revision"], "shared-state revision")
        if revision < 0:
            raise ValueError("shared-state revision must not be negative")
        raw_library = data.get("library", [])
        if not isinstance(raw_library, (list, tuple)):
            raise TypeError("shared-state library must be a list")
        return cls(
            server_id=text(data["server_id"], "shared-state server id", empty=False),
            revision=revision,
            author=text(data.get("author", ""), "shared-state author"),
            state=freeze_mapping(data["state"], "shared state"),
            project_path=optional_text(data.get("project_path"), "shared-state project path"),
            project_generation=integer(
                data.get("project_generation", 0), "shared-state project generation"
            ),
            active_capture_id=optional_text(
                data.get("active_capture_id"), "shared-state active capture id"
            ),
            active_serial=integer(
                data.get("active_serial", 0), "shared-state active serial"
            ),
            library=tuple(ProjectItemApiRecord.from_mapping(item) for item in raw_library),
            job=freeze_mapping(data.get("job", {}), "shared-state job"),
            render=freeze_mapping(data.get("render", {}), "shared-state render"),
            work=freeze_mapping(data.get("work", {}), "shared-state work"),
            extra_fields=extras_from(data, _RESPONSE_FIELDS),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update(
            {
                "server_id": self.server_id,
                "revision": self.revision,
                "author": self.author,
                "state": thaw_json(self.state),
                "project_path": self.project_path,
                "project_generation": self.project_generation,
                "active_capture_id": self.active_capture_id,
                "active_serial": self.active_serial,
                "library": [item.to_mapping() for item in self.library],
                "job": thaw_json(self.job),
                "render": thaw_json(self.render),
                "work": thaw_json(self.work),
            }
        )
        return result
