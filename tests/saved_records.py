"""Read saved edits and settings from their SQLite databases (2026-11-06)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3


def saved_record(database: Path, key: str):
    connection = sqlite3.connect(f"file:{Path(database)}?mode=ro", uri=True)
    try:
        row = connection.execute("SELECT value FROM records WHERE key = ?", (key,)).fetchone()
    finally:
        connection.close()
    return None if row is None else json.loads(row[0])


def saved_settings(library: Path):
    """The shared settings saved in ``<library>/settings.sqlite3``."""
    return saved_record(Path(library) / "settings.sqlite3", "shared-settings")


def saved_image_edit(metadata: Path):
    """A frame's saved edit; its metadata folder sits in its project's cache."""
    metadata = Path(metadata)
    return saved_record(metadata.parent / "edits.sqlite3", f"image-edit:{metadata.name}")
