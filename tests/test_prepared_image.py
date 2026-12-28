import json

import numpy as np
import pytest

from nkcolor.emulation.io import BitLayout
from nkcolor_webui.editor_cache import EditorContextCache
from nkcolor_webui.prepared_image import PreparedImageStore


def test_prepared_image_round_trip_and_source_invalidation(tmp_path):
    source = tmp_path / "scan.tiff"
    source.write_bytes(b"first")
    store = PreparedImageStore(tmp_path / "prepared")
    sources = {
        "draft": np.zeros((2, 3, 3), dtype=np.uint16),
        "thumbnail": np.ones((3, 4, 3), dtype=np.uint16),
        "editor": np.full((4, 5, 3), 2, dtype=np.uint16),
    }
    infrared_sources = {
        "draft": np.full((2, 3), 3, dtype=np.uint16),
        "thumbnail": np.full((3, 4), 4, dtype=np.uint16),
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
        for quality in ("thumbnail", "editor")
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
        for quality in ("thumbnail", "editor")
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


def _three(shape=(2, 3, 3), value=7):
    return {quality: np.full(shape, value, dtype=np.uint16) for quality in ("thumbnail", "editor")}


def test_prepared_previews_load_on_first_use_and_keep_the_bounds_key(tmp_path):
    """2026-11-12: a folder open opens no preview file (Windows profile)."""
    from nkcolor.lazy_sources import LazySources

    source = tmp_path / "scan.tiff"
    source.write_bytes(b"pixels")
    store = PreparedImageStore(tmp_path / "prepared")
    infrared = {quality: np.full((2, 3), 9, dtype=np.uint16) for quality in ("thumbnail", "editor")}
    bounds = np.asarray(((0, 1), (1, 2), (2, 3)), dtype=np.float32)
    store.save("item", source, _three(), bounds, (2, 3, 3), infrared_sources=infrared,
               density_bounds_key="key-1")

    loaded = store.load("item", source)
    assert isinstance(loaded.sources, LazySources)
    assert loaded.density_bounds_key == "key-1"
    assert not loaded.sources.loaded("editor")
    assert loaded.sources.shape("editor") == (2, 3, 3)
    assert not loaded.sources.loaded("editor")
    assert int(loaded.sources["editor"][0, 0, 0]) == 7
    assert int(loaded.infrared_sources["thumbnail"][0, 0]) == 9

    store.update_density_bounds("item", source, bounds + 1, "key-2")
    again = store.load("item", source)
    assert again.density_bounds_key == "key-2"
    assert np.array_equal(again.density_bounds, bounds + 1)


def test_a_damaged_preview_fails_when_it_is_read(tmp_path):
    source = tmp_path / "scan.tiff"
    source.write_bytes(b"pixels")
    store = PreparedImageStore(tmp_path / "prepared")
    store.save("item", source, _three(), np.zeros((3, 2)), (2, 3, 3))
    import json
    folder = tmp_path / "prepared" / "item"
    listed = json.loads((folder / "prepared.json").read_text())["files"]["thumbnail"]
    np.save(folder / listed, np.zeros((5, 5, 3), dtype=np.uint16))

    loaded = store.load("item", source)
    assert int(loaded.sources["editor"][0, 0, 0]) == 7
    with pytest.raises(ValueError, match="thumbnail"):
        loaded.sources["thumbnail"]


def test_old_metadata_gets_array_records_and_the_cache_follows_the_file(tmp_path):
    from nkcolor.lazy_sources import LazySources

    source = tmp_path / "scan.tiff"
    source.write_bytes(b"pixels")
    store = PreparedImageStore(tmp_path / "prepared")
    store.save("item", source, _three(), np.zeros((3, 2)), (2, 3, 3))
    metadata_path = tmp_path / "prepared" / "item" / "prepared.json"
    metadata = json.loads(metadata_path.read_text())
    metadata.pop("arrays")
    metadata_path.write_text(json.dumps(metadata))

    old = store.load("item", source)
    assert not isinstance(old.sources, LazySources)
    assert "arrays" in json.loads(metadata_path.read_text())
    assert isinstance(store.load("item", source).sources, LazySources)

    # A new store (the app makes one per call) sees the same folder; a removed
    # metadata file is seen at once
    metadata_path.unlink()
    assert PreparedImageStore(tmp_path / "prepared").load("item", source) is None


def test_the_headroom_grid_is_kept_with_the_prepared_previews(tmp_path):
    """2026-11-18: each Windows thumbnail read its own highlight headroom
    sample from the 360 MB scan. The grid is saved once beside the previews
    and comes back with them; a source change drops it with the rest."""
    source = tmp_path / "scan.tiff"
    source.write_bytes(b"scan")
    store = PreparedImageStore(tmp_path / "prepared")
    sources = {name: np.full((2, 3, 3), 100, np.uint16) for name in ("thumbnail", "editor")}
    store.save("item", source, sources, np.zeros((3, 2)), (2, 3, 3))
    assert store.load("item", source).headroom is None
    grid = np.arange(4 * 5 * 3, dtype=np.uint16).reshape(4, 5, 3)
    store.update_headroom("item", source, grid)
    loaded = store.load("item", source)
    assert np.array_equal(loaded.headroom, grid)
    assert np.array_equal(loaded.sources["editor"], sources["editor"])
    source.write_bytes(b"changed scan")
    assert store.load("item", source) is None


def test_a_rescan_never_writes_over_a_mapped_preview(tmp_path, monkeypatch):
    """User report 2026-12-04 (Windows): "access denied". A rescan to the same
    file saved new previews over display.npy while the open frame still mapped
    it, and Windows refuses to replace a mapped file. Each save now writes new
    file names; the old ones go when nothing maps them."""
    import json
    import os
    from nkcolor_webui import prepared_image

    source = tmp_path / "scan.tiff"
    source.write_bytes(b"pixels")
    store = PreparedImageStore(tmp_path / "prepared")
    store.save("item", source, _three(), np.zeros((3, 2)), (2, 3, 3))
    folder = tmp_path / "prepared" / "item"
    first = json.loads((folder / "prepared.json").read_text())["files"]
    opened = store.load("item", source)
    assert int(opened.sources["thumbnail"][0, 0, 0]) == 7

    # Windows: a mapped file can be neither replaced nor removed
    mapped = {folder / name for name in first.values()}
    real_replace, real_unlink = os.replace, prepared_image.Path.unlink

    def replace(source_path, target_path):
        if prepared_image.Path(target_path) in mapped:
            raise PermissionError(5, "Access is denied")
        return real_replace(source_path, target_path)

    def unlink(path, missing_ok=False):
        if path in mapped:
            raise PermissionError(5, "Access is denied")
        return real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(prepared_image.os, "replace", replace)
    monkeypatch.setattr(prepared_image.Path, "unlink", unlink)

    source.write_bytes(b"new pixels")  # the rescan
    rescanned = {quality: np.full((2, 3, 3), 9, dtype=np.uint16) for quality in ("thumbnail", "editor")}
    store.save("item", source, rescanned, np.zeros((3, 2)), (2, 3, 3))
    second = json.loads((folder / "prepared.json").read_text())["files"]

    assert set(first.values()).isdisjoint(second.values())
    assert int(store.load("item", source).sources["thumbnail"][0, 0, 0]) == 9
    assert int(opened.sources["thumbnail"][0, 0, 0]) == 7
    # The mapped files stay until a later save can remove them
    assert all((folder / name).exists() for name in first.values())
    mapped.clear()
    # Close the open frame's mappings so Windows permits unlinking them
    for array in (*opened.sources.values(), *opened.infrared_sources.values(), opened.density_bounds):
        mapping = getattr(array, "_mmap", None)
        if mapping is not None:
            mapping.close()
    del opened
    store.save("item", source, rescanned, np.zeros((3, 2)), (2, 3, 3))
    assert not any((folder / name).exists() for name in first.values())


def test_old_fixed_names_still_load(tmp_path):
    import json
    source = tmp_path / "scan.tiff"
    source.write_bytes(b"pixels")
    store = PreparedImageStore(tmp_path / "prepared")
    store.save("item", source, _three(), np.zeros((3, 2)), (2, 3, 3))
    folder = tmp_path / "prepared" / "item"
    metadata = json.loads((folder / "prepared.json").read_text())
    for name, filename in metadata.pop("files").items():
        (folder / filename).rename(folder / f"{name}.npy")
    (folder / "prepared.json").write_text(json.dumps(metadata))
    fresh = PreparedImageStore(tmp_path / "prepared")
    assert int(fresh.load("item", source).sources["editor"][0, 0, 0]) == 7
