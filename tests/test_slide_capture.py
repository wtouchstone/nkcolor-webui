"""A slide scan renders with Nikon's slide tables (2026-11-13).

User request, 2026-11-13: rebuild Nikon's slide processing. A capture made
with ``--film positive`` or ``--film kodachrome`` on a scanner with Nikon's
slide tables is a slide: it skips the negative pipeline, carries the
not-validated note, and renders through the tables and the gamma 2.2
encode.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

import numpy as np
import tifffile

from nkcolor.capture import package_nkscan_frame
from nkcolor.nikon.slides import SMALL_SCANNER_SLIDES, SlideCapture
from nkcolor.packed_tiff import pack_capture_tiff
from nkcolor_webui.file_editor import FileEditSession
from nkcolor_webui.project import Project


def _write_slide(path: Path, film: str) -> None:
    with tempfile.TemporaryDirectory(prefix="nkcolor-test-slide-") as folder:
        staging = Path(folder)
        ramp = (np.arange(8 * 10 * 3, dtype=np.uint32) * 270).astype(np.uint16).reshape(8, 10, 3)
        tifffile.imwrite(staging / "scan_1.tiff", ramp, photometric="rgb")
        tifffile.imwrite(
            staging / "scan_1_meter_1.tiff", np.ones((281, 413, 3), np.uint16), photometric="rgb"
        )
        (staging / "scan_1_meter.txt").write_text(
            "format=nkscan-meter-v2\nmethod=generic\n"
            "startup=red:10,green:20,blue:30\n"
            "pass=1 dpi=285 rows=281 cols=413 bits=14 channels=[1, 2, 3] "
            "complete=true exposures=red:16,green:80,blue:161\n"
            "selected=red:100,green:200,blue:300\n"
        )
        (staging / "command.json").write_text(json.dumps(["nkscan", "scan", "--film", film, "--meter"]))
        capture = staging / "capture"
        package_nkscan_frame(staging, capture, scanner_model="LS-50 ED")
        pack_capture_tiff(capture, path)


def test_a_slide_capture_is_found_as_a_slide(tmp_path):
    _write_slide(tmp_path / "slide.tiff", "kodachrome")
    items = Project(tmp_path, data_root=tmp_path / "data").discover()
    assert len(items) == 1
    item = items[0]
    assert item.process == "positive"
    assert item.slide == SlideCapture(SMALL_SCANNER_SLIDES, "kodachrome")
    assert item.warning is None
    assert "slide reconstruction follows Nikon's code" in item.nikon_note


def test_a_slide_renders_through_nikons_tables(tmp_path):
    source = (np.arange(6 * 7 * 3, dtype=np.uint32) * 1500).astype(np.uint16).reshape(6, 7, 3)
    path = tmp_path / "slide.tiff"
    tifffile.imwrite(path, source, photometric="rgb")
    slide = SlideCapture(SMALL_SCANNER_SLIDES, "positive")
    editor = FileEditSession(path, "positive", slide=slide)
    tables = slide.display_tables()
    expected = np.stack([tables[c][source[..., c]] for c in range(3)], axis=-1)
    assert np.array_equal(editor._slide_base(source), expected)
    # A positive without slide tables keeps its pixels
    plain = FileEditSession(path, "positive")
    assert np.array_equal(plain._slide_base(source), source)
