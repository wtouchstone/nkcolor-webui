"""Small validated records shared by HTTP routes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from ._values import EMPTY_MAPPING, extras_from, require_mapping, text, thaw_json


@dataclass(frozen=True)
class ApiError:
    error: str
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "ApiError":
        data = require_mapping(value, "API error")
        if "error" not in data:
            raise ValueError("API error needs an error message")
        return cls(
            error=text(data["error"], "API error message"),
            extra_fields=extras_from(data, ("error",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["error"] = self.error
        return result


@dataclass(frozen=True)
class EmptyJsonRequest:
    """A route body with no known fields and forward-compatible extras."""

    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "EmptyJsonRequest":
        return cls(extra_fields=extras_from(require_mapping(value, "request"), ()))

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        return result


@dataclass(frozen=True)
class CaptureIdRequest:
    id: str
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "CaptureIdRequest":
        data = require_mapping(value, "capture request")
        if "id" not in data:
            raise ValueError("capture request needs an id")
        return cls(
            id=text(data["id"], "capture id", empty=False),
            extra_fields=extras_from(data, ("id",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["id"] = self.id
        return result


@dataclass(frozen=True)
class WorkFailureRequest:
    """Name one failure in the work status by its id."""

    id: str
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "WorkFailureRequest":
        data = require_mapping(value, "work failure request")
        if "id" not in data:
            raise ValueError("work failure request needs an id")
        return cls(
            id=text(data["id"], "work failure id", empty=False),
            extra_fields=extras_from(data, ("id",)),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["id"] = self.id
        return result


@dataclass(frozen=True)
class FolderOpenRequest:
    path: str
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "FolderOpenRequest":
        data = require_mapping(value, "folder-open request")
        if "path" not in data:
            raise ValueError("folder-open request needs a path")
        path = text(data["path"], "folder-open path", empty=False)
        if not path.strip():
            raise ValueError("folder-open path must not be blank")
        return cls(path=path, extra_fields=extras_from(data, ("path",)))

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result["path"] = self.path
        return result


@dataclass(frozen=True)
class FolderCreateRequest:
    parent: str
    name: str
    extra_fields: Mapping[str, object] = field(default_factory=lambda: EMPTY_MAPPING)

    @classmethod
    def from_mapping(cls, value: object) -> "FolderCreateRequest":
        data = require_mapping(value, "folder-create request")
        if "parent" not in data or "name" not in data:
            raise ValueError("folder-create request needs parent and name")
        parent = text(data["parent"], "folder parent", empty=False)
        if not parent.strip():
            raise ValueError("folder parent must not be blank")
        name = text(data["name"], "folder name").strip()
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            raise ValueError("folder name must be one name")
        return cls(
            parent=parent,
            name=name,
            extra_fields=extras_from(data, ("parent", "name")),
        )

    def to_mapping(self) -> dict:
        result = thaw_json(self.extra_fields)
        assert isinstance(result, dict)
        result.update({"parent": self.parent, "name": self.name})
        return result
