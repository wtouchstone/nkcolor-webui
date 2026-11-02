import json
from pathlib import Path

import numpy as np
import pytest
import tifffile

from nkcolor.banding import CcdGeometry, apply_banding_correction, ccd_record_path
from nkcolor_webui.services.banding_service import FORMAT, BandingService

from banding_fixtures import banding_pair, write_ccd_record


def _write_pair(root: Path, **options):
    multi, single, clean = banding_pair(**options)
    tifffile.imwrite(root / "multi.tiff", multi, photometric="rgb")
    tifffile.imwrite(root / "single.tiff", single, photometric="rgb")
    write_ccd_record(root / "multi.tiff", multi.shape[0])
    write_ccd_record(root / "single.tiff", single.shape[0], ccd_rows=1, row_curves="none")
    return multi, clean


def _write_scan(path: Path, multi, **options):
    tifffile.imwrite(path, multi, photometric="rgb", **options)
    write_ccd_record(path, multi.shape[0])
    return CcdGeometry.read(ccd_record_path(path))


def test_a_pair_is_saved_for_its_scanner_model_and_read_back(tmp_path):
    _write_pair(tmp_path)
    path = tmp_path / "app" / "banding-calibration.json"
    service = BandingService(path)
    assert service.status("LS-8000 ED")["calibrated"] is False

    calibration = service.calibrate_from_pair(
        "LS-8000 ED", 4000, 2, tmp_path / "multi.tiff", tmp_path / "single.tiff"
    )

    saved = json.loads(path.read_text())
    assert saved["format"] == FORMAT
    assert saved["scanners"]["LS-8000 ED"]["dpi"] == 4000
    reloaded = BandingService(path)
    status = reloaded.status("LS-8000 ED")
    assert status["calibrated"] is True and status["dpi"] == 4000
    assert reloaded.calibration_for("LS-8000 ED") == (4000, calibration)
    assert reloaded.status("LS-50 ED")["calibrated"] is False


def test_a_scan_is_corrected_in_place_and_keeps_its_tags(tmp_path):
    multi, _clean = _write_pair(tmp_path)
    service = BandingService(tmp_path / "banding.json")
    calibration = service.calibrate_from_pair(
        "LS-8000 ED", 4000, 1, tmp_path / "multi.tiff", tmp_path / "single.tiff"
    )
    scan = tmp_path / "scan_1.tiff"
    icc = b"profile-bytes"
    geometry = _write_scan(
        scan, multi, resolution=(4000, 4000),
        extratags=[(34675, 7, len(icc), icc, True)],
    )

    record = service.correct_file(scan, "LS-8000 ED", 4000)

    np.testing.assert_array_equal(
        tifffile.imread(scan), apply_banding_correction(multi, calibration, geometry)
    )
    with tifffile.TiffFile(scan) as handle:
        tags = handle.pages[0].tags
        assert tags["XResolution"].value == (4000, 1)
        assert bytes(tags["InterColorProfile"].value) == icc
    assert record["dpi"] == 4000
    assert record["ccd"] == geometry.to_mapping()
    assert record["calibration"] == calibration.to_mapping()


def test_a_compressed_scan_is_rewritten_with_its_tags(tmp_path):
    multi, _clean = _write_pair(tmp_path)
    service = BandingService(tmp_path / "banding.json")
    calibration = service.calibrate_from_pair(
        "LS-8000 ED", 4000, 1, tmp_path / "multi.tiff", tmp_path / "single.tiff"
    )
    scan = tmp_path / "scan_1.tiff"
    icc = b"profile-bytes"
    geometry = _write_scan(
        scan, multi, compression="zlib", resolution=(4000, 4000),
        extratags=[(34675, 7, len(icc), icc, True)],
    )

    service.correct_file(scan, "LS-8000 ED", 4000)

    np.testing.assert_array_equal(
        tifffile.imread(scan), apply_banding_correction(multi, calibration, geometry)
    )
    with tifffile.TiffFile(scan) as handle:
        assert handle.pages[0].tags["XResolution"].value == (4000, 1)
        assert bytes(handle.pages[0].tags["InterColorProfile"].value) == icc


def test_a_scan_at_another_resolution_or_scanner_is_refused(tmp_path):
    multi, _clean = _write_pair(tmp_path)
    service = BandingService(tmp_path / "banding.json")
    service.calibrate_from_pair(
        "LS-8000 ED", 4000, 1, tmp_path / "multi.tiff", tmp_path / "single.tiff"
    )
    scan = tmp_path / "scan_1.tiff"
    _write_scan(scan, multi)
    before = scan.read_bytes()

    with pytest.raises(ValueError, match="calibrated at 4000 dpi"):
        service.correct_file(scan, "LS-8000 ED", 2000)
    with pytest.raises(ValueError, match="no banding calibration"):
        service.correct_file(scan, "LS-9000 ED", 4000)
    assert scan.read_bytes() == before


def test_an_unreadable_saved_file_reports_an_error_and_keeps_working(tmp_path):
    path = tmp_path / "banding.json"
    path.write_text("{broken")
    service = BandingService(path)
    status = service.status("LS-8000 ED")
    assert status["calibrated"] is False
    assert status["error"].startswith("Could not read the saved banding calibration")

    _write_pair(tmp_path)
    service.calibrate_from_pair(
        "LS-8000 ED", 4000, 1, tmp_path / "multi.tiff", tmp_path / "single.tiff"
    )
    assert service.status("LS-8000 ED")["error"] is None


def test_calibration_needs_a_scanner_model(tmp_path):
    _write_pair(tmp_path)
    service = BandingService(tmp_path / "banding.json")
    with pytest.raises(ValueError, match="scanner model"):
        service.calibrate_from_pair(
            "", 4000, 1, tmp_path / "multi.tiff", tmp_path / "single.tiff"
        )


def test_a_scan_fits_only_with_a_matching_ccd_record(tmp_path):
    multi, _clean = _write_pair(tmp_path)
    service = BandingService(tmp_path / "banding.json")
    service.calibrate_from_pair(
        "LS-8000 ED", 4000, 1, tmp_path / "multi.tiff", tmp_path / "single.tiff"
    )
    scan = tmp_path / "scan_1.tiff"
    tifffile.imwrite(scan, multi, photometric="rgb")
    # nkscan wrote no record: nothing says where the pixels came from.
    assert service.fits(scan, "LS-8000 ED") is False
    with pytest.raises(ValueError, match="did not write scan_1_ccd.txt"):
        service.correct_file(scan, "LS-8000 ED", 4000)
    write_ccd_record(scan, multi.shape[0], row_curves="none")
    assert service.fits(scan, "LS-8000 ED") is False
    write_ccd_record(scan, multi.shape[0])
    assert service.fits(scan, "LS-8000 ED") is True
    assert service.fits(scan, "LS-9000 ED") is False


def test_a_second_calibration_keeps_what_only_the_first_measured(tmp_path):
    service = BandingService(tmp_path / "banding.json")
    first_root = tmp_path / "first"
    first_root.mkdir()
    _write_pair(first_root)
    first = service.calibrate_from_pair(
        "LS-8000 ED", 4000, 1, first_root / "multi.tiff", first_root / "single.tiff"
    )
    # The second frame sits further along the CCD, so it measures other places.
    second_root = tmp_path / "second"
    second_root.mkdir()
    multi, single, _clean = banding_pair(height=400)
    tifffile.imwrite(second_root / "multi.tiff", multi, photometric="rgb")
    tifffile.imwrite(second_root / "single.tiff", single, photometric="rgb")
    write_ccd_record(second_root / "multi.tiff", 400, origin=2000)

    merged = service.calibrate_from_pair(
        "LS-8000 ED", 4000, 2, second_root / "multi.tiff", second_root / "single.tiff"
    )

    assert merged.address_knots[0] == first.address_knots[0]
    assert merged.address_knots[-1] == 2560
    measured = merged.samples_array() > 0
    for column, knot in enumerate(first.address_knots):
        place = merged.address_knots.index(knot)
        if knot < 2000:
            np.testing.assert_array_equal(
                measured[:, place], first.samples_array()[:, column] > 0
            )
    assert BandingService(tmp_path / "banding.json").calibration_for("LS-8000 ED") == (
        4000, merged
    )


def test_a_calibration_from_before_ccd_records_is_dropped_quietly(tmp_path):
    path = tmp_path / "banding.json"
    path.write_text(json.dumps({
        "format": "nkcolor-banding-v2",
        "scanners": {"LS-8000 ED": {"dpi": 4000, "calibration": {"version": 2}}},
    }))
    service = BandingService(path)
    status = service.status("LS-8000 ED")
    assert status["calibrated"] is False
    assert status["error"] is None


def test_a_calibration_from_before_the_dark_row_fix_is_dropped_quietly(tmp_path):
    path = tmp_path / "banding.json"
    path.write_text(json.dumps({
        "format": "nkcolor-banding-v3",
        "scanners": {"LS-8000 ED": {"dpi": 4000, "calibration": {"version": 3}}},
    }))
    status = BandingService(path).status("LS-8000 ED")
    assert status["calibrated"] is False
    assert status["error"] is None
