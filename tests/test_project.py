from pathlib import Path
import hashlib
import json
import shutil
import threading
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import tifffile

from nkcolor.nikon import EditSettings
from nkcolor.packed_tiff import pack_capture_tiff
from nkcolor_webui.app import RawPreviewCache, State
from nkcolor_webui.file_editor import FileEditSession
from nkcolor_webui.project import Project, detect_process
from nkcolor_webui.services import StaleProjectError
from nkcolor_webui.work_queue import WorkPriority
from saved_records import saved_image_edit, saved_settings


def _write(path: Path, rgb) -> None:
    height, width = 48, 64
    yy, xx = np.indices((height, width), dtype=np.float32)
    texture = np.stack(
        (
            0.72 + 0.20 * xx / width,
            0.64 + 0.24 * yy / height,
            0.60 + 0.18 * (xx + yy) / (width + height),
        ),
        axis=-1,
    )
    image = np.rint(texture * np.asarray(rgb, dtype=np.float32).reshape(1, 1, 3) * 65535).astype(np.uint16)
    tifffile.imwrite(path, image, photometric="rgb", metadata=None)


def _write_packed(
    path: Path,
    rgb=(1.0, 0.55, 0.35),
    scanner_model="unverified scanner",
    meter_method="generic",
    placement=None,
    infrared=False,
) -> Path:
    capture = path.parent / f".{path.stem}-capture"
    capture.mkdir()
    scan = capture / "scan.tiff"
    _write(scan, rgb)
    hashes = {scan.name: hashlib.sha256(scan.read_bytes()).hexdigest()}
    infrared_name = None
    if infrared:
        infrared_path = capture / "infrared.tiff"
        tifffile.imwrite(
            infrared_path,
            np.full((48, 64), 12000, dtype=np.uint16),
            photometric="minisblack",
            metadata=None,
        )
        infrared_name = infrared_path.name
        hashes[infrared_name] = hashlib.sha256(infrared_path.read_bytes()).hexdigest()
    if placement is not None:
        placement_path = capture / "nkcolor-frame-placement.json"
        placement_path.write_text(json.dumps(placement))
        hashes[placement_path.name] = hashlib.sha256(placement_path.read_bytes()).hexdigest()
    (capture / "manifest.json").write_text(json.dumps({
        "format": "nkcolor-capture-v1",
        "scanner": {"model": scanner_model},
        "frame": {"number": 1},
        "scan": {
            "file": scan.name,
            "shape": [48, 64, 3],
            "stored_bits": 16,
            "native_bits": 14,
            "encoding": "full-range-u16",
            "exposures": {"red": 1, "green": 1, "blue": 1},
            **({"infrared_file": infrared_name} if infrared_name else {}),
        },
        "meter": {"method": meter_method},
        "sha256": hashes,
    }))
    pack_capture_tiff(capture, path)
    shutil.rmtree(capture)
    return path


def test_project_marks_a_verified_rgbi_packed_tiff_as_infrared_available(tmp_path):
    path = _write_packed(tmp_path / "rgbi.tiff", infrared=True)

    item = Project(tmp_path, data_root=tmp_path / "cache").discover()[0]

    assert item.image == path
    assert item.infrared_available is True


def test_project_marks_an_rgb_only_packed_tiff_as_infrared_unavailable(tmp_path):
    """A During scan capture stores RGB only, so edit-time dust removal is off.

    The open LS-8000 roll was scanned with `--clean`; its packed TIFF has no
    infrared plane and no `scan.infrared_channel`. The Edit dust control
    depends on that field alone.
    """
    path = _write_packed(tmp_path / "rgb.tiff", infrared=False)

    item = Project(tmp_path, data_root=tmp_path / "cache").discover()[0]

    assert item.image == path
    assert item.infrared_available is False


def test_client_precalibration_endpoints_send_reduced_16_bit_pixels_and_exact_tables(tmp_path, monkeypatch):
    # Pre-calibration is an experimental preference, off by default
    monkeypatch.setattr(State, "precalibration_enabled", lambda self: True)
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path, open_library_project=False)
    source = np.arange(4 * 6 * 3, dtype=np.uint16).reshape(4, 6, 3) * 257

    class FakeEditor:
        sources = {"display": source}
        full_source_shape = source.shape
        native_bits = 14
        native_max = 16383
        captured_exposures = np.asarray((100, 200, 300), dtype=np.float32)
        meter_exposures = np.asarray((110, 210, 310), dtype=np.float32)
        reference = np.asarray((0.1, 0.2, 0.3), dtype=np.float32)
        gamma = np.arange(65536, dtype=np.uint16)
        profile = SimpleNamespace(name="test-profile")

        def build_model(self, _settings):
            parameters = SimpleNamespace(final_exposures=(120, 220, 320))
            tables = np.tile(np.arange(16384, dtype=np.uint16), (3, 1))
            return parameters, None, tables

    capture_id = "client-test"
    state.captures[capture_id] = {
        "id": capture_id,
        "hidden": False,
        "nikon_available": True,
    }
    context = {
        "editor": FakeEditor(),
        "autocrop": SimpleNamespace(bounds=(0.0, 0.0, 1.0, 1.0)),
    }
    state._prepare_capture_context = lambda _capture_id, **_options: context
    state._prepared_density_bounds = lambda: np.asarray(
        ((-0.2, 1.2), (-0.3, 1.3), (-0.4, 1.4)), dtype=np.float32
    )
    try:
        body, source_metadata = state.client_precalibration_source(
            capture_id,
            {
                "quarter_turns": 1,
                "autocrop": False,
                "crop": [0, 0, 1, 1],
            },
        )
        restored = np.frombuffer(body, dtype="<u2").reshape(source_metadata["shape"])

        assert source_metadata["shape"] == [6, 4, 3]
        assert np.array_equal(restored, np.rot90(source, 1))
        assert source_metadata["native_bits"] == 14
        assert source_metadata["captured_exposures"] == [100.0, 200.0, 300.0]

        model, model_metadata = state.client_precalibration_model(
            capture_id,
            {
                "cms": False,
                "curves": {name: [[0, 0], [1, 1]] for name in ("red", "green", "blue")},
                "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            },
        )

        assert len(model) == 3 * 16384 * 2
        assert model_metadata["table_length"] == 16384
        assert model_metadata["selected_exposures"] == [120.0, 220.0, 320.0]
        assert model_metadata["density_bounds"] == [
            [-0.20000000298023224, 1.2000000476837158],
            [-0.30000001192092896, 1.2999999523162842],
            [-0.4000000059604645, 1.399999976158142],
        ]
    finally:
        state.close()


def test_client_precalibration_model_does_not_force_unprepared_project_work(tmp_path, monkeypatch):
    # Pre-calibration is an experimental preference, off by default
    monkeypatch.setattr(State, "precalibration_enabled", lambda self: True)
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path, open_library_project=False)

    class FakeEditor:
        native_bits = 14
        native_max = 16383
        meter_exposures = np.asarray((110, 210, 310), dtype=np.float32)
        reference = np.asarray((0.1, 0.2, 0.3), dtype=np.float32)
        gamma = np.arange(65536, dtype=np.uint16)

        def build_model(self, _settings):
            parameters = SimpleNamespace(final_exposures=(120, 220, 320))
            tables = np.tile(np.arange(16384, dtype=np.uint16), (3, 1))
            return parameters, None, tables

    capture_id = "one-ready-frame"
    bounds = [[-0.2, 1.2], [-0.3, 1.3], [-0.4, 1.4]]
    state.captures[capture_id] = {
        "id": capture_id,
        "hidden": False,
        "nikon_available": True,
        "density_bounds": bounds,
    }
    state._prepare_capture_context = lambda _capture_id, **_options: {"editor": FakeEditor()}
    state._prepared_density_bounds = lambda: None
    state.project_density_bounds = lambda: (_ for _ in ()).throw(
        AssertionError("client preview forced the complete project to prepare")
    )
    try:
        _body, metadata = state.client_precalibration_model(
            capture_id, {"cms": False}
        )
        assert np.allclose(metadata["density_bounds"], bounds)
    finally:
        state.close()


def test_the_same_frame_setup_is_built_once_per_roll_state(tmp_path, monkeypatch):
    """2026-11-21: one light click asked the server for 49 frame setups,
    1-1.7 s each on the Windows server; most were the same request."""
    monkeypatch.setattr(State, "precalibration_enabled", lambda self: True)
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path, open_library_project=False)
    builds = []

    class FakeEditor:
        native_bits = 14
        native_max = 16383
        meter_exposures = np.asarray((110, 210, 310), dtype=np.float32)
        reference = np.asarray((0.1, 0.2, 0.3), dtype=np.float32)
        gamma = np.arange(65536, dtype=np.uint16)

        def build_model(self, _settings):
            builds.append(1)
            parameters = SimpleNamespace(final_exposures=(120, 220, 320))
            return parameters, None, np.tile(np.arange(16384, dtype=np.uint16), (3, 1))

    editor = FakeEditor()
    state.captures["frame"] = {"id": "frame", "hidden": False, "nikon_available": True,
                               "density_bounds": [[-0.2, 1.2], [-0.3, 1.3], [-0.4, 1.4]]}
    state._prepare_capture_context = lambda _capture_id, **_options: {"editor": editor}
    state._prepared_density_bounds = lambda: None
    try:
        first = state.client_precalibration_model("frame", {"cms": False})
        again = state.client_precalibration_model("frame", {"cms": False})
        assert len(builds) == 1 and again == first
        state.client_precalibration_model("frame", {"cms": True})
        assert len(builds) == 2
        state.roll_negative_service.touch()
        state.client_precalibration_model("frame", {"cms": False})
        assert len(builds) == 3
    finally:
        state.close()


def test_the_browser_test_reference_fills_the_density_range_as_the_frame_setup_does(tmp_path, monkeypatch):
    """Defect, 2026-11-21: right after a restart the browser sent no density
    range. The server's frame setup filled in the roll's; the reference did
    not, so 80% of the tables differed and the browser test saved "server"
    for good."""
    monkeypatch.setattr(State, "precalibration_enabled", lambda self: True)
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path, open_library_project=False)
    seen = {}
    source = np.zeros((4, 6, 3), dtype=np.uint16)

    class FakeEditor:
        sources = {"display": source}
        full_source_shape = source.shape

        def precalibration_model(self, settings):
            seen["model"] = np.asarray(settings.density_bounds).tolist()
            return SimpleNamespace(rendered_tables=np.zeros((3, 4), dtype=np.uint16))

        def render_inversion_source(self, image, settings, recovery_bounds=None):
            seen["render"] = np.asarray(settings.density_bounds).tolist()
            return (np.zeros(image.shape, dtype=np.uint16),)

        def apply_cms_stage(self, image, settings):
            return image

    capture_id = "after-restart"
    state.captures[capture_id] = {"id": capture_id, "hidden": False, "nikon_available": True}
    state._prepare_capture_context = lambda _capture_id, **_options: {
        "editor": FakeEditor(), "autocrop": SimpleNamespace(bounds=(0.0, 0.0, 1.0, 1.0)),
    }
    roll = np.asarray(((-0.2, 1.2), (-0.3, 1.3), (-0.4, 1.4)), dtype=np.float32)
    state._prepared_density_bounds = lambda: roll
    try:
        state.client_precalibration_reference(
            capture_id, {"cms": False, "highlight_recovery": False},
            quality="display", apply_source_geometry=False,
        )
        assert np.allclose(seen["model"], roll)
        assert np.allclose(seen["render"], roll)
    finally:
        state.close()


def test_project_rejects_plain_tiffs_and_creates_no_roll_sidecar(tmp_path):
    scan = tmp_path / "negative.tiff"
    _write(scan, (1.0, 0.55, 0.35))
    project = Project(tmp_path)
    items = project.discover()
    assert items == []
    assert not (tmp_path / "metadata").exists()


def test_project_ignores_old_sidecar_captures(tmp_path):
    scan = tmp_path / "frame-01.tiff"
    _write(scan, (1.0, 0.55, 0.35))
    digest = hashlib.sha256(scan.read_bytes()).hexdigest()
    capture = tmp_path / "metadata" / "frame-01" / "nikon-metadata"
    capture.mkdir(parents=True)
    (capture / "manifest.json").write_text(json.dumps({
        "format": "nkcolor-capture-v2",
        "scanner": {"model": "LS-8000 ED"},
        "frame": {"number": 1},
        "scan": {"file": scan.name, "location": "project-root", "shape": [48, 64, 3]},
        "meter": {"method": "nikon-negative"},
        "sha256": {scan.name: digest},
    }))

    assert Project(tmp_path).discover() == []


def test_project_marks_a_generic_packed_tiff_as_incomplete(tmp_path):
    scan = _write_packed(tmp_path / "frame-01.tiff", scanner_model="LS-8000 ED")
    item = Project(tmp_path).discover()[0]

    assert item.capture == scan
    assert "generic meter" in item.warning


def test_project_opens_a_packed_tiff_as_complete_nikon_data(tmp_path):
    capture = tmp_path / "capture"
    meter = capture / "meter"
    meter.mkdir(parents=True)
    scan = capture / "scan.tiff"
    _write(scan, (1.0, 0.55, 0.35))
    _write(meter / "pass-01.tiff", (0.8, 0.6, 0.4))
    hashes = {
        "scan.tiff": hashlib.sha256(scan.read_bytes()).hexdigest(),
        "meter/pass-01.tiff": hashlib.sha256(
            (meter / "pass-01.tiff").read_bytes()
        ).hexdigest(),
    }
    (capture / "manifest.json").write_text(json.dumps({
        "format": "nkcolor-capture-v1",
        "scanner": {"driver": "nkscan", "model": "LS-8000 ED"},
        "frame": {"number": 1},
        "scan": {
            "file": "scan.tiff",
            "shape": [48, 64, 3],
            "stored_bits": 16,
            "native_bits": 14,
            "encoding": "full-range-u16",
            "exposures": {"red": 1, "green": 1, "blue": 1},
        },
        "meter": {
            "method": "nikon-negative",
            "startup_exposures": {"red": 1, "green": 1, "blue": 1},
            "passes": [{
                "number": 1,
                "native_bits": 14,
                "exposures": {"red": 1, "green": 1, "blue": 1},
                "file": "meter/pass-01.tiff",
            }],
            "orientation": "nkscan-sensor-rows",
            "nikon_analyzer_rect": [0, 0, 47, 63],
        },
        "evidence": ["meter/pass-01.tiff"],
        "sha256": hashes,
    }))
    roll = tmp_path / "packed-roll"
    roll.mkdir()
    packed = roll / "frame-01.tiff"
    pack_capture_tiff(capture, packed)

    item = Project(roll).discover()[0]

    assert item.warning is None
    assert item.capture == packed
    assert not (roll / "metadata").exists()


def test_project_reopens_a_packed_tiff_without_sidecars(tmp_path):
    scan = _write_packed(tmp_path / "scan.tiff")
    project = Project(tmp_path)

    first = project.discover()
    second = project.discover()

    assert first[0].capture == scan
    assert second[0].capture == scan
    assert not (tmp_path / "metadata").exists()


def test_old_sidecar_is_left_for_manual_migration(tmp_path):
    old = tmp_path / ".nkcolor"
    old.mkdir()

    Project(tmp_path)

    assert old.is_dir()
    assert not (tmp_path / "metadata").exists()


def test_project_cache_stays_outside_the_roll(tmp_path):
    roll = tmp_path / "roll"
    data = tmp_path / "app-data"
    roll.mkdir()
    project = Project(roll, data_root=data)

    assert project.sidecar.parent == data.resolve()
    assert not (roll / "metadata").exists()


def test_new_scan_names_are_simple_and_avoid_collisions(tmp_path):
    project = Project(tmp_path)
    first = project.next_scan_image("frame-01.tiff")
    first.write_bytes(b"first")
    second = project.next_scan_image("frame-01.tiff")

    assert first.name == "frame-01.tiff"
    assert second.name == "frame-01-2.tiff"
    assert project.capture_for(first) == first


def test_renaming_a_packed_tiff_keeps_it_usable(tmp_path):
    original = tmp_path / "frame-01.tiff"
    renamed = tmp_path / "beach.tiff"
    _write_packed(original)
    original.rename(renamed)

    item = Project(tmp_path).discover()[0]

    assert item.capture == renamed
    assert item.image == renamed
    assert not (tmp_path / "metadata").exists()


def test_project_refuses_to_replace_a_file_outside_the_open_folder(tmp_path):
    project = Project(tmp_path)
    outside = tmp_path.parent / "outside-scan.tiff"
    with np.testing.assert_raises(ValueError):
        project.capture_for(outside)


def test_process_detector_keeps_a_color_positive_positive(tmp_path):
    path = tmp_path / "positive.tif"
    image = np.zeros((48, 64, 3), dtype=np.uint16)
    image[..., 0] = np.linspace(4000, 50000, 64, dtype=np.uint16)
    image[..., 1] = np.linspace(50000, 5000, 48, dtype=np.uint16)[:, None]
    image[..., 2] = 30000
    tifffile.imwrite(path, image, photometric="rgb", metadata=None)
    assert detect_process(path) == "positive"


def test_file_editor_renders_negative_without_sidecar(tmp_path):
    path = tmp_path / "negative.tiff"
    _write(path, (1.0, 0.55, 0.35))
    editor = FileEditSession(path, "negative", draft_size=32, display_size=48)
    image, metadata = editor.render(EditSettings.from_mapping({"cms": False}), "draft")
    assert image.dtype == np.uint8
    assert image.shape[2] == 3
    assert metadata["cms"] is False


def test_image_edits_live_in_app_data_without_a_roll_sidecar(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    image = roll / "frame-01.tiff"
    _write_packed(image)
    first = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    first.open_project(roll, select_first=False)
    item = next(iter(first.captures.values()))
    edit_key = f"capture:{item['id']}"
    first.update_shared_ui_state({
        "author": "test",
        "state": {
            "schema": 10,
            "frame_edits": {
                edit_key: {
                    "highlight_recovery": True,
                    "analysis_rect": [0.1, 0.2, 0.8, 0.9],
                }
            },
            "geometry_drafts": {edit_key: {"quarter_turns": 1, "crop": [0.1, 0.2, 0.8, 0.9]}},
        },
    })
    first.close()

    database = Path(item["metadata"]).parent / "edits.sqlite3"
    assert saved_image_edit(item["metadata"])["edit"]["highlight_recovery"] is True
    assert data.resolve() in database.resolve().parents
    assert saved_settings(data) is not None
    assert not (roll / "metadata").exists()
    second = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    second.open_project(roll, select_first=False)
    assert second.shared_ui_state()["state"]["frame_edits"][edit_key]["highlight_recovery"] is True
    assert second.shared_ui_state()["state"]["frame_edits"][edit_key]["analysis_rect"] == [
        0.1,
        0.2,
        0.8,
        0.9,
    ]
    # Unapplied crop work is not saved: a refresh or a restart returns to the
    # applied crop (user direction, 2026-12-07).
    assert "geometry_drafts" not in second.shared_ui_state()["state"]
    assert "geometry_draft" not in saved_image_edit(item["metadata"])
    second.close()


def test_a_saved_unapplied_crop_from_an_older_build_is_not_restored(tmp_path):
    """User direction, 2026-12-07: "do not apply unapplied crop work on
    refresh. it should revert to what it was before". Builds before then
    saved unapplied crop work in each image's record."""
    from nkcolor_webui.app import image_edit_key

    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    _write_packed(roll / "frame-01.tiff")
    first = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    first.open_project(roll, select_first=False)
    item = next(iter(first.captures.values()))
    edit_key = f"capture:{item['id']}"
    first._project_repository(first.project).put(image_edit_key(item["id"]), {
        "format": "nkcolor-image-edits-v1",
        "edit": {"highlight_recovery": True},
        "geometry_draft": {"quarter_turns": 1, "crop": [0.1, 0.2, 0.8, 0.9]},
    })
    first.close()

    second = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    second.open_project(roll, select_first=False)
    state = second.shared_ui_state()["state"]
    second.close()

    assert state["frame_edits"][edit_key]["highlight_recovery"] is True
    assert "geometry_drafts" not in state


def _legacy_edit(data: Path, roll: Path, image: Path, content: bytes) -> Path:
    """Write a frame's edit the way builds before SQLite saved it."""
    folder = Project(roll, data_root=data / "project-cache").metadata_for(image) / "nkcolor"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "edits.json").write_bytes(content)
    return folder / "edits.json"


def test_saved_json_edits_move_to_sqlite_at_start_and_the_files_stay_as_they_were(tmp_path):
    """User direction, 2026-11-06: move all JSON at once, at start. The
    files stay untouched; an unreadable one is copied aside and skipped."""
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    first_image = _write_packed(roll / "frame-01.tiff")
    second_image = _write_packed(roll / "frame-02.tiff")
    legacy = json.dumps({"format": "nkcolor-image-edits-v1", "edit": {"highlight_recovery": True}}).encode()
    first = _legacy_edit(data, roll, first_image, legacy)
    damaged = b'{"format": "nkcolor-image-edits-v1", "edit": {"highlight_recov'
    second = _legacy_edit(data, roll, second_image, damaged)
    (data / "shared-settings.json").write_bytes(b"not json")

    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    state.open_project(roll, select_first=False)
    items = {Path(item["image"]).name: item for item in state.captures.values()}
    key = f"capture:{items['frame-01.tiff']['id']}"
    assert state.shared_ui_state()["state"]["frame_edits"][key]["highlight_recovery"] is True
    state.update_shared_ui_state({
        "author": "browser",
        "state": {"schema": 10, "frame_edits": {key: {"highlight_recovery": False}}},
    })
    history = state.edit_repository.history(f"image-edit:{items['frame-01.tiff']['id']}")
    state.close()

    assert first.read_bytes() == legacy and second.read_bytes() == damaged
    assert saved_image_edit(items["frame-01.tiff"]["metadata"])["edit"]["highlight_recovery"] is False
    assert [v["value"]["edit"]["highlight_recovery"] for v in history] == [False, True]
    assert history[-1]["author"] == "imported from edits.json"
    assert saved_image_edit(items["frame-02.tiff"]["metadata"]) is None
    assert [q.read_bytes() for q in second.parent.glob("edits.json.unreadable-*")] == [damaged]
    assert [q.read_bytes() for q in data.glob("shared-settings.json.unreadable-*")] == [b"not json"]


def test_restart_reopens_saved_working_folder_and_finds_its_scan(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    scan = _write_packed(roll / "frame-01.tiff")
    first = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    first.open_project(roll, select_first=False, as_scan_folder=True)
    first.close()

    restarted = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        assert restarted.reopen_saved_project(background=False) is True
        assert restarted.project is not None
        assert restarted.project.root == roll.resolve()
        assert [item["name"] for item in restarted.library_items()] == [scan.name]
    finally:
        restarted.close()


def test_project_tiff_does_not_reapply_scanner_placement_rotation(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    image = roll / "frame-01.tiff"
    data.mkdir()
    roll.mkdir()
    _write_packed(image, placement={"quarter_turns": 3, "adjustment": 0})
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    state.open_project(roll, select_first=False)

    assert state.library_items()[0]["frame_rotation"] is None
    state.close()


def test_new_scanner_result_saves_its_orientation_as_an_image_edit(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    image = roll / "frame-01.tiff"
    data.mkdir()
    roll.mkdir()
    _write_packed(image)
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    state.project = Project(roll, data_root=data / "project-cache")

    capture_id = state.register_capture(
        image,
        image=image,
        frame=0,
        frame_rotation=3,
        scanner_result=True,
    )

    saved = saved_image_edit(state.project.metadata_for(image))
    assert saved["edit"]["geometry"]["quarter_turns"] == 3
    assert state.shared_ui_state()["state"]["frame_edits"][f"capture:{capture_id}"]["geometry"]["quarter_turns"] == 3
    state.close()


def _scan_state(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    state.project = Project(roll, data_root=data / "project-cache")
    return state, roll


def _frame_edits(state):
    return state.shared_ui_state()["state"]["frame_edits"]


def test_a_turn_made_after_scan_was_pressed_reaches_the_scan(tmp_path):
    # User report 2026-11-01: a frame turned after Scan was pressed scanned
    # in the old orientation. The request said 3; the frame is now at 1.
    state, roll = _scan_state(tmp_path)
    image = roll / "frame-01.tiff"
    _write_packed(image)
    state.set_frame_orientation(1, 1)

    capture_id = state.register_capture(
        image, image=image, frame=0, frame_rotation=3, scanner_result=True
    )

    assert _frame_edits(state)[f"capture:{capture_id}"]["geometry"]["quarter_turns"] == 1
    assert state.library_items()[0]["frame_rotation"] == 1
    saved = saved_image_edit(state.project.metadata_for(image))
    assert saved["edit"]["geometry"]["quarter_turns"] == 1
    state.close()


def test_a_turn_after_the_scan_landed_reaches_the_scan(tmp_path):
    # The page may turn the frame before it has heard of the new scan.
    state, roll = _scan_state(tmp_path)
    image = roll / "frame-01.tiff"
    _write_packed(image)
    capture_id = state.register_capture(
        image, image=image, frame=0, frame_rotation=3, scanner_result=True
    )

    state.set_frame_orientation(1, 2)

    edits = _frame_edits(state)
    assert edits[f"capture:{capture_id}"]["geometry"]["quarter_turns"] == 2
    assert edits["pending-frame:1"]["geometry"]["quarter_turns"] == 2
    assert state.library_items()[0]["frame_rotation"] == 2
    assert state.frame_orientation(1, 0) == 2
    state.close()


def test_a_scan_takes_its_preview_edit_and_the_frame_orientation(tmp_path):
    state, roll = _scan_state(tmp_path)
    preview = tmp_path / "preview.tiff"
    image = roll / "frame-01.tiff"
    _write_packed(preview)
    _write_packed(image)
    preview_id = state.register_capture(preview, image=preview, frame=0, preview=True)
    saved = state.shared_state_service.snapshot().to_mapping()["state"]
    saved.setdefault("frame_edits", {})[f"capture:{preview_id}"] = {
        "geometry": {"quarter_turns": 3, "crop": [0.1, 0.1, 0.9, 0.9], "crop_modified": True},
        "output": {"brightness": 0.31},
    }
    state.shared_state_service.replace(saved, author="test", sanitize=False)
    state.set_frame_orientation(1, 1)

    capture_id = state.register_capture(
        image, image=image, frame=0, frame_rotation=3, scanner_result=True
    )

    geometry = _frame_edits(state)[f"capture:{capture_id}"]["geometry"]
    assert geometry["quarter_turns"] == 1
    assert geometry["crop"] == [0.1, 0.1, 0.9, 0.9]
    assert geometry["crop_modified"] is True
    assert _frame_edits(state)[f"capture:{capture_id}"]["output"]["brightness"] == 0.31
    state.close()


def test_a_frame_without_a_turn_keeps_the_requested_orientation(tmp_path):
    state, roll = _scan_state(tmp_path)
    image = roll / "frame-01.tiff"
    _write_packed(image)
    assert state.frame_orientation(1, 3) == 3

    capture_id = state.register_capture(
        image, image=image, frame=0, frame_rotation=3, scanner_result=True
    )

    assert _frame_edits(state)[f"capture:{capture_id}"]["geometry"]["quarter_turns"] == 3
    state.close()


def _set_default_highlight_recovery(state, value):
    saved = state.shared_state_service.snapshot().to_mapping()["state"]
    saved["preferences"] = {**saved.get("preferences", {}), "defaults": {"highlightRecovery": value}}
    state.shared_state_service.replace(saved, author="test", sanitize=False)


def test_every_new_scan_takes_the_default_highlight_recovery(tmp_path):
    """User request, 2026-11-02: the Defaults preference reaches every scan."""
    state, roll = _scan_state(tmp_path)
    first, second, loose = roll / "frame-01.tiff", roll / "frame-02.tiff", roll / "loose.tiff"
    for image in (first, second):
        _write_packed(image)
    # A plain TIFF has no frame number.
    tifffile.imwrite(loose, np.zeros((8, 8, 3), dtype=np.uint16), photometric="rgb")

    off_id = state.register_capture(first, image=first, frame=0, scanner_result=True)
    _set_default_highlight_recovery(state, True)
    on_id = state.register_capture(second, image=second, frame=1, scanner_result=True)
    loose_id = state.register_capture(loose, image=loose, scanner_result=True)

    edits = _frame_edits(state)
    assert edits[f"capture:{off_id}"]["highlight_recovery"] is False
    assert edits[f"capture:{on_id}"]["highlight_recovery"] is True
    assert edits[f"capture:{loose_id}"]["highlight_recovery"] is True
    state.close()


def test_a_scan_keeps_the_highlight_recovery_its_preview_had(tmp_path):
    state, roll = _scan_state(tmp_path)
    preview = tmp_path / "preview.tiff"
    image = roll / "frame-01.tiff"
    _write_packed(preview)
    _write_packed(image)
    _set_default_highlight_recovery(state, True)
    preview_id = state.register_capture(preview, image=preview, frame=0, preview=True)
    assert _frame_edits(state)[f"capture:{preview_id}"]["highlight_recovery"] is True
    saved = state.shared_state_service.snapshot().to_mapping()["state"]
    saved["frame_edits"][f"capture:{preview_id}"]["highlight_recovery"] = False
    state.shared_state_service.replace(saved, author="test", sanitize=False)

    capture_id = state.register_capture(image, image=image, frame=0, scanner_result=True)

    assert _frame_edits(state)[f"capture:{capture_id}"]["highlight_recovery"] is False
    state.close()


def test_raw_preview_keeps_the_scanner_tone_direction():
    source = np.zeros((64, 96, 3), dtype=np.uint16)
    source[:, :32] = 4000
    source[:, 32:64] = 28000
    source[:, 64:] = 58000
    cache = RawPreviewCache(type("Editor", (), {"sources": {"editor": source}})())

    decoded = cv2.imdecode(np.frombuffer(cache.get(), dtype=np.uint8), cv2.IMREAD_COLOR)
    rgb = cv2.cvtColor(decoded, cv2.COLOR_BGR2RGB)

    assert float(rgb[:, :32].mean()) < float(rgb[:, 32:64].mean())
    assert float(rgb[:, 32:64].mean()) < float(rgb[:, 64:].mean())


def test_a_slow_raw_negative_logs_each_step(tmp_path, monkeypatch, caplog):
    """2026-11-23: the Raw negative took 40-48 s on the Windows server and
    0.09 s on the Mac. A slow load logs each step's time."""
    import logging
    import tifffile
    from nkcolor_webui import app as app_module
    path = tmp_path / "scan.tiff"
    tifffile.imwrite(path, np.full((64, 96, 3), 30000, dtype=np.uint16))
    source = np.full((32, 48, 3), 30000, dtype=np.uint16)
    cache = RawPreviewCache(type("Editor", (), {"sources": {"editor": source}})(), path)
    monkeypatch.setattr(app_module, "RAW_NEGATIVE_SLOW_MS", 0.0)
    with caplog.at_level(logging.INFO, logger="nkcolor.webui"):
        assert cache.get()[:2] == b"\xff\xd8"
    line = next(r.getMessage() for r in caplog.records if "NKCOLOR_RAW_NEGATIVE" in r.getMessage())
    fields = json.loads(line.split(" ", 1)[1])
    for name in ("total_ms", "key_ms", "saved_path_ms", "editor_shape_ms", "read_ms", "resize_ms", "encode_ms"):
        assert name in fields
    assert fields["memmap"] == 1.0 and fields["kept"] == 0.0


def test_the_raw_negative_uses_the_kept_scan_and_reads_no_file(tmp_path, monkeypatch):
    """User report, 2026-11-23: "47 seconds is insane". When the frame's
    full read kept the stored scan at the editor size, the Raw negative uses
    it and does not open the scan file."""
    import tifffile
    from nkcolor_webui import app as app_module
    path = tmp_path / "scan.tiff"
    tifffile.imwrite(path, np.full((64, 96, 3), 1000, dtype=np.uint16))
    kept = np.zeros((32, 48, 3), dtype=np.uint16)
    kept[:, 24:] = 60000

    class Editor:
        sources = {"editor": np.full((32, 48, 3), 30000, dtype=np.uint16)}

        def editor_shape(self):
            return (32, 48, 3)

        def raw_preview(self):
            return kept

    def no_read(*_args, **_kwargs):
        raise AssertionError("the scan file was read")

    monkeypatch.setattr(app_module.tifffile, "memmap", no_read)
    monkeypatch.setattr(app_module.tifffile, "imread", no_read)
    decoded = cv2.imdecode(np.frombuffer(RawPreviewCache(Editor(), path).get(), np.uint8), cv2.IMREAD_GRAYSCALE)
    assert decoded[:, :20].mean() < 30 and decoded[:, 28:].mean() > 200


def test_density_histogram_keeps_the_shared_folder_scale(tmp_path):
    path = tmp_path / "negative.tiff"
    _write(path, (1.0, 0.55, 0.35))
    editor = FileEditSession(path, "negative", draft_size=32, display_size=48)
    own = editor.absolute_density_bounds()
    wider = own.copy()
    wider[:, 0] -= 1.0
    wider[:, 1] += 1.0

    histogram = editor.histograms(bins=64, density_bounds=wider)

    assert np.allclose(histogram["bounds"], wider)
    assert histogram["red"][0] == 0
    assert histogram["red"][-1] == 0


def test_density_probe_uses_the_same_shared_axis_as_the_histogram(tmp_path):
    path = tmp_path / "negative.tiff"
    _write(path, (1.0, 0.55, 0.35))
    editor = FileEditSession(path, "negative", draft_size=32, display_size=48)
    bounds = editor.absolute_density_bounds()
    position = editor.density_at(0.5, 0.5, bounds)

    assert len(position) == 3
    assert all(np.isfinite(position))
    assert all(-0.05 <= value <= 1.05 for value in position)


def test_project_pixel_probe_returns_the_open_capture_density(tmp_path):
    path = tmp_path / "negative.tiff"
    _write_packed(path)
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    item = state.library_items()[0]
    state.open_capture(item["id"])
    bounds = state.project_density_bounds()

    result = state.current_pixel_probe({
        "point": [0.5, 0.5],
        "geometry": {
            "quarter_turns": 0,
            "autocrop": False,
            "crop_modified": False,
            "crop": [0, 0, 1, 1],
        },
        "density_bounds": bounds.tolist(),
    })

    assert result["capture_id"] == item["id"]
    assert len(result["density"]) == 3


def test_project_density_bounds_cover_every_loaded_negative(tmp_path):
    first = tmp_path / "first.tiff"
    second = tmp_path / "second.tiff"
    _write_packed(first, (1.0, 0.55, 0.35))
    _write_packed(second, (0.65, 0.42, 0.28))
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if all(item.get("density_bounds") is not None for item in state.captures.values()):
            break
        time.sleep(0.01)
    items = list(state.captures.values())
    first_bounds = np.asarray(items[0]["density_bounds"], dtype=np.float32)
    second_bounds = np.asarray(items[1]["density_bounds"], dtype=np.float32)

    bounds = state.project_density_bounds()

    assert np.allclose(bounds[:, 0], np.minimum(first_bounds[:, 0], second_bounds[:, 0]))
    assert np.allclose(bounds[:, 1], np.maximum(first_bounds[:, 1], second_bounds[:, 1]))


def test_density_histogram_height_preserves_measured_bin_ratios(tmp_path):
    path = tmp_path / "negative.tiff"
    _write(path, (1.0, 0.55, 0.35))
    editor = FileEditSession(path, "negative", draft_size=32, display_size=48)
    bounds = editor.absolute_density_bounds()
    histogram = editor.histograms(bins=64, density_bounds=bounds)
    source = editor.sources["display"].astype(np.float32) / 65535
    density = -np.log10(np.clip(source, 1 / ((1 << editor.layout.effective_bits) - 1), None))
    density -= editor._density_reference.reshape(1, 1, 3)
    counts, _ = np.histogram(density[..., 0], bins=64, range=tuple(bounds[0]))

    assert np.allclose(histogram["red"], counts / counts.max())


def test_pixel_only_precalibration_axis_removes_scan_channel_balance(tmp_path):
    path = tmp_path / "balanced-by-scanner.tiff"
    ramp = np.linspace(3000, 30000, 96 * 64, dtype=np.uint16).reshape(64, 96)
    source = np.stack((ramp, ramp // 2, ramp // 4), axis=-1)
    tifffile.imwrite(path, source, photometric="rgb", metadata=None)
    editor = FileEditSession(path, "negative", draft_size=64, display_size=96, editor_size=96)

    bounds = editor.absolute_density_bounds()
    probes = editor.density_at(0.5, 0.5, bounds)

    assert np.allclose(bounds[0], bounds[1])
    assert np.allclose(bounds[1], bounds[2])
    assert np.allclose(probes, [probes[0]] * 3, atol=3e-3)


def test_density_bounds_and_histogram_exclude_pixels_outside_detected_crop(tmp_path):
    path = tmp_path / "bordered-negative.tiff"
    image = np.full((100, 100, 3), 32000, dtype=np.uint16)
    image[:10] = 1
    image[-10:] = 1
    image[:, :10] = 1
    image[:, -10:] = 1
    tifffile.imwrite(path, image, photometric="rgb", metadata=None)
    editor = FileEditSession(path, "negative", draft_size=100, display_size=100, editor_size=100)
    crop = (0.1, 0.1, 0.9, 0.9)

    full = editor.absolute_density_bounds()
    content = editor.density_bounds_for_crop(crop)
    histogram = editor.histograms(bins=32, density_bounds=content, crop_bounds=crop)

    assert np.all(full[:, 1] > content[:, 1] + 1)
    assert np.allclose(content[:, 0], content[:, 1], atol=2e-6)
    assert max(histogram["red"]) == 1
    assert sum(value > 0 for value in histogram["red"]) == 1


def test_pixel_only_density_bounds_recalculate_after_each_crop_change(tmp_path):
    path = tmp_path / "split-negative.tiff"
    image = np.empty((80, 100, 3), dtype=np.uint16)
    image[:, :50] = 8000
    image[:, 50:] = 40000
    tifffile.imwrite(path, image, photometric="rgb", metadata=None)
    editor = FileEditSession(path, "negative", draft_size=100, display_size=100)

    dense = editor.density_bounds_for_crop((0.0, 0.0, 0.5, 1.0))
    thin = editor.density_bounds_for_crop((0.5, 0.0, 1.0, 1.0))

    assert np.all(dense > thin)


def test_density_histogram_uses_current_frame_on_shared_folder_axis(tmp_path, monkeypatch):
    # Pre-calibration is an experimental preference, off by default
    monkeypatch.setattr(State, "precalibration_enabled", lambda self: True)
    first = tmp_path / "first.tiff"
    second = tmp_path / "second.tiff"
    _write_packed(first, (1.0, 0.55, 0.35))
    _write_packed(second, (0.65, 0.42, 0.28))
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    items = state.library_items()

    state.open_capture(items[0]["id"])
    first_histogram = state.current_histograms()
    state.open_capture(items[1]["id"])
    second_histogram = state.current_histograms()

    assert first_histogram["capture_id"] == items[0]["id"]
    assert second_histogram["capture_id"] == items[1]["id"]
    assert np.allclose(first_histogram["bounds"], second_histogram["bounds"])
    assert first_histogram["red"] != second_histogram["red"]


def test_background_preparation_reuses_an_open_editor(tmp_path):
    first = tmp_path / "first.tiff"
    second = tmp_path / "second.tiff"
    _write_packed(first, (1.0, 0.55, 0.35))
    _write_packed(second, (0.65, 0.42, 0.28))
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if all(item["prepared"] for item in state.library_items()):
            break
        time.sleep(0.01)

    items = state.library_items()
    assert all(item["prepared"] for item in items)
    state.open_capture(items[0]["id"])
    first_editor = state.editor
    state.open_capture(items[1]["id"])
    state.open_capture(items[0]["id"])

    assert state.editor is first_editor
    state.close()


def test_background_preparation_leaves_thumbnail_render_on_demand(tmp_path):
    first = tmp_path / "first.tiff"
    second = tmp_path / "second.tiff"
    _write_packed(first, (1.0, 0.55, 0.35))
    _write_packed(second, (0.65, 0.42, 0.28))
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if all(item["cache_ready"] for item in state.library_items()):
            break
        time.sleep(0.01)

    items = state.library_items()
    assert all(item["cache_ready"] for item in items)
    assert not any(state.captures[item["id"]]["thumbnail_final"] for item in items)
    assert state.thumbnail_service.count == 0

    requested = items[0]["id"]
    assert state.capture_edited_thumbnail(requested)
    assert state.captures[requested]["thumbnail_final"] is True
    assert state.thumbnail_service.count == 1
    state.close()


def test_background_preparation_publishes_each_thumbnail_before_the_last_image(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    _write_packed(roll / "first.tiff", (1.0, 0.55, 0.35))
    _write_packed(roll / "second.tiff", (0.65, 0.42, 0.28))
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    original = state._prepare_capture_context
    release_last = threading.Event()
    last_started = threading.Event()

    def delayed_prepare(capture_id, generation=None, **_options):
        if state.captures[capture_id]["name"] == "second.tiff":
            last_started.set()
            release_last.wait(timeout=5)
        return original(capture_id, generation)

    state._prepare_capture_context = delayed_prepare
    try:
        state.open_project(roll, select_first=False)
        deadline = time.monotonic() + 5
        first = None
        while time.monotonic() < deadline:
            items = {item["name"]: item for item in state.library_items()}
            first = items["first.tiff"]
            if last_started.is_set() and first["cache_ready"]:
                break
            time.sleep(0.01)

        assert last_started.is_set()
        assert first is not None and first["cache_ready"] is True
        assert first["thumbnail_version"] >= 0
        assert items["second.tiff"]["cache_ready"] is False
    finally:
        release_last.set()
        state.close()


def test_background_project_open_publishes_names_before_pixel_discovery(tmp_path, monkeypatch):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    _write_packed(roll / "first.tiff", (1.0, 0.55, 0.35))
    _write_packed(roll / "second.tiff", (0.65, 0.42, 0.28))
    started = threading.Event()
    release = threading.Event()
    original = Project.discover

    def delayed_discover(project, on_item=None, **options):
        started.set()
        release.wait(timeout=5)
        return original(project, on_item=on_item, **options)

    monkeypatch.setattr(Project, "discover", delayed_discover)
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        state.open_project(roll, select_first=False, background=True)
        assert [item["name"] for item in state.library_items()] == ["first.tiff", "second.tiff"]
        assert all(item["process"] == "pending" for item in state.library_items())
        assert started.wait(timeout=1)
    finally:
        release.set()
        state.close()


def test_background_integrity_check_does_not_block_edit_open_and_surfaces_failure(
    tmp_path, monkeypatch
):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    _write_packed(roll / "damaged.tiff", (1.0, 0.55, 0.35))
    verification_started = threading.Event()
    release_verification = threading.Event()

    def delayed_failure(_project, _image):
        verification_started.set()
        release_verification.wait(timeout=5)
        raise ValueError("test pixel hash mismatch")

    monkeypatch.setattr(Project, "verify_item", delayed_failure)
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        state.open_project(roll, select_first=True, background=True)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if state.active_capture_id is not None and verification_started.is_set():
                break
            time.sleep(0.01)

        item = state.library_items()[0]
        assert verification_started.is_set()
        assert state.active_capture_id == item["id"]
        assert state.editor is not None
        assert item["process"] == "negative"

        release_verification.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            item = state.library_items()[0]
            if item["process"] == "unreadable":
                break
            time.sleep(0.01)

        assert item["process"] == "unreadable"
        assert "test pixel hash mismatch" in item["warning"]
        assert state.active_capture_id is None
        assert state.editor is None
        failures = state.work_queue.snapshot()["failed"]
        assert any(
            failure["category"] == "image-integrity"
            and "test pixel hash mismatch" in failure["error"]
            for failure in failures
        )
    finally:
        release_verification.set()
        state.close()


def test_background_integrity_checks_run_one_at_a_time_at_low_priority(
    tmp_path, monkeypatch
):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    _write_packed(roll / "first.tiff", (1.0, 0.55, 0.35))
    _write_packed(roll / "second.tiff", (0.65, 0.42, 0.28))
    release = threading.Event()
    first_started = threading.Event()
    calls = []
    active = 0
    maximum_active = 0
    lock = threading.Lock()

    def blocked_verification(_project, image):
        nonlocal active, maximum_active
        with lock:
            calls.append(Path(image).name)
            active += 1
            maximum_active = max(maximum_active, active)
            first_started.set()
        release.wait(timeout=5)
        with lock:
            active -= 1

    monkeypatch.setattr(Project, "verify_item", blocked_verification)
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        state.open_project(roll, select_first=False, background=True)
        assert first_started.wait(timeout=5)
        time.sleep(0.05)
        status = state.work_queue.snapshot()

        assert len(calls) == 1
        assert maximum_active == 1
        integrity = [
            item for item in status["active"] if item["category"] == "image-integrity"
        ]
        assert len(integrity) == 1
        assert integrity[0]["priority"] == int(WorkPriority.INTEGRITY)
        assert WorkPriority.INTEGRITY > WorkPriority.BACKGROUND

        release.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and len(calls) < 2:
            time.sleep(0.01)
        assert len(calls) == 2
        assert maximum_active == 1
    finally:
        release.set()
        state.close()


def test_project_replacement_rejects_an_old_open_capture_commit(tmp_path):
    data = tmp_path / "app-data"
    first_roll = tmp_path / "first-roll"
    second_roll = tmp_path / "second-roll"
    data.mkdir()
    first_roll.mkdir()
    second_roll.mkdir()
    _write_packed(first_roll / "first.tiff")
    _write_packed(second_roll / "second.tiff")
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    state.open_project(first_roll, select_first=False)
    first_id = state.library_items()[0]["id"]
    original = state._prepare_capture_context
    started = threading.Event()
    release = threading.Event()
    failures = []

    def blocked_prepare(capture_id, generation=None, **_options):
        started.set()
        release.wait(timeout=5)
        return original(capture_id, generation)

    state._prepare_capture_context = blocked_prepare

    def open_old_capture():
        try:
            state.open_capture(first_id)
        except Exception as error:
            failures.append(error)

    worker = threading.Thread(target=open_old_capture)
    worker.start()
    try:
        assert started.wait(timeout=2)
        state.open_project(second_roll, select_first=False)
        release.set()
        worker.join(timeout=5)

        assert not worker.is_alive()
        assert failures
        assert isinstance(failures[0], StaleProjectError)
        assert state.active_capture_id is None
        assert [item["name"] for item in state.library_items()] == ["second.tiff"]
        assert state.editor is None
    finally:
        release.set()
        worker.join(timeout=5)
        state.close()


def test_background_prepare_failure_does_not_leave_a_stuck_preparing_item(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    _write_packed(roll / "broken-after-discovery.tiff", (1.0, 0.55, 0.35))
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)

    def fail_prepare(_capture_id, _generation=None, **_options):
        raise RuntimeError("test preparation failure")

    state._prepare_capture_context = fail_prepare
    try:
        state.open_project(roll, select_first=False, background=True)
        deadline = time.monotonic() + 5
        item = None
        while time.monotonic() < deadline:
            item = state.library_items()[0]
            work = state.work_queue.snapshot()
            if item["process"] == "unreadable" and not work["active"] and not work["queued"]:
                break
            time.sleep(0.01)

        assert item is not None
        assert item["process"] == "unreadable"
        assert item["cache_ready"] is False
        assert "test preparation failure" in item["warning"]
    finally:
        state.close()


def test_thumbnail_cache_failure_keeps_the_packed_image_openable(tmp_path):
    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    _write_packed(roll / "cache-failure.tiff", (1.0, 0.55, 0.35))
    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    original_prepare = state._prepare_capture_context

    def fail_warm(_capture_id, _generation=None):
        raise RuntimeError("test thumbnail failure")

    state._warm_prepared_capture = fail_warm
    try:
        state.open_project(roll, select_first=False, background=True)
        deadline = time.monotonic() + 5
        item = None
        while time.monotonic() < deadline:
            item = state.library_items()[0]
            if item["cache_ready"]:
                break
            time.sleep(0.01)

        with pytest.raises(RuntimeError, match="test thumbnail failure"):
            state._warm_prepared_capture_safely(item["id"])
        item = state.library_items()[0]

        assert item is not None
        assert item["process"] == "negative"
        assert item["prepared"] is True
        assert item["cache_ready"] is True
        assert "test thumbnail failure" in item["cache_error"]
        original_prepare(item["id"])
    finally:
        state.close()


def test_edited_thumbnail_uses_saved_frame_rotation(tmp_path):
    path = tmp_path / "negative.tiff"
    _write_packed(path)
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    item = state.library_items()[0]
    state.captures[item["id"]]["frame"] = 0
    key = f"capture:{item['id']}"
    base = {
        "schema": 6,
        "edit": {
            "curves": {name: [[0, 0], [1, 1]] for name in ("red", "green", "blue")},
            "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        },
        "frame_edits": {
            key: {
                "cms": False,
                "geometry": {
                    "quarter_turns": 0,
                    "autocrop": False,
                    "crop": [0, 0, 1, 1],
                },
            },
        },
    }
    state.update_shared_ui_state({"author": "test", "state": base})
    first = cv2.imdecode(np.frombuffer(state.capture_edited_thumbnail(item["id"]), np.uint8), cv2.IMREAD_COLOR)

    base["frame_edits"][key]["geometry"]["quarter_turns"] = 1
    state.update_shared_ui_state({"author": "test", "state": base})
    second = cv2.imdecode(np.frombuffer(state.capture_edited_thumbnail(item["id"]), np.uint8), cv2.IMREAD_COLOR)

    assert first.shape[:2] == (48, 64)
    assert second.shape[:2] == (64, 48)


def test_unedited_project_tiff_keeps_its_stored_orientation(tmp_path):
    path = tmp_path / "negative.tiff"
    _write_packed(path)
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    item = state.library_items()[0]

    thumbnail = cv2.imdecode(
        np.frombuffer(state.capture_edited_thumbnail(item["id"]), np.uint8),
        cv2.IMREAD_COLOR,
    )

    assert thumbnail.shape[1] > thumbnail.shape[0]
    state.close()


def test_edited_thumbnail_uses_saved_crop(tmp_path, monkeypatch):
    # Pre-calibration is an experimental preference, off by default
    monkeypatch.setattr(State, "precalibration_enabled", lambda self: True)
    path = tmp_path / "negative.tiff"
    _write_packed(path)
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    item = state.library_items()[0]
    key = f"capture:{item['id']}"
    saved = {
        "schema": 7,
        "edit": {
            "curves": {name: [[0, 0], [1, 1]] for name in ("red", "green", "blue")},
            "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        },
        "frame_edits": {
            key: {
                "cms": False,
                "geometry": {
                    "quarter_turns": 0,
                    "autocrop": False,
                    "crop_modified": True,
                    "crop": [0, 0, 0.5, 1],
                },
            },
        },
    }
    state.update_shared_ui_state({"author": "test", "state": saved})
    left_bounds = np.asarray(state.captures[item["id"]]["density_bounds"])

    cropped = cv2.imdecode(
        np.frombuffer(state.capture_edited_thumbnail(item["id"]), np.uint8),
        cv2.IMREAD_COLOR,
    )

    saved["frame_edits"][key]["geometry"]["crop"] = [0.5, 0, 1, 1]
    state.update_shared_ui_state({"author": "test", "state": saved})
    right_bounds = np.asarray(state.captures[item["id"]]["density_bounds"])

    assert cropped.shape[:2] == (48, 32)
    assert np.any(np.abs(left_bounds - right_bounds) > 1e-5)
    state.close()


def test_batch_crop_replaces_every_previously_cached_thumbnail(tmp_path):
    _write_packed(tmp_path / "first.tiff")
    _write_packed(tmp_path / "second.tiff", rgb=(0.8, 0.7, 0.4))
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    items = state.library_items()

    before = [
        cv2.imdecode(
            np.frombuffer(state.capture_edited_thumbnail(item["id"]), np.uint8),
            cv2.IMREAD_COLOR,
        )
        for item in items
    ]
    identity = {name: [[0, 0], [1, 1]] for name in ("red", "green", "blue")}
    saved = {
        "schema": 7,
        "edit": {"curves": identity, "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]},
        "frame_edits": {
            f"capture:{items[0]['id']}": {
                "cms": False,
                "geometry": {
                    "autocrop": False,
                    "crop_modified": True,
                    "crop": [0, 0, 0.5, 1],
                },
            },
            f"capture:{items[1]['id']}": {
                "cms": False,
                "geometry": {
                    "autocrop": False,
                    "crop_modified": True,
                    "crop": [0, 0, 1, 0.5],
                },
            },
        },
    }

    state.update_shared_ui_state({"author": "test", "state": saved})
    after = [
        cv2.imdecode(
            np.frombuffer(state.capture_edited_thumbnail(item["id"]), np.uint8),
            cv2.IMREAD_COLOR,
        )
        for item in items
    ]

    assert [image.shape[:2] for image in before] == [(43, 58), (43, 58)]
    assert [image.shape[:2] for image in after] == [(48, 32), (24, 64)]
    state.close()


def test_export_logs_correlated_render_and_writer_stage_times(tmp_path, caplog):
    _write_packed(tmp_path / "negative.tiff")
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    try:
        item = state.library_items()[0]
        with caplog.at_level("INFO", logger="nkcolor.webui"):
            result = state.export_images(
                {
                    "items": [
                        {
                            "id": item["id"],
                            "edit": {
                                "cms": False,
                                "geometry": {
                                    "autocrop": False,
                                    "crop_modified": True,
                                    "crop": [0, 0, 1, 1],
                                },
                            },
                        }
                    ],
                    "folder": str(tmp_path / "exports"),
                    "format": "png",
                    "bit_depth": 16,
                }
            )

        records = []
        for record in caplog.records:
            message = record.getMessage()
            if message.startswith("NKCOLOR_EXPORT_PROFILE "):
                records.append(json.loads(message.split(" ", 1)[1]))
        item_record = next(record for record in records if record["stage"] == "item")
        batch_record = next(record for record in records if record["stage"] == "batch")
        timings = item_record["timings_ms"]

        assert item_record["export_id"] == batch_record["export_id"]
        assert item_record["capture_id"] == item["id"]
        assert set(timings) >= {
            "editor_open",
            "crop_analysis",
            "base_inversion",
            "output_apply",
            "geometry",
            "writer_encode",
            "writer_disk_write",
            "total",
        }
        assert Path(result["files"][0]["path"]).is_file()
    finally:
        state.close()


def test_only_a_slow_request_is_logged(monkeypatch, caplog):
    import nkcolor_webui.app as application

    now = [100.0]
    monkeypatch.setattr(application.time, "perf_counter", lambda: now[0])
    with caplog.at_level("INFO", logger="nkcolor.webui"):
        now[0] = 100.2
        assert application.log_slow_request("GET", "/api/fast", 100.0, 200) is None
        now[0] = 101.5
        line = application.log_slow_request("GET", "/api/precalibration/test-chart/image.jpg", 100.0, 200)
    assert "NKCOLOR_SLOW_REQUEST" in line
    assert '"path":"/api/precalibration/test-chart/image.jpg"' in line
    assert '"elapsed_ms":1500.0' in line
    assert "/api/fast" not in caplog.text


def test_a_slow_send_alone_is_not_logged(monkeypatch, caplog):
    """User report, 2026-11-08: "log is spamming /api/ui-state stage:"done"".
    The 60 KB shared state poll took longer than the limit to send over
    Wi-Fi; only the server's own work counts."""
    import nkcolor_webui.app as application

    now = [100.0]
    monkeypatch.setattr(application.time, "perf_counter", lambda: now[0])
    with caplog.at_level("INFO", logger="nkcolor.webui"):
        now[0] = 101.5
        assert application.log_slow_request("GET", "/api/ui-state", 100.0, 200, replied=100.05) is None
        line = application.log_slow_request("GET", "/api/ui-state", 100.0, 200, replied=100.9)
    assert '"elapsed_ms":900.0' in line and '"send_ms":600.0' in line


def test_the_raw_negative_is_saved_and_read_back_without_the_scan(tmp_path, monkeypatch):
    """2026-11-21: the Windows server took 55.8 s for one raw negative,
    waiting for a worker; the next open of the frame now reads it from disk."""
    from nkcolor_webui import app as app_module

    scan = tmp_path / "scan.tiff"
    pixels = (np.arange(40 * 30 * 3, dtype=np.uint32).reshape(40, 30, 3) * 37 % 65535).astype(np.uint16)
    tifffile.imwrite(scan, pixels)
    editor = SimpleNamespace(sources={"editor": np.zeros((20, 15, 3), dtype=np.uint16)})
    monkeypatch.setattr(app_module, "_source_key", lambda editor, quality: ("raw", id(editor)))
    first = app_module.RawPreviewCache(editor, scan, tmp_path / "meta").get()
    assert len(list((tmp_path / "meta").glob("raw-negative-*.jpg"))) == 1
    reads = []
    monkeypatch.setattr(app_module.tifffile, "memmap", lambda *a, **k: reads.append(1))
    again = app_module.RawPreviewCache(editor, scan, tmp_path / "meta").get()
    assert again == first and reads == []


def test_project_density_bounds_grow_to_hold_the_shared_density_curves(tmp_path):
    """User direction, 2026-11-23: curves that reach the top of the axis
    before its end clip the clouds. The render range grows to the curves'
    highest output."""
    path = tmp_path / "negative.tiff"
    _write_packed(path, (1.0, 0.55, 0.35))
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    saved = state.shared_state_service.snapshot().to_mapping()["state"]
    saved.setdefault("preferences", {}).setdefault("experimental", {})["precalibration"] = True
    state.shared_state_service.replace(saved, author="test", sanitize=False)
    measured = state.measured_density_bounds()
    low, high = float(measured[0, 0]), float(measured[0, 1])
    saved["edit"] = {**dict(saved.get("edit") or {}), "density_curves": {
        "blue": [[low, low], [high, high + 0.4]]}}
    state.shared_state_service.replace(saved, author="test", sanitize=False)

    bounds = state.project_density_bounds()

    assert np.allclose(bounds[:, 0], measured[:, 0])
    assert np.allclose(bounds[:, 1], high + 0.4, atol=1e-5)
    assert np.allclose(state.measured_density_bounds(), measured)
