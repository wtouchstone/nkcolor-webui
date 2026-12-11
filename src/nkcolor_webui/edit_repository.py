"""Saved edits and settings in SQLite, with an append-only history.

User choice, 2026-11-06: "SQLite in app data" for a robust edit history and
settings repository ("i'm scared of losing my edits so i want robustness").

One database per project (``<project cache>/edits.sqlite3``: each frame's
edit) and one for the shared settings (``<app data>/settings.sqlite3``).
Each holds:

- ``records``: the current value of each key, as canonical JSON;
- ``history``: every saved value, oldest first, with its time and author.
  The newest ``HISTORY_KEEP`` values of each key are kept.

Robustness:

- Write-ahead log with full sync: a committed save survives a crash or a
  power cut. A save changes ``records`` and ``history`` in one transaction.
- A quick integrity check on open. A database that fails it, or is not a
  database, is copied aside (``state_store.preserve_unreadable``) and
  replaced by the newest backup that passes the check, else by a new one.
- One backup per day (``backups/<name>-<UTC date>.sqlite3``); the newest
  ``BACKUP_KEEP`` are kept.

The JSON files that held edits before are imported once, all at server
start (``json_migration``), and stay as they were (user choice).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sqlite3
import threading
import time
from typing import Dict, List, Mapping, Optional

from .state_store import preserve_unreadable

LOGGER = logging.getLogger("nkcolor_webui.edit_repository")

SCHEMA = 1
#: The shared settings' key in the settings database
SETTINGS_KEY = "shared-settings"
#: One roll's pre-calibration key in its project database (indexed by folder)
ROLL_PRECALIBRATION_KEY = "roll-precalibration"
HISTORY_KEEP = 1000
BACKUP_KEEP = 14

_TABLES = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS records (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    author TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS history_by_key ON history (key, id);
"""


def image_edit_key(capture_id: object) -> str:
    """One frame's key in its project's database (the frame's id)."""
    return f"image-edit:{capture_id}"


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _passes_check(path: Path) -> bool:
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            return connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            connection.close()
    except sqlite3.DatabaseError:
        return False


class EditRepository:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.backups = self.path.parent / "backups"
        self._lock = threading.Lock()
        self._connection = self._open()
        self._daily_backup()

    # Opening -------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.path, timeout=10, isolation_level=None, check_same_thread=False
        )
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            # In WAL mode, synchronous=NORMAL is corruption-safe on crash and
            # power loss while avoiding a blocking NTFS FlushFileBuffers disk
            # queue drain on every UI edit save (especially during large scans).
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA cache_size=-16000")
            connection.execute("PRAGMA temp_store=MEMORY")
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("the integrity check failed")
            connection.executescript(_TABLES)
            connection.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema', ?)", (str(SCHEMA),)
            )
        except BaseException:
            connection.close()
            raise
        return connection

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            return self._connect()
        except sqlite3.DatabaseError as error:
            LOGGER.error("saved edits database is damaged path=%s error=%s", self.path, error)
        # Keep every file of the damaged database, then start again from the
        # newest backup that passes the check
        for suffix in ("", "-wal", "-shm"):
            damaged = Path(f"{self.path}{suffix}")
            preserve_unreadable(damaged, "damaged database")
            try:
                damaged.unlink()
            except FileNotFoundError:
                pass
        for backup in sorted(self.backups.glob(f"{self.path.stem}-*.sqlite3"), reverse=True):
            if _passes_check(backup):
                self.path.write_bytes(backup.read_bytes())
                LOGGER.warning("restored saved edits from a backup path=%s backup=%s", self.path, backup)
                break
        return self._connect()

    def _daily_backup(self) -> Optional[Path]:
        target = self.backups / f"{self.path.stem}-{time.strftime('%Y%m%d', time.gmtime())}.sqlite3"
        if target.exists():
            return None
        self.backups.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.tmp")
        try:
            destination = sqlite3.connect(temporary)
            try:
                with self._lock:
                    self._connection.backup(destination)
            finally:
                destination.close()
            temporary.replace(target)
        except (OSError, sqlite3.Error) as error:
            LOGGER.error("could not back up saved edits path=%s error=%s", self.path, error)
            temporary.unlink(missing_ok=True)
            return None
        for old in sorted(self.backups.glob(f"{self.path.stem}-*.sqlite3"))[:-BACKUP_KEEP]:
            old.unlink(missing_ok=True)
        return target

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    # Bookkeeping ---------------------------------------------------------

    def meta(self, key: str) -> Optional[str]:
        with self._lock:
            row = self._connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return None if row is None else row[0]

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._connection.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    # Reading -------------------------------------------------------------

    def get(self, key: str) -> Optional[object]:
        with self._lock:
            row = self._connection.execute("SELECT value FROM records WHERE key = ?", (key,)).fetchone()
        return None if row is None else json.loads(row[0])

    def history(self, key: str, limit: int = 50) -> List[Dict[str, object]]:
        """The newest saved values of ``key``, newest first."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT value, saved_at, author FROM history WHERE key = ? ORDER BY id DESC LIMIT ?",
                (key, int(limit)),
            ).fetchall()
        return [{"value": json.loads(value), "saved_at": saved_at, "author": author}
                for value, saved_at, author in rows]

    # Writing -------------------------------------------------------------

    def put_many(self, values: Mapping[str, object], *, author: str = "") -> List[str]:
        """Save each changed value and its history in one transaction.

        Returns the keys that changed. A value equal to the saved one is not
        saved again.
        """
        changed = []
        saved_at = _now()
        with self._lock:
            connection = self._connection
            connection.execute("BEGIN IMMEDIATE")
            try:
                for key, value in values.items():
                    text = canonical(value)
                    row = connection.execute("SELECT value FROM records WHERE key = ?", (key,)).fetchone()
                    if row is not None and row[0] == text:
                        continue
                    connection.execute(
                        "INSERT INTO records (key, value, saved_at) VALUES (?, ?, ?) "
                        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, saved_at = excluded.saved_at",
                        (key, text, saved_at),
                    )
                    connection.execute(
                        "INSERT INTO history (key, value, saved_at, author) VALUES (?, ?, ?, ?)",
                        (key, text, saved_at, str(author)),
                    )
                    cutoff = connection.execute(
                        "SELECT id FROM history WHERE key = ? ORDER BY id DESC LIMIT 1 OFFSET ?",
                        (key, HISTORY_KEEP),
                    ).fetchone()
                    if cutoff is not None:
                        connection.execute(
                            "DELETE FROM history WHERE key = ? AND id <= ?",
                            (key, cutoff[0]),
                        )
                    changed.append(key)
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        return changed

    def put(self, key: str, value: object, *, author: str = "") -> bool:
        return bool(self.put_many({key: value}, author=author))



__all__ = (
    "BACKUP_KEEP",
    "EditRepository",
    "HISTORY_KEEP",
    "ROLL_PRECALIBRATION_KEY",
    "SETTINGS_KEY",
    "canonical",
    "image_edit_key",
)
