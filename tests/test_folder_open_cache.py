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
