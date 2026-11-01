import json

import numpy as np

from nkcolor.emulation.io import BitLayout
from nkcolor_webui.editor_cache import EditorContextCache
from nkcolor_webui.prepared_image import PreparedImageStore


def test_prepared_image_round_trip_and_source_invalidation(tmp_path):
    source = tmp_path / "scan.tiff"
    source.write_bytes(b"first")
    store = PreparedImageStore(tmp_path / "prepared")
    sources = {
        "draft": np.zeros((2, 3, 3), dtype=np.uint16),
        "display": np.ones((3, 4, 3), dtype=np.uint16),
        "editor": np.full((4, 5, 3), 2, dtype=np.uint16),
    }
    infrared_sources = {
        "draft": np.full((2, 3), 3, dtype=np.uint16),
        "display": np.full((3, 4), 4, dtype=np.uint16),
        "editor": np.full((4, 5), 5, dtype=np.uint16),
    }
    bounds = np.asarray(((0, 1), (1, 2), (2, 3)), dtype=np.float32)
    layout = BitLayout(16, 14, 2, True, 65532)

    store.save(
        "item",
        source,
        sources,
        bounds,
        (40, 50, 3),
        layout,
        infrared_sources,
    )
    loaded = store.load("item", source)

    assert loaded is not None
    assert np.array_equal(loaded.sources["editor"], sources["editor"])
    assert np.array_equal(
        loaded.infrared_sources["editor"], infrared_sources["editor"]
    )
    assert np.array_equal(loaded.density_bounds, bounds)
    assert loaded.full_shape == (40, 50, 3)
    assert loaded.layout == layout

    source.write_bytes(b"changed source")
    assert store.load("item", source) is None


def test_old_prepared_image_keeps_pixels_and_replaces_density_bounds(tmp_path):
    source = tmp_path / "scan.tiff"
    source.write_bytes(b"pixels")
    store = PreparedImageStore(tmp_path / "prepared")
    sources = {
        quality: np.full((2, 3, 3), 1000, dtype=np.uint16)
        for quality in ("draft", "display", "editor")
    }
    bounds = np.asarray(((0, 1), (1, 2), (2, 3)), dtype=np.float32)
    store.save("item", source, sources, bounds, (2, 3, 3))
    metadata_path = tmp_path / "prepared" / "item" / "prepared.json"
    metadata = json.loads(metadata_path.read_text())
    metadata.pop("density_bounds_method")
    metadata_path.write_text(json.dumps(metadata))

    old = store.load("item", source)
    assert old is not None
    assert old.density_bounds is None
    assert np.array_equal(old.sources["editor"], sources["editor"])

    replacement = bounds + 4
    store.update_density_bounds("item", source, replacement)
    upgraded = store.load("item", source)
    assert upgraded is not None
    assert np.array_equal(upgraded.density_bounds, replacement)


def test_prepared_render_round_trip(tmp_path):
    source = tmp_path / "scan.tiff"
    source.write_bytes(b"pixels")
    store = PreparedImageStore(tmp_path / "prepared")
    sources = {
        quality: np.zeros((2, 3, 3), dtype=np.uint16)
        for quality in ("draft", "display", "editor")
    }
    store.save("item", source, sources, np.zeros((3, 2)), (2, 3, 3))
    payload = {"cms": False, "curves": {"red": [[0, 0], [1, 1]]}}
    metadata = {"quality": "editor", "render_ms": 12.5, "shape": [2, 3, 3]}

    store.save_render("item", source, payload, False, b"jpeg", metadata)

    assert store.load_render("item", source, payload, False) == (b"jpeg", metadata)
    assert store.load_render("item", source, {"cms": True}, False) is None


def test_prepared_render_key_uses_only_the_stage_dependencies():
    source = {"path": "/roll/frame.tiff", "size": 10, "mtime_ns": 20}
    base = {"cms": False, "geometry": {"crop": [0, 0, 1, 1]}}
    crop = {"cms": False, "geometry": {"crop": [0.1, 0.1, 0.9, 0.9]}}
    output = {"cms": False, "output": {"brightness": 0.4}}

    base_only = PreparedImageStore.render_key(base, False, source)
    assert PreparedImageStore.render_key(crop, False, source) == base_only
    assert PreparedImageStore.render_key(output, False, source) == base_only
    assert PreparedImageStore.render_key(output, True, source) != base_only


def test_editor_context_cache_is_bounded_and_keeps_active_item():
    cache = EditorContextCache(capacity=2)
    cache.put("active", 1)
    cache.put("second", 2)
    cache.put("third", 3, keep="active")

    assert cache.get("active") == 1
    assert cache.get("second") is None
    assert cache.get("third") == 3


def test_prepared_renders_follow_the_roll_conversion():
    # The roll film base and grey line change the pixels without changing an
    # edit setting, so a saved render must not survive a change of either.
    source = {"path": "/roll/frame.tiff", "size": 10, "mtime_ns": 20}
    off = PreparedImageStore.render_key({"cms": False, "_roll_conversion": "off"}, False, source)
    on = PreparedImageStore.render_key({"cms": False, "_roll_conversion": "abc123"}, False, source)
    assert off != on
    assert PreparedImageStore.render_key({"cms": False}, False, source) != on


def test_stored_renders_are_keyed_by_the_build(monkeypatch):
    # User report, 2026-10-30: a new build showed thumbnails an older one had rendered.
    from nkcolor_webui import prepared_image
    payload = {"cms": False}
    first = prepared_image.PreparedImageStore.render_key(payload, False)
    monkeypatch.setattr(prepared_image, "_BUILD", "another-build")
    assert prepared_image.PreparedImageStore.render_key(payload, False) != first
