from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from nkcolor_webui.services.thumbnail_service import ThumbnailService


def test_factory_output_is_published_as_immutable_bytes():
    service = ThumbnailService(limit=2, render_slots=1)
    source = bytearray(b"thumbnail")

    result = service.get_or_render("frame-1", "frame-1:v1", lambda: source)
    source[0] = ord("X")

    assert type(result) is bytes
    assert result == b"thumbnail"
    assert service.get("frame-1:v1") == b"thumbnail"
    assert service.count == 1
    assert service.snapshot_keys() == ("frame-1:v1",)


def test_get_updates_exact_lru_order():
    service = ThumbnailService(limit=2, render_slots=1)
    first = service.get_or_render("first", "first:v1", lambda: b"first")
    service.get_or_render("second", "second:v1", lambda: b"second")

    assert service.get("first:v1") is first
    service.get_or_render("third", "third:v1", lambda: b"third")

    assert service.get("second:v1") is None
    assert service.snapshot_keys() == ("first:v1", "third:v1")


def test_new_key_replaces_all_older_keys_for_the_same_capture():
    service = ThumbnailService(limit=4, render_slots=2)
    service.get_or_render("frame", "frame:v1", lambda: b"one")
    service.get_or_render("other", "other:v1", lambda: b"other")
    service.get_or_render("frame", "frame:v2", lambda: b"two")

    assert service.get("frame:v1") is None
    assert service.get("other:v1") == b"other"
    assert service.get("frame:v2") == b"two"
    assert service.count == 2


def test_same_key_render_is_single_flight():
    service = ThumbnailService(limit=4, render_slots=4)
    started = threading.Event()
    release = threading.Event()
    calls = []
    expected = b"one shared thumbnail"

    def factory():
        calls.append(1)
        started.set()
        assert release.wait(timeout=5)
        return expected

    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = [
            executor.submit(
                service.get_or_render, "frame", "frame:settings", factory
            )
            for _index in range(24)
        ]
        assert started.wait(timeout=5)
        release.set()
        results = [future.result(timeout=5) for future in futures]

    assert calls == [1]
    assert all(result is results[0] for result in results)
    assert results[0] == expected


def test_different_keys_render_in_parallel_up_to_the_slot_limit():
    service = ThumbnailService(limit=8, render_slots=2)
    lock = threading.Lock()
    two_active = threading.Event()
    release = threading.Event()
    active = 0
    maximum = 0

    def factory(value: bytes):
        nonlocal active, maximum
        with lock:
            active += 1
            maximum = max(maximum, active)
            if active == 2:
                two_active.set()
        assert release.wait(timeout=5)
        with lock:
            active -= 1
        return value

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(
                service.get_or_render,
                f"frame-{index}",
                f"frame-{index}:v1",
                lambda selected=index: factory(str(selected).encode()),
            )
            for index in range(4)
        ]
        assert two_active.wait(timeout=5)
        with lock:
            assert active == 2
        release.set()
        results = [future.result(timeout=5) for future in futures]

    assert sorted(results) == [b"0", b"1", b"2", b"3"]
    assert maximum == 2


def test_failed_render_publishes_nothing_and_allows_retry():
    service = ThumbnailService(limit=2, render_slots=1)

    with pytest.raises(ValueError, match="render failed"):
        service.get_or_render(
            "frame", "frame:v1", lambda: (_ for _ in ()).throw(ValueError("render failed"))
        )

    assert service.get("frame:v1") is None
    assert service.count == 0
    assert service.get_or_render("frame", "frame:v1", lambda: b"retry") == b"retry"


def test_invalidation_during_render_prevents_late_publication():
    service = ThumbnailService(limit=2, render_slots=1)
    started = threading.Event()
    release = threading.Event()

    def factory():
        started.set()
        assert release.wait(timeout=5)
        return b"stale"

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            service.get_or_render, "frame", "frame:v1", factory
        )
        assert started.wait(timeout=5)
        assert service.invalidate_capture("frame") == 0
        release.set()
        assert future.result(timeout=5) == b"stale"

    assert service.get("frame:v1") is None
    assert service.count == 0


def test_a_later_key_wins_when_an_older_render_finishes_last():
    service = ThumbnailService(limit=4, render_slots=2)
    old_started = threading.Event()
    release_old = threading.Event()

    def old_factory():
        old_started.set()
        assert release_old.wait(timeout=5)
        return b"old"

    with ThreadPoolExecutor(max_workers=2) as executor:
        old = executor.submit(
            service.get_or_render, "frame", "frame:old", old_factory
        )
        assert old_started.wait(timeout=5)
        assert service.get_or_render("frame", "frame:new", lambda: b"new") == b"new"
        release_old.set()
        assert old.result(timeout=5) == b"old"

    assert service.get("frame:old") is None
    assert service.get("frame:new") == b"new"
    assert service.snapshot_keys() == ("frame:new",)


def test_resize_evicts_oldest_entries_immediately():
    service = ThumbnailService(limit=3, render_slots=1)
    service.get_or_render("first", "first:v1", lambda: b"first")
    service.get_or_render("second", "second:v1", lambda: b"second")
    service.get_or_render("third", "third:v1", lambda: b"third")
    assert service.get("first:v1") == b"first"

    service.resize(2)

    assert service.get("second:v1") is None
    assert service.snapshot_keys() == ("third:v1", "first:v1")
    assert service.count == 2

    service.resize(0)
    assert service.snapshot_keys() == ()
    assert service.count == 0


def test_clear_removes_all_entries_and_blocks_current_builds_from_publishing():
    service = ThumbnailService(limit=3, render_slots=1)
    service.get_or_render("first", "first:v1", lambda: b"first")
    started = threading.Event()
    release = threading.Event()

    def factory():
        started.set()
        assert release.wait(timeout=5)
        return b"second"

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            service.get_or_render, "second", "second:v1", factory
        )
        assert started.wait(timeout=5)
        service.clear()
        release.set()
        assert future.result(timeout=5) == b"second"

    assert service.snapshot_keys() == ()
    assert service.count == 0


@pytest.mark.parametrize("limit", [-1, -5])
def test_negative_limits_are_rejected(limit):
    with pytest.raises(ValueError, match="must not be negative"):
        ThumbnailService(limit=limit, render_slots=1)

    service = ThumbnailService(limit=2, render_slots=1)
    with pytest.raises(ValueError, match="must not be negative"):
        service.resize(limit)


def test_render_slots_must_be_positive():
    with pytest.raises(ValueError, match="must be positive"):
        ThumbnailService(limit=2, render_slots=0)


def test_superseded_waiter_skips_redundant_factory_execution():
    service = ThumbnailService(limit=4, render_slots=1)
    first_started = threading.Event()
    release_first = threading.Event()
    calls = []

    def first_factory():
        calls.append("v1")
        first_started.set()
        assert release_first.wait(timeout=5)
        return b"v1"

    def second_factory():
        calls.append("v2")
        return b"v2"

    def third_factory():
        calls.append("v3")
        return b"v3"

    with ThreadPoolExecutor(max_workers=3) as executor:
        f1 = executor.submit(service.get_or_render, "frame", "frame:v1", first_factory)
        assert first_started.wait(timeout=5)
        # Queue v2 while slot is busy, then supersede v2 with v3 before v2 starts.
        f2 = executor.submit(service.get_or_render, "frame", "frame:v2", second_factory)
        # Wait until f2 registers its flight.
        for _ in range(200):
            with service._lock:
                if "frame:v2" in service._flights:
                    break
            threading.Event().wait(0.005)
        f3 = executor.submit(service.get_or_render, "frame", "frame:v3", third_factory)
        for _ in range(200):
            with service._lock:
                if "frame:v3" in service._flights:
                    break
            threading.Event().wait(0.005)
        release_first.set()
        assert f1.result(timeout=5) == b"v1"
        assert f3.result(timeout=5) == b"v3"
        assert f2.result(timeout=5) == b"v3"

    assert calls == ["v1", "v3"]
    assert service.get("frame:v3") == b"v3"

