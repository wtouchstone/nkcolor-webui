from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading

import numpy as np
import pytest

from nkcolor_webui.render.stage_cache import StageCache


def test_nbytes_inference_and_get_use_exact_lru_order():
    cache = StageCache(max_bytes=9)
    first = np.arange(4, dtype=np.uint8)
    second = np.arange(5, dtype=np.uint8)
    third = np.arange(5, dtype=np.uint8)
    cache.put("first", first)
    cache.put("second", second)

    assert cache.get("first") is first
    cache.put("third", third)

    assert cache.get("second") is None
    assert cache.get("first") is first
    assert cache.get("third") is third


def test_replacing_a_key_updates_its_size_and_recency():
    cache = StageCache(max_bytes=10)
    old_first = object()
    first = object()
    second = object()
    third = object()
    cache.put("first", old_first, size=6)
    cache.put("second", second, size=4)

    cache.put("first", first, size=2)
    cache.put("third", third, size=6)

    assert cache.get("second") is None
    assert cache.get("first") is first
    assert cache.get("third") is third


def test_exact_limit_is_kept_and_an_oversized_value_is_not_cached():
    cache = StageCache(max_bytes=5)
    exact = b"12345"
    oversized = b"123456"

    cache.put("exact", exact)
    assert cache.get("exact") is exact
    cache.put("oversized", oversized)

    assert cache.get("exact") is exact
    assert cache.get("oversized") is None


def test_explicit_size_supports_values_without_nbytes():
    cache = StageCache(max_bytes=8)
    value = {"metadata": True}

    cache.put("value", value, size=8)

    assert cache.get("value") is value
    with pytest.raises(TypeError, match="size is required"):
        cache.put("missing-size", object())
    assert cache.get("missing-size") is None


def test_get_or_create_returns_a_hit_without_calling_the_factory():
    cache = StageCache(max_bytes=16)
    cached = bytearray(b"cached")
    cache.put("key", cached)

    result = cache.get_or_create(
        "key", lambda: (_ for _ in ()).throw(AssertionError("factory called"))
    )

    assert result is cached


def test_same_key_build_is_single_flight():
    cache = StageCache(max_bytes=64)
    started = threading.Event()
    release = threading.Event()
    calls = []
    value = bytearray(b"one shared value")

    def factory():
        calls.append(1)
        started.set()
        assert release.wait(timeout=5)
        return value

    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = [executor.submit(cache.get_or_create, "same", factory) for _ in range(24)]
        assert started.wait(timeout=5)
        release.set()
        results = [future.result(timeout=5) for future in futures]

    assert len(calls) == 1
    assert all(result is value for result in results)


def test_different_keys_can_build_at_the_same_time():
    cache = StageCache(max_bytes=64)
    rendezvous = threading.Barrier(2, timeout=5)

    def factory(value):
        rendezvous.wait()
        return value

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(cache.get_or_create, "first", lambda: factory(b"a"))
        second = executor.submit(cache.get_or_create, "second", lambda: factory(b"b"))

    assert first.result() == b"a"
    assert second.result() == b"b"


def test_failed_factory_is_not_cached_and_a_later_call_can_retry():
    cache = StageCache(max_bytes=16)

    with pytest.raises(ValueError, match="failed build"):
        cache.get_or_create(
            "key", lambda: (_ for _ in ()).throw(ValueError("failed build"))
        )

    assert cache.get("key") is None
    assert cache.get_or_create("key", lambda: b"recovered") == b"recovered"


def test_remove_during_a_build_prevents_late_publication():
    cache = StageCache(max_bytes=16)
    started = threading.Event()
    release = threading.Event()

    def factory():
        started.set()
        assert release.wait(timeout=5)
        return b"stale"

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(cache.get_or_create, "key", factory)
        assert started.wait(timeout=5)
        cache.remove("key")
        release.set()
        assert future.result(timeout=5) == b"stale"

    assert cache.get("key") is None


def test_remove_and_clear_drop_entries():
    cache = StageCache(max_bytes=10)
    cache.put("first", b"1234")
    cache.put("second", b"5678")

    cache.remove("first")
    assert cache.get("first") is None
    assert cache.get("second") == b"5678"

    cache.clear()
    assert cache.get("second") is None


def test_set_max_bytes_evicts_oldest_entries_immediately():
    cache = StageCache(max_bytes=12)
    cache.put("first", b"1234")
    cache.put("second", b"5678")
    cache.put("third", b"abcd")
    assert cache.get("first") == b"1234"

    cache.set_max_bytes(8)

    assert cache.get("second") is None
    assert cache.get("third") == b"abcd"
    assert cache.get("first") == b"1234"

    cache.set_max_bytes(0)
    assert cache.get("first") is None
    assert cache.get("third") is None


def test_zero_sized_none_value_is_a_real_cache_hit():
    cache = StageCache(max_bytes=0)
    cache.put("none", None, size=0)

    result = cache.get_or_create(
        "none", lambda: (_ for _ in ()).throw(AssertionError("factory called"))
    )

    assert result is None


@pytest.mark.parametrize("size", [-1, -100])
def test_negative_byte_limits_and_entry_sizes_are_rejected(size):
    with pytest.raises(ValueError, match="must not be negative"):
        StageCache(max_bytes=size)

    cache = StageCache(max_bytes=10)
    with pytest.raises(ValueError, match="must not be negative"):
        cache.put("key", b"value", size=size)
    with pytest.raises(ValueError, match="must not be negative"):
        cache.set_max_bytes(size)
