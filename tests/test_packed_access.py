from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

from nkcolor.packed_reader import PackedTiffReader
from nkcolor.packed_tiff import pack_capture_tiff
from nkcolor_webui import app as webui_app


PLACEMENT_MEMBER = "nikon-metadata/nkcolor-frame-placement.json"


def _write_packed(path: Path, *, adjustment: int = 23, quarter_turns: int = 3) -> Path:
    capture = path.parent / ".capture"
    capture.mkdir()
    scan = capture / "scan.tiff"
    pixels = np.arange(4 * 5 * 3, dtype=np.uint16).reshape(4, 5, 3)
    tifffile.imwrite(scan, pixels, photometric="rgb", metadata=None)
    placement = capture / "nkcolor-frame-placement.json"
    placement.write_text(
        json.dumps(
            {
                "frame": 1,
                "adjustment": adjustment,
                "rect": [10, 20, 30, 40],
                "quarter_turns": quarter_turns,
            }
        ),
        encoding="utf-8",
    )
    hashes = {
        item.name: hashlib.sha256(item.read_bytes()).hexdigest()
        for item in (scan, placement)
    }
    (capture / "manifest.json").write_text(
        json.dumps(
            {
                "format": "nkcolor-capture-v1",
                "scanner": {"model": "LS-5000 ED"},
                "frame": {"number": 2},
                "scan": {
                    "file": "scan.tiff",
                    "shape": [4, 5, 3],
                    "stored_bits": 16,
                    "native_bits": 14,
                    "encoding": "full-range-u16",
                    "exposures": {"red": 1, "green": 2, "blue": 3},
                },
                "meter": {"method": "generic"},
                "sha256": hashes,
            }
        ),
        encoding="utf-8",
    )
    pack_capture_tiff(capture, path)
    shutil.rmtree(capture)
    return path


def _reject_eager_access(*_args, **_kwargs):
    raise AssertionError("the eager packed TIFF loader was called")


@pytest.mark.parametrize(
    ("read_value", "expected"),
    [
        (webui_app.read_frame_adjustment, 23),
        (webui_app.read_frame_rotation, 3),
    ],
    ids=("adjustment", "rotation"),
)
def test_frame_placement_reads_only_its_packed_member(
    tmp_path, monkeypatch, read_value, expected
):
    packed = _write_packed(tmp_path / "frame-02.tiff")
    opened = []
    members = []
    original_open = PackedTiffReader.open
    original_read_member = PackedTiffReader.read_member

    def observed_open(path):
        opened.append(Path(path))
        return original_open(path)

    def observed_read_member(self, name, *args, **kwargs):
        members.append(name)
        return original_read_member(self, name, *args, **kwargs)

    monkeypatch.setattr(
        webui_app, "read_packed_tiff", _reject_eager_access, raising=False
    )
    monkeypatch.setattr(PackedTiffReader, "open", staticmethod(observed_open))
    monkeypatch.setattr(PackedTiffReader, "read_member", observed_read_member)

    assert read_value(packed) == expected
    assert opened == [packed]
    assert members == [PLACEMENT_MEMBER]


def test_register_capture_reads_only_the_packed_manifest(tmp_path, monkeypatch):
    packed = _write_packed(tmp_path / "frame-02.tiff")
    state = webui_app.State(
        None,
        str(tmp_path / "missing-nkscan"),
        tmp_path / "app-data",
        open_library_project=False,
    )
    opened = []
    original_open = PackedTiffReader.open

    def observed_open(path):
        opened.append(Path(path))
        return original_open(path)

    def unexpected_member_read(*_args, **_kwargs):
        raise AssertionError("capture registration read a packed member body")

    monkeypatch.setattr(
        webui_app, "read_packed_tiff", _reject_eager_access, raising=False
    )
    monkeypatch.setattr(PackedTiffReader, "open", staticmethod(observed_open))
    monkeypatch.setattr(PackedTiffReader, "read_member", unexpected_member_read)
    try:
        capture_id = state.register_capture(
            packed,
            image=packed,
            frame_offset=23,
            frame_rotation=3,
        )

        assert state.captures[capture_id]["frame"] == 1
        assert opened == [packed]
    finally:
        state.close()


def test_density_bounds_reads_only_the_packed_manifest(tmp_path, monkeypatch):
    packed = _write_packed(tmp_path / "frame-02.tiff")
    state = webui_app.State(
        None,
        str(tmp_path / "missing-nkscan"),
        tmp_path / "app-data",
        open_library_project=False,
    )
    opened = []
    original_open = PackedTiffReader.open

    def observed_open(path):
        opened.append(Path(path))
        return original_open(path)

    class ExistingCrop:
        def __init__(self, _root):
            pass

        def load(self, _image, _scan_hash):
            return SimpleNamespace(bounds=(0.0, 0.0, 1.0, 1.0))

    monkeypatch.setattr(PackedTiffReader, "open", staticmethod(observed_open))
    monkeypatch.setattr(PackedTiffReader, "read_member", _reject_eager_access)
    monkeypatch.setattr(webui_app, "CropRecord", ExistingCrop)
    try:
        bounds = state._item_density_bounds(
            {
                "id": "packed-frame",
                "image": packed,
                "path": packed,
                "metadata": tmp_path / "metadata",
                "nikon_available": True,
                "scan_hash": "",
            }
        )

        assert bounds.shape == (3, 2)
        assert opened == [packed]
    finally:
        state.close()


def test_negative_download_sends_the_file_or_a_reduced_packed_copy(tmp_path):
    packed = _write_packed(tmp_path / "frame-02.tiff")
    state = webui_app.State(
        None,
        str(tmp_path / "missing-nkscan"),
        tmp_path / "app-data",
        open_library_project=False,
    )
    try:
        capture_id = state.register_capture(packed, image=packed)

        body, name = state.capture_negative(capture_id)
        assert body == packed.read_bytes()
        assert name == "frame-02.tiff"

        body, name = state.capture_negative(capture_id, 2)
        assert name == "frame-02 (1 in 3).tiff"
        reduced = tmp_path / "reduced.tiff"
        reduced.write_bytes(body)
        reader = PackedTiffReader.open(reduced)
        reader.verify_all()
        assert reader.descriptor["reduced_from"]["factor"] == 3
        assert tifffile.imread(reduced).shape == (1, 1, 3)

        with pytest.raises(ValueError, match="unknown scan"):
            state.capture_negative("missing")
    finally:
        state.close()
