"""Thread-safe ownership of the browser's shared application state."""

from __future__ import annotations

import copy
from dataclasses import dataclass
import json
from types import MappingProxyType
import threading
import time
from typing import Callable, Mapping, Optional, Tuple
import uuid


StateMapping = Mapping[str, object]
SanitizeState = Callable[[object], object]
MergeState = Callable[[object, object, object], object]


_PLAIN = (str, bool, int, float, type(None))


def _freeze(value: object) -> object:
    kind = type(value)
    if kind in _PLAIN:
        return value
    if kind is dict or isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if kind is list or kind is tuple or isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return copy.deepcopy(value)


def _copy_mapping(value: StateMapping) -> dict:
    thawed = _thaw(value)
    assert isinstance(thawed, dict)
    return thawed


def _thaw(value: object) -> object:
    kind = type(value)
    if kind in _PLAIN:
        return value
    if kind is dict or kind is MappingProxyType or isinstance(value, Mapping):
        return {str(key): _thaw(item) for key, item in value.items()}
    if kind is list or kind is tuple or isinstance(value, (list, tuple)):
        return [_thaw(item) for item in value]
    return copy.deepcopy(value)


def _crop_geometry_map(state: StateMapping) -> dict:
    frame_edits = state.get("frame_edits", {})
    if not isinstance(frame_edits, Mapping):
        return {}
    return {
        str(key)[len("capture:") :]: edit.get("geometry", {})
        for key, edit in frame_edits.items()
        if str(key).startswith("capture:")
        and isinstance(edit, Mapping)
        and isinstance(edit.get("geometry"), Mapping)
    }


@dataclass(frozen=True)
class SharedStateSnapshot:
    server_id: str
    revision: int
    author: str
    state: StateMapping

    def to_mapping(self) -> dict:
        return {
            "server_id": self.server_id,
            "revision": self.revision,
            "author": self.author,
            "state": _copy_mapping(self.state),
        }


@dataclass(frozen=True)
class SharedStateChange:
    server_id: str
    changed: bool
    changed_crop_ids: Tuple[str, ...]
    revision: int
    author: str
    state: StateMapping
    #: The parts of the state this update changed, two levels deep (for
    #: example ``frame_edits.capture:ab12``). The server log names them so a
    #: burst of saves shows what each save changed (2026-12-05).
    changed_paths: Tuple[str, ...] = ()

    def to_mapping(self) -> dict:
        return {
            "server_id": self.server_id,
            "changed": self.changed,
            "changed_crop_ids": list(self.changed_crop_ids),
            "revision": self.revision,
            "author": self.author,
            "state": _copy_mapping(self.state),
        }


def _changed_paths(before: StateMapping, after: StateMapping) -> Tuple[str, ...]:
    """The keys that differ between two states, two levels deep."""
    paths = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if isinstance(old, Mapping) and isinstance(new, Mapping):
            inner = [f"{key}.{name}" for name in sorted(set(old) | set(new)) if old.get(name) != new.get(name)]
            paths.extend(inner or [key])
        elif isinstance(old, (list, tuple)) and isinstance(new, (list, tuple)) and len(old) == len(new):
            paths.extend(f"{key}[{index}]" for index, (a, b) in enumerate(zip(old, new)) if a != b)
        else:
            paths.append(key)
    return tuple(paths)


class SharedStateService:
    """Own shared browser state without persistence or application callbacks."""

    def __init__(
        self,
        initial_state: StateMapping,
        sanitize: SanitizeState,
        merge: MergeState,
        *,
        server_id: Optional[str] = None,
        initial_revision: Optional[int] = None,
        author: str = "",
    ):
        if not isinstance(initial_state, Mapping):
            raise TypeError("initial shared state must be an object")
        if not callable(sanitize):
            raise TypeError("shared-state sanitizer must be callable")
        if not callable(merge):
            raise TypeError("shared-state merger must be callable")
        revision = int(time.time() * 1000) if initial_revision is None else int(initial_revision)
        if revision < 0:
            raise ValueError("initial shared-state revision must not be negative")
        self._server_id = str(server_id or uuid.uuid4().hex)
        if not self._server_id:
            raise ValueError("shared-state server id must not be empty")
        self._sanitize = sanitize
        self._merge = merge
        self._lock = threading.Lock()
        # Preserve the loaded representation until the first update. The
        # sanitizer performs schema migration using the submitted old state.
        self._state = _copy_mapping(initial_state)
        self._revision = revision
        self._author = str(author)[:100]

    @property
    def server_id(self) -> str:
        return self._server_id

    def _frozen_locked(self) -> StateMapping:
        """The immutable view of the state, made once per change: every
        poll used to copy the whole state (2026-11-12 profile)."""
        frozen = getattr(self, "_frozen", None)
        if frozen is None or frozen[0] is not self._state:
            frozen = (self._state, _freeze(self._state))
            self._frozen = frozen
        return frozen[1]

    def _snapshot_locked(self) -> SharedStateSnapshot:
        return SharedStateSnapshot(
            server_id=self._server_id,
            revision=self._revision,
            author=self._author,
            state=self._frozen_locked(),
        )

    def snapshot(self) -> SharedStateSnapshot:
        """Return an isolated, immutable view of the current shared state."""
        with self._lock:
            return self._snapshot_locked()

    def value(self, *keys: str, default=None):
        """Return one nested value without copying the whole state.

        For hot paths that read a single setting, such as a preference on
        every render. Mutable values are copied.
        """
        with self._lock:
            current = self._state
            for key in keys:
                if not isinstance(current, Mapping) or key not in current:
                    return default
                current = current[key]
            return _copy_mapping(current) if isinstance(current, Mapping) else current

    def replace(
        self,
        state: StateMapping,
        author: str = "server",
        *,
        sanitize: bool = True,
    ) -> SharedStateSnapshot:
        """Replace all shared state and advance its revision once."""
        if not isinstance(state, Mapping):
            raise TypeError("shared state must be an object")
        prepared = (
            self._sanitize(_copy_mapping(state))
            if sanitize
            else _copy_mapping(state)
        )
        if not isinstance(prepared, Mapping):
            raise TypeError("shared-state sanitizer must return an object")
        with self._lock:
            self._state = _copy_mapping(prepared)
            self._revision += 1
            self._author = str(author)[:100]
            return self._snapshot_locked()

    def set_scanner_folder(
        self,
        folder: str,
        author: str = "ui-scan-folder",
    ) -> SharedStateSnapshot:
        """Explicitly set scanner.scanFolder from a dedicated UI command."""
        if not isinstance(folder, str):
            raise TypeError("scan folder must be text")
        cleaned = folder.strip()
        with self._lock:
            updated = _copy_mapping(self._state)
            scanner = (
                dict(updated.get("scanner", {}))
                if isinstance(updated.get("scanner"), Mapping)
                else {}
            )
            if scanner.get("scanFolder", "") == cleaned:
                return self._snapshot_locked()
            scanner["scanFolder"] = cleaned
            updated["scanner"] = scanner
            prepared = self._sanitize(updated)
            if not isinstance(prepared, Mapping):
                raise TypeError("shared-state sanitizer must return an object")
            if type(prepared) is not dict:
                prepared = _copy_mapping(prepared)
            self._state = prepared
            self._revision += 1
            self._author = str(author)[:100]
            return self._snapshot_locked()

    def update(
        self,
        envelope: StateMapping,
        media_loaded: Optional[bool] = None,
    ) -> SharedStateChange:
        """Merge one client update and report effects for the application facade."""
        if not isinstance(envelope, Mapping):
            raise TypeError("shared-state update must be an object")
        client_server_id = envelope.get("server_id", "")
        if not isinstance(client_server_id, str):
            raise TypeError("shared-state server id must be text")
        if client_server_id.strip() and client_server_id.strip() != self._server_id:
            raise ValueError("the server restarted; refresh the shared state")
        state = envelope.get("state", {})
        base = envelope.get("base_state", {})
        if not isinstance(state, Mapping):
            raise ValueError("shared state must be an object")
        if not isinstance(base, Mapping):
            raise ValueError("shared base state must be an object")
        try:
            encoded = json.dumps(_thaw(state) if isinstance(state, MappingProxyType) else state, separators=(",", ":"))
        except (TypeError, ValueError) as error:
            raise ValueError("shared state must contain JSON values") from error
        if len(encoded) > 1_000_000:
            raise ValueError("shared state is too large")
        author = envelope.get("author", "")
        if not isinstance(author, str):
            raise TypeError("shared-state author must be text")

        raw_base_revision = envelope.get("base_revision")
        base_revision = None if raw_base_revision is None else int(raw_base_revision)
        with self._lock:
            # 2026-12-15 Windows bug: a stale tab from before a server restart
            # stayed at base_revision=-1 / base_state={} while guarded by an
            # old crop draft, then saved over the active roll's scanFolder and
            # namePrefix. Never merge an unsynced client over populated state.
            if (
                client_server_id.strip()
                and base_revision is not None
                and base_revision < 0
                and self._revision > 0
                and self._state
            ):
                raise ValueError(
                    "the page has not synced with this server yet; refresh the shared state"
                )
            # 2026-12-16 requirement: POST /api/ui-state NEVER changes
            # scanner.scanFolder. Only the explicit POST /api/scanner/scan-folder
            # UI command may change it.
            existing_scanner = self._state.get("scanner")
            locked_scan_folder = (
                existing_scanner.get("scanFolder", "")
                if isinstance(existing_scanner, Mapping)
                and isinstance(existing_scanner.get("scanFolder"), str)
                else ""
            )
            old_crop_geometries = _crop_geometry_map(self._state)
            merged = self._merge(self._state, base, state)
            prepared = self._sanitize(merged)
            if not isinstance(prepared, Mapping):
                raise TypeError("shared-state sanitizer must return an object")
            if type(prepared) is not dict:
                prepared = _copy_mapping(prepared)
            if isinstance(prepared.get("scanner"), Mapping):
                scanner_copy = dict(prepared["scanner"])
                scanner_copy["scanFolder"] = locked_scan_folder
                prepared["scanner"] = scanner_copy
            if media_loaded is False:
                prepared["scan_frames"] = []
            new_crop_geometries = _crop_geometry_map(prepared)
            changed_crop_ids = tuple(
                sorted(
                    capture_id
                    for capture_id in old_crop_geometries.keys()
                    | new_crop_geometries.keys()
                    if old_crop_geometries.get(capture_id)
                    != new_crop_geometries.get(capture_id)
                )
            )
            changed = prepared != self._state
            changed_paths = _changed_paths(self._state, prepared) if changed else ()
            if changed:
                self._state = prepared
                self._revision += 1
                self._author = author[:100]
            return SharedStateChange(
                server_id=self._server_id,
                changed=changed,
                changed_crop_ids=changed_crop_ids if changed else (),
                revision=self._revision,
                author=self._author,
                state=self._frozen_locked(),
                changed_paths=changed_paths,
            )

    def scanner_folder(self) -> str:
        """Return the current saved scanner folder, or an empty string."""
        with self._lock:
            scanner = self._state.get("scanner", {})
            if not isinstance(scanner, Mapping):
                return ""
            folder = scanner.get("scanFolder", "")
            return folder if isinstance(folder, str) else ""
