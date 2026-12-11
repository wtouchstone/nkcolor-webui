"""Thread-safe ownership of editor contexts and shared render state."""

from __future__ import annotations

import copy
from dataclasses import dataclass
import threading
import time
from typing import Callable, Dict, Hashable, Optional, Tuple

import numpy as np

from nkcolor.nikon import NikonFrameContextCache
from nkcolor_webui.editor_cache import EditorContextCache


_MEBIBYTE = 1024 * 1024
_UNBOUNDED_CONTEXTS = 2**31 - 1
_UNBOUNDED_BYTES = 2**63 - 1


def _memory_limits(memory_limit_mb: int) -> Tuple[int, int]:
    if isinstance(memory_limit_mb, bool):
        raise ValueError("the editor memory limit must be a positive integer")
    try:
        memory_mb = int(memory_limit_mb)
    except (TypeError, ValueError) as error:
        raise ValueError("the editor memory limit must be a positive integer") from error
    if memory_mb <= 0:
        raise ValueError("the editor memory limit must be a positive integer")
    editor_capacity = max(1, min(40, (memory_mb * 3 // 4) // 192))
    frame_context_bytes = max(64, memory_mb // 4) * _MEBIBYTE
    return editor_capacity, frame_context_bytes


def context_key(capture_id: str, banding: bool = False) -> str:
    """The cache key of a capture's editing context.

    A context with banding correction holds other pixels, so it has its own
    key. ``EditorService.remove_context`` removes both keys.
    """
    key = str(capture_id)
    return f"{key}#banding" if banding else key


@dataclass(frozen=True)
class ActiveEditor:
    """One atomic view of the selected capture and its prepared context."""

    capture_id: str
    context: object


class EditorService:
    """Own editor caches, active state, density state, and render activity."""

    def __init__(
        self,
        memory_limit_mb: Optional[int] = None,
        *,
        editor_context_cache=None,
        nikon_frame_context_cache=None,
    ):
        editor_capacity, frame_context_bytes = (
            (_UNBOUNDED_CONTEXTS, _UNBOUNDED_BYTES)
            if memory_limit_mb is None
            else _memory_limits(memory_limit_mb)
        )
        self._editor_contexts = (
            EditorContextCache(editor_capacity)
            if editor_context_cache is None
            else editor_context_cache
        )
        self._nikon_frame_contexts = (
            NikonFrameContextCache(frame_context_bytes)
            if nikon_frame_context_cache is None
            else nikon_frame_context_cache
        )

        self._active_lock = threading.RLock()
        self._active: Optional[ActiveEditor] = None

        self._prepare_locks_lock = threading.Lock()
        self._prepare_locks: Dict[str, threading.Lock] = {}

        self._density_lock = threading.Lock()
        # Serialises builders only; the density lock is never held while one
        # runs (see get_or_build_density_bounds)
        self._density_build_lock = threading.Lock()
        self._density_bounds: Optional[np.ndarray] = None
        self._density_published_generation: Optional[int] = None
        self._density_version = 0

        self._render_lock = threading.Lock()
        self._render_activity = {
            "state": "idle",
            "phase": "",
            "progress": None,
        }

    @property
    def context_capacity(self) -> int:
        return int(self._editor_contexts.capacity)

    def prepare_lock(self, capture_id: str) -> threading.Lock:
        """Return the stable preparation lock for one capture."""
        key = str(capture_id)
        with self._prepare_locks_lock:
            return self._prepare_locks.setdefault(key, threading.Lock())

    def get_context(self, capture_id: str):
        return self._editor_contexts.get(str(capture_id))

    @staticmethod
    def _context_cache_key(capture_id: str, context: object) -> str:
        banding = isinstance(context, dict) and bool(context.get("banding"))
        return context_key(capture_id, banding=banding)

    def put_context(self, capture_id: str, context: object) -> None:
        key = str(capture_id)
        with self._active_lock:
            keep = (
                None
                if self._active is None
                else self._context_cache_key(self._active.capture_id, self._active.context)
            )
            self._editor_contexts.put(key, context, keep=keep)

    def get_or_create_nikon_context(
        self,
        key: Hashable,
        factory: Callable[[], object],
    ):
        return self._nikon_frame_contexts.get_or_create(key, factory)

    def remove_context(self, capture_id: str) -> None:
        """Forget every editing context of the capture.

        A deleted or replaced image keeps its id when a new scan takes its
        name. A context left under any key of that id would show the old
        pixels (user report, 2026-11-18: "frame 2 is rendering the old,
        deleted image").
        """
        key = str(capture_id)
        with self._active_lock:
            self._editor_contexts.remove(context_key(key))
            self._editor_contexts.remove(context_key(key, banding=True))
            self._nikon_frame_contexts.remove(key)
            if self._active is not None and self._active.capture_id == key:
                self._active = None

    def remove_context_key(self, key, context) -> None:
        """Forget one cached context if it is still ``context``."""
        with self._active_lock:
            if self._editor_contexts.get(key) is context:
                self._editor_contexts.remove(key)
            if self._active is not None and getattr(self._active, "context", None) is context:
                self._active = None

    def clear_contexts(self) -> None:
        with self._active_lock:
            self._editor_contexts.clear()
            self._nikon_frame_contexts.clear()
            self._active = None

    def reset(self) -> None:
        """Clear all state that belongs to the replaced project."""
        self.clear_contexts()
        with self._prepare_locks_lock:
            self._prepare_locks.clear()
        self.invalidate_density_bounds()

    def activate(self, capture_id: str, context: object) -> ActiveEditor:
        key = str(capture_id)
        cache_key = self._context_cache_key(key, context)
        active = ActiveEditor(capture_id=key, context=context)
        with self._active_lock:
            self._editor_contexts.put(cache_key, context, keep=cache_key)
            self._active = active
        return active

    def clear_active(self, capture_id: Optional[str] = None) -> bool:
        """Clear the active editor, optionally only when its ID matches."""
        expected = None if capture_id is None else str(capture_id)
        with self._active_lock:
            if self._active is None:
                return False
            if expected is not None and self._active.capture_id != expected:
                return False
            self._active = None
            return True

    def active_snapshot(self) -> Optional[ActiveEditor]:
        with self._active_lock:
            return self._active

    def set_density_bounds(self, bounds: object) -> None:
        value = np.asarray(bounds, dtype=np.float32).reshape(3, 2).copy()
        with self._density_lock:
            changed = self._density_bounds is None or not np.array_equal(
                self._density_bounds, value
            )
            self._density_bounds = value
            self._density_version += 1
            if changed:
                self._density_published_generation = None

    def get_or_build_density_bounds(
        self, builder: Callable[[], object]
    ) -> np.ndarray:
        """Build one shared density result while concurrent callers wait.

        The builder runs without the density lock. It takes the project lock,
        and threads that hold the project lock read or clear the density
        result: holding both in opposite orders stopped the server (user
        report, 2026-11-07: "stuck on measuring 39 roll images"). A result
        cleared or replaced during the build is returned but not kept.
        """
        with self._density_build_lock:
            with self._density_lock:
                if self._density_bounds is not None:
                    return self._density_bounds.copy()
                version = self._density_version
            value = np.asarray(builder(), dtype=np.float32).reshape(3, 2).copy()
            with self._density_lock:
                if self._density_version == version:
                    self._density_bounds = value
                    self._density_published_generation = None
                elif self._density_bounds is not None:
                    return self._density_bounds.copy()
                return value.copy()

    def get_density_bounds(self) -> Optional[np.ndarray]:
        with self._density_lock:
            if self._density_bounds is None:
                return None
            return self._density_bounds.copy()

    def invalidate_density_bounds(self) -> None:
        with self._density_lock:
            self._density_bounds = None
            self._density_published_generation = None
            self._density_version += 1

    def mark_density_published(self, project_generation: int) -> bool:
        generation = int(project_generation)
        with self._density_lock:
            if self._density_published_generation == generation:
                return False
            self._density_published_generation = generation
            return True

    def density_published(self, project_generation: int) -> bool:
        generation = int(project_generation)
        with self._density_lock:
            return self._density_published_generation == generation

    def update_memory_limits(self, memory_limit_mb: int) -> Tuple[int, int]:
        """Resize both context caches from the shared editor memory limit."""
        editor_capacity, frame_context_bytes = _memory_limits(memory_limit_mb)
        with self._active_lock:
            keep = None if self._active is None else self._active.capture_id
            self._editor_contexts.set_capacity(editor_capacity, keep=keep)
            self._nikon_frame_contexts.set_max_bytes(frame_context_bytes)
        return editor_capacity, frame_context_bytes

    def update_render_activity(self, phase: str, progress) -> Dict[str, object]:
        activity = {
            "state": (
                "idle"
                if phase == "complete"
                else "failed"
                if phase == "failed"
                else "running"
            ),
            "phase": str(phase),
            "progress": copy.deepcopy(progress),
            "updated": time.time(),
        }
        with self._render_lock:
            self._render_activity = activity
            return copy.deepcopy(activity)

    def render_activity_snapshot(self) -> Dict[str, object]:
        with self._render_lock:
            return copy.deepcopy(self._render_activity)


__all__ = ("ActiveEditor", "EditorService", "context_key")
