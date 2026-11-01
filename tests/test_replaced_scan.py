"""New pixels under an existing image name must replace the old derived files."""

from __future__ import annotations

import json

from nkcolor_webui.autocrop import CropRecord, Detection
from nkcolor_webui.project import Project


def _project(tmp_path):
    root = tmp_path / "roll"
    root.mkdir()
    return Project(root, data_root=tmp_path / "app-data")


def test_the_first_record_keeps_the_existing_derived_files(tmp_path):
    project = _project(tmp_path)
    image = project.root / "Scan (001).tiff"
    image.write_bytes(b"first")
    folder = project.metadata_for(image) / "nkcolor"
    folder.mkdir(parents=True)
    (folder / "thumbnail.jpg").write_bytes(b"old thumbnail")

    replaced = project.note_scan_identity(image, "hash-one")

    assert replaced is False
    assert (folder / "thumbnail.jpg").read_bytes() == b"old thumbnail"
    assert json.loads((folder / "identity.json").read_text())["scan_sha256"] == "hash-one"


def test_new_pixels_under_the_same_name_drop_the_old_thumbnail_and_crop(tmp_path):
    project = _project(tmp_path)
    image = project.root / "Scan (001).tiff"
    image.write_bytes(b"first")
    folder = project.metadata_for(image) / "nkcolor"
    project.note_scan_identity(image, "hash-one")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "thumbnail.jpg").write_bytes(b"old thumbnail")
    (folder / "autocrop.json").write_text("{}")
    (folder / "edits.json").write_text('{"kept": true}')

    unchanged = project.note_scan_identity(image, "hash-one")
    replaced = project.note_scan_identity(image, "hash-two")

    assert unchanged is False
    assert replaced is True
    assert not (folder / "thumbnail.jpg").exists()
    assert not (folder / "autocrop.json").exists()
    assert json.loads((folder / "edits.json").read_text()) == {"kept": True}
    assert json.loads((folder / "identity.json").read_text())["scan_sha256"] == "hash-two"


def test_a_saved_crop_record_is_rejected_when_the_pixels_change(tmp_path):
    folder = tmp_path / "nkcolor"
    record = CropRecord(folder)
    capture = tmp_path / "Scan (001).tiff"
    capture.write_bytes(b"first")
    saved = Detection((0.1, 0.1, 0.9, 0.9), 0.8, 0.25)
    record.path_for(capture, "hash-one").write_text(
        json.dumps(
            {
                "format": "nkcolor-autocrop-v4",
                "capture": str(capture.resolve()),
                "scan_sha256": "hash-one",
                "source_size": [100, 80],
                "bounds": list(saved.bounds),
                "confidence": saved.confidence,
                "angle": saved.angle,
            }
        )
    )

    assert record.load(capture, "hash-one") == saved
    assert record.load(capture, "hash-two") is None
