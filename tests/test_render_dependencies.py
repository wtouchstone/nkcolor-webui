from __future__ import annotations

from dataclasses import is_dataclass
import copy

import pytest

from nkcolor_webui.render.dependencies import (
    CmsKey,
    DeeKey,
    DragKey,
    EncodeKey,
    GeometryKey,
    InversionKey,
    OutputKey,
    PrecalibrationKey,
    SourceKey,
)


BASE_PAYLOAD = {
    "curves": {name: [[0, 0], [1, 1]] for name in ("red", "green", "blue")},
    "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    "density_bounds": [[-0.2, 1.2], [-0.3, 1.3], [-0.4, 1.4]],
    "analysis_rect": [0.1, 0.15, 0.9, 0.85],
    "cms": False,
    "highlight_recovery": False,
    "output": {
        "curves": {name: [[0, 0], [1, 1]] for name in ("master", "red", "green", "blue")},
        "brightness": 0.0,
        "contrast": 0.0,
        "balance": [0.0, 0.0, 0.0],
        "temperature": 0.0,
        "luminance": 0.0,
        "saturation": 0.0,
        "vibrance": 0.0,
        "hue": 0.0,
        "lch": {
            "lightness": [[0, 0], [1, 1]],
            "chroma": [[0, 0], [1, 1]],
            "hue": [[0, 0.5], [1, 0.5]],
        },
        "grading": {"shadows": [0, 0], "midtones": [0, 0], "highlights": [0, 0]},
    },
    "geometry": {
        "quarter_turns": 0,
        "flip_horizontal": False,
        "flip_vertical": False,
        "rotation": 0.0,
        "crop": [0.0, 0.0, 1.0, 1.0],
        "crop_modified": False,
        "autocrop": True,
        "autocrop_buffer": 0.0,
        "debug_crop": False,
    },
}


def _keys(payload=None, *, revision="r1", apply_output=True):
    payload = copy.deepcopy(BASE_PAYLOAD if payload is None else payload)
    source = SourceKey("frame", revision, "editor")
    precalibration = PrecalibrationKey.from_payload(source, payload)
    inversion = InversionKey.from_payload(precalibration, payload)
    drag = DragKey.from_payload(inversion, payload)
    dee = DeeKey.from_payload(drag, payload)
    cms = CmsKey.from_payload(dee, payload)
    output = OutputKey.from_payload(cms, payload, apply_output=apply_output)
    geometry = GeometryKey.from_payload(output, payload)
    encode = EncodeKey.from_options(geometry, format="jpeg", options={"quality": 92})
    return source, precalibration, inversion, drag, dee, cms, output, geometry, encode


def _changed(path, value):
    payload = copy.deepcopy(BASE_PAYLOAD)
    target = payload
    for name in path[:-1]:
        target = target[name]
    target[path[-1]] = value
    return payload


def test_all_stage_keys_are_immutable_and_hashable():
    for key in _keys():
        assert is_dataclass(key)
        assert key.__dataclass_params__.frozen
        hash(key)


def test_geometry_change_starts_at_geometry_stage():
    original = _keys()
    changed = _keys(_changed(("geometry", "crop"), [0.1, 0.2, 0.8, 0.9]))
    assert changed[:7] == original[:7]
    assert changed[7:] != original[7:]


def test_output_change_reuses_every_color_stage():
    original = _keys()
    changed = _keys(_changed(("output", "brightness"), 0.25))
    assert changed[:6] == original[:6]
    assert changed[6:] != original[6:]


def test_cms_change_reuses_inversion_and_enhancement():
    original = _keys()
    changed = _keys(_changed(("cms",), True))
    assert changed[:5] == original[:5]
    assert changed[5:] != original[5:]


def test_enhancement_change_reuses_inversion():
    original = _keys()
    changed = _keys(_changed(("enhancement",), {"roc": 1}))
    assert changed[:3] == original[:3]
    assert changed[3:] != original[3:]


def test_dee_change_reuses_drag_result():
    original = _keys()
    changed = _keys(
        _changed(
            ("enhancement",),
            {"dee": {"enabled": True, "shadow": 0, "highlight": 0, "threshold": 0}},
        )
    )
    assert changed[:4] == original[:4]
    assert changed[4:] != original[4:]


def test_highlight_recovery_change_starts_at_inversion():
    original = _keys()
    changed = _keys(_changed(("highlight_recovery",), True))
    assert changed[:2] == original[:2]
    assert changed[2:] != original[2:]


def test_precalibration_change_reuses_only_source():
    original = _keys()
    changed = _keys(_changed(("curves", "red"), [[0, 0], [0.5, 0.4], [1, 1]]))
    assert changed[0] == original[0]
    assert changed[1:] != original[1:]


def test_source_change_invalidates_every_stage():
    assert all(left != right for left, right in zip(_keys(revision="r1"), _keys(revision="r2")))


def test_apply_output_change_reuses_color_stages():
    original = _keys(apply_output=True)
    changed = _keys(apply_output=False)
    assert changed[:6] == original[:6]
    assert changed[6:] != original[6:]


def test_invalid_source_and_encode_values_are_rejected():
    with pytest.raises(ValueError):
        SourceKey("", "r1", "editor")
    with pytest.raises(ValueError):
        SourceKey("frame", "r1", "unknown")
    geometry = _keys()[7]
    with pytest.raises(ValueError):
        EncodeKey.from_options(geometry, format="jpeg", options={"quality": float("nan")})
