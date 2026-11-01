from __future__ import annotations

import numpy as np
import tifffile

from nkcolor.image import block_average_python
from nkcolor.nikon.edit import EditSettings, NikonEditSession
from nkcolor_webui.app import render_preview_with_output
from nkcolor_webui.file_editor import FileEditSession
from nkcolor_webui.output_edit import OutputRenderer, OutputSettings


SOURCE = np.asarray(
    (
        ((0, 0, 0), (1024, 8192, 32768), (12000, 40000, 60000), (65535, 65535, 65535)),
        ((4000, 3000, 2000), (10000, 20000, 30000), (50000, 25000, 10000), (65000, 100, 32000)),
    ),
    dtype=np.uint16,
)

COMBINED_OUTPUT = {
    "curves": {
        "master": [[0, 0], [0.3, 0.2], [0.72, 0.86], [1, 1]],
        "red": [[0, 0], [0.5, 0.58], [1, 1]],
        "green": [[0, 0], [0.4, 0.31], [1, 1]],
        "blue": [[0, 0], [0.65, 0.78], [1, 1]],
    },
    "brightness": 0.13,
    "contrast": 0.24,
    "balance": [0.08, -0.12, 0.19],
    "temperature": -0.2,
    "luminance": 0.11,
    "saturation": 0.21,
    "vibrance": 0.17,
    "hue": -0.08,
    "lch": {
        "lightness": [[0, 0], [0.5, 0.57], [1, 1]],
        "chroma": [[0, 0], [0.45, 0.37], [1, 1]],
        "hue": [[0, 0.5], [0.33, 0.58], [0.8, 0.44], [1, 0.5]],
    },
    "grading": {
        "shadows": [18, 0.2],
        "midtones": [205, 0.27],
        "highlights": [315, 0.31],
    },
}


def test_file_editor_uses_composition_instead_of_the_nikon_session():
    assert NikonEditSession not in FileEditSession.__mro__


def test_positive_file_render_applies_shared_output_at_16_bit_precision(tmp_path):
    path = tmp_path / "positive.tiff"
    tifffile.imwrite(path, SOURCE, photometric="rgb", metadata=None)
    session = FileEditSession(
        path,
        "positive",
        draft_size=8,
        display_size=8,
        editor_size=8,
    )
    payload = {"cms": False, "output": COMBINED_OUTPUT}
    settings = OutputSettings.from_edit(payload)
    expected16 = OutputRenderer().apply(SOURCE, settings)
    expected8 = ((expected16.astype(np.uint32) + 128) // 257).astype(np.uint8)

    base, _metadata = session.render_post_cms(EditSettings.from_mapping(payload), "display")
    actual, metadata = render_preview_with_output(session, payload, quality="display")

    assert np.array_equal(base, SOURCE)
    assert np.array_equal(actual, expected8)
    assert metadata["shape"] == [2, 4, 3]
    assert not hasattr(session, "apply_output")


def test_file_full_render_reports_source_and_inversion_times(tmp_path):
    path = tmp_path / "positive.tiff"
    tifffile.imwrite(path, SOURCE, photometric="rgb", metadata=None)
    session = FileEditSession(
        path,
        "positive",
        draft_size=8,
        display_size=8,
        editor_size=8,
    )

    output, metadata = session.render_full_base(
        EditSettings.from_mapping({"cms": False})
    )

    assert np.array_equal(output, SOURCE)
    assert metadata["timings_ms"]["source"] >= 0
    assert metadata["timings_ms"]["inversion"] >= 0


def test_file_session_reduced_sources_have_the_saved_exact_pixels(tmp_path):
    source = np.arange(5 * 7 * 3, dtype=np.uint16).reshape(5, 7, 3)
    path = tmp_path / "positive.tiff"
    tifffile.imwrite(path, source, photometric="rgb", metadata=None)

    session = FileEditSession(
        path,
        "positive",
        draft_size=3,
        display_size=3,
        editor_size=3,
    )
    expected = np.asarray(
        (
            ((12, 13, 14), (18, 19, 20), (24, 25, 26)),
            ((54, 55, 56), (60, 61, 62), (66, 67, 68)),
        ),
        dtype=np.uint16,
    )

    assert np.array_equal(block_average_python(source, 3), expected)
    assert np.array_equal(session.sources["draft"], expected)
    assert np.array_equal(session.sources["display"], expected)
    assert np.array_equal(session.sources["editor"], expected)


def test_file_session_straight_added_output_points_are_an_exact_noop(tmp_path):
    path = tmp_path / "positive.tiff"
    tifffile.imwrite(path, SOURCE, photometric="rgb", metadata=None)
    session = FileEditSession(
        path,
        "positive",
        draft_size=8,
        display_size=8,
        editor_size=8,
    )
    straight = [[0, 0], [0.2, 0.2], [0.5, 0.5], [0.8, 0.8], [1, 1]]
    payload = {
        "cms": False,
        "output": {
            "curves": {
                "master": straight,
                "red": straight,
                "green": straight,
                "blue": straight,
            }
        },
    }
    expected = ((SOURCE.astype(np.uint32) + 128) // 257).astype(np.uint8)

    actual, _metadata = render_preview_with_output(session, payload, quality="display")

    assert np.array_equal(actual, expected)
