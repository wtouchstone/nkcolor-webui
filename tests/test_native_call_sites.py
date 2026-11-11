"""The server's 8-bit conversions run in Rust and give the same bytes.

User direction, 2026-11-11: port the shipping work code to Rust "with VERY
robust tests to ensure parity". ``EditorPreviewCache.get`` (without output
edits), ``RawPreviewCache.get`` and ``State.client_precalibration_reference``
convert with the native ``rgb16_to_rgb8``. Each test runs the real call site
on real LS-50 and LS-8000 captures three ways: the native path, the NumPy
expression that the server used before, and every step on its Python
reference. All three must give the same pixels and the same bytes.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil

import numpy as np
import pytest

from nkcolor import native_core
from nkcolor_webui import app

REPO = Path(__file__).resolve().parents[2]
LS50_FRAME = (REPO / "images/nikon-capture/ls50/vision3 500t xa berlin roll (low res)"
              / "Olympus XA Vision3 500T Berlin (006).tiff")
LS8000_FRAME = (REPO / "images/nikon-capture/ls8000/500t canon beach ls800"
                / "ETRSi Vision3 500T Cannon Beach(000).tiff")
FRAMES = [pytest.param(LS50_FRAME, id="LS-50"), pytest.param(LS8000_FRAME, id="LS-8000")]


def _numpy_8bit(image):
    """The NumPy expression that the server used before 2026-11-11."""
    return ((np.asarray(image).astype(np.uint32) + 128) // 257).astype(np.uint8)


@pytest.fixture(scope="module")
def native():
    result = native_core.get_native_core("rgb16_to_rgb8")
    if result is None:
        pytest.skip("the test run selects the Python references")
    return result


@pytest.fixture
def recorded_jpeg_pixels(monkeypatch):
    """The 8-bit pixels that each call site gives to the JPEG encoder."""
    pixels = []
    encode = app.encode_jpeg

    def record(rgb8, *args, **kwargs):
        pixels.append(np.array(rgb8, copy=True))
        return encode(rgb8, *args, **kwargs)

    monkeypatch.setattr(app, "encode_jpeg", record)
    return pixels


def _frame(path: Path) -> Path:
    if not path.exists():
        pytest.skip(f"{path} is not present")
    return path


def _three_ways(run, monkeypatch, pixels):
    """``run()`` on the native path, with the old NumPy expression, and on
    the Python references. Return the three results and their 8-bit pixels."""
    results = []
    results.append(run())
    native_pixels = pixels[-1]
    with monkeypatch.context() as patch:
        patch.setattr(app, "rgb16_to_rgb8", _numpy_8bit)
        results.append(run())
    numpy_pixels = pixels[-1]
    with native_core.python_reference_for_tests():
        results.append(run())
    reference_pixels = pixels[-1]
    assert native_pixels.dtype == np.uint8 and native_pixels.ndim == 3
    assert native_pixels.tobytes() == numpy_pixels.tobytes() == reference_pixels.tobytes()
    return results


@pytest.mark.parametrize("path", FRAMES)
@pytest.mark.parametrize("preview_pixels", [280, 1800])
def test_editor_preview_without_output_edits_matches(native, path, preview_pixels, monkeypatch,
                                                     recorded_jpeg_pixels):
    from nkcolor.nikon.edit import NikonEditSession

    frame = _frame(path)
    payload = {"cms": True, "edit_preview_pixels": preview_pixels, "geometry": {"autocrop": False}}

    def run():
        # A new session each time, so that no cache holds the other path's result
        cache = app.EditorPreviewCache(NikonEditSession(frame))
        return cache.get(dict(payload), apply_output=False)

    (found, _), (numpy_jpeg, _), (reference, _) = _three_ways(
        run, monkeypatch, recorded_jpeg_pixels
    )
    assert found[:2] == b"\xff\xd8"
    assert found == numpy_jpeg == reference


@pytest.mark.parametrize("path", FRAMES)
def test_raw_preview_matches(native, path, monkeypatch, recorded_jpeg_pixels):
    from nkcolor.nikon.edit import NikonEditSession

    frame = _frame(path)
    editor = NikonEditSession(frame)

    for source_path in (None, frame):
        def run():
            return app.RawPreviewCache(editor, source_path).get()

        found, numpy_jpeg, reference = _three_ways(run, monkeypatch, recorded_jpeg_pixels)
        assert found == numpy_jpeg == reference


def _link(frame: Path, folder: Path) -> None:
    folder.mkdir()
    try:
        os.link(frame, folder / frame.name)
    except OSError:
        shutil.copy2(frame, folder / frame.name)


@pytest.mark.parametrize("path", FRAMES)
def test_client_precalibration_reference_matches(native, path, tmp_path, monkeypatch):
    frame = _frame(path)
    _link(frame, tmp_path / "roll")
    payload = {"cms": True, "geometry": {"autocrop": False}}
    results = []
    for mode in ("native", "numpy", "python"):
        state = app.State(None, str(tmp_path / "missing-nkscan"), tmp_path / f"data-{mode}",
                          open_library_project=False)
        try:
            state.open_project(tmp_path / "roll")
            item = next(entry for entry in state.library_items() if entry.get("nikon_available"))
            with monkeypatch.context() as patch:
                if mode == "numpy":
                    patch.setattr(app, "rgb16_to_rgb8", _numpy_8bit)
                if mode == "python":
                    with native_core.python_reference_for_tests():
                        results.append(state.client_precalibration_reference(
                            item["id"], dict(payload), quality="draft", apply_source_geometry=False))
                else:
                    results.append(state.client_precalibration_reference(
                        item["id"], dict(payload), quality="draft", apply_source_geometry=False))
        finally:
            state.close()
    (found, found_meta), (numpy_bytes, numpy_meta), (reference, reference_meta) = results
    assert found_meta == numpy_meta == reference_meta
    assert found_meta["shape"][2] == 4
    assert found == numpy_bytes == reference
    rgba = np.frombuffer(found[found_meta["table_bytes"]:], dtype=np.uint8).reshape(found_meta["shape"])
    assert np.all(rgba[..., 3] == 255)
