from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from pathlib import Path
import threading

import pytest

from nkcolor_webui.project import Project, ProjectItem
from nkcolor_webui.services.project_service import (
    ProjectService,
    StaleProjectError,
)


def _project(tmp_path: Path, name: str) -> Project:
    root = tmp_path / name
    root.mkdir()
    return Project(root, data_root=tmp_path / "data")


def _item(project: Project, name: str, process: str = "negative") -> ProjectItem:
    image = project.root / name
    image.write_bytes(b"packed image placeholder")
    return ProjectItem(
        id=project.item_id(image),
        image=image,
        process=process,
        capture=image if process != "unreadable" else None,
        warning=None if process != "unreadable" else "could not open",
        metadata=project.metadata_for(image),
        scan_hash="a" * 64 if process != "unreadable" else None,
    )


def _record(item_id: str, name: str, **changes):
    value = {
        "id": item_id,
        "name": name,
        "path": Path(f"/{name}"),
        "metadata": Path(f"/metadata/{name}"),
        "image": Path(f"/{name}"),
        "thumbnail": None,
        "process": "negative",
        "scan_hash": "a" * 64,
        "nikon_available": True,
        "infrared_available": False,
        "warning": None,
        "preview": False,
        "frame": None,
        "frame_offset": None,
        "frame_rotation": None,
        "prepared": False,
        "cache_ready": False,
        "cache_error": None,
        "thumbnail_version": 0,
        "thumbnail_final": False,
        "density_bounds": [[0.0, 1.0]] * 3,
    }
    value.update(changes)
    return value


def test_replace_project_atomically_replaces_items_and_selection(tmp_path):
    service = ProjectService(tmp_path / "library")
    old_project = _project(tmp_path, "old")
    old_item = _item(old_project, "old.tiff")
    old = service.replace_project(old_project, [old_item])
    service.select(old_item.id, generation=old.generation)
    new_project = _project(tmp_path, "new")
    new_items = [_item(new_project, "first.tiff"), _item(new_project, "second.tiff")]

    new = service.replace_project(new_project, new_items)

    assert new.generation == old.generation + 1
    assert new.root == new_project.root
    assert new.selected_id is None
    assert [item["name"] for item in new.items] == ["first.tiff", "second.tiff"]
    assert [item["name"] for item in service.snapshot().items] == [
        "first.tiff",
        "second.tiff",
    ]


def test_stale_discovery_publication_is_rejected_by_generation_and_identity(tmp_path):
    service = ProjectService(tmp_path / "library")
    first = _project(tmp_path, "first")
    first_state = service.replace_project(first, [])
    second = _project(tmp_path, "second")
    second_item = _item(second, "second.tiff")
    second_state = service.replace_project(second, [second_item])

    assert service.publish_item(
        _item(first, "late.tiff"), first_state.generation, first
    ) is False
    assert service.publish_item(
        _item(second, "wrong-object.tiff"), second_state.generation, first
    ) is False
    assert [item["name"] for item in service.snapshot().items] == ["second.tiff"]


def test_stale_update_and_selection_are_rejected(tmp_path):
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    item = _item(project, "frame.tiff")
    first = service.replace_project(project, [item])
    current = service.replace_project(project, [item])

    with pytest.raises(StaleProjectError):
        service.update(item.id, {"prepared": True}, generation=first.generation)
    with pytest.raises(StaleProjectError):
        service.select(item.id, generation=first.generation)

    service.update(item.id, {"prepared": True}, generation=current.generation)
    selected = service.select(item.id, generation=current.generation)
    assert selected["prepared"] is True
    assert service.snapshot().selected_id == item.id


def test_update_rejects_unknown_and_identity_fields(tmp_path):
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    item = _item(project, "frame.tiff")
    state = service.replace_project(project, [item])

    with pytest.raises(ValueError, match="cannot update project item fields"):
        service.update(item.id, {"id": "changed"}, generation=state.generation)
    with pytest.raises(ValueError, match="cannot update project item fields"):
        service.update(item.id, {"future": True}, generation=state.generation)


def test_register_record_replaces_only_the_explicit_item(tmp_path):
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    state = service.replace_project(project, [])
    service.register_record(_record("preview", "preview.tiff", preview=True), generation=state.generation)
    service.register_record(_record("keep", "keep.tiff"), generation=state.generation)
    service.select("preview", generation=state.generation)

    result = service.register_record(
        _record("scan", "scan.tiff"),
        generation=state.generation,
        replace_id="preview",
    )

    assert result == "scan"
    assert [item["id"] for item in service.list_items()] == ["keep", "scan"]
    assert service.snapshot().selected_id is None


def test_get_and_snapshots_are_isolated_copies(tmp_path):
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    original = _record("frame", "frame.tiff")
    state = service.replace_project(project, [])
    service.register_record(original, generation=state.generation)
    original["density_bounds"][0][0] = 0.75

    fetched = service.get("frame")
    fetched["density_bounds"][0][0] = 0.5
    listed = service.list_items()
    listed[0]["name"] = "changed"
    snapshot = service.snapshot()

    assert service.get("frame")["density_bounds"][0][0] == 0.0
    assert service.list_items()[0]["name"] == "frame.tiff"
    with pytest.raises(TypeError):
        snapshot.items[0]["name"] = "changed"
    with pytest.raises(FrozenInstanceError):
        state.generation = 100


def test_concurrent_readers_never_see_partial_records(tmp_path):
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    generation = service.replace_project(project, []).generation
    start = threading.Barrier(6, timeout=5)

    def writer(worker: int):
        start.wait()
        for index in range(40):
            item_id = f"{worker}-{index}"
            service.register_record(
                _record(item_id, f"{item_id}.tiff"), generation=generation
            )

    def reader():
        start.wait()
        for _index in range(100):
            snapshot = service.snapshot()
            for item in snapshot.items:
                assert item["id"]
                assert item["name"]
                assert "thumbnail_version" in item

    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = [executor.submit(writer, index) for index in range(3)]
        futures += [executor.submit(reader) for _index in range(3)]
        for future in futures:
            future.result(timeout=10)

    assert len(service.list_items()) == 120


def test_provisional_item_iteration_runs_outside_the_service_lock(tmp_path):
    service = ProjectService(tmp_path / "library")
    first = _project(tmp_path, "first")
    service.replace_project(first, [])
    second = _project(tmp_path, "second")
    item = _item(second, "frame.tiff")
    callback_finished = threading.Event()

    def provisional_items():
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(service.snapshot)
            future.result(timeout=2)
            callback_finished.set()
        yield item

    service.replace_project(second, provisional_items())

    assert callback_finished.is_set()


def test_item_disk_checks_run_outside_the_service_lock(tmp_path, monkeypatch):
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    state = service.replace_project(project, [])
    item = _item(project, "frame.tiff")
    original_is_file = Path.is_file
    checked = threading.Event()

    def observed_is_file(path):
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(service.snapshot).result(timeout=2)
        checked.set()
        return original_is_file(path)

    monkeypatch.setattr(Path, "is_file", observed_is_file)

    assert service.publish_item(item, state.generation, project) is True
    assert checked.is_set()


def test_remove_and_clear_selection_return_isolated_records(tmp_path):
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    state = service.replace_project(project, [])
    service.register_record(_record("first", "first.tiff"), generation=state.generation)
    service.select("first", generation=state.generation)

    removed = service.remove("first", generation=state.generation)
    removed["name"] = "changed"

    assert service.list_items() == []
    assert service.snapshot().selected_id is None
    service.clear_selection(generation=state.generation)


def test_cache_and_scan_destinations_follow_the_current_project(tmp_path):
    library = tmp_path / "library"
    service = ProjectService(library)
    outside = tmp_path / "outside.tiff"
    project = _project(tmp_path, "roll")
    state = service.replace_project(project, [])
    inside = project.root / "inside.tiff"

    assert service.packed_cache_root(inside) == project.sidecar / "packed-cache"
    assert service.packed_cache_root(outside) == library.resolve() / "packed-cache"
    assert service.scan_destination("") == project.root
    assert service.scan_destination(str(tmp_path / "chosen")) == (
        tmp_path / "chosen"
    ).resolve()
    assert service.snapshot().generation == state.generation


def test_list_items_preserves_project_item_api_shape_and_order(tmp_path):
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    state = service.replace_project(project, [])
    service.register_record(_record("one", "one.tiff"), generation=state.generation)
    service.register_record(_record("two", "two.tiff"), generation=state.generation)
    service.select("two", generation=state.generation)

    items = service.list_items()

    assert [item["id"] for item in items] == ["one", "two"]
    assert items[0] == {
        "id": "one",
        "name": "one.tiff",
        "active": False,
        "process": "negative",
        "nikon_available": True,
        "infrared_available": False,
        "warning": None,
        "preview": False,
        "frame": None,
        "frame_offset": None,
        "frame_rotation": None,
        "prepared": False,
        "cache_ready": False,
        "cache_error": None,
        "thumbnail_version": 0,
        # The scan pixels' hash: a rescan keeps the ID (2026-12-02)
        "scan_hash": "a" * 64,
    }
    assert items[1]["active"] is True


def test_every_selection_change_advances_the_selection_count(tmp_path):
    """User report 2026-10-30: a late answer moved the browser back to an
    image it had left. The count tells an older answer from a newer one."""
    service = ProjectService(tmp_path / "library")
    project = _project(tmp_path, "roll")
    first, second = _item(project, "first.tiff"), _item(project, "second.tiff")
    opened = service.replace_project(project, [first, second])
    counts = [service.selection]
    service.select(first.id, generation=opened.generation)
    counts.append(service.selection)
    service.select(second.id, generation=opened.generation)
    counts.append(service.selection)
    service.select(first.id, generation=opened.generation)
    counts.append(service.selection)
    service.clear_selection()
    counts.append(service.selection)
    service.clear_selection()
    counts.append(service.selection)

    assert counts == [
        (None, 0),
        (first.id, 1),
        (second.id, 2),
        (first.id, 3),
        (None, 4),
        (None, 4),
    ]
