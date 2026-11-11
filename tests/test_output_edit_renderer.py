"""The output-edit stage renderer, moved out of nkcolor (user direction 2026-10-09).

The curves tool and the other output edits run after the inversion and CMS.
They must not live in or depend on nkcolor.
"""

from __future__ import annotations

import ast
import copy
from pathlib import Path

import numpy as np
import pytest

from nkcolor.nikon.edit import EditSettings, NikonEditSession
from nkcolor_webui.models import EditInput
from nkcolor_webui.output_edit import (
    OutputRenderer,
    OutputSettings,
    apply_hue_curve,
    apply_lch_edits,
    apply_tables_python,
    default_output_renderer,
    hue_curve_shift,
    lch_is_identity,
)
from nkcolor_webui.output_edit.native import native_kernels


PACKAGE = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "output_edit"


def _image() -> np.ndarray:
    values = np.arange(19 * 23 * 3, dtype=np.uint32).reshape(19, 23, 3)
    image = ((values * 7919 + values * values * 17) % 65536).astype(np.uint16)
    image[0, 0] = (0, 0, 0)
    image[0, 1] = (65535, 65535, 65535)
    image[0, 2] = (1, 32768, 65534)
    return image


CONTROL_CASES = [
    pytest.param({}, id="identity"),
    pytest.param({"curves": {"master": [[0, 0], [0.42, 0.31], [1, 1]]}}, id="master-curve"),
    pytest.param({"curves": {"red": [[0, 0], [0.55, 0.68], [1, 1]]}}, id="channel-curve"),
    pytest.param({"brightness": 0.37}, id="brightness"),
    pytest.param({"contrast": -0.42}, id="contrast"),
    pytest.param({"balance": [0.2, -0.3, 0.1]}, id="rgb-balance"),
    pytest.param({"temperature": 0.8}, id="temperature"),
    pytest.param({"grading": {"shadows": [25, 0.7]}}, id="shadow-grading"),
    pytest.param({"grading": {"midtones": [145, 0.55]}}, id="midtone-grading"),
    pytest.param({"grading": {"highlights": [275, 0.8]}}, id="highlight-grading"),
    pytest.param({"luminance": 0.25}, id="luminance"),
    pytest.param({"saturation": -0.4}, id="saturation"),
    pytest.param({"vibrance": 0.6}, id="vibrance"),
    pytest.param({"hue": 0.15}, id="hue"),
    pytest.param({"lch": {"lightness": [[0, 0], [0.4, 0.52], [1, 1]]}}, id="lch-lightness"),
    pytest.param({"lch": {"chroma": [[0, 0], [0.5, 0.7], [1, 1]]}}, id="lch-chroma"),
    pytest.param({"lch": {"hue": [[0, 0.5], [0.33, 0.68], [1, 0.5]]}}, id="lch-hue"),
    pytest.param({"curve_gamma": {"master": 1.7, "blue": 0.6}}, id="curve-gamma"),
]


def test_output_edit_package_does_not_import_nkcolor_outside_the_native_adapter():
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text())
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names.append(node.module or "")
        nkcolor = [name for name in names if name.split(".")[0] == "nkcolor"]
        if path.name == "native.py":
            assert nkcolor == ["nkcolor.native_core"]
        else:
            assert nkcolor == [], path.name


def test_nkcolor_has_no_output_stage():
    import nkcolor
    import nkcolor.image as image

    root = Path(nkcolor.__file__).parent
    assert not (root / "output").exists()
    assert not hasattr(image, "hue_curve_table")
    assert not hasattr(NikonEditSession, "apply_output")
    assert not hasattr(NikonEditSession, "render_output_preview")
    assert "grading" not in EditSettings.__dataclass_fields__


@pytest.mark.parametrize("output", CONTROL_CASES)
def test_native_routing_matches_the_python_backend_exactly(output):
    image = _image()
    settings = OutputSettings.from_mapping(output)

    expected = OutputRenderer(backend=None).apply(image, settings)
    actual = OutputRenderer().apply(image, settings)

    assert actual.dtype == np.uint16
    assert actual.shape == image.shape
    assert np.array_equal(actual, expected)


def test_prepared_tables_are_cached_and_shared():
    settings = OutputSettings.from_mapping({"brightness": 0.12345})
    renderer = OutputRenderer()
    prepared = renderer.prepare(settings)

    assert prepared is not None
    assert renderer.prepare(OutputSettings.from_mapping({"brightness": 0.12345})) is prepared
    assert default_output_renderer().prepare(settings) is default_output_renderer().prepare(settings)


def test_python_output_backend_matches_the_python_reference_exactly():
    image = _image()
    settings = OutputSettings.from_mapping(
        {
            "curves": {"blue": [[0, 0], [0.55, 0.7], [1, 1]]},
            "brightness": 0.18,
            "contrast": -0.23,
            "grading": {"midtones": [120, 0.62]},
            "luminance": 0.1,
            "saturation": 0.2,
            "vibrance": -0.15,
            "hue": 0.07,
            "lch": {
                "lightness": [[0, 0], [0.5, 0.56], [1, 1]],
                "chroma": [[0, 0], [0.6, 0.48], [1, 1]],
                "hue": [[0, 0.5], [0.4, 0.57], [1, 0.5]],
            },
        }
    )
    prepared = OutputRenderer(backend=None).prepare(settings)
    assert prepared is not None
    expected = apply_tables_python(image, prepared.tables, prepared.grading_offsets)
    expected = apply_lch_edits(expected, settings)

    assert np.array_equal(OutputRenderer(backend=None).apply(image, settings), expected)


@pytest.mark.parametrize("use_grading", [False, True])
def test_native_output_kernel_matches_the_python_reference(use_grading):
    native = native_kernels("output_edit")
    if native is None:
        pytest.skip("the native kernels are not built")
    random = np.random.default_rng(20260910 + use_grading)
    image = random.integers(0, 65_536, size=(109, 131, 3), dtype=np.uint16)
    tables = random.integers(0, 65_536, size=(3, 65_536), dtype=np.uint16)
    grades = None
    if use_grading:
        grades = random.integers(-20_000, 20_001, size=(65_536, 3), dtype=np.int32)

    assert np.array_equal(
        native.output_edit(image, tables, grades), apply_tables_python(image, tables, grades)
    )


def test_added_straight_curve_point_is_an_exact_no_op():
    image = _image()
    source_before = image.copy()
    settings = OutputSettings.from_mapping(
        {"curves": {name: [[0, 0], [0.5, 0.5], [1, 1]] for name in ("master", "red", "green", "blue")}}
    )

    output = OutputRenderer().apply(image, settings)

    assert output is image
    assert np.array_equal(output, source_before)


def test_added_straight_curve_point_does_not_change_another_output_edit():
    image = _image()
    straight = [[0, 0], [0.2, 0.2], [0.7, 0.7], [1, 1]]
    baseline = OutputSettings.from_mapping({"brightness": 0.25})
    with_points = OutputSettings.from_mapping({
        "brightness": 0.25,
        "curves": {name: straight for name in ("master", "red", "green", "blue")},
    })

    renderer = OutputRenderer()
    assert np.array_equal(renderer.apply(image, baseline), renderer.apply(image, with_points))


def test_nonidentity_render_does_not_modify_source_or_settings():
    image = _image()
    source_before = image.copy()
    mapping = {
        "brightness": 0.3,
        "grading": {"shadows": [20, 0.5]},
        "lch": {"chroma": [[0, 0], [0.5, 0.65], [1, 1]]},
    }
    mapping_before = copy.deepcopy(mapping)

    result = OutputRenderer().apply(image, OutputSettings.from_mapping(mapping))

    assert result is not image
    assert np.array_equal(image, source_before)
    assert mapping == mapping_before


@pytest.mark.parametrize(
    "image",
    [
        np.zeros((4, 5), dtype=np.uint16),
        np.zeros((4, 5, 4), dtype=np.uint16),
        np.zeros((4, 5, 3), dtype=np.uint8),
    ],
)
def test_renderer_rejects_non_rgb16_input(image):
    with pytest.raises(TypeError, match="H by W by 3 uint16"):
        OutputRenderer().apply(image, OutputSettings.from_mapping({}))


def test_output_values_are_limited_to_editor_ranges():
    settings = OutputSettings.from_edit({
        "output": {
            "brightness": 4,
            "contrast": -4,
            "balance": [2, 0, -2],
            "temperature": 3,
            "luminance": -3,
            "saturation": 4,
            "vibrance": -4,
            "hue": 2,
            "lch": {"lightness": [[0, 0], [0.5, 0.6], [1, 1]]},
            "grading": {"shadows": [725, 2]},
            "curve_gamma": {"master": 9, "red": 0.1},
        }
    })
    assert settings.brightness == 1
    assert settings.contrast == -1
    assert np.array_equal(settings.color_balance, np.asarray((1, 0, -1), dtype=np.float32))
    assert settings.temperature == 1
    assert settings.luminance == -1
    assert settings.saturation == 1
    assert settings.vibrance == -1
    assert settings.hue == 1
    assert settings.lch_curves[0] == ((0.0, 0.0), (0.5, 0.6), (1.0, 1.0))
    assert settings.lch_curves[1:] == (((0.0, 0.0), (1.0, 1.0)), ())
    assert np.array_equal(settings.grading[0], np.asarray((5, 1), dtype=np.float32))
    assert settings.curve_gamma == (3.0, 0.45, 1.0, 1.0)


def test_luminance_chroma_and_hue_edits_run_after_rgb_output_tables():
    image = np.asarray([[[12000, 24000, 42000], [20000, 20000, 20000]]], dtype=np.uint16)
    edited = OutputSettings.from_mapping({
        "luminance": 0.2,
        "saturation": 0.4,
        "vibrance": 0.2,
        "hue": 0.1,
        "lch": {
            "lightness": [[0, 0], [0.5, 0.6], [1, 1]],
            "chroma": [[0, 0], [0.5, 0.7], [1, 1]],
            "hue": [[0.5, -0.1, 0.2]],
        },
    })

    assert np.array_equal(OutputRenderer().apply(image, OutputSettings.from_mapping({})), image)
    result = OutputRenderer().apply(image, edited)
    assert result.dtype == np.uint16
    assert result.shape == image.shape
    assert not np.array_equal(result, image)


def test_hue_point_dragged_up_at_green_turns_green_toward_cyan():
    # NikonScan4.ds 0x10107a42 gradient rows, 0x1010c637 hue table.
    pixels = np.asarray([[[0.2, 0.6, 0.2], [0.8, 0.2, 0.2], [0.5, 0.5, 0.5]]], np.float32)
    up = apply_hue_curve(pixels, ((0.4, 1 / 3, 0.3),))
    down = apply_hue_curve(pixels, ((0.4, -1 / 3, 0.3),))

    assert up[0, 0, 2] > up[0, 0, 0] + 0.3
    assert down[0, 0, 0] > down[0, 0, 2] + 0.3
    assert up[0, 1] == pytest.approx(pixels[0, 1], abs=1e-4)
    assert up[0, 2] == pytest.approx(pixels[0, 2], abs=1e-4)
    assert hue_curve_shift(np.asarray((0.4,)), ((0.4, 1 / 3, 0.3),))[0] == pytest.approx(1 / 3)


def test_nikon_brightness_uses_power_of_two():
    prepared = OutputRenderer().prepare(OutputSettings.from_mapping({"brightness": 1}))
    quarter = prepared.tables[0, round(65535 * 0.25)] / 65535
    assert quarter == pytest.approx(0.5, abs=2 / 65535)


def test_rgb_balance_uses_each_channel_brightness():
    prepared = OutputRenderer().prepare(OutputSettings.from_mapping({"balance": [1, 0, -1]}))
    middle = round(65535 * 0.5)
    assert prepared.tables[0, middle] / 65535 == pytest.approx(0.5 ** 0.5, abs=2 / 65535)
    assert prepared.tables[1, middle] / 65535 == pytest.approx(0.5, abs=2 / 65535)
    assert prepared.tables[2, middle] / 65535 == pytest.approx(0.25, abs=2 / 65535)


def test_hue_offset_is_saved_and_applied():
    settings = OutputSettings.from_mapping({"lch": {"hue_offset": 0.25}})
    assert settings.hue_offset == 0.25
    assert not lch_is_identity(settings)
    assert OutputSettings.from_mapping({}).hue_offset == 0.0
    assert OutputSettings.from_edit({"output": {"lch": {"hue_offset": -0.5}}}).hue_offset == -0.5


def test_edit_input_still_rejects_a_bad_output_curve():
    with pytest.raises(ValueError, match="curve needs at least two points"):
        EditInput.from_mapping({"output": {"curves": {"master": [[0, 0]]}}})
    with pytest.raises(TypeError, match="curve gamma must be an object"):
        EditInput.from_mapping({"output": {"curve_gamma": 2}})


def test_export_applies_lch_only_output_edits():
    # Regression found during the split (2026-10-09): export skipped the
    # output stage when no tone table or grading was active, so a saturation
    # or LCH-only edit never reached the exported file.
    from nkcolor_webui.app import render_export_pixels
    from test_highlight_recovery import RecoveryEditor, payload

    editor = RecoveryEditor()
    base = np.zeros(editor.full_source_shape, dtype=np.uint16)
    base[..., 0] = 50000
    base[..., 1] = 20000
    base[..., 2] = 10000
    editor.render_full_base = lambda *args, **kwargs: (
        base.copy(), {"render_ms": 1.0, "final_exposures": [1, 1, 1]}
    )
    request = payload(False)
    request["geometry"]["autocrop"] = False
    request["geometry"]["crop_modified"] = True
    request["output"] = {"saturation": 0.5}

    actual = render_export_pixels(editor, request, (0, 0, 1, 1), 16)
    expected = OutputRenderer().apply(base, OutputSettings.from_edit(request))

    assert not np.array_equal(expected, base)
    assert np.array_equal(actual, expected)
