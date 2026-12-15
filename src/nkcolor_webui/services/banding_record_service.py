"""A record of how much multi-line banding each scan needs (user, 2026-11-03).

User: put banding correction in the Edit tab for now, and record how much we
correct on every scan made with multi-line reading, so that the curves can
be averaged as data builds up.

Every multi-line scan is measured from its own pixels
(:mod:`nkcolor.banding_frame`) on one background thread after it is saved.
The scan itself is not changed. One JSON file per scan goes to the records
folder: the scanner, resolution, CCD record, the full correction table and a
per-level summary.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import threading
from typing import Callable, Dict, Mapping, Optional

import numpy as np
import tifffile

from nkcolor import banding_frame
from nkcolor_webui.services.banding_service import read_geometry

LOGGER = logging.getLogger(__name__)
FORMAT = "nkcolor-banding-record-v1"


def _close_memmap(value: object) -> None:
    if isinstance(value, np.memmap):
        mmap = getattr(value, "_mmap", None)
        if mmap is not None:
            try:
                mmap.close()
            except OSError:
                pass


def is_multi_line(ccd_record_of: Path) -> bool:
    """Whether the scan at ``ccd_record_of`` was read with more than one CCD row."""
    try:
        return read_geometry(ccd_record_of).ccd_rows >= 2
    except (OSError, ValueError, TypeError):
        return False


class BandingRecordService:
    """Measures saved multi-line scans in the background and writes records."""

    def __init__(
        self,
        folder: Path,
        *,
        is_busy: Optional[Callable[[], bool]] = None,
        idle_poll_seconds: float = 2.0,
    ):
        self.folder = Path(folder)
        self._is_busy = is_busy
        self._idle_poll_seconds = max(0.05, float(idle_poll_seconds))
        self._stop = threading.Event()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nkcolor-banding-record")

    def submit(self, scan: Path, ccd_record_of: Path, details: Mapping[str, object]) -> Optional[Future]:
        """Queue one saved scan. ``ccd_record_of`` names the scan with nkscan's CCD record.

        The CCD record is read now, because the staged copy that holds it is
        removed after the scan is saved.
        """
        try:
            geometry = read_geometry(ccd_record_of)
        except (OSError, ValueError, TypeError):
            return None
        if geometry.ccd_rows < 2:
            return None
        ccd = geometry.to_mapping()
        return self._executor.submit(self._record, Path(scan), ccd, dict(details))

    def _wait_until_idle(self) -> bool:
        """Pause full-scan banding measurement while scanning/packing uses the disk."""
        if self._is_busy is None:
            return not self._stop.is_set()
        while not self._stop.is_set():
            try:
                if not self._is_busy():
                    return True
            except Exception:
                return True
            self._stop.wait(self._idle_poll_seconds)
        return False

    def _record(self, scan: Path, ccd: Dict[str, object], details: Dict[str, object]) -> Optional[Path]:
        if not self._wait_until_idle():
            return None
        pixels = None
        try:
            try:
                pixels = tifffile.memmap(scan, mode="r")
            except (OSError, ValueError):
                pixels = tifffile.imread(scan)
            measured = banding_frame.measure(np.asarray(pixels))
            now = datetime.now(timezone.utc)
            record = {
                "format": FORMAT,
                "recorded_utc": now.isoformat(),
                "scan": scan.name,
                "scan_folder": str(scan.parent),
                **details,
                "ccd": ccd,
                "measurement": measured.to_mapping(),
                "summary": measured.summary(),
            }
            self.folder.mkdir(parents=True, exist_ok=True)
            stem = re.sub(r"[^A-Za-z0-9._-]+", "_", scan.stem)[:80]
            target = self.folder / f"{now:%Y%m%dT%H%M%SZ}-{stem}.json"
            temporary = target.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(record) + "\n")
            os.replace(temporary, target)
            LOGGER.info("NKCOLOR_BANDING record scan=%s file=%s", scan.name, target.name)
            return target
        except Exception as error:
            LOGGER.warning("NKCOLOR_BANDING record failed scan=%s error=%s", scan.name, error)
            return None
        finally:
            _close_memmap(pixels)

    def shutdown(self) -> None:
        self._stop.set()
        self._executor.shutdown(wait=False)


__all__ = ("BandingRecordService", "FORMAT", "is_multi_line")
