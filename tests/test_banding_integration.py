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
from nkcolor_webui.services.banding_service import BandingService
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


def _calibrated_service(tmp_path: Path) -> BandingService:
    multi, single, _clean = banding_pair()
    tifffile.imwrite(tmp_path / "multi.tiff", multi, photometric="rgb")
    tifffile.imwrite(tmp_path / "single.tiff", single, photometric="rgb")
    write_ccd_record(tmp_path / "multi.tiff", multi.shape[0])
    service = BandingService(tmp_path / "banding.json")
    service.calibrate_from_pair(
        "LS-8000 ED", 4000, 1, tmp_path / "multi.tiff", tmp_path / "single.tiff"
    )
    return service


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


def test_calibrate_banding_scans_a_matched_pair_of_one_frame_and_saves_it(
    tmp_path, monkeypatch
):
    multi, single, _clean = banding_pair()
    commands = []

    def popen(command, **_options):
        commands.append(list(command))
        return _Process(command, multi, single)

    monkeypatch.setattr(scan_module.subprocess, "Popen", popen)
    banding = BandingService(tmp_path / "banding.json")
    job = ScanJob(_Cli(), tmp_path, banding=banding)
    service = ScanService(
        job, _Direct(), _Cli(),
        display_negative=lambda image, **_options: image,
        encode_jpeg=lambda image, **_options: b"",
        banding=banding,
    )
    try:
        service.queue_banding_calibration({
            "scanner_model": "LS-8000 ED",
            "dpi": 4000,
            "film": "negative",
            "superfine": True,
            "ir_dust_removal": "during_scan",
            "frame_items": [{"frame": 3, "rect": [100, 0, 300, 200], "adjustment": 12}],
            "frame_table_items": [{"frame": 3, "rect": [100, 0, 300, 200]}],
        })
        job.operation_executor.shutdown(wait=True)
        final = service.job_status()
    finally:
        job.close()

    assert final["state"] == "complete", final
    assert final["kind"] == "banding-calibration"
    command = commands[0]
    assert "--superfine-pair" in command
    assert "--superfine" not in command
    assert "--clean" not in command and "--ir" not in command
    assert command[command.index("--frames") + 1] == "3"
    assert command[command.index("--dpi") + 1] == "4000"
    assert "3:100:0:300:200" in command
    assert "--no-eject" in command
    status = banding.status("LS-8000 ED")
    assert status["calibrated"] is True and status["dpi"] == 4000
    assert final["result"]["banding"]["dpi"] == 4000


def test_calibrate_banding_reports_a_pair_without_a_ccd_record(tmp_path, monkeypatch):
    multi, single, _clean = banding_pair()
    monkeypatch.setattr(
        scan_module.subprocess, "Popen",
        lambda command, **_options: _Process(command, multi, single, records=False),
    )
    banding = BandingService(tmp_path / "banding.json")
    job = ScanJob(_Cli(), tmp_path, banding=banding)
    service = ScanService(
        job, _Direct(), _Cli(),
        display_negative=lambda image, **_options: image,
        encode_jpeg=lambda image, **_options: b"",
        banding=banding,
    )
    try:
        service.queue_banding_calibration({
            "scanner_model": "LS-8000 ED", "dpi": 4000,
            "frame_items": [{"frame": 1, "rect": [0, 0, 10, 10]}],
        })
        job.operation_executor.shutdown(wait=True)
        final = service.job_status()
    finally:
        job.close()

    assert final["state"] == "failed"
    assert "nkscan did not write scan_1_ccd.txt" in final["error"]
    assert banding.status("LS-8000 ED")["calibrated"] is False


def test_calibrate_banding_needs_a_frame_and_a_scanner(tmp_path):
    banding = BandingService(tmp_path / "banding.json")
    job = ScanJob(_Cli(), tmp_path, banding=banding)
    service = ScanService(
        job, _Direct(), _Cli(),
        display_negative=lambda image, **_options: image,
        encode_jpeg=lambda image, **_options: b"",
        banding=banding,
    )
    try:
        with pytest.raises(ValueError, match="select a frame"):
            service.queue_banding_calibration({"scanner_model": "LS-8000 ED", "dpi": 4000})
        with pytest.raises(ValueError, match="select a scanner"):
            service.queue_banding_calibration({"dpi": 4000, "frame_items": [{"frame": 1}]})
    finally:
        job.close()


def test_a_scan_is_packaged_as_read_even_with_banding_correction_asked(
    tmp_path, monkeypatch
):
    """2026-11-03: banding is corrected in the Edit tab, never in the saved scan."""
    banding = _calibrated_service(tmp_path)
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
    job = ScanJob(_Cli(), tmp_path / "library", banding=banding)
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


def test_a_scan_without_banding_correction_is_packaged_unchanged(tmp_path, monkeypatch):
    banding = _calibrated_service(tmp_path)
    multi, _single, _clean = banding_pair(height=300, width=200)
    staging = tmp_path / "staging"
    staging.mkdir()
    tifffile.imwrite(staging / "scan_1.tiff", multi, photometric="rgb")
    seen = {}

    class Stop(Exception):
        pass

    def package(source, destination, **_options):
        seen["pixels"] = tifffile.imread(source / "scan_1.tiff")
        seen["record"] = (source / "scan_1_banding.json").exists()
        raise Stop()

    monkeypatch.setattr(scan_module, "package_nkscan_frame", package)
    job = ScanJob(_Cli(), tmp_path / "library", banding=banding)
    job.state = {"state": "processing", "items": [{"frame": 1, "slot": 1}], "log": []}
    project = tmp_path / "roll"
    project.mkdir()
    try:
        with pytest.raises(Stop):
            job._finish_frame_serial(
                project, project / "metadata", staging, 1, "off", "LS-8000 ED",
                {"_banding_correction": False, "dpi": 4000, "frame_items": [{"frame": 1}]},
            )
    finally:
        job.close()

    np.testing.assert_array_equal(seen["pixels"], multi)
    assert seen["record"] is False
