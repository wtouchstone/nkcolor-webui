"""Thread-safe ownership of the current project and its item registry."""

from __future__ import annotations

from collections import OrderedDict
import copy
from dataclasses import dataclass
from pathlib import Path
import tempfile
import threading
from types import MappingProxyType
from typing import Dict, Iterable, Mapping, Optional, Tuple

from nkcolor_webui.models import ProjectItemApiRecord
from nkcolor_webui.project import Project, ProjectItem


_API_FIELDS = (
    "id",
    "name",
    "active",
    "process",
    "nikon_available",
    # Marks an exact Nikon pipeline that is not validated (2026-11-13)
    "nikon_note",
    # A black and white negative: the browser leaves it to the server (2026-11-17)
    "monochrome",
    "infrared_available",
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
    # The scan pixels' hash: a rescan keeps its ID (2026-12-02)
    "scan_hash",
    # The colour fringe measurement (Edit, Lens correction, 2026-11-11)
    "fringe_state",
    "fringe_version",
)

# Sent only once set, so items without them keep their earlier shape.
_OPTIONAL_API_FIELDS = frozenset(("fringe_state", "fringe_version"))

_UPDATABLE_FIELDS = frozenset(
    (
        "cache_error",
        "cache_ready",
        "density_bounds",
        "frame_offset",
        "frame_rotation",
        "fringe_state",
        "fringe_version",
        "nikon_available",
        "nikon_note",
        "prepared",
        "process",
        "render_warning",
        "scan_hash",
        "thumbnail",
        "thumbnail_bytes",
        "thumbnail_final",
        "thumbnail_version",
        "warning",
    )
)


class StaleProjectError(RuntimeError):
    """A background result belongs to a project that is no longer current."""


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, set):
        return frozenset(_freeze(item) for item in value)
    return copy.deepcopy(value)


def _copy_record(value: Mapping[str, object]) -> Dict[str, object]:
    return copy.deepcopy(dict(value))


def _normalize_record(value: Mapping[str, object]) -> Dict[str, object]:
    record = _copy_record(value)
    api_source = {name: record[name] for name in _API_FIELDS if name in record}
    normalized = ProjectItemApiRecord.from_mapping(api_source).to_mapping()
    normalized.pop("active", None)
    record.pop("active", None)
    record.update(normalized)
    return record


def _record_from_item(item: ProjectItem) -> Dict[str, object]:
    thumbnail = None
    if item.capture is not None and item.metadata is not None:
        candidate = Path(item.metadata) / "nkcolor" / "thumbnail.jpg"
        if candidate.is_file():
            thumbnail = candidate
    return _normalize_record(
        {
            "id": item.id,
            "path": item.capture or item.image,
            "metadata": item.metadata or item.image,
            "image": item.image,
            "name": item.image.name,
            "thumbnail": thumbnail,
            "process": item.process,
            "scan_hash": item.scan_hash,
            # A slide has Nikon's slide tables, not the negative pipeline
            "nikon_available": item.capture is not None and item.warning is None and item.slide is None,
            "slide": item.slide,
            "monochrome": item.monochrome,
            "nikon_note": item.nikon_note,
            "infrared_available": item.infrared_available,
            "warning": item.warning,
            "preview": False,
            "frame": item.frame,
            "frame_offset": None,
            "frame_rotation": None,
            "prepared": False,
            "cache_ready": False,
            "cache_error": None,
            "thumbnail_version": 0,
            "thumbnail_final": False,
            "density_bounds": None,
        }
    )


@dataclass(frozen=True)
class ProjectSnapshot:
    generation: int
    root: Optional[Path]
    selected_id: Optional[str]
    items: Tuple[Mapping[str, object], ...]


class ProjectService:
    """Own one current project and publish atomic item snapshots."""

    def __init__(self, library_root: Path):
        self._library_root = Path(library_root).expanduser().resolve()
        self._library_root.mkdir(parents=True, exist_ok=True)
        # The migration adapter in ``State`` still has a few nested catalog
        # transactions. Keep those safe while each caller moves to the public
        # snapshot and update methods.
        self._lock = threading.RLock()
        self._project: Optional[Project] = None
        self._generation = 0
        self._items: "OrderedDict[str, Dict[str, object]]" = OrderedDict()
        self._selected_id: Optional[str] = None
        # Counts every change of the selection. An answer that carries the
        # selection also carries this count, so a browser can tell an older
        # answer that arrives late from a newer selection. (User report,
        # 2026-10-30: a late answer moved the browser back to an image that
        # it had already left, and edits landed on the wrong image.)
        self._selection_serial = 0

    @property
    def current_root(self) -> Optional[Path]:
        with self._lock:
            return None if self._project is None else self._project.root

    @property
    def current_project(self) -> Optional[Project]:
        """Return the current immutable project path adapter."""
        with self._lock:
            return self._project

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    @property
    def selected_id(self) -> Optional[str]:
        with self._lock:
            return self._selected_id

    @property
    def selection(self) -> Tuple[Optional[str], int]:
        """Return the selected id and its change count, read together."""
        with self._lock:
            return self._selected_id, self._selection_serial

    def _set_selected_locked(self, value: Optional[str]) -> None:
        if value is None and self._selected_id is None:
            return
        self._selected_id = value
        self._selection_serial += 1

    def _snapshot_locked(self) -> ProjectSnapshot:
        root = None if self._project is None else self._project.root
        items = tuple(_freeze(item) for item in self._items.values())
        return ProjectSnapshot(self._generation, root, self._selected_id, items)

    def snapshot(self) -> ProjectSnapshot:
        """Return one immutable view of the complete registry state."""
        with self._lock:
            return self._snapshot_locked()

    @property
    def migration_lock(self) -> threading.RLock:
        """Temporary lock adapter for State methods awaiting service extraction."""
        return self._lock

    @property
    def migration_records(self) -> "OrderedDict[str, Dict[str, object]]":
        """Temporary registry adapter for State methods awaiting extraction."""
        return self._items

    def replace_records(self, records: Mapping[str, Mapping[str, object]]) -> None:
        """Replace records for compatibility tests that construct partial State objects."""
        replacement = OrderedDict(
            (str(capture_id), _copy_record(record))
            for capture_id, record in records.items()
        )
        with self._lock:
            self._items = replacement
            if self._selected_id not in self._items:
                self._set_selected_locked(None)

    def replace_project(
        self,
        project: Project,
        provisional_items: Iterable[ProjectItem],
    ) -> ProjectSnapshot:
        """Atomically replace the project after item preparation has completed."""
        return self.replace_project_records(
            project, (_record_from_item(item) for item in provisional_items)
        )

    def replace_project_records(
        self,
        project: Project,
        records: Iterable[Mapping[str, object]],
    ) -> ProjectSnapshot:
        """Atomically replace the project with prepared application records."""
        prepared = [_normalize_record(record) for record in records]
        replacement = OrderedDict((str(record["id"]), record) for record in prepared)
        with self._lock:
            self._project = project
            self._generation += 1
            self._items = replacement
            self._set_selected_locked(None)
            return self._snapshot_locked()

    def publish_item(
        self,
        item: ProjectItem,
        generation: int,
        project: Project,
    ) -> bool:
        """Publish one discovered item only if its project is still current."""
        record = _record_from_item(item)
        with self._lock:
            if generation != self._generation or project is not self._project:
                return False
            self._items[str(record["id"])] = record
            return True

    def _check_generation_locked(self, generation: Optional[int]) -> None:
        if generation is not None and int(generation) != self._generation:
            raise StaleProjectError(
                f"stale project generation: {generation}; current={self._generation}"
            )

    def register_record(
        self,
        record: Mapping[str, object],
        generation: Optional[int] = None,
        replace_id: Optional[str] = None,
    ) -> str:
        """Register one complete item record and optionally replace one exact ID."""
        prepared = _normalize_record(record)
        item_id = str(prepared["id"])
        with self._lock:
            self._check_generation_locked(generation)
            if replace_id is not None and str(replace_id) != item_id:
                removed = self._items.pop(str(replace_id), None)
                if removed is not None and self._selected_id == str(replace_id):
                    self._set_selected_locked(None)
            self._items[item_id] = prepared
        return item_id

    def get(
        self, capture_id: str, generation: Optional[int] = None
    ) -> Dict[str, object]:
        """Return an isolated copy of one item."""
        with self._lock:
            self._check_generation_locked(generation)
            try:
                return _copy_record(self._items[str(capture_id)])
            except KeyError as error:
                raise ValueError("unknown scan") from error

    def list_items(self) -> list[Dict[str, object]]:
        """Return API records in stable project order."""
        with self._lock:
            selected_id = self._selected_id
            records = []
            for item in self._items.values():
                if item.get("hidden"):
                    continue
                source = {
                    name: item.get(name)
                    for name in _API_FIELDS
                    if name != "active" and (name not in _OPTIONAL_API_FIELDS or name in item)
                }
                source["active"] = item["id"] == selected_id
                source["nikon_available"] = bool(item.get("nikon_available"))
                source["infrared_available"] = bool(item.get("infrared_available"))
                source["monochrome"] = bool(item.get("monochrome"))
                source["preview"] = bool(item.get("preview"))
                source["prepared"] = bool(item.get("prepared"))
                source["cache_ready"] = bool(item.get("cache_ready"))
                source["thumbnail_version"] = int(item.get("thumbnail_version", 0))
                records.append(ProjectItemApiRecord.from_mapping(source).to_mapping())
            return records

    def update(
        self,
        capture_id: str,
        changes: Mapping[str, object],
        *,
        generation: Optional[int] = None,
    ) -> bool:
        """Apply allowed status fields to one current-generation item."""
        prepared_changes = _copy_record(changes)
        rejected = sorted(set(prepared_changes) - _UPDATABLE_FIELDS)
        if rejected:
            raise ValueError(f"cannot update project item fields: {rejected}")
        with self._lock:
            self._check_generation_locked(generation)
            try:
                current = self._items[str(capture_id)]
            except KeyError as error:
                raise ValueError("unknown scan") from error
            candidate = dict(current)
            candidate.update(prepared_changes)
            self._items[str(capture_id)] = _normalize_record(candidate)
            return True

    def select(
        self, capture_id: str, *, generation: Optional[int] = None
    ) -> Dict[str, object]:
        """Select one visible item and return an isolated copy."""
        with self._lock:
            self._check_generation_locked(generation)
            try:
                item = self._items[str(capture_id)]
            except KeyError as error:
                raise ValueError("unknown scan") from error
            if item.get("hidden"):
                raise ValueError("unknown scan")
            self._set_selected_locked(str(capture_id))
            return _copy_record(item)

    def clear_selection(
        self,
        capture_id: Optional[str] = None,
        *,
        generation: Optional[int] = None,
    ) -> bool:
        """Clear the selection, or clear it only when one ID is active."""
        with self._lock:
            self._check_generation_locked(generation)
            if capture_id is not None and self._selected_id != str(capture_id):
                return False
            changed = self._selected_id is not None
            self._set_selected_locked(None)
            return changed

    def remove(
        self, capture_id: str, *, generation: Optional[int] = None
    ) -> Dict[str, object]:
        """Remove one item from the registry and clear its selection."""
        with self._lock:
            self._check_generation_locked(generation)
            try:
                removed = self._items.pop(str(capture_id))
            except KeyError as error:
                raise ValueError("unknown scan") from error
            if self._selected_id == str(capture_id):
                self._set_selected_locked(None)
            return _copy_record(removed)

    def packed_cache_root(self, capture: Path) -> Path:
        """Return the persistent packed-member cache for one capture."""
        capture = Path(capture).expanduser().resolve()
        with self._lock:
            project = self._project
            if project is not None and capture.parent == project.root:
                return project.sidecar / "packed-cache"
        return self._library_root / "packed-cache"

    def scan_destination(self, requested: str = "") -> Path:
        """Return an explicit destination, the current project, or a temporary folder."""
        if str(requested).strip():
            return Path(requested).expanduser().resolve()
        with self._lock:
            root = None if self._project is None else self._project.root
        if root is not None:
            return root
        return Path(tempfile.mkdtemp(prefix="nkcolor-scan-"))
