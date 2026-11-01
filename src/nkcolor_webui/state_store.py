"""Thread-safe JSON persistence with Windows-safe atomic replacement."""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
import uuid
from typing import Dict, Optional


class AtomicJsonStore:
    def __init__(self, server_id: str, retry_delays=(0.01, 0.02, 0.04, 0.08)):
        self.server_id = str(server_id)
        self.retry_delays = tuple(float(value) for value in retry_delays)
        self.lock = threading.Lock()

    @staticmethod
    def text(value: object) -> str:
        return json.dumps(value, indent=2) + "\n"

    def read(self, path: Path) -> Optional[object]:
        with self.lock:
            return self.read_unlocked(path)

    @staticmethod
    def read_unlocked(path: Path) -> Optional[object]:
        path = Path(path)
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def write(self, path: Path, value: object) -> Dict[str, int]:
        with self.lock:
            return self.write_unlocked(path, value)

    def write_unlocked(self, path: Path, value: object) -> Dict[str, int]:
        path = Path(path)
        text = self.text(value)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{self.server_id}.{uuid.uuid4().hex}.tmp")
        retries = 0
        try:
            temporary.write_text(text, encoding="utf-8")
            while True:
                try:
                    os.replace(temporary, path)
                    break
                except PermissionError:
                    if retries >= len(self.retry_delays):
                        raise
                    time.sleep(self.retry_delays[retries])
                    retries += 1
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return {"bytes": len(text.encode("utf-8")), "replace_retries": retries}
