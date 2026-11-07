"""Saved edits and settings in SQLite (user choice, 2026-11-06)."""

from __future__ import annotations

import sqlite3

from nkcolor_webui import edit_repository as er
from nkcolor_webui.edit_repository import EditRepository


def test_a_save_keeps_its_history_and_skips_an_unchanged_value(tmp_path):
    repository = EditRepository(tmp_path / "edits.sqlite3")
    assert repository.put("image-edit:a", {"x": 1}, author="browser") is True
    assert repository.put("image-edit:a", {"x": 1}, author="browser") is False
    assert repository.put_many({"image-edit:a": {"x": 2}, "image-edit:b": {"y": 1}}) == ["image-edit:a", "image-edit:b"]
    assert repository.get("image-edit:a") == {"x": 2}
    assert [v["value"] for v in repository.history("image-edit:a")] == [{"x": 2}, {"x": 1}]
    assert repository.history("image-edit:a")[1]["author"] == "browser"
    repository.close()
    # A committed save is there after a restart
    again = EditRepository(tmp_path / "edits.sqlite3")
    assert again.get("image-edit:b") == {"y": 1}
    again.close()


def test_history_keeps_the_newest_versions(tmp_path, monkeypatch):
    monkeypatch.setattr(er, "HISTORY_KEEP", 3)
    repository = EditRepository(tmp_path / "edits.sqlite3")
    for value in range(6):
        repository.put("k", {"v": value})
    assert [v["value"]["v"] for v in repository.history("k")] == [5, 4, 3]
    repository.close()


def test_one_backup_a_day_and_the_newest_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(er, "BACKUP_KEEP", 2)
    backups = tmp_path / "backups"
    backups.mkdir()
    for day in ("20260101", "20260102", "20260103"):
        (backups / f"edits-{day}.sqlite3").write_bytes(b"")
    repository = EditRepository(tmp_path / "edits.sqlite3")
    repository.close()
    names = sorted(p.name for p in backups.glob("edits-*.sqlite3"))
    assert len(names) == 2 and names[0] == "edits-20260103.sqlite3"
    # The same day makes no second backup
    EditRepository(tmp_path / "edits.sqlite3").close()
    assert len(list(backups.glob("edits-*.sqlite3"))) == 2


def test_a_damaged_database_is_kept_and_restored_from_its_backup(tmp_path):
    path = tmp_path / "edits.sqlite3"
    repository = EditRepository(path)
    repository.put("image-edit:a", {"x": 1})
    repository.close()
    # Back up the saved state the way the daily backup does
    backup = tmp_path / "backups" / "edits-20260101.sqlite3"
    for old in backup.parent.glob("*.sqlite3"):
        old.unlink()
    source = sqlite3.connect(path)
    target = sqlite3.connect(backup)
    source.backup(target)
    source.close()
    target.close()
    for suffix in ("-wal", "-shm"):
        (tmp_path / f"edits.sqlite3{suffix}").unlink(missing_ok=True)
    path.write_bytes(b"this is not a database" * 100)

    restored = EditRepository(path)
    assert restored.get("image-edit:a") == {"x": 1}
    restored.close()
    kept = list(tmp_path.glob("edits.sqlite3.unreadable-*"))
    assert [p.read_bytes() for p in kept] == [b"this is not a database" * 100]
