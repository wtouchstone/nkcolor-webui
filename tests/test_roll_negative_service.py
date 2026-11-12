import json
from pathlib import Path

import numpy as np
import pytest

from nkcolor.nikon.roll_negative import RollCalibration
from nkcolor_webui.models import RollNegativeStatusResponse
from nkcolor_webui.models.route_registry import ROUTES
from nkcolor_webui.routes.dispatcher import GET_HANDLERS, POST_HANDLERS
from nkcolor_webui.services.roll_negative_service import (
    FORMAT, FORMAT_V1, IDLE_MESSAGE, RollNegativeService,
)


@pytest.fixture(autouse=True)
def precalibration_on(monkeypatch):
    """These tests cover pre-calibration, an experimental preference that is
    off by default (user direction, 2026-11-09)."""
    from nkcolor_webui import app

    monkeypatch.setattr(app.State, "precalibration_enabled", lambda self: True)

REPO = Path(__file__).resolve().parents[2]
ROLL_250D = REPO / "images/nikon-capture/ls50/vision3 250d london roll"


def calibration():
    return RollCalibration(base=(5.244, 5.646, 5.523), base_frames=(3, 3, 3), frame_count=3)


def test_a_new_roll_has_no_film_base_until_a_measurement(tmp_path):
    """User direction, 2026-11-04: only an analysis run measures the film base."""
    service = RollNegativeService()
    service.bind(tmp_path / "first")
    assert service.conversion() is None
    assert service.status()["state"] == "idle" and service.status()["message"] == IDLE_MESSAGE
    service.commit_measurement(service.begin_measurement(3), calibration())
    assert np.allclose(service.base(), (5.244, 5.646, 5.523))
    saved = json.loads((tmp_path / "first" / "roll-negative.json").read_text())
    assert saved["format"] == FORMAT and "mode" not in saved
    again = RollNegativeService()
    again.bind(tmp_path / "first")
    assert again.status()["measured"] is True


def _write_v1(folder, grey_line=None):
    folder.mkdir(parents=True, exist_ok=True)
    old = {**calibration().to_mapping(), "factors": {"tungsten": [0.929, 1.0, 1.149]},
           "ranges": {}, "nikon_slopes": [0.495, 0.59, 0.65]}
    (folder / "roll-negative.json").write_text(json.dumps(
        {"format": FORMAT_V1, "mode": "roll", "calibration": old, "grey_line": grey_line}
    ))


def test_a_v1_film_base_measured_on_open_is_dropped_without_an_analysis(tmp_path):
    """v1 measured the film base when a roll opened. A roll with no analysis
    and no grey line opens with no film base, so it renders as plain Nikon."""
    _write_v1(tmp_path / "plain")
    service = RollNegativeService()
    service.bind(tmp_path / "plain")
    assert service.conversion() is None and service.status()["measured"] is False
    service.bind(tmp_path / "plain", analyzed=True)
    assert np.allclose(service.base(), (5.244, 5.646, 5.523))
    assert "factors" not in service.status() and "mode" not in service.status()


def test_a_v1_film_base_with_a_grey_line_is_kept(tmp_path):
    from nkcolor.nikon.grey_line import fit_path

    green = np.linspace(0.6, 1.6, 6)
    path = fit_path(np.column_stack((0.737 * green + 0.108, green, 1.010 * green - 0.084)))
    _write_v1(tmp_path / "chart", {"path": path.to_mapping(), "on": True, "summary": {}})
    service = RollNegativeService()
    service.bind(tmp_path / "chart")
    assert service.conversion().grey_line == path
    assert np.allclose(service.conversion().base, (5.244, 5.646, 5.523))


def test_status_matches_the_response_model(tmp_path):
    service = RollNegativeService()
    service.bind(tmp_path)
    RollNegativeStatusResponse.from_mapping(service.status(eligible_images=0))
    service.commit_measurement(service.begin_measurement(3), calibration())
    model = RollNegativeStatusResponse.from_mapping(service.status(eligible_images=3))
    assert model.base_frames == (3, 3, 3) and model.measured is True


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
    assert "/api/precalibration/roll-negative" in GET_HANDLERS
    assert ("POST", "/api/precalibration/roll-film") in paths
    assert "/api/precalibration/roll-film" in POST_HANDLERS
    # The roll measure button and the slope match are removed (2026-11-04)
    for removed in ("/api/precalibration/roll-negative/measure", "/api/precalibration/roll-negative/mode"):
        assert ("POST", removed) not in paths and removed not in POST_HANDLERS


def test_film_settings_are_saved_and_give_each_frame_its_correction(tmp_path):
    """User direction, 2026-11-05: film type, "Developed in ECN-2" and the
    light the film is balanced for, with each frame's light."""
    from nkcolor.nikon import process_correction as pc

    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    assert service.film() == {"type": "c41", "ecn2_development": False, "balance": "daylight",
                              "chart_light": "sunlight"}
    # Plain C-41 with no measurement renders as plain Nikon
    assert service.conversion("daylight") is None and not service.needs_base()
    assert service.set_film({"type": "ecn2", "ecn2_development": True, "balance": "tungsten"})
    # ECN-2 film is not "C-41 developed in ECN-2"
    # The charts keep the film's own light until the user picks one
    assert service.film() == {"type": "ecn2", "ecn2_development": False, "balance": "tungsten",
                              "chart_light": "tungsten"}
    assert not service.set_film(service.film())
    # Choosing ECN-2 asks for the film base; before it, each frame uses its own
    assert service.needs_base()
    before = service.conversion("tungsten")
    assert not np.isfinite(before.base).any() and before.process == pc.for_frame("ecn2", False, "tungsten", "tungsten")
    service.commit_measurement(service.begin_measurement(3), calibration())
    assert not service.needs_base()
    daylight, tungsten = service.conversion("daylight"), service.conversion("tungsten")
    assert daylight.process.shift == pc.DAYLIGHT_ON_TUNGSTEN and tungsten.process.shift == (0.0, 0.0, 0.0)
    assert daylight.fingerprint() != tungsten.fingerprint()
    # The roll's measured slope factors replace the constant ones (2026-11-12)
    assert daylight.process.factors == pc.ECN2_SLOPE_FACTORS
    measured = service.conversion("daylight", (0.988, 1.0, 1.219))
    assert measured.process.factors == (0.988, 1.0, 1.219)
    assert measured.fingerprint() != daylight.fingerprint()
    again = RollNegativeService()
    again.bind(tmp_path / "roll")
    assert again.film() == service.film()
    assert RollNegativeStatusResponse.from_mapping(again.status()).to_mapping()["film"] == service.film()
    with pytest.raises(ValueError):
        service.set_film({"type": "e6", "ecn2_development": False, "balance": "daylight"})


@pytest.mark.skipif(not ROLL_250D.exists(), reason="the 250D roll captures are not present")
def test_measure_250d_roll_matches_the_test_tool(tmp_path):
    service = RollNegativeService()
    service.bind(tmp_path)
    paths = sorted(ROLL_250D.glob("*.tiff"))
    read = []
    result = service.measure(paths, on_frame=lambda count, name, details: read.append((count, name, details)))
    # Each frame reports as it is read (user report, 2026-11-07)
    assert [(count, name) for count, name, _ in read] == [(index + 1, path.name) for index, path in enumerate(paths)]
    details = read[0][2]
    assert {"read_ms", "base_ms", "pixels", "scanner", "base", "ok", "reason", "clipped", "counts"} <= set(details)
    json.dumps(details)
    assert result.base_frames == (3, 3, 3)
    assert np.allclose(result.base, (5.244, 5.646, 5.523), atol=0.01)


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
    plain = service.conversion().fingerprint()
    green = np.linspace(0.6, 1.6, 6)
    path = fit_path(np.column_stack((0.737 * green + 0.108, green, 1.010 * green - 0.084)))
    service.set_grey_line(path, {"lift": 0.12, "patches": 6})
    assert service.conversion().grey_line == path
    # With the correction every frame shares the roll black point (2026-10-30)
    assert service.conversion().roll_balance is True
    assert service.grey_line_status() == {"on": True, "summary": {"lift": 0.12, "patches": 6}}
    assert service.status()["grey_line"]["on"] is True
    assert service.conversion().fingerprint() != plain
    assert service.set_grey_line_on(False) is True and service.set_grey_line_on(False) is False
    assert service.conversion().grey_line is None and service.conversion().fingerprint() == plain
    assert service.conversion().roll_balance is False
    again = RollNegativeService()
    again.bind(tmp_path / "roll")
    assert again.grey_line_status()["on"] is False
    again.set_grey_line_on(True)
    assert again.conversion().grey_line == path



def test_the_test_chart_light_reaches_the_grey_line(tmp_path):
    """User direction (2026-11-09): "test charts shot in" tungsten,
    sunlight, flash or overcast. The grey line carries that light's change
    against the film's own light; it is saved with the film settings."""
    from nkcolor.nikon import process_correction as pc
    from nkcolor.nikon.grey_line import fit_path

    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    service.commit_measurement(service.begin_measurement(3), calibration())
    green = np.linspace(0.6, 1.6, 6)
    path = fit_path(np.column_stack((0.737 * green + 0.108, green, 1.010 * green - 0.084)))
    service.set_grey_line(path, {"lift": 0.12, "patches": 6})
    own = service.conversion()
    assert own.grey_line == path and own.grey_line.light == (0.0, 0.0, 0.0)
    assert service.set_film({**service.film(), "chart_light": "tungsten"})
    lit = service.conversion()
    assert lit.grey_line.light == pc.chart_light_change("tungsten", "daylight") == pc.TUNGSTEN_ON_DAYLIGHT
    assert lit.fingerprint() != own.fingerprint()
    # Tungsten film with tungsten charts needs no change
    assert service.set_film({**service.film(), "balance": "tungsten"})
    assert service.conversion().grey_line.light == (0.0, 0.0, 0.0)
    again = RollNegativeService()
    again.bind(tmp_path / "roll")
    assert again.film()["chart_light"] == "tungsten"
    assert RollNegativeStatusResponse.from_mapping(again.status()).to_mapping()["film"] == again.film()
    with pytest.raises(ValueError):
        service.set_film({**service.film(), "chart_light": "moonlight"})
    # The request carries it; an older client without it gets the film's own light
    from nkcolor_webui.models.operations import RollFilmRequest

    request = {"type": "c41", "ecn2_development": False, "balance": "tungsten"}
    assert RollFilmRequest.from_mapping(request).chart_light == "tungsten"
    assert RollFilmRequest.from_mapping({**request, "chart_light": "flash"}).to_mapping()["chart_light"] == "flash"
    with pytest.raises(ValueError):
        RollFilmRequest.from_mapping({**request, "chart_light": "moonlight"})

def test_the_roll_reads_an_own_base_scan_at_nikons_exposures(tmp_path):
    """The LS-8000 scans each channel at its own film base. The roll
    measurement reads the scan as Nikon Scan's exposures would give it."""
    import tifffile

    from nkcolor.nikon.roll_negative import find_film_base
    from nkcolor_webui.services import roll_negative_service

    capture = tmp_path / "capture"
    capture.mkdir()
    size = 24 * roll_negative_service.BASE_STEP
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
    reading, exposures, _profile = RollNegativeService._read_frame(capture)

    names = ("red", "green", "blue")
    assert np.array_equal(exposures, [nikon[name] for name in names])
    scale = np.asarray([nikon[name] / scanned[name] for name in names])
    step = roll_negative_service.BASE_STEP
    expected = np.rint(pixels[::step, ::step].astype(np.float64) * scale).clip(0, 65535)
    assert np.array_equal(reading.value, find_film_base(expected / 65535.0).value)


def test_choosing_ecn2_film_queues_the_film_base_at_once(tmp_path, monkeypatch):
    """Regression (2026-11-05): choosing "Developed in ECN-2" left the status
    idle until a background job began, so the browser did not wait for the
    film base. The request now begins the measurement; the job finishes it."""
    import threading
    from types import SimpleNamespace
    from nkcolor_webui.app import State

    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    queued, seen = [], []

    class LaterQueue:
        def submit(self, label, _priority, run, **_options):
            seen.append(service.status()["state"])
            queued.append(run)

    state = object.__new__(State)
    state.__dict__.update(roll_negative_service=service, work_queue=LaterQueue())
    state.capture_lock = threading.RLock()
    state.project_generation = 1
    monkeypatch.setattr(state, "_roll_analysis_paths", lambda: [tmp_path / "a.tiff"], raising=False)
    monkeypatch.setattr(state, "_rebuild_derived_pixels", lambda generation: None, raising=False)
    monkeypatch.setattr(state, "roll_negative_status", lambda: service.status(), raising=False)
    monkeypatch.setattr(service, "measure", lambda paths, on_frame=None: calibration())
    status = state.set_roll_film({"type": "c41", "ecn2_development": True, "balance": "daylight"})
    assert status["state"] == "queued" and seen == ["queued"]
    queued[0](None)
    assert service.status()["state"] == "ready" and service.base() is not None
    # A roll that has its film base measures nothing
    assert not state.set_roll_film({"type": "ecn2", "ecn2_development": False, "balance": "tungsten"})["state"] == "queued"
    assert len(queued) == 1
