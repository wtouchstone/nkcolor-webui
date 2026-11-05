import json
from pathlib import Path

import numpy as np
import pytest

from nkcolor.nikon.roll_negative import RollCalibration
from nkcolor_webui.models import RollNegativeModeRequest, RollNegativeStatusResponse
from nkcolor_webui.models.route_registry import ROUTES
from nkcolor_webui.routes.dispatcher import GET_HANDLERS, POST_HANDLERS
from nkcolor_webui.services.roll_negative_service import FORMAT, RollNegativeService

REPO = Path(__file__).resolve().parents[2]
ROLL_250D = REPO / "images/nikon-capture/ls50/vision3 250d london roll"


def calibration():
    return RollCalibration(
        base=(5.244, 5.646, 5.523), base_frames=(3, 3, 3), frame_count=3,
        factors={"tungsten": (0.929, 1.0, 1.149), "sunlight": (0.874, 1.0, 1.297)},
        ranges={"tungsten": (1.358, 1.503, 1.44), "sunlight": (1.442, 1.503, 1.276)},
        nikon_slopes=(0.495, 0.59, 0.65),
    )


def test_the_slope_match_is_replaced_and_a_saved_match_opens_off(tmp_path):
    """2026-10-29: Analyze grey scale replaced the slope match."""
    service = RollNegativeService()
    service.bind(tmp_path / "first")
    assert service.needs_initial_measurement()
    assert service.conversion() is None
    assert service.fingerprint() == "off"
    service.commit_measurement(service.begin_measurement(3), calibration())
    assert service.conversion().factors is None  # the roll base only
    with pytest.raises(ValueError, match="Auto neutralize"):
        service.set_mode("roll")
    assert service.set_mode("off") is False

    saved_path = tmp_path / "first" / "roll-negative.json"
    saved = json.loads(saved_path.read_text())
    saved["mode"] = "roll"
    saved_path.write_text(json.dumps(saved))
    again = RollNegativeService()
    again.bind(tmp_path / "first")
    assert again.status()["mode"] == "off" and again.status()["measured"] is True
    assert again.conversion().factors is None


def test_status_matches_the_response_model(tmp_path):
    service = RollNegativeService()
    service.bind(tmp_path)
    RollNegativeStatusResponse.from_mapping(service.status(eligible_images=0))
    service.commit_measurement(service.begin_measurement(3), calibration())
    model = RollNegativeStatusResponse.from_mapping(service.status(eligible_images=3))
    assert model.to_mapping()["factors"]["sunlight"] == [0.874, 1.0, 1.297]
    assert model.base_frames == (3, 3, 3)
    with pytest.raises(ValueError):
        RollNegativeModeRequest.from_mapping({"mode": "on"})


def test_failed_measurement_keeps_previous_state(tmp_path):
    service = RollNegativeService()
    service.bind(tmp_path)
    service.commit_measurement(service.begin_measurement(3), calibration())
    token = service.begin_measurement(3)
    service.fail_measurement(token, RuntimeError("no frames"))
    status = service.status()
    assert status["state"] == "failed" and status["measured"] is True


def test_routes_are_registered():
    paths = {(boundary.method, boundary.path) for boundary in ROUTES}
    assert ("GET", "/api/precalibration/roll-negative") in paths
    assert ("POST", "/api/precalibration/roll-negative/measure") in paths
    assert ("POST", "/api/precalibration/roll-negative/mode") in paths
    assert "/api/precalibration/roll-negative" in GET_HANDLERS
    assert "/api/precalibration/roll-negative/mode" in POST_HANDLERS


@pytest.mark.skipif(not ROLL_250D.exists(), reason="the 250D roll captures are not present")
def test_measure_250d_roll_matches_the_test_tool(tmp_path):
    service = RollNegativeService()
    service.bind(tmp_path)
    result = service.measure(sorted(ROLL_250D.glob("*.tiff")))
    assert result.base_frames == (3, 3, 3)
    assert np.allclose(result.factors["tungsten"], (0.929, 1.0, 1.149), atol=0.002)


def test_the_grey_line_is_saved_switched_and_reaches_the_conversion(tmp_path):
    """User direction (2026-10-30): Auto neutralize from test charts fits a
    grey line; the user can switch it off and on; it is saved with the roll."""
    from nkcolor.nikon.grey_line import fit_path

    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    service.commit_measurement(service.begin_measurement(3), calibration())
    with pytest.raises(ValueError, match="test charts"):
        service.set_grey_line_on(True)
    assert service.grey_line_status() is None
    plain = service.fingerprint()
    green = np.linspace(0.6, 1.6, 6)
    path = fit_path(np.column_stack((0.737 * green + 0.108, green, 1.010 * green - 0.084)))
    service.set_grey_line(path, {"lift": 0.12, "patches": 6})
    assert service.conversion().grey_line == path
    # With the correction every frame shares the roll black point (2026-10-30)
    assert service.conversion().roll_balance is True
    assert service.grey_line_status() == {"on": True, "summary": {"lift": 0.12, "patches": 6}}
    assert service.status()["grey_line"]["on"] is True
    assert service.fingerprint() != plain
    assert service.set_grey_line_on(False) is True and service.set_grey_line_on(False) is False
    assert service.conversion().grey_line is None and service.fingerprint() == plain
    assert service.conversion().roll_balance is False
    again = RollNegativeService()
    again.bind(tmp_path / "roll")
    assert again.grey_line_status()["on"] is False
    again.set_grey_line_on(True)
    assert again.conversion().grey_line == path


def test_the_roll_reads_an_own_base_scan_at_nikons_exposures(tmp_path):
    """The LS-8000 scans each channel at its own film base. The roll
    measurement reads the scan as Nikon Scan's exposures would give it."""
    import tifffile

    from nkcolor_webui.services import roll_negative_service

    capture = tmp_path / "capture"
    capture.mkdir()
    size = 4 * roll_negative_service.POOL_STEP * roll_negative_service.BASE_STEP
    pixels = np.random.default_rng(3).integers(100, 65000, (size, size, 3), dtype=np.uint16)
    tifffile.imwrite(capture / "scan.tiff", pixels, photometric="rgb")
    nikon = {"red": 637570, "green": 2504657, "blue": 3196974}
    scanned = {"red": 816217, "green": 2504657, "blue": 5652043}
    (capture / "manifest.json").write_text(json.dumps({
        "format": "nkcolor-capture-v1",
        "scanner": {"model": "LS-8000 ED"},
        "scan": {"file": "scan.tiff", "exposures": nikon, "scanned_exposures": scanned},
        "sha256": {"scan.tiff": "unchecked"},
    }))
    frame, _reading = RollNegativeService._read_frame(capture)

    names = ("red", "green", "blue")
    assert np.array_equal(frame.scan_exposures, [nikon[name] for name in names])
    scale = np.asarray([nikon[name] / scanned[name] for name in names])
    step = roll_negative_service.POOL_STEP
    expected = np.rint(pixels[::step, ::step].astype(np.float64) * scale).astype(np.uint16)
    assert np.array_equal(frame.source16, expected)
