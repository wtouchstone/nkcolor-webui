"""One-time move of the saved JSON edits and settings into SQLite.

User direction, 2026-11-06: "i think we should have it do a json migration
of all json at once instead" (of importing each file when it is first read).

At server start, while the settings database has no migration record:

- ``<app data>/shared-settings.json`` goes to ``settings.sqlite3``;
- every ``<app data>/project-cache/<project>/<frame>/nkcolor/edits.json``
  goes to that project's ``edits.sqlite3``, one transaction per project.

A key already in a database is never replaced. A file that cannot be read,
or fails its format check, is copied aside (``preserve_unreadable``) and
skipped. The JSON files are never changed or deleted. The record keeps the
time and the counts, so the move runs once; a project that fails leaves no
record, so the move runs again at the next start.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import time
from typing import Dict, Optional

from .edit_repository import SETTINGS_KEY, EditRepository, image_edit_key
from .models.persistence import ImageEditRecord, SharedStateFileRecord
from .state_store import preserve_unreadable

LOGGER = logging.getLogger("nkcolor_webui.json_migration")

MIGRATION_KEY = "json-migration"


def _load(path: Path, model) -> Optional[dict]:
    try:
        return model.from_mapping(json.loads(path.read_text(encoding="utf-8"))).to_mapping()
    except (OSError, ValueError, TypeError) as error:
        preserve_unreadable(path, error)
        return None


def migrate_json(library: Path, settings: EditRepository) -> Optional[Dict[str, object]]:
    """Import every saved JSON edit and settings file; None when already done."""
    if settings.meta(MIGRATION_KEY) is not None:
        return None
    library = Path(library)
    summary: Dict[str, object] = {"settings": 0, "edits": 0, "projects": 0, "already_saved": 0,
                                  "unreadable": 0, "failed_projects": []}
    source = library / "shared-settings.json"
    if source.is_file():
        if settings.get(SETTINGS_KEY) is not None:
            summary["already_saved"] += 1
        else:
            value = _load(source, SharedStateFileRecord)
            if value is None:
                summary["unreadable"] += 1
            else:
                settings.put(SETTINGS_KEY, value, author=f"imported from {source.name}")
                summary["settings"] = 1
    cache = library / "project-cache"
    projects = sorted(p for p in cache.iterdir() if p.is_dir()) if cache.is_dir() else []
    for project in projects:
        files = sorted(project.glob("*/nkcolor/edits.json"))
        if not files:
            continue
        try:
            repository = EditRepository(project / "edits.sqlite3")
            try:
                values = {}
                for path in files:
                    key = image_edit_key(path.parent.parent.name)
                    if repository.get(key) is not None:
                        summary["already_saved"] += 1
                        continue
                    value = _load(path, ImageEditRecord)
                    if value is None:
                        summary["unreadable"] += 1
                        continue
                    values[key] = value
                if values:
                    repository.put_many(values, author="imported from edits.json")
                summary["edits"] += len(values)
                summary["projects"] += 1
            finally:
                repository.close()
        except Exception as error:  # one project must not stop the others
            LOGGER.error("could not move a project's saved edits project=%s error=%s", project, error)
            summary["failed_projects"].append(project.name)
    if not summary["failed_projects"]:
        settings.set_meta(MIGRATION_KEY, json.dumps(
            {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **summary}, sort_keys=True
        ))
    LOGGER.warning("moved saved JSON edits and settings to SQLite %s", json.dumps(summary, sort_keys=True))
    return summary


__all__ = ("MIGRATION_KEY", "migrate_json")
