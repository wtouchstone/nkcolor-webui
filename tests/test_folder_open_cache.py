"""A second folder open uses what the first one measured (2026-11-12).

User, 2026-11-12: "fix all of them", about the Windows server profile
(`diagnostics/perf-profile/FINDINGS.md`). Each folder open prepared every
frame again: it measured the density bounds again (39 % of the prepare time)
and opened every saved preview array (25 %). A frame now keeps its density
bounds with a key of what they depend on, and its previews are read when a
step first uses them.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil

import numpy as np
import pytest

from nkcolor.lazy_sources import LazySources
from nkcolor.nikon import edit as nikon_edit
from nkcolor_webui import app

REPO = Path(__file__).resolve().parents[2]
LONDON = REPO / "images/nikon-capture/ls50/vision3 250d london roll"


def _state(tmp_path):
    return app.State(None, str(tmp_path / "missing-nkscan"), tmp_path / "data", open_library_project=False)


def _precalibration_on(state):
    state.update_shared_ui_state({
        "author": "test",
        "state": {
            "schema": app.SHARED_STATE_SCHEMA,
            "preferences": {"experimental": {"precalibration": True}},
        },
    })


@pytest.mark.skipif(not LONDON.exists(), reason="the London 250D roll is not present")
def test_second_open_reuses_density_bounds_and_reads_no_preview(tmp_path, monkeypatch):
    roll = tmp_path / "roll"
    roll.mkdir()
    frame = sorted(LONDON.glob("*.tiff"))[0]
    try:
        os.link(frame, roll / frame.name)
    except OSError:
        shutil.copy2(frame, roll / frame.name)

    measured = []
    original = nikon_edit.NikonEditSession.density_bounds_for_crop

    def counting(self, crop_bounds):
        measured.append(tuple(crop_bounds))
        return original(self, crop_bounds)

    monkeypatch.setattr(nikon_edit.NikonEditSession, "density_bounds_for_crop", counting)

    first_state = _state(tmp_path)
    try:
        _precalibration_on(first_state)
        first_state.open_project(roll)
        item = next(entry for entry in first_state.library_items() if entry.get("nikon_available"))
        first = first_state._prepare_capture_context(item["id"], banding=False)
        first_bounds = list(first_state.captures[item["id"]]["density_bounds"])
    finally:
        first_state.close()
    assert len(measured) >= 1
    count = len(measured)

    second_state = _state(tmp_path)
    try:
        _precalibration_on(second_state)
        second_state.open_project(roll, select_first=False)
        second = second_state._prepare_capture_context(item["id"], banding=False)
        editor = second["editor"]
        assert len(measured) == count
        assert second_state.captures[item["id"]]["density_bounds"] == first_bounds
        # Nothing has asked for the preview pixels yet
        assert isinstance(editor.sources, LazySources)
        assert not any(editor.sources.loaded(quality) for quality in ("draft", "display", "editor"))
        # The first use reads the same pixels as the first open made
        assert np.array_equal(editor.sources["display"], first["editor"].sources["display"])
        # A new crop measures again
        bounds = second_state.captures[item["id"]]["density_bounds"]
        crop_measured = editor.density_bounds_for_crop((0.1, 0.1, 0.6, 0.6))
        assert len(measured) == count + 1
        assert crop_measured.shape == (3, 2)
        assert bounds == first_bounds
    finally:
        second_state.close()


GOLD = REPO / "images/nikon-capture/ls8000/ETRSi Gold 200 Lakehouse Trip Legolas Pics"


@pytest.mark.skipif(not GOLD.exists(), reason="the Gold 200 LS-8000 roll is not present")
def test_a_banding_corrected_frame_opens_from_its_saved_previews(tmp_path, monkeypatch):
    """Defect, 2026-11-18 / 2026-11-21: a banding-corrected frame never used
    or wrote the prepared store, so every first open read and corrected the
    whole 360 MB scan (8.6-35 s on the Windows server), and the session kept
    the full scan in memory."""
    roll = tmp_path / "roll"
    roll.mkdir()
    frame = sorted(GOLD.glob("*.tiff"))[0]
    try:
        os.link(frame, roll / frame.name)
    except OSError:
        shutil.copy2(frame, roll / frame.name)

    reads = []
    original = nikon_edit.NikonEditSession._read_full_source

    def counting(self):
        reads.append(self.source_revision)
        return original(self)

    monkeypatch.setattr(nikon_edit.NikonEditSession, "_read_full_source", counting)

    first_state = _state(tmp_path)
    try:
        _precalibration_on(first_state)
        first_state.open_project(roll, select_first=False)
        item = next(entry for entry in first_state.library_items() if entry.get("nikon_available"))
        assert first_state._banding_applies(item["id"])
        first = first_state._prepare_capture_context(item["id"], banding=True)
        assert first["banding"] is True
        assert first["editor"]._full_source is None
        display = np.array(first["editor"].sources["display"])
    finally:
        first_state.close()
    count = len(reads)

    second_state = _state(tmp_path)
    try:
        _precalibration_on(second_state)
        second_state.open_project(roll, select_first=False)
        second = second_state._prepare_capture_context(item["id"], banding=True)
        editor = second["editor"]
        assert second["banding"] is True
        assert len(reads) == count
        assert isinstance(editor.sources, LazySources)
        assert np.array_equal(editor.sources["display"], display)
        assert editor._headroom_grid is not None
    finally:
        second_state.close()


@pytest.mark.skipif(not LONDON.exists(), reason="the London 250D roll is not present")
def test_a_light_change_during_preparation_is_not_lost(tmp_path, monkeypatch):
    """User report, 2026-11-25: "i clicked the light toggle on 02-3. it
    switched to looking kinda neutral, i go to edit. i watch it flash back to
    SUPER WARM". A preparation that started before a light change stored
    its context, built with the old light, after the change had cleared the
    frame's contexts. The frame then rendered with the old light."""
    import numpy as np
    from nkcolor.nikon import process_correction
    from nkcolor.nikon.roll_negative import RollConversion

    roll = tmp_path / "roll"
    roll.mkdir()
    frame = sorted(LONDON.glob("*.tiff"))[0]
    try:
        os.link(frame, roll / frame.name)
    except OSError:
        shutil.copy2(frame, roll / frame.name)
    light = {"value": "daylight"}

    def conversion(_item):
        return RollConversion(base=np.full(3, np.nan), process=process_correction.for_frame(
            "ecn2", False, "tungsten", light["value"]))

    original = nikon_edit.NikonEditSession.density_bounds_for_crop
    changed = []

    def change_light_once(self, crop_bounds):
        # The user changes the frame's light while it is being prepared
        if not changed:
            changed.append(True)
            light["value"] = "tungsten"
        return original(self, crop_bounds)

    monkeypatch.setattr(nikon_edit.NikonEditSession, "density_bounds_for_crop", change_light_once)
    state = _state(tmp_path)
    try:
        _precalibration_on(state)
        state.open_project(roll, select_first=False)
        monkeypatch.setattr(state, "_roll_conversion_for_item", conversion)
        item = next(entry for entry in state.library_items() if entry.get("nikon_available"))
        state.editor_service.remove_context(item["id"])
        context = state._prepare_capture_context(item["id"], banding=False)
        assert changed
        assert context["editor"].roll_conversion.fingerprint() == conversion(item).fingerprint()
        stored = state.editor_service.get_context(app.context_key(item["id"]) if hasattr(app, "context_key") else item["id"])
        assert stored is context
    finally:
        state.close()
