"""The banding diagnostics job, with nkscan replaced by a stand-in."""

from datetime import datetime, timezone
import json
from pathlib import Path
import zipfile

import numpy as np
import pytest
import tifffile

import nkcolor_webui.services.scan_service as scan_module
from nkcolor.banding import CcdGeometry, apply_banding_correction
from nkcolor_webui.services import banding_diagnostics_service as diagnostics
from nkcolor_webui.services.banding_service import BandingService
from nkcolor_webui.services.scan_service import ScanJob, ScanService

from banding_fixtures import banding_pair
from test_banding_integration import _Cli, _Direct, _Process, _calibrated_service


EXPECTED_FILES = {
    "scan_1.tiff",
    "scan_superfine_1.tiff",
    "scan_1_ccd.txt",
    "scan_superfine_1_ccd.txt",
    "corrected.tiff",
    "analysis.json",
    "summary.txt",
    "manifest.json",
    "nkscan.log",
    "command.json",
    "profile-rows.png",
    "profile-columns.png",
    "spectrum-rows.png",
    "spectrum-columns.png",
    "ratio-map.png",
}

REQUEST = {
    "scanner_model": "LS-8000 ED",
    "dpi": 4000,
    "device": "usb:1",
    "film": "negative",
    "superfine": True,
    "ir_dust_removal": "during_scan",
    "frame_items": [{"frame": 3, "rect": [100, 0, 300, 200], "adjustment": 12}],
    "frame_table_items": [{"frame": 3, "rect": [100, 0, 300, 200]}],
}


def _run(tmp_path, monkeypatch, banding, multi, single, request=None, code=0):
    commands = []

    class Process(_Process):
        def wait(self):
            return code

    def popen(command, **_options):
        commands.append(list(command))
        return Process(command, multi, single)

    project = tmp_path / "roll"
    project.mkdir(exist_ok=True)
    job = ScanJob(_Cli(), tmp_path / "library", banding=banding)
    service = ScanService(
        job, _Direct(), _Cli(),
        display_negative=lambda image, **_options: image,
        encode_jpeg=lambda image, **_options: b"",
        banding=banding,
    )
    # Only the job's nkscan run is replaced. Later checks may start processes.
    with monkeypatch.context() as patch:
        patch.setattr(scan_module.subprocess, "Popen", popen)
        try:
            queued = service.queue_banding_diagnostics(
                {**REQUEST, **(request or {}), "diagnostics_folder": str(project)}
            )
            job.operation_executor.shutdown(wait=True)
            final = service.job_status()
        finally:
            job.close()
    return queued, final, commands, project


def test_diagnostics_scans_the_calibration_pair_and_writes_every_promised_file(
    tmp_path, monkeypatch
):
    banding = _calibrated_service(tmp_path)
    saved_before = (tmp_path / "banding.json").read_text()
    multi, single, _clean = banding_pair()

    queued, final, commands, project = _run(tmp_path, monkeypatch, banding, multi, single)

    assert queued["state"] in ("queued", "scanning", "processing", "complete")
    assert final["state"] == "complete", final
    assert final["kind"] == "banding-diagnostics"
    folder = Path(final["result"]["folder"])
    assert folder.parent == project / "nkcolor-banding-diagnostics"
    assert folder.name.endswith("-frame3")
    assert final["log"][-1] == f"Banding diagnostics saved in {folder}"
    assert {path.name for path in folder.iterdir()} == EXPECTED_FILES

    # The same matched pair that calibration scans.
    command = commands[0]
    assert "--superfine-pair" in command and "--superfine" not in command
    assert "--clean" not in command and "--ir" not in command
    assert command[command.index("--frames") + 1] == "3"
    assert command[command.index("--dpi") + 1] == "4000"
    assert "3:100:0:300:200" in command
    assert command[command.index("--basename") + 1] == str(folder / "scan")

    # The raw pair stays as nkscan wrote it, and the correction is the saved one.
    np.testing.assert_array_equal(tifffile.imread(folder / "scan_1.tiff"), multi)
    np.testing.assert_array_equal(tifffile.imread(folder / "scan_superfine_1.tiff"), single)
    _dpi, calibration = banding.calibration_for("LS-8000 ED")
    geometry = CcdGeometry.read(folder / "scan_1_ccd.txt")
    np.testing.assert_array_equal(
        tifffile.imread(folder / "corrected.tiff"),
        apply_banding_correction(multi, calibration, geometry),
    )
    # Diagnostics never changes the saved calibration.
    assert (tmp_path / "banding.json").read_text() == saved_before

    analysis = json.loads((folder / "analysis.json").read_text())
    assert analysis["comparisons"] == ["multi_line", "saved_corrected", "fresh_corrected"]
    assert analysis["registration"] == list(calibration.registration)
    assert analysis["correction"] == {"corrected": True, "corrected_reason": None}
    assert "Profile along rows" in (folder / "summary.txt").read_text()

    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["scanner_model"] == "LS-8000 ED"
    assert manifest["dpi"] == 4000 and manifest["frame"] == 3
    assert manifest["frame_item"]["rect"] == [100, 0, 300, 200]
    assert manifest["nkscan_version"] == "nkscan test"
    assert manifest["nkscan_command"] == command
    assert "NKSCAN_PROGRESS" in manifest["nkscan_log"]
    assert manifest["saved_calibration_file"] == saved_before
    assert manifest["scan_options"]["superfine_pair"] is True
    assert manifest["corrected"] is True
    assert manifest["fresh_calibration"]["ccd_rows"] == 3
    assert manifest["fresh_calibration"]["lines_per_row"] == 2
    assert manifest["app_build"] and manifest["platform"]
    assert manifest["capabilities"] == {"error": "the direct scanner binding is not available"}
    for key in ("started_utc", "scan_finished_utc", "finished_utc"):
        assert manifest[key]
    assert "error" not in manifest

    archive = folder.with_name(folder.name + ".zip")
    assert manifest["zip"] == str(archive)
    with zipfile.ZipFile(archive) as handle:
        names = {Path(name).name for name in handle.namelist()}
    assert names == {name for name in EXPECTED_FILES if not name.endswith(".tiff")}


def test_diagnostics_without_a_calibration_says_why_nothing_was_corrected(
    tmp_path, monkeypatch
):
    banding = BandingService(tmp_path / "banding.json")
    multi, single, _clean = banding_pair()

    _queued, final, _commands, _project = _run(tmp_path, monkeypatch, banding, multi, single)

    assert final["state"] == "complete", final
    folder = Path(final["result"]["folder"])
    assert not (folder / "corrected.tiff").exists()
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["corrected"] is False
    assert manifest["corrected_reason"] == "no banding calibration for LS-8000 ED"
    assert manifest["saved_calibration_file"] is None
    analysis = json.loads((folder / "analysis.json").read_text())
    assert analysis["comparisons"] == ["multi_line", "fresh_corrected"]
    assert (folder / "summary.txt").read_text().startswith("No saved correction applied")
    assert not (tmp_path / "banding.json").exists()


def test_diagnostics_at_another_resolution_keeps_the_scan_uncorrected(tmp_path, monkeypatch):
    banding = _calibrated_service(tmp_path)
    multi, single, _clean = banding_pair()

    _queued, final, _commands, _project = _run(
        tmp_path, monkeypatch, banding, multi, single, request={"dpi": 2000}
    )

    folder = Path(final["result"]["folder"])
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["corrected"] is False
    assert "calibrated at 4000 dpi" in manifest["corrected_reason"]
    assert not (folder / "corrected.tiff").exists()


def test_a_failed_pair_scan_keeps_the_log_and_names_the_folder(tmp_path, monkeypatch):
    banding = _calibrated_service(tmp_path)
    multi, single, _clean = banding_pair()

    _queued, final, _commands, project = _run(
        tmp_path, monkeypatch, banding, multi, single, code=3
    )

    assert final["state"] == "failed"
    [folder] = [
        path for path in (project / "nkcolor-banding-diagnostics").iterdir() if path.is_dir()
    ]
    assert final["error"] == f"nkscan stopped with exit code 3. What was captured is in {folder}"
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["error"] == "nkscan stopped with exit code 3"
    assert "NKSCAN_PROGRESS" in manifest["nkscan_log"]
    assert folder.with_name(folder.name + ".zip").is_file()


def test_diagnostics_checks_its_request_before_it_queues(tmp_path):
    banding = BandingService(tmp_path / "banding.json")
    job = ScanJob(_Cli(), tmp_path, banding=banding)
    service = ScanService(
        job, _Direct(), _Cli(),
        display_negative=lambda image, **_options: image,
        encode_jpeg=lambda image, **_options: b"",
        banding=banding,
    )
    try:
        with pytest.raises(ValueError, match="open a folder"):
            service.queue_banding_diagnostics({**REQUEST})
        folder = {"diagnostics_folder": str(tmp_path)}
        with pytest.raises(ValueError, match="select a frame to capture banding diagnostics"):
            service.queue_banding_diagnostics(
                {"scanner_model": "LS-8000 ED", "dpi": 4000, **folder}
            )
        with pytest.raises(ValueError, match="select a scanner"):
            service.queue_banding_diagnostics(
                {"dpi": 4000, "frame_items": [{"frame": 1}], **folder}
            )
        with pytest.raises(ValueError, match="set the scan resolution"):
            service.queue_banding_diagnostics(
                {"scanner_model": "LS-8000 ED", "frame_items": [{"frame": 1}], **folder}
            )
    finally:
        job.close()
    assert job.status()["state"] == "idle"


def test_a_new_capture_folder_never_reuses_an_existing_one(tmp_path):
    moment = datetime(2026, 10, 30, 12, 0, 0, tzinfo=timezone.utc)

    first = diagnostics.new_diagnostics_folder(tmp_path, 4, moment)
    second = diagnostics.new_diagnostics_folder(tmp_path, 4, moment)
    (tmp_path / "nkcolor-banding-diagnostics" / "20261030T120000Z-frame4-3.zip").write_bytes(b"")
    third = diagnostics.new_diagnostics_folder(tmp_path, 4, moment)

    assert first.name == "20261030T120000Z-frame4"
    assert second.name == "20261030T120000Z-frame4-2"
    assert third.name == "20261030T120000Z-frame4-4"
    assert all(path.is_dir() and not any(path.iterdir()) for path in (first, second, third))


def test_the_capture_goes_into_the_open_folder_then_the_scan_folder(tmp_path):
    from types import SimpleNamespace

    from nkcolor_webui.app import State

    opened = SimpleNamespace(project=SimpleNamespace(root=tmp_path / "open"))
    closed = SimpleNamespace(project=None)
    scans = {"scan_folder": str(tmp_path / "scans")}

    assert State.banding_diagnostics_folder(opened, scans) == tmp_path / "open"
    assert State.banding_diagnostics_folder(closed, scans) == (tmp_path / "scans").resolve()
    with pytest.raises(ValueError, match="open a folder"):
        State.banding_diagnostics_folder(closed, {})
