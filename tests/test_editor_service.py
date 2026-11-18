from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
import threading

import numpy as np
import pytest

from nkcolor_webui.services.editor_service import ActiveEditor, EditorService


class _FrameContext:
    def __init__(self, key, nbytes=1):
        self.key = key
        self.nbytes = nbytes


class _RecordingEditorCache:
    def __init__(self):
        self.values = {}
        self.capacity_updates = []

    def get(self, key):
        return self.values.get(key)

    def put(self, key, value, keep=None):
        self.values[key] = value

    def remove(self, key):
        self.values.pop(key, None)

    def clear(self):
        self.values.clear()

    def set_capacity(self, capacity, keep=None):
        self.capacity_updates.append((capacity, keep))


class _RecordingNikonCache:
    def __init__(self):
        self.values = {}
        self.byte_updates = []

    def get_or_create(self, key, factory):
        if key not in self.values:
            self.values[key] = factory()
        return self.values[key]

    def remove(self, key):
        self.values.pop(key, None)

    def clear(self):
        self.values.clear()

    def set_max_bytes(self, max_bytes):
        self.byte_updates.append(max_bytes)


def test_context_cache_reuses_values_and_keeps_the_active_context_on_eviction():
    service = EditorService(memory_limit_mb=512)
    active_context = object()
    service.activate("active", active_context)
    service.put_context("second", object())
    service.put_context("third", object())

    assert service.get_context("active") is active_context
    assert service.get_context("second") is None
    assert service.get_context("third") is not None


def test_nikon_context_creation_reuse_remove_and_clear_delegate_to_owned_cache():
    service = EditorService(memory_limit_mb=512)
    calls = []

    def build():
        calls.append("built")
        return _FrameContext("frame")

    first = service.get_or_create_nikon_context("frame", build)
    second = service.get_or_create_nikon_context("frame", build)
    assert first is second
    assert calls == ["built"]

    service.remove_context("frame")
    third = service.get_or_create_nikon_context("frame", build)
    assert third is not first
    assert calls == ["built", "built"]

    service.clear_contexts()
    fourth = service.get_or_create_nikon_context("frame", build)
    assert fourth is not third
    assert calls == ["built", "built", "built"]


def test_active_snapshot_is_frozen_and_conditional_clear_is_safe():
    service = EditorService()
    context = object()

    active = service.activate("frame", context)

    assert active == ActiveEditor("frame", context)
    assert service.active_snapshot() is active
    with pytest.raises(FrozenInstanceError):
        active.capture_id = "changed"
    assert service.clear_active("other") is False
    assert service.active_snapshot() is active
    assert service.clear_active("frame") is True
    assert service.active_snapshot() is None
    assert service.clear_active() is False


def test_remove_and_clear_contexts_clear_matching_active_state():
    service = EditorService()
    service.activate("first", object())
    service.remove_context("other")
    assert service.active_snapshot().capture_id == "first"

    service.remove_context("first")
    assert service.active_snapshot() is None

    service.activate("second", object())
    service.clear_contexts()
    assert service.get_context("second") is None
    assert service.active_snapshot() is None


def test_remove_context_forgets_the_banding_context_too():
    """User report, 2026-11-18: after a delete and a rescan into the same
    name, frame 2 showed the deleted image. Its banding context stayed."""
    from nkcolor_webui.services.editor_service import context_key

    service = EditorService()
    service.put_context(context_key("frame"), "plain")
    service.put_context(context_key("frame", banding=True), "banding")
    service.put_context(context_key("other", banding=True), "kept")
    service.remove_context("frame")
    assert service.get_context(context_key("frame")) is None
    assert service.get_context(context_key("frame", banding=True)) is None
    assert service.get_context(context_key("other", banding=True)) == "kept"


def test_density_bounds_are_isolated_copies_and_invalidation_clears_them():
    service = EditorService()
    source = np.arange(6, dtype=np.float64).reshape(3, 2)

    service.set_density_bounds(source)
    source[0, 0] = 99
    first = service.get_density_bounds()
    first[1, 1] = 88

    assert service.get_density_bounds().tolist() == [
        [0.0, 1.0],
        [2.0, 3.0],
        [4.0, 5.0],
    ]
    assert service.get_density_bounds().dtype == np.float32
    service.invalidate_density_bounds()
    assert service.get_density_bounds() is None


def test_density_publication_is_tracked_by_project_generation_and_resets():
    service = EditorService()
    service.set_density_bounds(np.zeros((3, 2), dtype=np.float32))

    assert service.density_published(7) is False
    assert service.mark_density_published(7) is True
    assert service.mark_density_published(7) is False
    assert service.density_published(7) is True
    assert service.density_published(8) is False

    service.set_density_bounds(np.ones((3, 2), dtype=np.float32))
    assert service.density_published(7) is False
    service.mark_density_published(8)
    service.invalidate_density_bounds()
    assert service.density_published(8) is False


def test_parallel_density_callers_share_one_build_and_receive_copies():
    service = EditorService()
    calls = []
    release = threading.Event()

    def build():
        calls.append("build")
        release.wait(timeout=2)
        return np.arange(6, dtype=np.float32).reshape(3, 2)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(service.get_or_build_density_bounds, build)
        second = executor.submit(service.get_or_build_density_bounds, build)
        release.set()
        left = first.result(timeout=2)
        right = second.result(timeout=2)

    left[0, 0] = 99
    assert calls == ["build"]
    assert right[0, 0] == 0
    assert service.get_density_bounds()[0, 0] == 0


def test_a_density_build_never_blocks_a_thread_that_holds_the_project_lock():
    """User report, 2026-11-07: "stuck on measuring 39 roll images". A
    thumbnail built the shared range under the density lock and waited for
    the project lock; a thread that held the project lock waited for the
    density lock. Both stopped, and with them every request."""
    service = EditorService()
    project_lock = threading.RLock()
    building = threading.Event()
    holder_ready = threading.Event()

    def build():
        building.set()
        holder_ready.wait(timeout=2)
        with project_lock:
            return np.arange(6, dtype=np.float32).reshape(3, 2)

    def holder():
        building.wait(timeout=2)
        with project_lock:
            holder_ready.set()
            service.get_density_bounds()
            service.mark_density_published(1)
            service.invalidate_density_bounds()

    results = {}
    # Daemon threads: a deadlock fails the test and does not hang the suite
    threads = [
        threading.Thread(target=lambda: results.update(value=service.get_or_build_density_bounds(build)), daemon=True),
        threading.Thread(target=lambda: results.update(held=holder() or True), daemon=True),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)
    assert not any(thread.is_alive() for thread in threads), "the two locks deadlocked"
    value = results["value"]
    assert value[2, 1] == 5
    # The holder cleared the range during the build, so it is not kept
    assert service.get_density_bounds() is None


def test_reset_clears_project_owned_editor_state():
    service = EditorService()
    old_lock = service.prepare_lock("frame")
    service.activate("frame", object())
    service.set_density_bounds(np.arange(6, dtype=np.float32).reshape(3, 2))
    service.mark_density_published(9)

    service.reset()

    assert service.active_snapshot() is None
    assert service.get_context("frame") is None
    assert service.get_density_bounds() is None
    assert service.density_published(9) is False
    assert service.prepare_lock("frame") is not old_lock


def test_render_activity_uses_atomic_copy_isolated_snapshots():
    service = EditorService()
    assert service.render_activity_snapshot() == {
        "state": "idle",
        "phase": "",
        "progress": None,
    }
    progress = {"completed": [1]}

    running = service.update_render_activity("Building tables", progress)
    progress["completed"].append(2)
    running["progress"]["completed"].append(3)
    stored = service.render_activity_snapshot()

    assert stored["state"] == "running"
    assert stored["phase"] == "Building tables"
    assert stored["progress"] == {"completed": [1]}
    assert isinstance(stored["updated"], float)
    assert service.update_render_activity("failed", None)["state"] == "failed"
    assert service.update_render_activity("complete", 1.0)["state"] == "idle"


def test_prepare_locks_are_stable_per_capture_and_independent_between_captures():
    service = EditorService()
    first_lock = service.prepare_lock("first")
    assert service.prepare_lock("first") is first_lock
    assert service.prepare_lock("second") is not first_lock

    same_started = threading.Event()
    same_acquired = threading.Event()
    other_acquired = threading.Event()

    def acquire_same():
        same_started.set()
        with service.prepare_lock("first"):
            same_acquired.set()

    def acquire_other():
        with service.prepare_lock("second"):
            other_acquired.set()

    with ThreadPoolExecutor(max_workers=2) as executor:
        with first_lock:
            same = executor.submit(acquire_same)
            other = executor.submit(acquire_other)
            assert same_started.wait(timeout=2)
            assert other_acquired.wait(timeout=2)
            assert same_acquired.is_set() is False
        same.result(timeout=2)
        other.result(timeout=2)
    assert same_acquired.is_set()


def test_memory_resize_delegates_exact_limits_and_preserves_active_context():
    editor_cache = _RecordingEditorCache()
    nikon_cache = _RecordingNikonCache()
    service = EditorService(
        editor_context_cache=editor_cache,
        nikon_frame_context_cache=nikon_cache,
    )
    context = object()
    service.activate("active", context)

    limits = service.update_memory_limits(512)

    assert limits == (2, 128 * 1024 * 1024)
    assert editor_cache.capacity_updates == [(2, "active")]
    assert nikon_cache.byte_updates == [128 * 1024 * 1024]


def test_default_context_cache_has_no_user_memory_ceiling():
    service = EditorService()

    assert service.context_capacity == 2**31 - 1


@pytest.mark.parametrize("value", [0, -1, True, "bad"])
def test_memory_limit_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="positive integer"):
        EditorService(memory_limit_mb=value)
