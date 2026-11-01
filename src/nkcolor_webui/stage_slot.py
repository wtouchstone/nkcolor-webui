"""Keep one finished render-stage result, and only one.

Full detail keeps the result of each stage boundary (inversion, enhancements,
CMS) so a change re-runs only its own stage and the later stages. Each slot
releases its old result before it builds a new one, so a stale full-size
image never sits beside the new one it is replaced by.
"""

from __future__ import annotations

import threading
from typing import Callable, Hashable, Optional


_EMPTY = object()


class StageSlot:
    """One key and one value. A new key replaces the value."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key: object = _EMPTY
        self._value: object = None

    def get(self, key: Hashable) -> Optional[object]:
        with self._lock:
            return self._value if self._key == key else None

    def has(self, key: Hashable) -> bool:
        with self._lock:
            return self._key == key

    def get_or_create(self, key: Hashable, factory: Callable[[], object]) -> object:
        """Return the kept value for `key`, or release the old one and build.

        One build runs at a time per slot. A caller that waits for the same
        key gets the finished value without a second build.
        """
        with self._lock:
            if self._key == key:
                return self._value
            self._key = _EMPTY
            self._value = None
            value = factory()
            self._key = key
            self._value = value
            return value

    def clear(self) -> None:
        with self._lock:
            self._key = _EMPTY
            self._value = None


class StageSlotGroup:
    """The slots of one image. Only one group in the process keeps pixels.

    When another image's group starts a build, this group's results are
    released first, so full-size results of an earlier image do not stay
    in memory.
    """

    _active_lock = threading.Lock()
    _active: Optional["StageSlotGroup"] = None

    def __init__(self, *names: str) -> None:
        self.slots = {name: StageSlot() for name in names}

    def __getitem__(self, name: str) -> StageSlot:
        return self.slots[name]

    def activate(self) -> None:
        with StageSlotGroup._active_lock:
            previous = StageSlotGroup._active
            StageSlotGroup._active = self
        if previous is not None and previous is not self:
            previous.clear()

    def clear(self) -> None:
        for slot in self.slots.values():
            slot.clear()
