"""Pre-calibration is an experimental preference, off by default.

User direction, 2026-11-09: "pre-cal tab needs to be a setting that is
entirely toggleable. NO precalibratin code should run if the UI is set to off.
i want this release to be basically \"nikonscan but headless\" so pre-cal
should be under experimental settings in preferences".
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil

import pytest

from nkcolor.nikon import edit as nikon_edit
from nkcolor.nikon import grey_line, precalibration, process_correction
from nkcolor_webui import app
from nkcolor_webui.routes.dispatcher import PRECALIBRATION_PATHS, RouteDispatcher
from nkcolor_webui.routes.primitives import HttpRequest
from nkcolor_webui.services.roll_negative_service import RollNegativeService

REPO = Path(__file__).resolve().parents[2]
LONDON = REPO / "images/nikon-capture/ls50/vision3 250d london roll"
CURVE = {name: [[0, 0], [0.5, 0.4], [1, 1]] for name in ("red", "green", "blue")}


def _state(tmp_path):
    return app.State(None, str(tmp_path / "missing-nkscan"), tmp_path / "data", open_library_project=False)


def _set_precalibration(state, on):
    state.update_shared_ui_state({
        "author": "test",
        "state": {
            "schema": app.SHARED_STATE_SCHEMA,
            "preferences": {"experimental": {"precalibration": on}},
        },
    })


def test_pre_calibration_is_off_by_default_and_the_preference_round_trips(tmp_path):
    state = _state(tmp_path)
    try:
        assert app.DEFAULT_PREFERENCES["experimental"] == {"precalibration": False}
        assert state.precalibration_enabled() is False
        _set_precalibration(state, True)
        assert state.precalibration_enabled() is True
        assert state.shared_ui_state()["state"]["preferences"]["experimental"] == {"precalibration": True}
        _set_precalibration(state, False)
        assert state.precalibration_enabled() is False
        # Anything but true is off
        sanitized = app.sanitize_shared_state({"preferences": {"experimental": {"precalibration": "yes"}}})
        assert sanitized["preferences"]["experimental"] == {"precalibration": False}
    finally:
        state.close()


def test_off_drops_pre_calibration_settings_from_render_requests(tmp_path):
    state = _state(tmp_path)
    try:
        request = {"curves": CURVE, "matrix": [[1, 0.1, 0], [0, 1, 0], [0, 0, 1]],
                   "density_bounds": [[0, 1]] * 3, "shadow_rolloff": True, "cms": False,
                   "analysis_rect": [0, 0, 1, 1]}
        assert state.render_payload(request) == {"cms": False, "analysis_rect": [0, 0, 1, 1]}
        _set_precalibration(state, True)
        assert state.render_payload(request) == request
    finally:
        state.close()


@pytest.mark.parametrize("action", [
    lambda state: state.set_roll_film({"type": "ecn2", "ecn2_development": False, "balance": "daylight"}),
    lambda state: state.queue_roll_analysis(),
    lambda state: state.queue_roll_neutralize(),
    lambda state: state.set_roll_frame_light("capture", "daylight"),
    lambda state: state.set_grey_line_on(True),
    lambda state: state.set_test_chart("capture", [[0, 0], [1, 0], [1, 1], [0, 1]], []),
    lambda state: state.test_chart_image("capture"),
    lambda state: state.current_histograms(),
])
def test_off_refuses_every_pre_calibration_action(tmp_path, action):
    state = _state(tmp_path)
    try:
        with pytest.raises(LookupError):
            action(state)
    finally:
        state.close()


def test_off_gives_no_roll_conversion_even_with_a_measured_roll(tmp_path, monkeypatch):
    state = _state(tmp_path)
    try:
        monkeypatch.setattr(RollNegativeService, "conversion", lambda self, light: pytest.fail("roll conversion ran"))
        item = {"process": "negative", "nikon_available": True, "path": str(tmp_path / "frame.tiff")}
        assert state._roll_conversion_for_item(item) is None
    finally:
        state.close()


@pytest.mark.skipif(not LONDON.exists(), reason="the London 250D roll is not present")
def test_off_prepares_and_renders_a_nikon_frame_without_any_pre_calibration_code(tmp_path, monkeypatch):
    roll = tmp_path / "roll"
    roll.mkdir()
    frame = sorted(LONDON.glob("*.tiff"))[0]
    try:
        os.link(frame, roll / frame.name)
    except OSError:
        shutil.copy2(frame, roll / frame.name)

    ran = []

    def forbidden(name):
        def call(*_args, **_kwargs):
            ran.append(name)
            raise AssertionError(f"pre-calibration code ran: {name}")
        return call

    for module, name in (
        (precalibration, "correct_linear"),
        (nikon_edit, "correct_linear"),
        (nikon_edit, "shared_relative_density_bounds"),
        (process_correction, "tables"),
        (grey_line, "tables"),
    ):
        monkeypatch.setattr(module, name, forbidden(f"{module.__name__}.{name}"))
    monkeypatch.setattr(nikon_edit.NikonEditSession, "density_bounds_for_crop", forbidden("density_bounds_for_crop"))
    monkeypatch.setattr(app.State, "_item_density_bounds", forbidden("_item_density_bounds"))
    monkeypatch.setattr(RollNegativeService, "conversion", forbidden("roll conversion"))

    state = _state(tmp_path)
    try:
        state.open_project(roll)
        item = next(entry for entry in state.library_items() if entry.get("nikon_available"))
        # Saved pre-calibration curves stay saved, but nothing applies them
        state.update_shared_ui_state({
            "author": "test",
            "state": {"schema": app.SHARED_STATE_SCHEMA, "edit": {"curves": CURVE}},
        })
        state.open_capture(item["id"])
        thumbnail = state.capture_edited_thumbnail(item["id"])
        assert thumbnail[:2] == b"\xff\xd8"
        assert state.captures[item["id"]]["density_bounds"] == [list(row) for row in app.NIKON_ONLY_DENSITY_BOUNDS]
        assert state.project_density_bounds().tolist() == [list(row) for row in app.NIKON_ONLY_DENSITY_BOUNDS]
        assert ran == []
    finally:
        state.close()


def test_off_pre_calibration_routes_do_not_exist(tmp_path):
    """User direction, 2026-11-09: "there should be no disabled text because
    it doesn't exist". Off, every pre-calibration route answers as unknown."""
    state = _state(tmp_path)
    try:
        dispatcher = RouteDispatcher(state, static_root=tmp_path, token="t",
                                     geometry_handler=lambda *a, **k: None, timing_header=lambda *a: None)
        for path in sorted(PRECALIBRATION_PATHS):
            for method in ("GET", "POST"):
                assert dispatcher.dispatch(HttpRequest(method=method, path=path, query={}, json={})) is None
    finally:
        state.close()
