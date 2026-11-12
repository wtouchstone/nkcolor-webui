import hashlib
import json
import os
from pathlib import Path

import numpy as np
import tifffile

from nkcolor import native_formats
from nkcolor.capture import CaptureBundle, FORMAT
from nkcolor.packed_reader import PackedTiffReader
from nkcolor.packed_reader_reference import PackedTiffReader as ReferenceReader
from nkcolor.packed_tiff import pack_capture_tiff
import nkcolor_webui.project as project_module
from nkcolor_webui.project import Project


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_packed_project_image(roll: Path) -> Path:
    capture = roll.parent / "capture"
    capture.mkdir()
    scan = capture / "scan.tiff"
    pixels = np.arange(3 * 4 * 3, dtype=np.uint16).reshape(3, 4, 3)
    tifffile.imwrite(scan, pixels, photometric="rgb", metadata=None)
    evidence = capture / "evidence.bin"
    evidence.write_bytes(b"deterministic scanner evidence")
    manifest = {
        "format": FORMAT,
        "scanner": {"model": "unverified scanner"},
        "frame": {"number": 1},
        "scan": {"file": "scan.tiff", "native_bits": 14},
        "meter": {"method": "generic"},
        "sha256": {
            "scan.tiff": _sha256(scan),
            "evidence.bin": _sha256(evidence),
        },
    }
    (capture / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    destination = roll / "frame-01.tiff"
    pack_capture_tiff(CaptureBundle(capture, manifest), destination)
    return destination


def _observe_full_verification(monkeypatch, record):
    """Call ``record(path, include_pixels)`` for each full packed check.

    The Python reference runs ``verify_all`` on a reference reader. The
    native store runs the check in one call (``verify_packed_receipt``) and
    answers ``verified`` true when it ran the check (2026-11-11).
    """
    original_call = native_formats.call

    def observe(reader_class):
        original_verify_all = reader_class.verify_all

        def observed_verify_all(self, include_pixels=True):
            record(self.path, include_pixels)
            return original_verify_all(self, include_pixels=include_pixels)

        monkeypatch.setattr(reader_class, "verify_all", observed_verify_all)

    def observed_call(step, op, document, *args, **kwargs):
        answer, data = original_call(step, op, document, *args, **kwargs)
        if op == "verify_packed_receipt" and answer.get("verified"):
            record(Path(document["path"]), True)
        return answer, data

    observe(PackedTiffReader)
    observe(ReferenceReader)
    monkeypatch.setattr(native_formats, "call", observed_call)


def test_first_project_discovery_fully_verifies_and_persists_a_receipt(
    tmp_path, monkeypatch
):
    roll = tmp_path / "roll"
    roll.mkdir()
    packed = _write_packed_project_image(roll)
    data_root = tmp_path / "data"
    calls = []
    _observe_full_verification(
        monkeypatch, lambda path, include_pixels: calls.append((path, include_pixels))
    )

    project = Project(roll, data_root=data_root)
    items = project.discover()

    assert len(items) == 1
    assert items[0].process == "negative"
    assert items[0].capture == packed
    assert calls == [(packed, True)]
    receipt_root = project.sidecar / "packed-cache" / "verification"
    receipts = list(receipt_root.rglob("*.json"))
    assert len(receipts) == 1
    receipt = json.loads(receipts[0].read_text(encoding="utf-8"))
    assert receipt["format"] == "nkcolor-verification-receipt-v1"
    assert receipt["details"] == {"members": 2, "pixels": True}


def test_second_project_instance_reuses_the_persistent_verification_receipt(
    tmp_path, monkeypatch
):
    roll = tmp_path / "roll"
    roll.mkdir()
    packed = _write_packed_project_image(roll)
    data_root = tmp_path / "data"
    first = Project(roll, data_root=data_root)
    assert first.discover()[0].process == "negative"
    receipt_root = first.sidecar / "packed-cache" / "verification"
    receipt_before = next(receipt_root.rglob("*.json")).read_bytes()
    verify_calls = []

    def unexpected_full_verification(path, include_pixels=True):
        verify_calls.append((path, include_pixels))
        raise AssertionError("the second Project repeated full verification")

    _observe_full_verification(monkeypatch, unexpected_full_verification)

    second = Project(roll, data_root=data_root)
    items = second.discover()

    assert len(items) == 1
    assert items[0].process == "negative"
    assert items[0].capture == packed
    assert verify_calls == []
    assert next(receipt_root.rglob("*.json")).read_bytes() == receipt_before


def test_fast_project_discovery_defers_full_verification(tmp_path, monkeypatch):
    roll = tmp_path / "roll"
    roll.mkdir()
    packed = _write_packed_project_image(roll)
    project = Project(roll, data_root=tmp_path / "data")
    calls = []
    _observe_full_verification(
        monkeypatch, lambda path, include_pixels: calls.append((path, include_pixels))
    )

    items = project.discover(verify=False)

    assert len(items) == 1
    assert items[0].capture == packed
    assert items[0].process == "negative"
    assert calls == []
    assert project.last_discovery_stats["packed_inspected"] == 1
    assert project.last_discovery_stats["packed_verified"] == 0
    assert not list((project.sidecar / "packed-cache" / "verification").rglob("*.json"))

    project.verify_item(packed)

    assert calls == [(packed, True)]
    assert len(list((project.sidecar / "packed-cache" / "verification").rglob("*.json"))) == 1


def test_project_manifest_discovery_uses_the_lazy_packed_reader(
    tmp_path, monkeypatch
):
    roll = tmp_path / "roll"
    roll.mkdir()
    packed = _write_packed_project_image(roll)
    data_root = tmp_path / "data"
    Project(roll, data_root=data_root).discover()
    opened = []
    original_open = PackedTiffReader.open

    def observed_open(cls, path):
        opened.append(Path(path))
        return original_open(path)

    def compatibility_reader_was_used(*_args, **_kwargs):
        raise AssertionError("Project used the eager compatibility reader")

    monkeypatch.setattr(PackedTiffReader, "open", classmethod(observed_open))
    monkeypatch.setattr(
        project_module,
        "read_packed_tiff",
        compatibility_reader_was_used,
        raising=False,
    )

    items = Project(roll, data_root=data_root).discover()

    assert len(items) == 1
    assert items[0].process == "negative"
    assert opened == [packed]


def test_38_image_project_verifies_each_identity_once_across_restart(
    tmp_path, monkeypatch
):
    roll = tmp_path / "roll"
    roll.mkdir()
    first = _write_packed_project_image(roll)
    for number in range(2, 39):
        os.link(first, roll / f"frame-{number:02d}.tiff")
    data_root = tmp_path / "data"
    verified = []
    _observe_full_verification(
        monkeypatch, lambda path, include_pixels: verified.append(path)
    )

    first_items = Project(roll, data_root=data_root).discover()
    assert len(first_items) == 38
    assert len(verified) == 38

    verified.clear()
    second_items = Project(roll, data_root=data_root).discover()
    assert len(second_items) == 38
    assert verified == []
