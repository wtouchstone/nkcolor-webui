"""Saved multi-line banding calibration for each scanner model.

Calibration scans one frame twice at the same position: once in the normal
multi-line mode and once in Super Fine. The measured correction is keyed on
the scanner (line in the CCD block, place along the CCD, signal level), from
the CCD record nkscan writes beside each scan. It is saved for the scanner
model and its resolution, and holds for later rolls. A new calibration at the
same resolution replaces the saved one where it measured, and keeps the rest.
A scan with banding correction selected is corrected when it is written to
disk.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import uuid
from typing import Dict, Optional

import numpy as np
import tifffile

from nkcolor.banding import (
    BandingCalibration,
    CcdGeometry,
    apply_banding_correction,
    calibrate_banding_pair,
    ccd_record_path,
    merge_banding_calibrations,
)


FORMAT = "nkcolor-banding-v4"
#: Formats whose calibrations no longer fit the scans, so they are dropped and
#: the scanner reads uncalibrated. v2 counted lines from the start of each scan
#: and had no CCD keys. v3 measured dense film before nkscan kept each CCD
#: row's gain under its curve's first point (2026-11-01).
_OLD_FORMATS = ("nkcolor-banding-v2", "nkcolor-banding-v3")
#: Evidence written next to a corrected scan.
RECORD_FILE = "nkcolor-banding-correction.json"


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


class BandingService:
    """Own the saved banding calibration of every scanner model."""

    def __init__(self, path: Path):
        self._path = Path(path)
        self._lock = threading.RLock()
        self._records: Dict[str, dict] = {}
        self._error: Optional[str] = None
        try:
            value = json.loads(self._path.read_text(encoding="utf-8"))
            if value.get("format") in _OLD_FORMATS:
                value = {"format": FORMAT, "scanners": {}}
            if value.get("format") != FORMAT:
                raise ValueError("unsupported banding calibration format")
            for model, record in dict(value.get("scanners", {})).items():
                BandingCalibration.from_mapping(record["calibration"])
                self._records[str(model)] = {
                    "dpi": int(record["dpi"]),
                    "frame": int(record.get("frame", 0)),
                    "created_utc": str(record.get("created_utc", "")),
                    "calibration": dict(record["calibration"]),
                }
        except FileNotFoundError:
            pass
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            self._records = {}
            self._error = f"Could not read the saved banding calibration: {error}"

    def _write_locked(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        value = {"format": FORMAT, "scanners": self._records}
        temporary = self._path.with_name(f".{self._path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, self._path)
        finally:
            temporary.unlink(missing_ok=True)

    def status(self, scanner_model: Optional[str]) -> dict:
        """Return what the Scan panel shows for one scanner model."""
        with self._lock:
            record = self._records.get(str(scanner_model or ""))
            return {
                "calibrated": record is not None,
                "dpi": None if record is None else record["dpi"],
                "created_utc": None if record is None else record["created_utc"],
                "error": self._error,
            }

    def saved_file_text(self) -> Optional[str]:
        """Return the saved calibration file as it is on disk, or None."""
        try:
            return self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def calibration_for(
        self, scanner_model: Optional[str]
    ) -> Optional[tuple[int, BandingCalibration]]:
        with self._lock:
            record = self._records.get(str(scanner_model or ""))
            if record is None:
                return None
            return record["dpi"], BandingCalibration.from_mapping(record["calibration"])

    def calibrate_from_pair(
        self,
        scanner_model: Optional[str],
        dpi: int,
        frame: int,
        multi_line: Path,
        super_fine: Path,
    ) -> BandingCalibration:
        """Measure a matched pair and save it for this scanner model.

        A saved calibration at the same resolution fills what this pair did
        not measure.
        """
        model = str(scanner_model or "").strip()
        if not model:
            raise ValueError("banding calibration needs the scanner model")
        geometry = read_geometry(multi_line)
        measured = calibrate_banding_pair(
            read_rgb(multi_line), read_rgb(super_fine), geometry
        )
        with self._lock:
            previous = self._records.get(model)
            earlier = None
            if previous is not None and previous["dpi"] == int(dpi):
                earlier = BandingCalibration.from_mapping(previous["calibration"])
            calibration = merge_banding_calibrations(measured, earlier)
            self._records[model] = {
                "dpi": int(dpi),
                "frame": int(frame),
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "calibration": calibration.to_mapping(),
            }
            try:
                self._write_locked()
            except Exception:
                if previous is None:
                    self._records.pop(model, None)
                else:
                    self._records[model] = previous
                raise
            self._error = None
        return calibration

    def correct_file(
        self,
        path: Path,
        scanner_model: Optional[str],
        dpi: int,
        ccd_record_of: Optional[Path] = None,
    ) -> dict:
        """Correct one staged scan in place and return its evidence record.

        The scan keeps every TIFF tag. Only the red, green and blue samples
        change. A scan at another resolution is left unchanged, because the
        repeat length depends on the resolution. The scan's CCD record must
        match the calibration's CCD layout; :meth:`fits` checks that first.
        ``ccd_record_of`` names the scan whose CCD record describes ``path``,
        for a copy of a scan; by default it is ``path`` itself.
        """
        saved = self.calibration_for(scanner_model)
        if saved is None:
            raise ValueError(f"no banding calibration for {scanner_model}")
        calibrated_dpi, calibration = saved
        if int(dpi) != calibrated_dpi:
            raise ValueError(
                f"banding was calibrated at {calibrated_dpi} dpi; this scan is at {int(dpi)} dpi"
            )
        geometry = read_geometry(path if ccd_record_of is None else ccd_record_of)
        try:
            image = tifffile.memmap(path, mode="r+")
        except (OSError, ValueError):
            image = None
        if image is not None:
            try:
                apply_banding_correction(image, calibration, geometry, out=image)
                image.flush()
            finally:
                mapping = getattr(image, "_mmap", None)
                if mapping is not None:
                    mapping.close()
        else:
            # A file that cannot be mapped is rewritten with its own
            # photometric, resolution and color profile.
            with tifffile.TiffFile(path) as handle:
                page = handle.pages[0]
                pixels = page.asarray()
                options = {"photometric": page.photometric}
                tags = page.tags
                if "XResolution" in tags and "YResolution" in tags:
                    options["resolution"] = (
                        tags["XResolution"].value, tags["YResolution"].value
                    )
                    if "ResolutionUnit" in tags:
                        options["resolutionunit"] = tags["ResolutionUnit"].value
                if "InterColorProfile" in tags:
                    icc = bytes(tags["InterColorProfile"].value)
                    options["extratags"] = [(34675, 7, len(icc), icc, True)]
            corrected = apply_banding_correction(pixels, calibration, geometry)
            tifffile.imwrite(path, corrected, **options)
        return {
            "format": FORMAT,
            "scanner_model": scanner_model,
            "dpi": calibrated_dpi,
            "ccd": geometry.to_mapping(),
            "calibration": calibration.to_mapping(),
        }

    def fits(self, path: Path, scanner_model: Optional[str]) -> bool:
        """Whether the saved calibration applies to the scan at ``path``.

        False when the scan has no CCD record, or when its CCD layout or row
        curve setting differs from the calibration's.
        """
        saved = self.calibration_for(scanner_model)
        if saved is None:
            return False
        try:
            geometry = read_geometry(path)
        except (OSError, ValueError):
            return False
        return saved[1].accepts(geometry)


__all__ = ("BandingService", "FORMAT", "RECORD_FILE", "read_geometry", "read_rgb")
