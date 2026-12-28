"""Regression tests for image pipeline reliability, cache keys, and race handoffs."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from nkcolor.nikon import EditSettings
from nkcolor.nikon.edit import NikonEditSession
from nkcolor_webui import app as webui_app
from nkcolor_webui.project import Project
from nkcolor_webui.render.dependencies import PrecalibrationKey, SourceKey
from nkcolor_webui.routes import HttpRequest, editor as editor_routes, status as status_routes
from nkcolor_webui.services.editor_service import EditorService, context_key
from nkcolor_webui.work_queue import PriorityWorkQueue, WorkPriority


def _identity_edit(**overrides):
    identity = [[0.0, 0.0], [1.0, 1.0]]
    payload = {
        "curves": {"red": identity, "green": identity, "blue": identity},
        "matrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        "cms": False,
        "highlight_recovery": False,
        "geometry": {
            "quarter_turns": 0,
            "flip_horizontal": False,
            "flip_vertical": False,
            "rotation": 0.0,
            "crop": [0.0, 0.0, 1.0, 1.0],
            "crop_modified": False,
            "autocrop": False,
            "autocrop_buffer": 0,
        },
    }
    payload.update(overrides)
    return payload


def test_precalibration_key_tracks_shadow_rolloff():
    source = SourceKey("capture-1", "raw:(10,10,3)", "editor")
    off_key = PrecalibrationKey.from_payload(source, _identity_edit(shadow_rolloff=False))
    on_key = PrecalibrationKey.from_payload(source, _identity_edit(shadow_rolloff=True))
    assert off_key != on_key
    assert off_key.shadow_rolloff is False
    assert on_key.shadow_rolloff is True


def test_editor_preview_cache_preserves_shadow_rolloff_analysis_rect_and_recovery_geometry():
    seen_settings = []

    class _FakeEditor:
        full_source_shape = (100, 100, 3)
        sources = {"editor": np.zeros((20, 20, 3), dtype=np.uint16)}
        cms_supported = False
        _source_path = "fake-path"

        def render_preview_inversion(self, settings: EditSettings, quality="editor", recovery_bounds=None, max_pixels=None):
            seen_settings.append((settings, recovery_bounds))
            image = np.full((20, 20, 3), 32000, dtype=np.uint16)
            return image, {
                "render_ms": 1.0,
                "quality": quality,
                "final_exposures": [1.0, 1.0, 1.0],
                "shape": [20, 20, 3],
                "timings_ms": {},
            }

        def apply_drag_stage(self, image, _settings):
            return image

        def apply_dee_stage(self, image, _settings):
            return image

        def apply_cms_stage(self, image, _settings):
            return image

    cache = webui_app.EditorPreviewCache(_FakeEditor(), (0.0, 0.0, 1.0, 1.0))

    # 1. shadow_rolloff must reach render_preview_inversion and produce a distinct key
    cache.get(_identity_edit(shadow_rolloff=False), apply_output=False)
    cache.get(_identity_edit(shadow_rolloff=True), apply_output=False)
    assert len(seen_settings) == 2
    assert seen_settings[0][0].shadow_rolloff is False
    assert seen_settings[1][0].shadow_rolloff is True

    # 2. analysis_rect must reach render_preview_inversion and produce a distinct key
    cache.get(_identity_edit(analysis_rect=[0.1, 0.1, 0.8, 0.8]), apply_output=False)
    assert len(seen_settings) == 3
    assert seen_settings[2][0].analysis_rect == (0.1, 0.1, 0.8, 0.8)

    # 3. With highlight_recovery on, changing crop must invalidate the inversion cache
    crop_a = {**_identity_edit(highlight_recovery=True), "geometry": {**_identity_edit()["geometry"], "crop": [0.0, 0.0, 0.5, 1.0], "crop_modified": True}}
    crop_b = {**_identity_edit(highlight_recovery=True), "geometry": {**_identity_edit()["geometry"], "crop": [0.5, 0.0, 1.0, 1.0], "crop_modified": True}}
    cache.get(crop_a, apply_output=False)
    cache.get(crop_b, apply_output=False)
    assert len(seen_settings) == 5
    assert seen_settings[3][1] != seen_settings[4][1]


def test_editor_service_activate_keeps_banding_and_raw_contexts_separate():
    service = EditorService()
    raw_ctx = {"banding": False, "tag": "raw"}
    banding_ctx = {"banding": True, "tag": "banding"}

    service.put_context(context_key("cap1", banding=False), raw_ctx)
    service.put_context(context_key("cap1", banding=True), banding_ctx)
    service.activate("cap1", banding_ctx)

    assert service.get_context(context_key("cap1", banding=False)) is raw_ctx
    assert service.get_context(context_key("cap1", banding=True)) is banding_ctx
    assert service.active_snapshot().context is banding_ctx


def test_editor_routes_use_atomic_snapshot_and_revision_in_work_key():
    render_calls = []

    class _DeferredQueue:
        def __init__(self):
            self.keys = []

        def run(self, _name, _priority, operation, **options):
            self.keys.append(options.get("key"))
            # Simulate a concurrent frame switch happening BEFORE the worker runs!
            state.active_capture_id = "capture-b"
            state.editor_preview_cache = cache_b
            state.render_cache = None
            return operation(None)

    class _FakeCache:
        def __init__(self, tag):
            self.tag = tag

        def get(self, *_args, **_kwargs):
            render_calls.append(self.tag)
            return b"jpeg-" + self.tag.encode(), {
                "render_ms": 1.0,
                "quality": "editor",
                "final_exposures": [1, 2, 3],
                "shape": [10, 10, 3],
                "timings_ms": {},
                "detected_crop": [0, 0, 1, 1],
                "detected_polygon": [[0, 0], [1, 0], [1, 1], [0, 1]],
                "real_crop": [0, 0, 1, 1],
                "safe_crop": [0, 0, 1, 1],
                "movement_crop": [0, 0, 1, 1],
                "buffered_crop": [0, 0, 1, 1],
                "debug_crop": False,
            }

    cache_a = _FakeCache("A")
    cache_b = _FakeCache("B")

    class _MockState:
        @staticmethod
        def render_payload(payload):
            return dict(payload)

        @staticmethod
        def capture_label(cid):
            return str(cid)

        def __init__(self):
            self.active_capture_id = "capture-a"
            self.capture_lock = threading.RLock()
            self.work_queue = _DeferredQueue()
            self.editor_preview_cache = cache_a
            self.render_cache = cache_a
            self.crop_preview_cache = cache_a
            self.full_base_cache = cache_a
            self.raw_preview_cache = cache_a
            self.editor = type("E", (), {"full_source_shape": (10, 10, 3)})()
            self.autocrop = type("C", (), {"bounds": (0, 0, 1, 1)})()
            self._rev = "1:7"

        def client_render_revision(self):
            return self._rev

        def client_precalibration_model(self, _cid, _payload):
            return b"model", {
                "native_bits": 14,
                "selected_exposures": [1, 2, 3],
                "final_reference": [0.1, 0.2, 0.3],
                "density_bounds": [[0, 1], [0, 1], [0, 1]],
                "table_length": 16384,
                "table_bytes": 5,
            }

    state = _MockState()
    resp = editor_routes.post(
        HttpRequest.from_target("POST", "/api/crop-source.jpg", {}),
        state,
        geometry_handler=lambda *_: {},
        timing_header=lambda *_: "render;dur=1.0",
    )
    # Even though state switched to capture-b before the worker ran, the
    # request rendered capture-a's snapshotted cache and returned capture-a's header.
    assert resp.body == b"jpeg-A"
    assert resp.headers["X-Nkcolor-Capture-Id"] == "capture-a"
    assert render_calls == ["A"]

    # precal-model.bin work key must include client_render_revision
    editor_routes.post(
        HttpRequest.from_target("POST", "/api/library/precal-model.bin", {"id": "capture-a", "edit": {}}),
        state,
        geometry_handler=lambda *_: {},
        timing_header=lambda *_: "",
    )
    assert any("1:7" in str(k) for k in state.work_queue.keys)


def test_status_response_survives_deleted_active_capture():
    class _ScanService:
        direct_available = False

        def version(self):
            return None

        def devices(self):
            return []

    class _Job:
        def status(self):
            return {"state": "idle", "items": []}

    class _EditorService:
        def render_activity_snapshot(self):
            return {"state": "idle", "phase": "", "progress": None}

    class _WorkQueue:
        def snapshot(self):
            return {"workers": 2, "active": [], "queued": [], "queued_count": 0, "failed": []}

    class _MissingActiveState:
        capture_lock = threading.RLock()
        active_selection = ("deleted-capture-id", 3)
        captures = {}  # Active capture already removed concurrently
        editor = None
        autocrop = None
        project = None
        project_generation = 1
        scan_service = _ScanService()
        job = _Job()
        editor_service = _EditorService()
        work_queue = _WorkQueue()

        def library_items(self):
            return []

    response = status_routes._status_response(_MissingActiveState()).to_mapping()
    assert response["capture"] is None
    assert response["nikon_available"] is False


def test_work_queue_snapshot_queued_count_is_thread_safe():
    queue = PriorityWorkQueue(workers=1)
    gate = threading.Event()
    try:
        queue.submit("blocker", WorkPriority.IMMEDIATE, lambda _ctx: gate.wait(2.0))
        for i in range(10):
            queue.submit(f"task-{i}", WorkPriority.BACKGROUND, lambda _ctx: None)
        snap = queue.snapshot(queued_limit=4)
        assert snap["queued_count"] >= 0
        assert len(snap["queued"]) <= 4
    finally:
        gate.set()
        queue.shutdown(wait=True, cancel_pending=True)


def test_capture_thumbnail_does_not_hold_capture_lock_during_disk_read(tmp_path, monkeypatch):
    state = webui_app.State(None, "missing-nkscan", tmp_path / "app-data", open_library_project=False)
    try:
        image_path = tmp_path / "dummy.tiff"
        image_path.write_bytes(b"")
        cid = "cap-lock-test"
        state.captures[cid] = {
            "id": cid,
            "image": str(image_path),
            "path": str(image_path),
            "process": "positive",
            "scan_hash": "abc",
        }
        lock_acquired_during_read = []

        def fake_imread(_path, **_kwargs):
            # Another thread must be able to acquire capture_lock while imread runs!
            other_acquired = threading.Event()

            def probe():
                if state.capture_lock.acquire(blocking=False):
                    other_acquired.set()
                    state.capture_lock.release()

            t = threading.Thread(target=probe)
            t.start()
            t.join(timeout=2.0)
            lock_acquired_during_read.append(other_acquired.is_set())
            return np.full((16, 16, 3), 128, dtype=np.uint8)

        import nkcolor.nikon.tile_reader as tile_reader_mod

        monkeypatch.setattr(tile_reader_mod, "read_tiff_thumbnail_source", fake_imread)
        jpeg = state.capture_thumbnail(cid)
        assert jpeg[:2] == b"\xff\xd8"
        assert lock_acquired_during_read == [True]
    finally:
        state.close()


def test_delete_capture_clears_active_editor_and_invalidates_thumbnails(tmp_path):
    state = webui_app.State(None, "missing-nkscan", tmp_path / "app-data", open_library_project=False)
    try:
        roll = tmp_path / "roll"
        roll.mkdir()
        tiff = roll / "frame.tiff"
        tiff.write_bytes(b"not-a-real-tiff")
        state.open_project(roll, select_first=False, background=False)
        cid = "cap-del"
        state.captures[cid] = {
            "id": cid,
            "name": "frame.tiff",
            "path": str(tiff),
            "image": str(tiff),
            "metadata": str(state.project.sidecar / cid),
            "process": "negative",
            "preview": False,
            "hidden": False,
        }
        state.project_service.select(cid, generation=state.project_generation)
        state.editor_service.activate(cid, {"editor": object(), "banding": False})
        state.thumbnail_service.get_or_render(cid, f"{cid}:k1", lambda: b"thumb-bytes")
        assert state.thumbnail_service.get(f"{cid}:k1") == b"thumb-bytes"

        state.delete_capture(cid)
        assert state.active_capture_id is None
        assert state.editor_service.active_snapshot() is None
        assert state.thumbnail_service.get(f"{cid}:k1") is None
    finally:
        state.close()


def test_nikon_edit_session_full_source_never_returns_none_under_concurrent_release():
    session = NikonEditSession.__new__(NikonEditSession)
    session._full_source = None
    session._full_infrared = None
    session._raw_transform = None
    session._source_lock = threading.RLock()
    sample = np.zeros((8, 8, 3), dtype=np.uint16)
    session._read_full_source = lambda: sample

    errors = []

    def reader():
        for _ in range(100):
            value = session.full_source
            if value is None:
                errors.append("full_source returned None")
                return

    def releaser():
        for _ in range(100):
            session.release_full_source()

    t1 = threading.Thread(target=reader)
    t2 = threading.Thread(target=releaser)
    t1.start()
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)
    assert not errors


def test_project_discover_survives_out_of_folder_symlink(tmp_path, monkeypatch):
    from nkcolor_webui import project as project_module

    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "scan.tiff"
    target.write_bytes(b"packed-placeholder")
    roll = tmp_path / "roll"
    roll.mkdir()
    try:
        (roll / "scan.tiff").symlink_to(target)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("creating symlinks requires Developer Mode or elevation on Windows")
        raise

    monkeypatch.setattr(project_module, "is_packed_tiff", lambda _path: True)
    project = Project(roll, data_root=tmp_path / "cache")
    items = project.discover()
    assert len(items) == 1
    assert items[0].process == "unreadable"


def test_block_average_pyramid_matches_python_on_rgb_rgbi_and_ir():
    from nkcolor.image.pyramid import block_average_python, build_pyramid
    from nkcolor.nikon.edit import _infrared_pyramid
    from nkcolor import native_codecs

    rng = np.random.default_rng(123)
    rgbi = rng.integers(0, 65536, size=(193, 251, 4), dtype=np.uint16)
    targets = {"thumbnail": 64, "editor": 96}
    for source in (np.ascontiguousarray(rgbi[..., :3]), rgbi[..., :3]):
        pyr = build_pyramid(source, targets)
        for name, target in targets.items():
            assert np.array_equal(pyr[name], block_average_python(source, target))
    ir_pyr = _infrared_pyramid(rgbi[..., 3], targets)
    for name, target in targets.items():
        step = max(1, int(round(max(193, 251) / float(target))))
        assert np.array_equal(ir_pyr[name], native_codecs.block_average(rgbi[..., 3], step))


def test_edit_repository_wal_normal_and_indexed_history_trim(tmp_path, monkeypatch):
    from nkcolor_webui import edit_repository

    monkeypatch.setattr(edit_repository, "HISTORY_KEEP", 5)
    repo = edit_repository.EditRepository(tmp_path / "edits.sqlite3")
    try:
        with repo._lock:
            sync_mode = repo._connection.execute("PRAGMA synchronous").fetchone()[0]
        # 1 == NORMAL in SQLite WAL mode
        assert sync_mode == 1
        for i in range(9):
            repo.put("k1", {"step": i}, author="tester")
        rows = repo.history("k1", limit=20)
        assert [row["value"]["step"] for row in rows] == [8, 7, 6, 5, 4]
    finally:
        repo.close()


def test_client_precalibration_model_ignores_output_edits_and_skips_reload_on_cache_hit(tmp_path):
    from types import SimpleNamespace
    from nkcolor_webui.app import State

    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path, open_library_project=False)
    builds = []
    prepares = []

    class FakeEditor:
        native_bits = 14
        native_max = 16383.0
        meter_exposures = np.asarray((100.0, 200.0, 300.0), dtype=np.float32)
        reference = np.asarray((0.1, 0.2, 0.3), dtype=np.float32)
        gamma = np.arange(65536, dtype=np.uint16)

        def build_model(self, _settings):
            builds.append(1)
            parameters = SimpleNamespace(final_exposures=(120, 220, 320))
            return parameters, None, np.tile(np.arange(16384, dtype=np.uint16), (3, 1))

    editor = FakeEditor()
    state.captures["frame"] = {
        "id": "frame",
        "hidden": False,
        "nikon_available": True,
        "scan_hash": "abc123",
        "density_bounds": [[-0.2, 1.2], [-0.3, 1.3], [-0.4, 1.4]],
    }
    def fake_prepare(_cid, **_kw):
        prepares.append(1)
        return {"editor": editor}
    state._prepare_capture_context = fake_prepare
    state._prepared_density_bounds = lambda: None
    try:
        first = state.client_precalibration_model("frame", {"cms": True, "output": {"brightness": 0}})
        second = state.client_precalibration_model("frame", {"cms": True, "output": {"brightness": 25}})
        assert second == first
        assert len(builds) == 1
        assert len(prepares) == 1
    finally:
        state.close()
