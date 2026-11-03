"""Read a multi-line scan and the CCD record nkscan writes beside it.

Banding is corrected in the Edit tab from each scan's own pixels
(:mod:`nkcolor.banding_frame`, 2026-11-03). The saved banding calibration,
the Calibrate banding button and the scan-time correction were removed on
2026-11-03 (user direction). Their code is kept in the workspace at
``archive/banding-calibration/``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import tifffile

from nkcolor.banding import CcdGeometry, ccd_record_path


def read_rgb(path: Path) -> np.ndarray:
    """Read the RGB pixels of a scan, mapped from disk when possible."""
    try:
        image = np.asarray(tifffile.memmap(path, mode="r"))
    except (OSError, ValueError):
        image = np.asarray(tifffile.imread(path))
    if image.ndim != 3 or image.shape[2] < 3:
        raise ValueError(f"{Path(path).name} must contain RGB pixels")
    if not np.issubdtype(image.dtype, np.unsignedinteger):
        raise TypeError(f"{Path(path).name} must contain unsigned integer pixels")
    return image


def read_geometry(scan_path: Path) -> CcdGeometry:
    """Read the CCD record nkscan wrote beside ``scan_path``."""
    record = ccd_record_path(scan_path)
    try:
        return CcdGeometry.read(record)
    except FileNotFoundError as error:
        raise ValueError(f"nkscan did not write {record.name}") from error


__all__ = ("read_geometry", "read_rgb")
