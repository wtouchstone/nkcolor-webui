"""Write a banding diagnostics folder from one matched pair scan.

The folder holds the two raw scans, the multi-line scan with the per-frame
correction (:mod:`nkcolor.banding_frame`, the correction the Edit tab uses),
the measurements of :mod:`nkcolor.banding_diagnostics`, plots, and a
manifest. The saved calibration it used before 2026-11-03 is archived in the
workspace at ``archive/banding-calibration/``.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from typing import Dict, Mapping, Optional
import zipfile

import cv2
import numpy as np

import tifffile

from nkcolor import banding_frame
from nkcolor.banding_diagnostics import analyze_banding_pair, summary_text

from nkcolor_webui.services.banding_service import read_geometry, read_rgb


#: Folder inside the open project that holds every diagnostics capture.
DIAGNOSTICS_FOLDER = "nkcolor-banding-diagnostics"
MULTI_LINE_FILE = "scan_1.tiff"
SUPER_FINE_FILE = "scan_superfine_1.tiff"
CORRECTED_FILE = "corrected.tiff"
ANALYSIS_FILE = "analysis.json"
SUMMARY_FILE = "summary.txt"
MANIFEST_FILE = "manifest.json"


def _utc_stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def new_diagnostics_folder(
    project: Path, frame: int, now: Optional[datetime] = None
) -> Path:
    """Create a new, empty capture folder. Never reuse an existing one."""
    parent = Path(project) / DIAGNOSTICS_FOLDER
    parent.mkdir(parents=True, exist_ok=True)
    stem = f"{_utc_stamp(now or datetime.now(timezone.utc))}-frame{int(frame)}"
    for attempt in range(1, 1000):
        name = stem if attempt == 1 else f"{stem}-{attempt}"
        folder = parent / name
        if (parent / f"{name}.zip").exists():
            continue
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        return folder
    raise RuntimeError(f"could not make a new folder in {parent}")


def _json_text(value) -> str:
    return json.dumps(value, indent=1, default=str, allow_nan=False) + "\n"


def _write_png(path: Path, image: np.ndarray) -> None:
    success, encoded = cv2.imencode(".png", cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
    if not success:
        raise RuntimeError(f"could not encode {path.name}")
    path.write_bytes(encoded.tobytes())


def _write_frame_corrected(source: Path, target: Path) -> banding_frame.FrameBanding:
    """Copy ``source`` to ``target`` with the per-frame correction applied.

    The copy keeps every TIFF tag. Only the red, green and blue samples
    change.
    """
    measured = banding_frame.measure(read_rgb(source))
    shutil.copyfile(source, target)
    try:
        image = tifffile.memmap(target, mode="r+")
    except (OSError, ValueError):
        image = None
    if image is not None:
        try:
            banding_frame.apply(image, measured, out=image)
            image.flush()
        finally:
            mapping = getattr(image, "_mmap", None)
            if mapping is not None:
                mapping.close()
        return measured
    with tifffile.TiffFile(target) as handle:
        page = handle.pages[0]
        pixels = page.asarray()
        options = {"photometric": page.photometric}
    tifffile.imwrite(target, banding_frame.apply(pixels, measured), **options)
    return measured


def analyze_folder(folder: Path) -> Dict[str, object]:
    """Write the corrected scan, the analysis, the summary and the plots.

    Return what the manifest records about the correction and the fits.
    """
    folder = Path(folder)
    multi_path = folder / MULTI_LINE_FILE
    single_path = folder / SUPER_FINE_FILE
    corrected_path = folder / CORRECTED_FILE
    record: Dict[str, object] = {
        "corrected": False, "corrected_reason": None, "correction": banding_frame.FORMAT,
    }
    try:
        measured = _write_frame_corrected(multi_path, corrected_path)
    except (TypeError, ValueError) as error:
        corrected_path.unlink(missing_ok=True)
        record["corrected_reason"] = str(error)
    else:
        record["corrected"] = True
        record["frame_banding"] = measured.to_mapping()

    try:
        geometry = read_geometry(multi_path)
    except ValueError:
        geometry = None
    multi = read_rgb(multi_path)
    single = read_rgb(single_path)
    corrected = read_rgb(corrected_path) if record["corrected"] else None
    analysis, plots = analyze_banding_pair(
        multi, single, frame_corrected=corrected, geometry=geometry
    )
    del multi, single, corrected
    analysis["correction"] = dict(record)
    (folder / ANALYSIS_FILE).write_text(_json_text(analysis), encoding="utf-8")
    summary = summary_text(analysis)
    if not record["corrected"]:
        summary = f"No per-frame correction applied: {record['corrected_reason']}\n\n" + summary
    (folder / SUMMARY_FILE).write_text(summary, encoding="utf-8")
    for name, image in plots.items():
        _write_png(folder / f"{name}.png", image)
    record["fresh_calibration"] = analysis.get("fresh_calibration_mapping")
    record["fresh_calibration_error"] = analysis.get("fresh_calibration_error")
    return record


def write_manifest(folder: Path, manifest: Mapping[str, object]) -> None:
    folder = Path(folder)
    (folder / MANIFEST_FILE).write_text(_json_text(dict(manifest)), encoding="utf-8")


def zip_path(folder: Path) -> Path:
    """Return the zip file that goes next to a capture folder."""
    folder = Path(folder)
    return folder.with_name(folder.name + ".zip")


def zip_without_scans(folder: Path) -> Path:
    """Zip every file of the folder except the TIFF scans, next to the folder."""
    folder = Path(folder)
    target = zip_path(folder)
    temporary = target.with_name(target.name + ".tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix.lower() not in (".tif", ".tiff"):
                archive.write(path, Path(folder.name) / path.relative_to(folder))
    temporary.replace(target)
    return target


__all__ = (
    "ANALYSIS_FILE",
    "CORRECTED_FILE",
    "DIAGNOSTICS_FOLDER",
    "MANIFEST_FILE",
    "MULTI_LINE_FILE",
    "SUMMARY_FILE",
    "SUPER_FINE_FILE",
    "analyze_folder",
    "new_diagnostics_folder",
    "write_manifest",
    "zip_path",
    "zip_without_scans",
)
