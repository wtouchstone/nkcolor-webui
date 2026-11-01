from collections import Counter
from pathlib import Path
import hashlib
import json
import shutil
import threading
import time

import numpy as np
import tifffile

from nkcolor.packed_tiff import pack_capture_tiff
import nkcolor_webui.app as app_module
import nkcolor_webui.file_editor as file_editor_module
from nkcolor_webui.app import State
from nkcolor_webui.file_editor import FileEditSession


def _write_packed(path: Path, rgb) -> None:
    capture = path.parent / f".{path.stem}-capture"
    capture.mkdir()
    yy, xx = np.indices((24, 32), dtype=np.float32)
    texture = np.stack(
        (
            0.72 + 0.20 * xx / 32,
            0.64 + 0.24 * yy / 24,
            0.60 + 0.18 * (xx + yy) / 56,
        ),
        axis=-1,
    )
    image = np.rint(
        texture * np.asarray(rgb, dtype=np.float32).reshape(1, 1, 3) * 65535
    ).astype(np.uint16)
    scan = capture / "scan.tiff"
    tifffile.imwrite(scan, image, photometric="rgb", metadata=None)
    digest = hashlib.sha256(scan.read_bytes()).hexdigest()
    (capture / "manifest.json").write_text(
        json.dumps(
            {
                "format": "nkcolor-capture-v1",
                "scanner": {"model": "unverified scanner"},
                "frame": {"number": 1},
                "scan": {
                    "file": scan.name,
                    "shape": list(image.shape),
                    "stored_bits": 16,
                    "native_bits": 14,
                    "encoding": "full-range-u16",
                    "exposures": {"red": 1, "green": 1, "blue": 1},
                },
                "meter": {"method": "generic"},
                "sha256": {scan.name: digest},
            }
        )
    )
    pack_capture_tiff(capture, path)
    shutil.rmtree(capture)


def _wait_for_preparation(state: State, expected: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with state.capture_lock:
            items = [
                dict(item) for item in state.captures.values() if not item.get("hidden")
            ]
        work = state.work_queue.snapshot()
        if (
            len(items) == expected
            and all(item.get("prepared") for item in items)
            and not work["active"]
            and not work["queued"]
        ):
            return
        time.sleep(0.01)
    raise AssertionError(
        f"project preparation did not finish: items={items!r}, work={work!r}"
    )


def test_folder_open_prepares_once_and_renders_thumbnails_only_when_requested(
    tmp_path, monkeypatch
):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    _write_packed(roll / "first.tiff", (1.0, 0.55, 0.35))
    _write_packed(roll / "second.tiff", (0.65, 0.42, 0.28))

    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    prepare_calls = []
    warm_calls = []
    render_calls = []
    calls_lock = threading.Lock()
    original_prepare = state._prepare_capture_safely
    original_warm = state._warm_prepared_capture_safely
    original_render = app_module.render_edited_thumbnail

    def record_prepare(capture_id, generation=None):
        with calls_lock:
            prepare_calls.append(capture_id)
        return original_prepare(capture_id, generation)

    def record_warm(capture_id):
        with calls_lock:
            warm_calls.append(capture_id)
        return original_warm(capture_id)

    def record_render(*args, **kwargs):
        with calls_lock:
            render_calls.append(True)
        return original_render(*args, **kwargs)

    state._prepare_capture_safely = record_prepare
    state._warm_prepared_capture_safely = record_warm
    monkeypatch.setattr(app_module, "render_edited_thumbnail", record_render)

    try:
        # This matches the folder-open HTTP route. The route does not select a frame.
        state.open_project(roll, select_first=False, as_scan_folder=True, background=True)
        _wait_for_preparation(state, expected=2)

        items = sorted(state.library_items(), key=lambda item: item["name"])
        ids = [item["id"] for item in items]
        assert Counter(prepare_calls) == Counter({capture_id: 1 for capture_id in ids})
        assert warm_calls == []
        assert render_calls == []
        assert state.thumbnail_service.count == 0
        assert all(not state.captures[capture_id]["thumbnail_final"] for capture_id in ids)

        first = ids[0]
        second = ids[1]
        assert state.capture_edited_thumbnail(first)
        assert render_calls == [True]
        assert state.captures[first]["thumbnail_final"] is True
        assert state.captures[second]["thumbnail_final"] is False
        assert all(
            key.startswith(f"{first}:")
            for key in state.thumbnail_service.snapshot_keys()
        )

        # A repeat request uses the thumbnail cache. It does not render again.
        assert state.capture_edited_thumbnail(first)
        assert render_calls == [True]

        assert state.capture_edited_thumbnail(second)
        assert render_calls == [True, True]
        assert Counter(prepare_calls) == Counter({capture_id: 1 for capture_id in ids})
        assert warm_calls == []
    finally:
        state.close()


def test_new_scan_reuses_its_existing_preview_pyramid_for_thumbnail_and_edit(
    tmp_path, monkeypatch
):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    path = roll / "frame-01.tiff"
    _write_packed(path, (1.0, 0.55, 0.35))

    pyramid_calls = []
    original_build_pyramid = file_editor_module.build_pyramid

    def count_pyramid(*args, **kwargs):
        pyramid_calls.append(True)
        return original_build_pyramid(*args, **kwargs)

    monkeypatch.setattr(file_editor_module, "build_pyramid", count_pyramid)
    source = np.asarray(tifffile.imread(path))[..., :3]

    def unexpected_source_read(_self):
        raise AssertionError("the registered scan must reuse its prepared preview pyramid")

    monkeypatch.setattr(FileEditSession, "_read_source", unexpected_source_read)
    editor = FileEditSession(path, "negative", source=source)
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        capture_id = state.register_capture(
            path,
            image=path,
            frame=0,
            frame_rotation=3,
            scanner_result=True,
            prepared_editor=editor,
        )
        state.open_capture(capture_id)
        assert state.capture_edited_thumbnail(capture_id)

        context = state.editor_service.get_context(capture_id)
        assert context is not None
        assert context["editor"] is editor
        assert editor._full_source is None
        assert pyramid_calls == [True]
        item = state.captures[capture_id]
        store, key = state._prepared_store_for(item)
        assert store.load(key, path) is not None
    finally:
        state.close()
