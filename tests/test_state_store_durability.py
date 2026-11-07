"""Saved state survives crashes and unreadable files (user direction, 2026-11-06)."""

from __future__ import annotations

import json
import os

from nkcolor_webui.services.chart_mark_service import ChartMarkService
from nkcolor_webui.services.roll_negative_service import RollNegativeService
from nkcolor_webui.state_store import AtomicJsonStore, preserve_unreadable, write_durable


def test_a_durable_write_reaches_the_disk_before_it_replaces_the_file(tmp_path, monkeypatch):
    synced = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda handle: (synced.append(handle), real(handle))[1])
    path = tmp_path / "state.json"
    path.write_text("old")
    assert write_durable(path, "new") == 0
    assert path.read_text() == "new"
    assert synced, "the data must be flushed to the disk before the rename"
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_the_json_store_writes_durably(tmp_path):
    store = AtomicJsonStore("server")
    result = store.write(tmp_path / "a.json", {"x": 1})
    assert json.loads((tmp_path / "a.json").read_text()) == {"x": 1}
    assert result["replace_retries"] == 0 and result["bytes"] > 0


def test_an_unreadable_file_is_kept_once_per_content(tmp_path):
    path = tmp_path / "edits.json"
    assert preserve_unreadable(path) is None
    path.write_bytes(b"{broken")
    first = preserve_unreadable(path, "bad json")
    assert first is not None and first.read_bytes() == b"{broken"
    assert preserve_unreadable(path, "bad json") == first
    path.write_bytes(b"{other")
    second = preserve_unreadable(path)
    assert second != first and second.read_bytes() == b"{other"
    assert path.read_bytes() == b"{other"


def test_unreadable_chart_marks_are_kept_before_the_next_mark_saves(tmp_path):
    marks = tmp_path / "test-charts.json"
    marks.write_bytes(b'{"format": "nkcolor-test-charts-v3", "charts": {')
    service = ChartMarkService()
    service.bind(tmp_path)
    with service._lock:
        service._save()
    kept = list(tmp_path.glob("test-charts.json.unreadable-*"))
    assert [p.read_bytes() for p in kept] == [b'{"format": "nkcolor-test-charts-v3", "charts": {']
    assert json.loads(marks.read_text())["charts"] == {}


def test_unreadable_roll_settings_are_kept(tmp_path):
    saved = tmp_path / "roll-negative.json"
    saved.write_bytes(b'{"format": "nkcolor-roll-negative-v1", "film": ')
    service = RollNegativeService()
    service.bind(tmp_path)
    assert service.status()["state"] == "failed"
    assert [p.read_bytes() for p in tmp_path.glob("roll-negative.json.unreadable-*")] == [saved.read_bytes()]
