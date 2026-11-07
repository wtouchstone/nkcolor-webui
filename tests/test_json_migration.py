"""The one-time move of saved JSON into SQLite (user direction, 2026-11-06)."""

from __future__ import annotations

import json

from nkcolor_webui import json_migration
from nkcolor_webui.edit_repository import EditRepository
from nkcolor_webui.json_migration import MIGRATION_KEY, migrate_json

EDIT = {"format": "nkcolor-image-edits-v1", "edit": {"highlight_recovery": True}}


def _edit(library, project, frame, value=EDIT):
    folder = library / "project-cache" / project / frame / "nkcolor"
    folder.mkdir(parents=True)
    (folder / "edits.json").write_text(json.dumps(value))


def test_the_move_runs_once_and_never_replaces_a_saved_value(tmp_path):
    _edit(tmp_path, "p1", "a")
    _edit(tmp_path, "p1", "b")
    _edit(tmp_path, "p2", "c")
    saved = EditRepository(tmp_path / "project-cache" / "p1" / "edits.sqlite3")
    saved.put("image-edit:b", {"format": "nkcolor-image-edits-v1", "edit": {"newer": True}})
    saved.close()
    settings = EditRepository(tmp_path / "settings.sqlite3")

    summary = migrate_json(tmp_path, settings)
    assert summary["edits"] == 2 and summary["already_saved"] == 1 and summary["projects"] == 2
    assert json.loads(settings.meta(MIGRATION_KEY))["edits"] == 2
    p1 = EditRepository(tmp_path / "project-cache" / "p1" / "edits.sqlite3")
    assert p1.get("image-edit:a") == EDIT
    assert p1.get("image-edit:b")["edit"] == {"newer": True}
    p1.close()

    _edit(tmp_path, "p3", "d")
    assert migrate_json(tmp_path, settings) is None
    assert not (tmp_path / "project-cache" / "p3" / "edits.sqlite3").exists()
    settings.close()


def test_a_failed_project_leaves_no_record_so_the_move_runs_again(tmp_path, monkeypatch):
    _edit(tmp_path, "p1", "a")
    settings = EditRepository(tmp_path / "settings.sqlite3")
    real = json_migration.EditRepository

    def failing(path):
        raise OSError("disk unavailable")

    monkeypatch.setattr(json_migration, "EditRepository", failing)
    summary = migrate_json(tmp_path, settings)
    assert summary["failed_projects"] == ["p1"] and settings.meta(MIGRATION_KEY) is None
    monkeypatch.setattr(json_migration, "EditRepository", real)
    assert migrate_json(tmp_path, settings)["edits"] == 1
    assert settings.meta(MIGRATION_KEY) is not None
    settings.close()
