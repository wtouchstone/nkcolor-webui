"""A generic thread-safe, byte-bounded stage cache."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import operator
import threading
from typing import Any, Callable, Dict, Hashable, Optional


_MISSING = object()


@dataclass(frozen=True)
class _Entry:
    value: Any
    size: int


@dataclass
class _Flight:
    owner: int
    event: threading.Event = field(default_factory=threading.Event)
    value: Any = _MISSING
    error: Optional[BaseException] = None
    invalidated: bool = False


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


def _value_size(value: object, size: Optional[int]) -> int:
    if size is not None:
        return _nonnegative_integer(size, "cache entry size")
    if isinstance(value, (bytes, bytearray, memoryview)):
        return len(value) if not isinstance(value, memoryview) else value.nbytes
    inferred = getattr(value, "nbytes", _MISSING)
    if inferred is _MISSING:
        raise TypeError("size is required when a cache value has no nbytes")
    return _nonnegative_integer(inferred, "cache entry size")


class StageCache:
    """Keep least-recently-used stage results within an exact byte limit."""

    def __init__(self, max_bytes: int):
        self._max_bytes = _nonnegative_integer(max_bytes, "max_bytes")
        self._bytes = 0
        self._values: "OrderedDict[Hashable, _Entry]" = OrderedDict()
        self._flights: Dict[Hashable, _Flight] = {}
        self._lock = threading.Lock()

    @property
    def max_bytes(self) -> int:
        with self._lock:
            return self._max_bytes

    @property
    def current_bytes(self) -> int:
        with self._lock:
            return self._bytes

    def __len__(self) -> int:
        with self._lock:
            return len(self._values)

    def get(self, key: Hashable):
        """Return one cached value and mark it as most recently used."""
        with self._lock:
            entry = self._values.get(key, _MISSING)
            if entry is _MISSING:
                return None
            self._values.move_to_end(key)
            return entry.value

    def _evict_locked(self) -> None:
        while self._bytes > self._max_bytes and self._values:
            _key, entry = self._values.popitem(last=False)
            self._bytes -= entry.size

    def _store_locked(self, key: Hashable, value: object, size: int) -> None:
        previous = self._values.pop(key, None)
        if previous is not None:
            self._bytes -= previous.size
        if size > self._max_bytes:
            return
        self._values[key] = _Entry(value, size)
        self._bytes += size
        self._evict_locked()

    def put(self, key: Hashable, value: object, size: Optional[int] = None) -> None:
        """Insert one value and evict old entries until the byte limit is met."""
        byte_count = _value_size(value, size)
        with self._lock:
            flight = self._flights.pop(key, None)
            if flight is not None:
                flight.invalidated = True
            self._store_locked(key, value, byte_count)

    def get_or_create(
        self,
        key: Hashable,
        factory: Callable[[], object],
        size: Optional[int] = None,
    ):
        """Return a hit or share one in-progress factory call for this key."""
        owner = threading.get_ident()
        with self._lock:
            entry = self._values.get(key, _MISSING)
            if entry is not _MISSING:
                self._values.move_to_end(key)
                return entry.value
            flight = self._flights.get(key)
            if flight is None:
                flight = _Flight(owner=owner)
                self._flights[key] = flight
                build = True
            else:
                if flight.owner == owner:
                    raise RuntimeError("a stage cache factory cannot request its own key")
                build = False

        if not build:
            flight.event.wait()
            if flight.error is not None:
                raise flight.error
            return flight.value

        try:
            value = factory()
            byte_count = _value_size(value, size)
        except BaseException as error:
            with self._lock:
                flight.error = error
                if self._flights.get(key) is flight:
                    self._flights.pop(key, None)
                flight.event.set()
            raise

        with self._lock:
            flight.value = value
            if not flight.invalidated:
                self._store_locked(key, value, byte_count)
            if self._flights.get(key) is flight:
                self._flights.pop(key, None)
            flight.event.set()
        return value

    def remove(self, key: Hashable) -> None:
        """Remove one value and stop an older in-flight build from publishing."""
        with self._lock:
            entry = self._values.pop(key, None)
            if entry is not None:
                self._bytes -= entry.size
            flight = self._flights.pop(key, None)
            if flight is not None:
                flight.invalidated = True

    def clear(self) -> None:
        """Remove all values and stop current builds from publishing later."""
        with self._lock:
            self._values.clear()
            self._bytes = 0
            for flight in self._flights.values():
                flight.invalidated = True
            self._flights.clear()

    def set_max_bytes(self, max_bytes: int) -> None:
        """Set a new byte limit and evict old values immediately."""
        limit = _nonnegative_integer(max_bytes, "max_bytes")
        with self._lock:
            self._max_bytes = limit
            self._evict_locked()
