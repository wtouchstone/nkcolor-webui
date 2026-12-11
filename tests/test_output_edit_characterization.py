"""Saved exact pixels of every output edit. Moved from nkcolor with the stage."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest

from nkcolor.nikon.edit import EditSettings, NikonEditSession
from nkcolor_webui.app import render_preview_with_output
from nkcolor_webui.output_edit import OutputRenderer, OutputSettings
from nkcolor_webui.output_edit.native import native_kernels


SOURCE = np.asarray(
    (
        ((0, 0, 0), (1024, 8192, 32768), (12000, 40000, 60000), (65535, 65535, 65535)),
        ((4000, 3000, 2000), (10000, 20000, 30000), (50000, 25000, 10000), (65000, 100, 32000)),
    ),
    dtype=np.uint16,
)

OUTPUT_CASES = (
    (
        "master-curve",
        {"curves": {"master": [[0, 0], [0.35, 0.2], [0.7, 0.85], [1, 1]]}},
        "db392ba1d77124c9096e8607b82c724b9a0876f58c29f278427a5bf283933d9f",
    ),
    (
        "channel-curves",
        {
            "curves": {
                "red": [[0, 0], [0.4, 0.2], [1, 1]],
                "green": [[0, 0], [0.5, 0.7], [1, 1]],
                "blue": [[0, 0], [0.6, 0.5], [1, 1]],
            }
        },
        "5fc0bc0103bd603957011039faeee28370e0f607a9c565b7a595707781dc81ad",
    ),
    ("brightness", {"brightness": 0.37}, "61856efd743678f870136478683489f29537d12ca5617783119ebd7a9a071427"),
    ("contrast", {"contrast": -0.42}, "50b14798f8e7e149058621944cb91efd554d876cf3f83c936682a32110954e95"),
    ("balance", {"balance": [0.3, -0.25, 0.5]}, "693c50add3385908a2ea4fc940459188e636c3a0a36f548e1dba46979e1aa2af"),
    ("temperature", {"temperature": -0.65}, "c3808f02f2d9dcd39fd58d9389aed91ebc88a8d9f424e6d458f90d079fc08cf5"),
    ("luminance", {"luminance": 0.27}, "2862ce51b78973b7db134d7d6f5e735881e94cb8c478468f18af3b15af09f864"),
    ("saturation", {"saturation": 0.6}, "cd78f9b676c7df420a4a1f3f6789b38277d231511bd804890c47bdb12943013a"),
    ("vibrance", {"vibrance": -0.45}, "ea351a9b773290c495ca9e5bbad2726c6e0f8c4d91974e119c4bba8da3af144d"),
    ("hue", {"hue": 0.18}, "1b202fa706f5ac30e24da42e37aa62482898deee13750007356e73e77c294900"),
    (
        "lch-lightness",
        {"lch": {"lightness": [[0, 0], [0.45, 0.62], [1, 1]]}},
        "2f70702b034b31b61ca72337ac0ff3979fbd724441feab9ad41be3bc5b31b846",
    ),
    (
        "lch-chroma",
        {"lch": {"chroma": [[0, 0], [0.5, 0.72], [1, 1]]}},
        "3c7d1e3b11cb63c564df8b28a440efec550b3c1864b0b3bec37e254f0bc6aa31",
    ),
    (
        "lch-hue",
        {"lch": {"hue": [[0.27, 0.36, 0.2], [0.74, -0.24, 0.15]]}},
        "9bccaf07b4044b7d2687773f3a4976b8a4cabfd0bab15fd3defe65831f13f0e8",
    ),
    (
        "grade-shadows",
        {"grading": {"shadows": [32, 0.55]}},
        "45f76e90c74bcee0f3332ebbd81547f7664456ca1caaf9a1444b8111fcf01035",
    ),
    (
        "grade-midtones",
        {"grading": {"midtones": [184, 0.4]}},
        "325cc955bdae623bad13ea7f5ca0aba808c52510c566d42be7607221f3b90a41",
    ),
    (
        "grade-highlights",
        {"grading": {"highlights": [302, 0.7]}},
        "e6ffbab6128aee86867e77f978bf8b889e6810942c79399d028184e19cfde1cf",
    ),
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
        "hue": [[0.33, 0.16, 0.2], [0.8, -0.12, 0.15]],
    },
    "grading": {
        "shadows": [18, 0.2],
        "midtones": [205, 0.27],
        "highlights": [315, 0.31],
    },
}
COMBINED_SHA256 = "a429981cb834c594d0815f6d088e7b0b0afd66014fe9c05675b78fa60669dc85"


def _digest(image: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()


@pytest.mark.parametrize(("_name", "mapping", "expected"), OUTPUT_CASES)
def test_each_output_control_has_the_saved_exact_pixels(_name, mapping, expected):
    output_settings = OutputSettings.from_mapping(mapping)
    from_edit = OutputSettings.from_edit({"output": mapping, "cms": False})
    renderer = OutputRenderer(backend=None)
    rendered = renderer.apply(SOURCE, output_settings)

    assert _digest(rendered) == expected
    prepared = OutputRenderer().prepare(from_edit)
    assert np.array_equal(
        OutputRenderer().apply(SOURCE, from_edit, prepared=prepared), rendered
    )


def test_combined_output_controls_have_the_saved_exact_pixels():
    settings = OutputSettings.from_mapping(COMBINED_OUTPUT)
    rendered = OutputRenderer(backend=None).apply(SOURCE, settings)

    assert _digest(rendered) == COMBINED_SHA256


def test_straight_added_output_curve_points_are_an_exact_noop():
    straight = [[0, 0], [0.125, 0.125], [0.5, 0.5], [0.875, 0.875], [1, 1]]
    settings = OutputSettings.from_mapping(
        {
            "curves": {
                "master": straight,
                "red": straight,
                "green": straight,
                "blue": straight,
            }
        }
    )

    rendered = OutputRenderer(backend=None).apply(SOURCE, settings)

    assert rendered is SOURCE
    assert np.array_equal(rendered, SOURCE)


def test_output_renderer_native_backend_matches_the_python_backend():
    native = native_kernels("output_edit")
    if native is None:
        pytest.skip("the native core library is not built")
    settings = OutputSettings.from_mapping(COMBINED_OUTPUT)

    expected = OutputRenderer(backend=None).apply(SOURCE, settings)
    actual = OutputRenderer(backend=native).apply(SOURCE, settings)

    assert np.array_equal(actual, expected)


def test_output_stage_runs_after_the_unchanged_nikon_post_cms_pixels():
    capture = Path(__file__).resolve().parents[2] / "images/verification/ls50/complete-20260902"
    if not (capture / "manifest.json").is_file():
        pytest.skip("local LS-50 verification capture is not present")
    session = NikonEditSession(capture)
    identity = EditSettings.from_mapping({"cms": False})
    edited_payload = {"cms": False, "output": COMBINED_OUTPUT}
    edited = EditSettings.from_mapping(edited_payload)

    expected_reductions = {
        "draft": (
            (187, 275, 3),
            "f4fb09fc4203d3d06037b93a6fa47a6eee7fd3f34b61708fef6cafae27a11b1a",
        ),
        "display": (
            (657, 963, 3),
            "09b7df5c57d2f8bac6e9ccb910be999422e0238154f78f7db95e46c8ac29c32f",
        ),
        "editor": (
            (1315, 1927, 3),
            "1265878f5f754da1371473b847f6fd38c1a78f76f64261aa4b5904c1177f1d01",
        ),
    }
    for name, (shape, digest) in expected_reductions.items():
        assert session.sources[name].shape == shape
        assert _digest(session.sources[name]) == digest

    identity_base, _metadata = session.render_preview_base(identity, "draft")
    edited_base, _metadata = session.render_preview_base(edited, "draft")
    expected = OutputRenderer().apply(edited_base, OutputSettings.from_edit(edited_payload))
    expected8 = ((expected.astype(np.uint32) + 128) // 257).astype(np.uint8)
    actual8, _metadata = render_preview_with_output(session, edited_payload, quality="draft")
    post_cms8, _metadata = session.render(edited, "draft")
    identity8, _metadata = session.render(identity, "draft")

    assert np.array_equal(edited_base, identity_base)
    assert np.array_equal(actual8, expected8)
    # nkcolor ignores output edits: its own preview is the post-CMS image.
    assert np.array_equal(post_cms8, identity8)
