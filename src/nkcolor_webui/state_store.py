"""Thread-safe JSON persistence with Windows-safe atomic replacement.

Saved state is the user's work (edits, settings, chart marks, film settings).
Two rules keep it (user direction, 2026-11-06: "i'm scared of losing my
edits so i want robustness"):

- ``write_durable``: a write reaches the disk before it replaces the old
  file, so a crash or power loss leaves the old file or the new one, never a
  part of one.
- ``preserve_unreadable``: a saved file that cannot be read is copied aside
  before anything can save over it.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import shutil
import threading
import time
import uuid
from typing import Dict, Optional, Union

LOGGER = logging.getLogger("nkcolor_webui.state_store")

RETRY_DELAYS = (0.01, 0.02, 0.04, 0.08)


def _sync_folder(folder: Path) -> None:
    """Make a rename in ``folder`` durable. Windows has no folder handle for this."""
    if os.name == "nt":
        return
    try:
        handle = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


def write_durable(
    path: Path,
    data: Union[str, bytes],
    *,
    tag: str = "",
    retry_delays=RETRY_DELAYS,
) -> int:
    """Replace ``path`` with ``data``; return the number of replace retries.

    The data is written to a temporary file in the same folder and flushed to
    the disk, then renamed over ``path``. Windows refuses the rename while
    another handle reads the file, so a refused rename is retried.
    """
    path = Path(path)
    payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{tag}{uuid.uuid4().hex}.tmp")
    retries = 0
    try:
        with open(temporary, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        while True:
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if retries >= len(retry_delays):
                    raise
                time.sleep(retry_delays[retries])
                retries += 1
        _sync_folder(path.parent)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return retries


def preserve_unreadable(path: Path, reason: object = "") -> Optional[Path]:
    """Copy a saved file that could not be read to ``<name>.unreadable-<UTC time>``.

    Returns the copy, or None when there is no file. A file already kept with
    the same bytes is not copied again, so a file that fails on every start
    keeps one copy.
    """
    path = Path(path)
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        LOGGER.error("could not read an unreadable saved file to keep it path=%s error=%s", path, error)
        return None
    for kept in sorted(path.parent.glob(f"{path.name}.unreadable-*")):
        try:
            if kept.stat().st_size == len(content) and kept.read_bytes() == content:
                return kept
        except OSError:
            continue
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    copy = path.with_name(f"{path.name}.unreadable-{stamp}")
    number = 1
    while copy.exists():
        copy = path.with_name(f"{path.name}.unreadable-{stamp}-{number}")
        number += 1
    try:
        shutil.copy2(path, copy)
    except OSError as error:
        LOGGER.error("could not keep an unreadable saved file path=%s error=%s", path, error)
        return None
    LOGGER.warning("kept a saved file that could not be read path=%s copy=%s reason=%s", path, copy, reason)
    return copy


class AtomicJsonStore:
    def __init__(self, server_id: str, retry_delays=RETRY_DELAYS):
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
        text = self.text(value)
        retries = write_durable(
            Path(path), text, tag=f"{self.server_id}.", retry_delays=self.retry_delays
        )
        return {"bytes": len(text.encode("utf-8")), "replace_retries": retries}
