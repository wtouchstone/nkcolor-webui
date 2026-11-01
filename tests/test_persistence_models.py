from dataclasses import FrozenInstanceError

import pytest

from nkcolor_webui.models.persistence import (
    FramePlacementRecord,
    ImageEditRecord,
    PrecalPresetFileRecord,
    ScanPresetFileRecord,
    SharedStateFileRecord,
)


def test_image_edit_record_round_trips_without_changing_the_saved_format():
    source = {
        "format": "nkcolor-image-edits-v1",
        "edit": {"output": {"brightness": 0.2}},
        "geometry_draft": {"crop": [0.1, 0.2, 0.9, 0.8]},
        "future": 1,
    }
    record = ImageEditRecord.from_mapping(source)

    assert record.to_mapping() == source
    with pytest.raises(TypeError):
        record.edit["new"] = True  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        record.edit = None  # type: ignore[misc]


def test_image_edit_record_rejects_wrong_or_empty_records():
    with pytest.raises(ValueError, match="unsupported"):
        ImageEditRecord.from_mapping({"format": "other", "edit": {}})
    with pytest.raises(ValueError, match="needs an edit"):
        ImageEditRecord.from_mapping({"format": "nkcolor-image-edits-v1"})
    with pytest.raises(TypeError, match="must be an object"):
        ImageEditRecord.from_mapping(
            {"format": "nkcolor-image-edits-v1", "edit": []}
        )


def test_frame_placement_record_round_trips_and_normalizes_rotation():
    source = {
        "frame": "3",
        "adjustment": "-12",
        "rect": [10, 0, 20, 30],
        "quarter_turns": -1,
        "future": "kept",
    }

    assert FramePlacementRecord.from_mapping(source).to_mapping() == {
        "frame": 3,
        "adjustment": -12,
        "rect": [10, 0, 20, 30],
        "quarter_turns": 3,
        "future": "kept",
    }


def test_frame_placement_record_accepts_an_old_record_without_rotation():
    assert FramePlacementRecord.from_mapping(
        {"frame": 1, "adjustment": 0, "rect": None}
    ).quarter_turns == 3


@pytest.mark.parametrize(
    "value,message",
    [
        ({}, "needs frame and adjustment"),
        ({"frame": 1, "adjustment": 0, "rect": [1, 2]}, "four integers"),
        ({"frame": 1.5, "adjustment": 0}, "must be an integer"),
    ],
)
def test_frame_placement_record_rejects_invalid_values(value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        FramePlacementRecord.from_mapping(value)


def test_shared_state_file_round_trips_current_and_legacy_shapes():
    current = {"state": {"schema": 10, "scanner": {}}, "future": True}
    assert SharedStateFileRecord.from_mapping(current).to_mapping() == current

    legacy = {"schema": 9, "scanner": {"device": "usb:1"}}
    record = SharedStateFileRecord.from_mapping(legacy)
    assert record.wrapped is False
    assert record.to_mapping() == legacy


def test_shared_state_file_requires_an_object_state():
    with pytest.raises(TypeError, match="must be an object"):
        SharedStateFileRecord.from_mapping({"state": []})


def test_precalibration_preset_file_round_trips_exact_format():
    source = {
        "format": "nkcolor-precalibration-v1",
        "stock": "Any stock",
        "development": "ECN-2",
        "curves": {},
        "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    }
    assert PrecalPresetFileRecord.from_mapping(source).to_mapping() == source


def test_precalibration_preset_file_rejects_old_or_incomplete_data():
    with pytest.raises(ValueError, match="unsupported"):
        PrecalPresetFileRecord.from_mapping({"format": "old"})
    with pytest.raises(ValueError, match="must not be blank"):
        PrecalPresetFileRecord.from_mapping(
            {"format": "nkcolor-precalibration-v1", "stock": "", "development": "ECN-2"}
        )


def test_scan_preset_file_round_trips_and_preserves_unknown_fields():
    source = {
        "format": "nkcolor-scan-preset-v1",
        "name": "Default",
        "settings": {"dpi": "4000"},
        "future": True,
    }
    assert ScanPresetFileRecord.from_mapping(source).to_mapping() == source


def test_scan_preset_file_rejects_wrong_format_and_settings_shape():
    with pytest.raises(ValueError, match="unsupported"):
        ScanPresetFileRecord.from_mapping({"format": "old"})
    with pytest.raises(TypeError, match="must be an object"):
        ScanPresetFileRecord.from_mapping(
            {"format": "nkcolor-scan-preset-v1", "name": "Default", "settings": []}
        )
