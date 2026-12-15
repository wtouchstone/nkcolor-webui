"""A black and white negative in the web UI (user report, 2026-11-17).

The user scanned B&W frames on an LS-50 with Film "Black and white negative".
Each frame card said "Could not cache this image preview: Nikon CMS is not
available for this scanner", and the pictures kept a colour tint. A B&W
capture has no Nikon CMS, so a request for CMS renders as CMS off. Its last
Nikon stage is Nikon Scan's Grayscale mix, so the picture is grey.
"""

from __future__ import annotations

from pathlib import Path
import tempfile

import numpy as np
import tifffile

from nkcolor.capture import package_nkscan_frame
from nkcolor.nikon.edit import NikonEditSession
from nkcolor.packed_tiff import pack_capture_tiff
from nkcolor_webui.app import EditorPreviewCache, FullBaseCache
from nkcolor_webui.models.project import ProjectItemApiRecord
from nkcolor_webui.project import Project


def _write_bw(
    path: Path,
    method: str = "nikon-monochrome-negative",
    scanner_model: str = "LS-50 ED",
) -> None:
    with tempfile.TemporaryDirectory(prefix="nkcolor-test-bw-") as folder:
        staging = Path(folder)
        steps = np.linspace(3000, 52000, 413, dtype=np.float64)
        meter = np.repeat(np.repeat(steps[None, :, None], 281, axis=0), 3, axis=2)
        meter = np.rint(meter * 16383 / 65535).astype(np.uint16)
        scan = np.repeat(
            np.repeat(np.linspace(3000, 52000, 40)[None, :, None], 24, axis=0), 3, axis=2
        )
        tifffile.imwrite(staging / "scan_1.tiff", np.rint(scan).astype(np.uint16), photometric="rgb")
        tifffile.imwrite(staging / "scan_1_meter_1.tiff", meter, photometric="rgb")
        (staging / "scan_1_meter.txt").write_text(
            "format=nkscan-meter-v2\n"
            f"method={method}\n"
            "startup=red:50000,green:50000,blue:50000\n"
            "pass=1 dpi=285 rows=281 cols=413 bits=14 channels=[1, 2, 3] "
            "complete=true exposures=red:93104,green:104465,blue:104465\n"
            "selected=red:120000,green:130000,blue:130000\n"
        )
        (staging / "scan_1_scan_windows.bin").write_bytes(b"window")
        capture = staging / "capture"
        package_nkscan_frame(
            staging, capture, nkscan_version="0.21.1", scanner_model=scanner_model
        )
        pack_capture_tiff(capture, path)


def test_a_black_and_white_capture_is_found_as_monochrome(tmp_path):
    _write_bw(tmp_path / "bw.tiff")
    _write_bw(tmp_path / "bw-ls8000.tiff", scanner_model="LS-8000 ED")
    _write_bw(tmp_path / "colour.tiff", method="nikon-negative")
    items = {item.image.name: item for item in Project(tmp_path, data_root=tmp_path / "data").discover()}
    assert items["bw.tiff"].monochrome is True
    assert items["bw-ls8000.tiff"].monochrome is True
    assert items["bw-ls8000.tiff"].capture is not None
    assert items["bw-ls8000.tiff"].warning is None
    assert "LS-8000 black and white negative" in (items["bw-ls8000.tiff"].nikon_note or "")
    assert items["colour.tiff"].monochrome is False


def test_the_monochrome_flag_is_sent_only_when_set():
    assert ProjectItemApiRecord.from_mapping(
        {"id": "a", "name": "a.tiff", "monochrome": True}
    ).to_mapping()["monochrome"] is True
    assert "monochrome" not in ProjectItemApiRecord.from_mapping(
        {"id": "b", "name": "b.tiff", "monochrome": False}
    ).to_mapping()


def test_the_preview_caches_render_a_black_and_white_frame_grey_with_cms_asked_for(tmp_path):
    path = tmp_path / "bw.tiff"
    _write_bw(path)
    editor = NikonEditSession(path)
    payload = {"cms": True, "geometry": {"autocrop": False}}

    responsive = EditorPreviewCache(editor, (0.0, 0.0, 1.0, 1.0))
    image, metadata = responsive.get(dict(payload), apply_output=False)
    assert metadata["cms"] is False

    full = FullBaseCache(editor, (0.0, 0.0, 1.0, 1.0))
    base, _jpeg, full_metadata = full.get(dict(payload))
    assert full_metadata["cms"] is False
    assert np.array_equal(base[..., 0], base[..., 1])
    assert np.array_equal(base[..., 1], base[..., 2])
