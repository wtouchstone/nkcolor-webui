from __future__ import annotations

from pathlib import Path

import pytest

from nkcolor_webui.services.scan_naming import (
    ScanNameConflict,
    ScanNameSpec,
    existing_conflicts,
    naming_response,
    publish_without_overwrite,
    requested_paths,
)


def test_scan_name_spec_formats_and_suggests_next_index(tmp_path: Path):
    spec = ScanNameSpec("Scan (", 3, ")")
    (tmp_path / "Scan (001).tiff").write_bytes(b"old")
    (tmp_path / "Scan (010).TIFF").write_bytes(b"old")
    (tmp_path / "Scan (not-a-number).tiff").write_bytes(b"old")

    assert spec.filename(11) == "Scan (011).tiff"
    assert spec.next_index(tmp_path) == 11
    assert naming_response(tmp_path, {"name_prefix": "Scan (", "name_digits": 3, "name_suffix": ")"})["example"] == "Scan (011).tiff"


def test_scan_name_rejects_path_injection():
    with pytest.raises(ValueError, match="path separator"):
        ScanNameSpec("../", 3, "")
    with pytest.raises(ValueError, match="Windows file names"):
        ScanNameSpec("Scan:", 3, "")


def test_scan_name_conflicts_are_exact_and_duplicate_indexes_are_rejected(tmp_path: Path):
    (tmp_path / "Scan (002).tiff").write_bytes(b"old")
    options = {
        "name_prefix": "Scan (",
        "name_digits": 3,
        "name_suffix": ")",
        "starting_index": 2,
    }
    items = [{"frame": 1}, {"frame": 2, "scan_index": 2}]
    assert requested_paths(tmp_path, options, items) == (
        tmp_path / "Scan (002).tiff",
        tmp_path / "Scan (002).tiff",
    )
    with pytest.raises(ValueError, match="unique output file names"):
        existing_conflicts(tmp_path, options, items)

    conflicts = existing_conflicts(tmp_path, options, [{"frame": 1, "scan_index": 2}])
    assert [path.name for path in conflicts] == ["Scan (002).tiff"]
    with pytest.raises(ScanNameConflict):
        raise ScanNameConflict(conflicts)


def test_scan_publication_never_overwrites_an_unconfirmed_late_collision(tmp_path: Path):
    completed = tmp_path / ".completed.tmp"
    target = tmp_path / "Scan (001).tiff"
    completed.write_bytes(b"new")
    target.write_bytes(b"existing")

    with pytest.raises(FileExistsError):
        publish_without_overwrite(completed, target)

    assert completed.read_bytes() == b"new"
    assert target.read_bytes() == b"existing"


def test_scan_publication_links_completed_file_into_an_unused_name(tmp_path: Path):
    completed = tmp_path / ".completed.tmp"
    target = tmp_path / "Scan (000).tiff"
    completed.write_bytes(b"new")

    publish_without_overwrite(completed, target)

    assert not completed.exists()
    assert target.read_bytes() == b"new"
