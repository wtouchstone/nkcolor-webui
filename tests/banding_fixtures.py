"""Synthetic multi-line and Super Fine pairs for banding tests."""

from pathlib import Path

import numpy as np

from nkcolor.banding import ccd_record_path


#: The CCD block of the synthetic scanner: 3 rows of 2 lines.
CCD_ROWS, LINES_PER_ROW = 3, 2


def banding_pair(*, shift=(2, -3), height=600, width=500):
    """Return a banded multi-line scan, its Super Fine pair, and the truth.

    The pattern repeats every CCD block along the feed, which is the columns.
    Super Fine's first pixel shows the film at multi-line row and column
    ``shift``.
    """
    pad = 8
    y = np.arange(height + 2 * pad, dtype=np.float64)[:, None, None]
    x = np.arange(width + 2 * pad, dtype=np.float64)[None, :, None]
    scale = np.array([0.70, 0.52, 0.36])[None, None, :]
    scene = (
        0.08 + 0.55 * x / (width + 2 * pad) + 0.25 * y / (height + 2 * pad)
        + 0.04 * np.sin(x / 13.0 + y / 29.0)
    ) * scale
    scene = np.clip(scene, 0.003, 0.95)
    clean = scene[pad:pad + height, pad:pad + width]
    moved = scene[pad + shift[0]:pad + shift[0] + height, pad + shift[1]:pad + shift[1] + width]
    period = CCD_ROWS * LINES_PER_ROW
    lines = np.arange(width) % period
    gain = np.exp(0.02 * np.sin(2.0 * np.pi * lines / period))[None, :, None]
    full = np.iinfo(np.uint16).max
    as_u16 = lambda value: np.rint(np.clip(value, 0, 1) * full).astype(np.uint16)
    return as_u16(clean * gain), as_u16(moved), as_u16(clean)


def ccd_record(rows, *, ccd_rows=CCD_ROWS, row_curves="applied", origin=518):
    """Return the CCD record nkscan writes for a scan of ``rows`` rows."""
    return (
        f"format=nkscan-ccd-v1\ndpi=4000\nrows={rows}\nccd_rows={ccd_rows}\n"
        f"lines_per_row={LINES_PER_ROW if ccd_rows > 1 else 1}\nfirst_block_line=0\n"
        f"row_curves={row_curves}\naddress_first={origin + rows - 1}\naddress_step=-1\n"
    )


def write_ccd_record(scan: Path, rows: int, **options) -> Path:
    """Write the CCD record beside ``scan``, as nkscan does."""
    path = ccd_record_path(Path(scan))
    path.write_text(ccd_record(rows, **options))
    return path
