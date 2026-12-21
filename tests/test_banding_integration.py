import json
from pathlib import Path

import cv2
import numpy as np
import pytest
import tifffile

import nkcolor_webui.services.scan_service as scan_module
from nkcolor_webui.app import RawPreviewCache, _source_key
from nkcolor_webui.file_editor import FileEditSession
from nkcolor.banding_frame import FrameBanding
from nkcolor_webui.services.banding_record_service import BandingRecordService
from nkcolor_webui.services.scan_service import ScanJob, ScanService

from banding_fixtures import banding_pair, write_ccd_record


def _halve(image):
    return image // 2


def test_file_editor_applies_a_source_transform_before_its_preview_pyramid(tmp_path):
    source = np.full((12, 18, 3), 20000, dtype=np.uint16)
    path = tmp_path / "scan.tiff"
    tifffile.imwrite(path, source, photometric="rgb")

    editor = FileEditSession(
        path, "negative", source_transform=_halve, source_revision="half"
    )

    np.testing.assert_array_equal(editor.full_source, _halve(source))
    assert _source_key(editor, "editor").revision.endswith(":half:(12, 18, 3)")


def test_raw_negative_cache_reads_untransformed_tiff_pixels(tmp_path):
    source = np.full((12, 18, 3), 20000, dtype=np.uint16)
    path = tmp_path / "scan.tiff"
    tifffile.imwrite(path, source, photometric="rgb")
    editor = FileEditSession(
        path, "negative", source_transform=_halve, source_revision="half"
    )

    shown = cv2.imdecode(
        np.frombuffer(RawPreviewCache(editor, path).get(), dtype=np.uint8),
        cv2.IMREAD_COLOR,
    )

    assert abs(float(shown.mean()) - round(20000 / 257)) < 2


class _Cli:
    executable = "nkscan"

    def version(self):
        return "nkscan test"


class _Direct:
    available = False
    frames = []

    def close(self):
        pass


class _Process:
    """An nkscan stand-in that writes the matched pair the command asks for."""

    def __init__(self, command, multi, single, records=True):
        self.command = command
        basename = Path(command[command.index("--basename") + 1])
        tifffile.imwrite(f"{basename}_1.tiff", multi, photometric="rgb")
        tifffile.imwrite(f"{basename}_superfine_1.tiff", single, photometric="rgb")
        if records:
            write_ccd_record(Path(f"{basename}_1.tiff"), multi.shape[0])
            write_ccd_record(
                Path(f"{basename}_superfine_1.tiff"), single.shape[0],
                ccd_rows=1, row_curves="none",
            )
        self.stdout = iter([
            "NKSCAN_PROGRESS frame=1 phase=scan bytes=4 total=4\n",
            "NKSCAN_PROGRESS frame=1 phase=superfine bytes=4 total=4\n",
        ])
        self.pid = 1

    def wait(self):
        return 0

    def poll(self):
        return 0


def test_a_scan_is_packaged_as_read_even_with_banding_correction_asked(
    tmp_path, monkeypatch
):
    """2026-11-03: banding is corrected in the Edit tab, never in the saved scan.

    An older page can still send the scan option; it changes nothing.
    """
    multi, _single, _clean = banding_pair(height=300, width=200)
    staging = tmp_path / "staging"
    staging.mkdir()
    tifffile.imwrite(staging / "scan_1.tiff", multi, photometric="rgb")
    write_ccd_record(staging / "scan_1.tiff", multi.shape[0])
    seen = {}

    class Stop(Exception):
        pass

    def package(source, destination, **_options):
        seen["pixels"] = tifffile.imread(source / "scan_1.tiff")
        seen["record"] = (source / "scan_1_banding.json").exists()
        raise Stop()

    monkeypatch.setattr(scan_module, "package_nkscan_frame", package)
    job = ScanJob(_Cli(), tmp_path / "library")
    job.state = {"state": "processing", "items": [{"frame": 1, "slot": 1}], "log": []}
    project = tmp_path / "roll"
    project.mkdir()
    try:
        with pytest.raises(Stop):
            job._finish_frame_serial(
                project, project / "metadata", staging, 1, "off", "LS-8000 ED",
                {"banding_correction": True, "dpi": 4000, "frame_items": [{"frame": 1}]},
            )
    finally:
        job.close()

    np.testing.assert_array_equal(seen["pixels"], multi)
    assert seen["record"] is False
    assert not any("phase=correcting banding" in line for line in job.state["log"])


def test_every_multi_line_scan_gets_a_record_of_its_banding(tmp_path):
    """User, 2026-11-03: record how much we correct on every multi-line scan."""
    multi, _single, _clean = banding_pair(height=300, width=200)
    scan = tmp_path / "Roll (001).tiff"
    tifffile.imwrite(scan, multi, photometric="rgb")
    staged = tmp_path / "staging" / "scan_1.tiff"
    staged.parent.mkdir()
    write_ccd_record(staged, multi.shape[0])
    single = tmp_path / "staging" / "scan_2.tiff"
    write_ccd_record(single, multi.shape[0], ccd_rows=1)
    records = BandingRecordService(tmp_path / "records")
    try:
        assert records.submit(scan, single, {"dpi": 4000}) is None
        written = records.submit(scan, staged, {"scanner_model": "LS-8000 ED", "dpi": 4000}).result(timeout=60)
    finally:
        records.shutdown()

    record = json.loads(written.read_text())
    assert record["format"] == "nkcolor-banding-record-v1"
    assert record["scan"] == "Roll (001).tiff"
    assert record["scanner_model"] == "LS-8000 ED"
    assert record["ccd"]["ccd_rows"] == 3
    measured = FrameBanding.from_mapping(record["measurement"])
    assert measured.shape == multi.shape[:2]
    assert "levels" in record["summary"]
    assert list((tmp_path / "records").glob("*.json")) == [written]


def test_a_frame_without_a_saved_choice_takes_the_banding_default():
    """User direction (2026-11-03): banding correction is on by default for
    every multi-line scan, from the Defaults preference, which the user can
    turn off. A frame opened from a folder has no saved choice."""
    from types import SimpleNamespace

    from nkcolor_webui.app import State, _default_banding

    def state_with(shared):
        snapshot = SimpleNamespace(state=shared)
        return SimpleNamespace(
            _banding_overrides={},
            shared_state_service=SimpleNamespace(snapshot=lambda: snapshot),
        )

    assert _default_banding({}) is True
    assert _default_banding({"preferences": {"defaults": {"bandingCorrection": False}}}) is False
    unsaved = {"frame_edits": {"capture:a": {"highlight_recovery": False}}}
    assert State._banding_enabled(state_with(unsaved), "a") is True
    assert State._banding_enabled(state_with({}), "a") is True
    off = {**unsaved, "preferences": {"defaults": {"bandingCorrection": False}}}
    assert State._banding_enabled(state_with(off), "a") is False
    chosen = {"frame_edits": {"capture:a": {"banding_correction": False}}}
    assert State._banding_enabled(state_with(chosen), "a") is False


def test_older_multi_line_captures_without_a_ccd_record_get_the_correction(tmp_path):
    """Regression (user report, 2026-11-06): 500T Canon Beach roll 2 frames
    008-014 were scanned multi-line with nkscan 0.17, before the CCD record,
    so the Edit banding correction never ran and its switch did nothing. The
    removed scan-time correction's evidence marks such scans multi-line; a
    Super Fine scan and a scan with neither record nor evidence stay out."""
    import json
    from types import SimpleNamespace
    from nkcolor_webui.app import _scan_read_multi_line

    def bundle(files):
        for name, text in files.items():
            (tmp_path / name.replace("/", "_")).write_text(text)
        return SimpleNamespace(
            manifest={"sha256": {name: "x" for name in files}},
            path=lambda name: tmp_path / name.replace("/", "_"),
        )

    multi = json.dumps(["nkscan.exe", "scan", "--samples", "1"])
    fine = json.dumps(["nkscan.exe", "scan", "--superfine"])
    assert _scan_read_multi_line(bundle({"evidence/banding.json": "{}", "evidence/command.json": multi}))
    assert not _scan_read_multi_line(bundle({"evidence/banding.json": "{}", "evidence/command.json": fine}))
    assert not _scan_read_multi_line(bundle({"evidence/command.json": multi}))
    assert not _scan_read_multi_line(bundle({"evidence/nkscan-ccd.txt": "not a record"}))


def test_super_fine_only_when_the_scan_command_says_so(tmp_path):
    """User direction, 2026-11-06: call a scan Super Fine only when certain."""
    import json
    from types import SimpleNamespace
    from nkcolor_webui.project import scanned_super_fine

    def bundle(files):
        for name, text in files.items():
            (tmp_path / name.replace("/", "_")).write_text(text)
        return SimpleNamespace(
            manifest={"sha256": {name: "x" for name in files}},
            path=lambda name: tmp_path / name.replace("/", "_"),
            read_bytes=lambda name: (tmp_path / name.replace("/", "_")).read_bytes(),
        )

    assert scanned_super_fine(bundle({"evidence/command.json": json.dumps(["nkscan", "scan", "--superfine"])}))
    assert not scanned_super_fine(bundle({"evidence/command.json": json.dumps(["nkscan", "scan"])}))
    assert not scanned_super_fine(bundle({}))
    assert not scanned_super_fine(bundle({"evidence/command.json": "not json"}))
