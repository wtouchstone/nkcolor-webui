"""Bounded cache for ready-to-use editor state."""

from __future__ import annotations

from collections import OrderedDict
import threading
from typing import Optional


class EditorContextCache:
    """Keep recently used image contexts without retaining the full project."""

    def __init__(self, capacity: int = 6):
        self.capacity = max(1, int(capacity))
        self.lock = threading.Lock()
        self.values = OrderedDict()

    def get(self, key: str):
        with self.lock:
            value = self.values.get(str(key))
            if value is not None:
                self.values.move_to_end(str(key))
            return value

    def put(self, key: str, value, keep: Optional[str] = None) -> None:
        key = str(key)
        with self.lock:
            self.values[key] = value
            self.values.move_to_end(key)
            while len(self.values) > self.capacity:
                removed = next(iter(self.values))
                if removed == keep and len(self.values) > 1:
                    self.values.move_to_end(removed)
                    removed = next(iter(self.values))
                self.values.pop(removed, None)

    def remove(self, key: str) -> None:
        with self.lock:
            self.values.pop(str(key), None)

    def clear(self) -> None:
        with self.lock:
            self.values.clear()

    def set_capacity(self, capacity: int, keep: Optional[str] = None) -> None:
        """Resize the cache and evict old contexts immediately."""
        with self.lock:
            self.capacity = max(1, int(capacity))
            while len(self.values) > self.capacity:
                removed = next(iter(self.values))
                if removed == keep and len(self.values) > 1:
                    self.values.move_to_end(removed)
                    removed = next(iter(self.values))
                self.values.pop(removed, None)
