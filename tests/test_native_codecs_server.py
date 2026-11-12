"""The server's encoders and reductions run in the native library and give
the bytes of the Python references (port step 4, 2026-11-11).

Each test runs one server path twice: with the native library, and with
``native_core.python_reference_for_tests()``, which selects the OpenCV,
imagecodecs, tifffile and zlib calls of ``nkcolor.codecs_reference``. The
written files must be identical byte for byte.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from nkcolor import native_codecs, native_core
from nkcolor_webui.models.operations import ExportEncoding
from nkcolor_webui.services.export_service import write_export_image

HAVE_IMAGECODECS = importlib.util.find_spec("imagecodecs") is not None


@pytest.fixture(autouse=True)
def native_library():
    if native_core.get_native_core(native_codecs.JPEG) is None:
        pytest.skip("the test run selects the Python references")


def _picture(seed: int, dtype, height: int = 53, width: int = 71) -> np.ndarray:
    rng = np.random.default_rng(seed)
    top = 255 if dtype == np.uint8 else 65535
    y, x = np.mgrid[0:height, 0:width]
    base = np.stack([x * top // max(width - 1, 1), y * top // max(height - 1, 1),
                     (x + y) * top // max(width + height - 2, 1)], axis=-1)
    noise = rng.integers(-top // 50, top // 50 + 1, base.shape)
    return np.clip(base + noise, 0, top).astype(dtype)


def _both(run) -> tuple:
    native = run()
    with native_core.python_reference_for_tests():
        reference = run()
    return native, reference


#: Every export setting that the native library writes, and the bit depths
#: that each format takes.
EXPORT_CASES = (
    [("tiff", {"compression": c}, depth) for c in ("none", "deflate", "lzw", "zstd")
     for depth in (8, 16)]
    + [("png", {"level": level}, depth) for level in (0, 1, 3, 6, 9) for depth in (8, 16)]
    + [("jpeg", {"quality": q, "chroma": c}, 8) for q in (1, 75, 92, 100)
       for c in ("444", "422", "420")]
    + [("webp", {"lossless": False, "quality": q, "effort": e}, 8)
       for q in (1, 60, 90, 100) for e in (0, 4, 6)]
    + [("webp", {"lossless": True, "quality": 90, "effort": e}, 8) for e in (0, 3, 6)]
)


@pytest.mark.parametrize(("format_name", "settings", "depth"), EXPORT_CASES)
def test_export_writer_matches_the_python_reference(tmp_path, format_name, settings, depth):
    # Without imagecodecs, tifffile writes Deflate with zlib, not with the
    # libdeflate of the shipped build.
    needs_codecs = format_name in ("jpeg", "webp") or settings.get("compression") in (
        "deflate", "lzw", "zstd"
    )
    if needs_codecs and not HAVE_IMAGECODECS:
        pytest.skip("the Python reference needs imagecodecs")
    encoding = ExportEncoding.from_mapping(format_name, settings)
    image = _picture(depth, np.uint8 if depth == 8 else np.uint16)
    paths = iter([tmp_path / "native", tmp_path / "reference"])

    def run():
        path = next(paths)
        write_export_image(path, image, format_name, encoding, depth)
        return path.read_bytes()

    native, reference = _both(run)
    assert native == reference


@pytest.mark.parametrize(
    ("format_name", "bit_depth", "encoding"),
    [
        ("tiff", 16, {"compression": "deflate"}),
        ("tiff", 16, {"compression": "none"}),
        ("tiff", 8, {"compression": "lzw"}),
        ("tiff", 8, {"compression": "zstd"}),
        ("png", 16, {"level": 3}),
        ("png", 8, {"level": 9}),
        ("jpeg", 8, {"quality": 92, "chroma": "444"}),
        ("jpeg", 8, {"quality": 80, "chroma": "420"}),
        ("webp", 8, {"lossless": False, "quality": 90, "effort": 4}),
        ("webp", 8, {"lossless": True, "quality": 90, "effort": 4}),
    ],
)
def test_export_route_round_trip_matches_the_python_reference(tmp_path, format_name, bit_depth, encoding):
    """``State.export_images``, the work of ``POST /api/export``, from a packed
    negative to the written file: the whole render, then the encoder."""
    needs_codecs = format_name in ("jpeg", "webp") or encoding.get("compression") in (
        "deflate", "lzw", "zstd"
    )
    if needs_codecs and not HAVE_IMAGECODECS:
        pytest.skip("the Python reference needs imagecodecs")
    from nkcolor_webui.app import State
    from test_project import _write_packed

    _write_packed(tmp_path / "negative.tiff")
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    try:
        item = state.library_items()[0]
        folders = iter([tmp_path / "native", tmp_path / "reference"])

        def run():
            result = state.export_images({
                "items": [{
                    "id": item["id"],
                    "edit": {
                        "cms": False,
                        "geometry": {"autocrop": False, "crop_modified": True, "crop": [0, 0, 1, 1]},
                    },
                }],
                "folder": str(next(folders)),
                "format": format_name,
                "bit_depth": bit_depth,
                "encoding": encoding,
            })
            return Path(result["files"][0]["path"]).read_bytes()

        native, reference = _both(run)
    finally:
        state.close()
    assert native == reference
    assert len(native) > 0


def test_thumbnails_match_the_python_reference(tmp_path):
    from nkcolor_webui.app import State
    from test_project import _write_packed

    _write_packed(tmp_path / "negative.tiff")
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    try:
        item = state.library_items()[0]

        def run():
            state.captures[item["id"]].pop("thumbnail_bytes", None)
            plain = state.capture_thumbnail(item["id"])
            edited = state.capture_edited_thumbnail(item["id"])
            return plain, edited

        native, reference = _both(run)
    finally:
        state.close()
    assert native == reference


@pytest.mark.parametrize("compression", [1, 3, 4, 9])
def test_render_png_matches_the_python_reference(compression):
    from nkcolor_webui.app import encode_png

    image = _picture(compression, np.uint8, 61, 47)
    native, reference = _both(lambda: encode_png(image, compression))
    assert native == reference


def test_banding_plot_png_matches_opencv(tmp_path):
    from nkcolor_webui.services import banding_diagnostics_service as diagnostics

    image = _picture(4, np.uint8, 120, 300)
    paths = iter([tmp_path / "native.png", tmp_path / "reference.png"])

    def run():
        path = next(paths)
        diagnostics._write_png(path, image)
        return path.read_bytes()

    native, reference = _both(run)
    assert native == reference


@pytest.mark.parametrize("quality", [72, 86, 92])
def test_preview_jpeg_and_reductions_match_the_python_reference(quality):
    from nkcolor_webui.image_primitives import encode_jpeg

    image = _picture(quality, np.uint8, 517, 777)

    def run():
        reduced = native_codecs.resize_area(image, fx=480 / 777, fy=480 / 777)
        data = encode_jpeg(reduced, quality)
        return reduced.tobytes(), data, native_codecs.decode_jpeg(data).tobytes()

    native, reference = _both(run)
    assert native == reference


def test_status_reports_the_codec_steps_as_native():
    steps = native_core.native_status()["steps"]
    for name in ("resize_area", "jpeg", "png", "tiff_export", "webp"):
        assert steps[name]["implementation"] == "native"
        assert steps[name]["exact"] is True
