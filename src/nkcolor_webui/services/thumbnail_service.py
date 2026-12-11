"""Thread-safe storage and rendering for edited thumbnail bytes."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import operator
import threading
from typing import Callable, Dict, Hashable, Optional, Tuple


_MISSING = object()


def _nonnegative_integer(value: object, name: str) -> int:
    if isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")
    try:
        result = operator.index(value)
    except TypeError:
        raise TypeError(f"{name} must be an integer") from None
    if result < 0:
        raise ValueError(f"{name} must not be negative")
    return int(result)


def _positive_integer(value: object, name: str) -> int:
    result = _nonnegative_integer(value, name)
    if result == 0:
        raise ValueError(f"{name} must be positive")
    return result


def _immutable_bytes(value: object) -> bytes:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise TypeError("a thumbnail factory must return bytes")
    return bytes(value)


@dataclass(frozen=True)
class _Thumbnail:
    capture_id: str
    data: bytes


@dataclass
class _Flight:
    capture_id: str
    owner: int
    event: threading.Event = field(default_factory=threading.Event)
    value: object = _MISSING
    error: Optional[BaseException] = None
    invalidated: bool = False


class ThumbnailService:
    """Keep edited thumbnails with exact LRU and bounded render concurrency."""

    def __init__(self, limit: int, render_slots: int):
        self._limit = _nonnegative_integer(limit, "thumbnail limit")
        slots = _positive_integer(render_slots, "render_slots")
        self._lock = threading.Lock()
        self._render_slots = threading.Semaphore(slots)
        self._values: "OrderedDict[Hashable, _Thumbnail]" = OrderedDict()
        self._flights: Dict[Hashable, _Flight] = {}

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._values)

    @property
    def limit(self) -> int:
        with self._lock:
            return self._limit

    def snapshot_keys(self) -> Tuple[Hashable, ...]:
        """Return cache keys from least to most recently used."""
        with self._lock:
            return tuple(self._values)

    def keys(self) -> Tuple[Hashable, ...]:
        """Return cache keys from least to most recently used."""
        return self.snapshot_keys()

    def get(self, key: Hashable) -> Optional[bytes]:
        """Return one thumbnail and mark it as most recently used."""
        with self._lock:
            entry = self._values.get(key, _MISSING)
            if entry is _MISSING:
                return None
            self._values.move_to_end(key)
            return entry.data

    def _evict_locked(self) -> None:
        while len(self._values) > self._limit:
            self._values.popitem(last=False)

    def _publish_locked(
        self, capture_id: str, key: Hashable, data: bytes
    ) -> None:
        for old_key, entry in tuple(self._values.items()):
            if entry.capture_id == capture_id and old_key != key:
                self._values.pop(old_key, None)
        if self._limit == 0:
            self._values.pop(key, None)
            return
        self._values[key] = _Thumbnail(capture_id, data)
        self._values.move_to_end(key)
        self._evict_locked()

    def get_or_render(
        self,
        capture_id: str,
        key: Hashable,
        factory: Callable[[], object],
    ) -> bytes:
        """Return a hit or share one bounded render for this exact key."""
        capture_id = str(capture_id)
        if not capture_id:
            raise ValueError("capture_id must not be empty")
        owner = threading.get_ident()
        with self._lock:
            entry = self._values.get(key, _MISSING)
            if entry is not _MISSING:
                if entry.capture_id != capture_id:
                    raise ValueError("the thumbnail key belongs to another capture")
                self._values.move_to_end(key)
                return entry.data
            flight = self._flights.get(key)
            if flight is not None:
                if flight.capture_id != capture_id:
                    raise ValueError("the thumbnail key belongs to another capture")
                if flight.owner == owner:
                    raise RuntimeError(
                        "a thumbnail factory cannot request its own key"
                    )
                build = False
            else:
                for old_key, old_flight in tuple(self._flights.items()):
                    if old_flight.capture_id == capture_id:
                        old_flight.invalidated = True
                        self._flights.pop(old_key, None)
                flight = _Flight(capture_id=capture_id, owner=owner)
                self._flights[key] = flight
                build = True

        if not build:
            flight.event.wait()
            if flight.error is not None:
                raise flight.error
            assert isinstance(flight.value, bytes)
            return flight.value

        try:
            with self._render_slots:
                with self._lock:
                    superseded = flight.invalidated
                    newer_flight = None
                    newer_cached = None
                    if superseded:
                        for active in self._flights.values():
                            if active.capture_id == capture_id and not active.invalidated:
                                newer_flight = active
                                break
                        if newer_flight is None:
                            for entry in reversed(self._values.values()):
                                if entry.capture_id == capture_id:
                                    newer_cached = entry.data
                                    break
                if superseded and newer_cached is not None:
                    rendered = newer_cached
                elif superseded and newer_flight is not None:
                    rendered = None
                else:
                    rendered = _immutable_bytes(factory())
            if rendered is None and newer_flight is not None:
                newer_flight.event.wait()
                if newer_flight.error is not None:
                    raise newer_flight.error
                assert isinstance(newer_flight.value, bytes)
                rendered = newer_flight.value
        except BaseException as error:
            with self._lock:
                flight.error = error
                if self._flights.get(key) is flight:
                    self._flights.pop(key, None)
                flight.event.set()
            raise

        with self._lock:
            flight.value = rendered
            if not flight.invalidated:
                self._publish_locked(capture_id, key, rendered)
            if self._flights.get(key) is flight:
                self._flights.pop(key, None)
            flight.event.set()
        return rendered

    def invalidate_capture(self, capture_id: str) -> int:
        """Remove all thumbnails and pending publications for one capture."""
        capture_id = str(capture_id)
        with self._lock:
            keys = [
                key
                for key, entry in self._values.items()
                if entry.capture_id == capture_id
            ]
            for key in keys:
                self._values.pop(key, None)
            for key, flight in tuple(self._flights.items()):
                if flight.capture_id == capture_id:
                    flight.invalidated = True
                    self._flights.pop(key, None)
            return len(keys)

    def clear(self) -> None:
        """Remove all thumbnails and block current renders from publishing."""
        with self._lock:
            self._values.clear()
            for flight in self._flights.values():
                flight.invalidated = True
            self._flights.clear()

    def resize(self, limit: int) -> None:
        """Set a new item limit and evict old thumbnails immediately."""
        value = _nonnegative_integer(limit, "thumbnail limit")
        with self._lock:
            self._limit = value
            self._evict_locked()
