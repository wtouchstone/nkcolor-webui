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


def test_a_v1_film_base_with_a_grey_line_is_kept_and_the_line_dropped(tmp_path):
    """The grey line no longer moves the negative (user direction,
    2026-11-18); a roll saved with one keeps its film base and opens
    without it."""
    from nkcolor.nikon.grey_line import fit_path

    green = np.linspace(0.6, 1.6, 6)
    path = fit_path(np.column_stack((0.737 * green + 0.108, green, 1.010 * green - 0.084)))
    _write_v1(tmp_path / "chart", {"path": path.to_mapping(), "on": True, "summary": {}})
    service = RollNegativeService()
    service.bind(tmp_path / "chart")
    conversion = service.conversion()
    assert not hasattr(conversion, "grey_line")
    assert np.allclose(conversion.base, (5.244, 5.646, 5.523))
    assert "grey_line" not in service.status()
    service.set_film({**service.film(), "light_balance": "tungsten"})
    saved = json.loads((tmp_path / "chart" / "roll-negative.json").read_text())
    assert "grey_line" not in saved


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
    assert ("POST", "/api/precalibration/roll-negative/remeasure") in paths
    assert "/api/precalibration/roll-negative/remeasure" in POST_HANDLERS
    assert ("POST", "/api/precalibration/roll-negative/clear") in paths
    assert "/api/precalibration/roll-negative/clear" in POST_HANDLERS
    # Legacy measure/mode routes stay removed (2026-11-04)
    for removed in ("/api/precalibration/roll-negative/measure", "/api/precalibration/roll-negative/mode"):
        assert ("POST", removed) not in paths and removed not in POST_HANDLERS


def test_film_settings_are_saved_and_give_each_frame_its_correction(tmp_path):
    """Outcome-based roll settings: align_base, anchor_black, slopes, and
    light_balance (2026-12-15)."""
    from nkcolor.nikon import process_correction as pc

    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    assert service.film() == {
        "align_base": False, "anchor_black": False,
        "slopes": "nikon_c41", "light_balance": "off",
    }
    # Defaults with no measurement render as plain Nikon
    assert service.conversion("daylight") is None and not service.needs_base()
    assert service.set_film({
        "align_base": True, "anchor_black": False,
        "slopes": "ecn2", "light_balance": "tungsten",
    })
    assert service.film() == {
        "align_base": True, "anchor_black": False,
        "slopes": "ecn2", "light_balance": "tungsten",
    }
    assert not service.set_film(service.film())
    assert service.needs_base()
    before = service.conversion("tungsten")
    assert not np.isfinite(before.base).any() and before.process == pc.for_settings(
        True, False, "ecn2", "tungsten", "tungsten"
    )
    service.commit_measurement(service.begin_measurement(3), calibration())
    assert not service.needs_base()
    daylight, tungsten = service.conversion("daylight"), service.conversion("tungsten")
    assert daylight.process.shift == pc.DAYLIGHT_ON_TUNGSTEN and tungsten.process.shift == (0.0, 0.0, 0.0)
    assert daylight.fingerprint() != tungsten.fingerprint()
    assert daylight.process.factors == pc.ECN2_SLOPE_FACTORS
    # Measured slopes do not stack linear slope factors on top of density curves
    service.set_film({**service.film(), "slopes": "measured"})
    assert service.conversion("daylight").process.factors == (1.0, 1.0, 1.0)
    # Clear removes the saved base while keeping roll settings
    assert service.clear_measurement()
    assert service.base() is None and service.status()["measured"] is False
    assert service.film()["slopes"] == "measured"
    again = RollNegativeService()
    again.bind(tmp_path / "roll")
    assert again.film() == service.film()
    assert RollNegativeStatusResponse.from_mapping(again.status()).to_mapping()["film"] == service.film()
    with pytest.raises(ValueError):
        service.set_film({"align_base": False, "anchor_black": False, "slopes": "bogus", "light_balance": "off"})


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
    assert details["source"] == "meter"
    assert np.allclose(result.base, (5.244, 5.646, 5.523), atol=0.02)


def test_the_roll_conversion_carries_only_the_base_and_the_process_correction(tmp_path):
    """User direction (2026-11-18): the test chart greys go into the density
    curves, so the roll conversion has no grey line of its own."""
    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    service.commit_measurement(service.begin_measurement(3), calibration())
    assert not hasattr(service, "set_grey_line") and not hasattr(service, "set_grey_line_on")
    conversion = service.conversion()
    assert conversion.process is None
    service.set_film({**service.film(), "align_base": True})
    assert service.conversion().process is not None and service.conversion().process.active


def test_a_saved_test_chart_light_is_dropped(tmp_path):
    """Legacy chart_light is ignored; legacy RollFilmRequest migrates cleanly."""
    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    service.commit_measurement(service.begin_measurement(3), calibration())
    own = service.conversion().fingerprint()
    assert not service.set_film({**service.film(), "chart_light": "tungsten"})
    assert "chart_light" not in service.film()
    assert service.conversion().fingerprint() == own
    assert RollNegativeStatusResponse.from_mapping(service.status()).to_mapping()["film"] == service.film()
    from nkcolor_webui.models.operations import RollFilmRequest

    legacy = {"type": "c41", "ecn2_development": False, "balance": "tungsten"}
    assert RollFilmRequest.from_mapping({**legacy, "chart_light": "flash"}).to_mapping() == {
        "align_base": False, "anchor_black": False,
        "slopes": "nikon_c41", "light_balance": "tungsten",
    }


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
    measured = RollCalibration(base=(5.244, 5.646, 5.523), base_frames=(1, 1, 1), frame_count=1,
                               frames=({"name": "a.tiff"},))
    monkeypatch.setattr(service, "measure", lambda paths, on_frame=None: measured)
    monkeypatch.setattr(state, "precalibration_enabled", lambda: True, raising=False)
    status = state.set_roll_film({"type": "c41", "ecn2_development": True, "balance": "daylight"})
    assert status["state"] == "queued" and seen == ["queued"]
    queued[0](None)
    assert service.status()["state"] == "ready" and service.base() is not None
    # A roll that has its film base measures nothing
    assert not state.set_roll_film({"type": "ecn2", "ecn2_development": False, "balance": "tungsten"})["state"] == "queued"
    assert len(queued) == 1


def test_a_film_base_from_other_frames_is_measured_again(tmp_path):
    """User direction, 2026-11-21: "base should remeasure as more info comes
    in". The Windows roll kept a base measured on its first frame after 14
    more were scanned."""
    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    service.set_film({"type": "ecn2", "ecn2_development": False, "balance": "daylight"})
    one = RollCalibration(base=(5.2, 5.6, 5.5), base_frames=(1, 1, 1), frame_count=1,
                          frames=({"name": "Roll (001).tiff"},))
    service.commit_measurement(service.begin_measurement(1), one)
    assert not service.needs_base([tmp_path / "Roll (001).tiff"])
    assert service.needs_base([tmp_path / "Roll (001).tiff", tmp_path / "Roll (002).tiff"])
    service.set_film({"type": "c41", "ecn2_development": False, "balance": "daylight"})
    assert not service.needs_base([tmp_path / "Roll (001).tiff", tmp_path / "Roll (002).tiff"])


def test_a_new_frame_queues_a_new_film_base_measurement(tmp_path):
    from types import SimpleNamespace
    from nkcolor_webui import app

    queued = []
    state = app.State.__new__(app.State)
    service = RollNegativeService()
    service.bind(tmp_path / "roll")
    service.set_film({"type": "ecn2", "ecn2_development": False, "balance": "daylight"})
    service.commit_measurement(service.begin_measurement(1), RollCalibration(
        base=(5.2, 5.6, 5.5), base_frames=(1, 1, 1), frame_count=1, frames=({"name": "a.tiff"},)))
    frames = [tmp_path / "a.tiff"]
    state.__dict__.update(
        roll_negative_service=service,
        work_queue=SimpleNamespace(submit=lambda name, *a, **k: queued.append(name)),
    )
    state.precalibration_enabled = lambda: True
    state._roll_analysis_paths = lambda: list(frames)
    assert state._check_roll_base(1, "test") is False and queued == []
    frames.append(tmp_path / "b.tiff")
    assert state._check_roll_base(1, "frame added") is True
    assert queued == ["Measure roll film base"]
    # One measurement at a time; the measurement checks again when it ends
    assert state._check_roll_base(1, "frame added") is False


def test_clear_measurement_resets_saved_base_without_versioning(tmp_path):
    """Clearing a saved roll base drops the measurement while keeping film settings."""
    folder = tmp_path / "clear-roll"
    folder.mkdir()
    service = RollNegativeService()
    service.bind(folder)
    service.set_film({
        "align_base": True, "anchor_black": False,
        "slopes": "measured", "light_balance": "tungsten",
    })
    service.commit_measurement(service.begin_measurement(1), RollCalibration(
        base=(5.1, 5.5, 5.6), base_frames=(1, 1, 1), frame_count=1,
        frames=({"name": "a.tiff"},),
    ))
    paths = [tmp_path / "a.tiff"]
    assert not service.needs_base(paths)
    assert service.clear_measurement()
    assert service.base() is None
    assert service.needs_base(paths)
    assert service.needs_base(paths, for_analysis=True)
    assert service.film()["slopes"] == "measured"
    assert service.film()["light_balance"] == "tungsten"

