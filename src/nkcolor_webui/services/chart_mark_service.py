"""Project-scoped test charts: 4 corners from the user, patches found.

User direction (2026-10-30): "Identify test charts" opens a frame in a
popout. The user clicks the 4 corners of the chart; a perspective map crops
and straightens the chart into a large view. The patches inside the corners
are found from colour histograms (``test_chart.find_patches``; user
direction, 2026-11-03: "no point in having user specifiable boxes on the
test chart"); the user can remove a found patch. This service saves the
marks of each frame with the roll and their measured scan values. Marking is
itself a data collection: automatic steps read the saved patch values. When
a roll has test charts, Auto neutralize uses their grey patches.

Saved format v3 stores found patches ("grey" or "color"). Format v2 stored
the corners and hand-drawn rectangles (grey, red, green, blue); it still
reads, and its rectangles stay until the corners change. Format v1 stored
level guides and the map they made; it is read and moved to corners around
its patches, over the same scan pixels (``test_chart.corners_around``).
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
import uuid
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np

from nkcolor import test_chart
from nkcolor.nikon import roll_negative
from nkcolor.nikon.edit import EditSettings
from nkcolor.nikon.frame_context import NikonFrameContext

from ..state_store import preserve_unreadable, write_durable


FORMAT = "nkcolor-test-charts-v3"
FORMAT_V2 = "nkcolor-test-charts-v2"
FORMAT_V1 = "nkcolor-test-charts-v1"
FS16 = 65535.0
IDENTITY = {name: [[0.0, 0.0], [1.0, 1.0]] for name in ("red", "green", "blue")}


def _signature(path: Path) -> Dict[str, object]:
    stat = Path(path).stat()
    return {"size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}


def _corners(value) -> List[List[float]]:
    corners = []
    for corner in value or []:
        point = [float(v) for v in corner]
        if len(point) != 2 or not all(np.isfinite(point)):
            raise ValueError("a chart corner needs two finite numbers")
        corners.append(point)
    if corners and len(corners) != 4:
        raise ValueError("a chart needs 4 corners")
    return corners


def _migrated(chart: dict) -> dict:
    """A format v1 chart (level guides) moved to corners over the same pixels."""
    old = np.asarray(chart["transform"], dtype=np.float64)
    corners = test_chart.corners_around([patch["rect"] for patch in chart.get("patches", [])], old)
    try:
        new = test_chart.corner_map(corners)
    except ValueError:
        return {}
    result = {key: value for key, value in chart.items() if key != "guides"}
    result["corners"] = [[float(x), float(y)] for x, y in test_chart.order_corners(corners)]
    result["transform"] = [[float(v) for v in row] for row in new]
    result["patches"] = [{**patch, "rect": test_chart.move_rect(patch["rect"], old, new)}
                         for patch in chart.get("patches", [])]
    return result


def _patches(value) -> List[dict]:
    patches = []
    for patch in value or []:
        kind = str(patch.get("kind", ""))
        if kind not in test_chart.KINDS:
            raise ValueError("a patch kind must be grey, color, red, green, or blue")
        rect = [float(v) for v in patch.get("rect", ())]
        if len(rect) != 4 or not all(np.isfinite(rect)):
            raise ValueError("a patch needs a rectangle of four finite numbers")
        rect = [min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])]
        patches.append({"id": str(patch.get("id") or uuid.uuid4().hex[:12]), "kind": kind, "rect": rect})
    return patches


class ChartMarkService:
    """Own one roll's hand-marked test charts."""

    def __init__(self):
        self._lock = threading.RLock()
        self._folder: Optional[Path] = None
        self._charts: Dict[str, dict] = {}

    def bind(self, project_cache: Path) -> None:
        folder = Path(project_cache)
        charts = {}
        try:
            value = json.loads((folder / "test-charts.json").read_text(encoding="utf-8"))
            if value.get("format") in (FORMAT, FORMAT_V2):
                charts = dict(value.get("charts", {}))
            elif value.get("format") == FORMAT_V1:
                # Saved as format v2 at the next change
                charts = {path: chart for path, chart in (
                    (path, _migrated(chart)) for path, chart in value.get("charts", {}).items()
                ) if chart}
        except FileNotFoundError:
            charts = {}
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
            # The next mark is saved over this file: keep the hand-made marks first
            preserve_unreadable(folder / "test-charts.json", error)
            charts = {}
        with self._lock:
            self._folder = folder
            self._charts = charts

    def clear(self) -> None:
        with self._lock:
            self._folder = None
            self._charts = {}

    def _save(self) -> None:
        write_durable(self._folder / "test-charts.json",
                      json.dumps({"format": FORMAT, "charts": self._charts}, indent=2) + "\n")

    def _current(self, eligible: Iterable[Path]) -> Dict[str, dict]:
        """Saved charts whose frame file is unchanged and still on the roll."""
        current = {}
        for path in eligible:
            chart = self._charts.get(str(path))
            if chart is None:
                continue
            try:
                if _signature(Path(path)) != {"size": chart["size"], "mtime_ns": chart["mtime_ns"]}:
                    continue
            except OSError:
                continue
            current[str(path)] = chart
        return current

    def status(self, eligible: Iterable[Path]) -> List[dict]:
        """Each current chart: its corners, chart view map, and patches."""
        with self._lock:
            return [{
                "path": path,
                "corners": chart["corners"],
                "transform": chart["transform"],
                "patches": [{
                    "id": patch["id"], "kind": patch["kind"], "rect": patch["rect"],
                    "density": [float(-np.log10(max(v, 1.0) / FS16)) for v in patch["code"]],
                } for patch in chart["patches"]],
            } for path, chart in self._current(eligible).items()]

    def grey_count(self, eligible: Iterable[Path]) -> int:
        with self._lock:
            return sum(
                patch["kind"] == "grey"
                for chart in self._current(eligible).values() for patch in chart["patches"]
            )

    def set_chart(self, path: Path, corners, patches=None, *, open_editor, rect_transform=None) -> None:
        """Save one frame's corners and its patches. No corners removes it.

        ``patches`` None finds the patches inside the corners. A list keeps
        those patches: a saved patch with the same id and the same corners
        keeps its measured value; any other is measured again: its rectangle
        picks its histogram peak and the value is that peak's statistic over
        the chart (``test_chart.patch_colour``). ``rect_transform`` is the map
        the rectangle was drawn under, so new corners move it with the chart.
        """
        if self._folder is None:
            raise RuntimeError("open a roll before identifying its test charts")
        path = Path(path)
        corners = _corners(corners)
        if not corners and not patches:
            with self._lock:
                if self._charts.pop(str(path), None) is not None:
                    self._save()
            return
        if not corners:
            raise ValueError("mark the 4 corners of the chart first")
        ordered = [[float(x), float(y)] for x, y in test_chart.order_corners(corners)]
        transform = test_chart.corner_map(corners)
        with self._lock:
            saved = self._charts.get(str(path))
        same = saved is not None and saved.get("corners") == ordered
        editor = None
        if patches is None:
            editor = open_editor(path)
            source = np.asarray(editor.sources["editor"])[..., :3]
            measured = [{**patch, "id": uuid.uuid4().hex[:12]} for patch in test_chart.find_patches(source, ordered)]
        else:
            patches = _patches(patches)
            if rect_transform is not None:
                patches = [{**patch, "rect": test_chart.move_rect(patch["rect"], rect_transform, transform)}
                           for patch in patches]
            kept = {patch["id"]: patch for patch in saved["patches"]} if same else {}
            measured = []
            for patch in patches:
                if patch["id"] in kept:
                    # The user can mark a found patch grey (2026-11-09): keep
                    # its measured value, take the new kind
                    measured.append({**kept[patch["id"]], "kind": patch["kind"]})
                    continue
                if editor is None:
                    editor = open_editor(path)
                code, pixels = test_chart.patch_colour(np.asarray(editor.sources["editor"])[..., :3], ordered, patch["rect"])
                measured.append({**patch, "code": [float(v) for v in code], "pixels": pixels})
        if editor is not None:
            reference = [float(v) for v in NikonFrameContext.from_capture(editor.bundle).scan_density_reference()]
        else:
            reference = list(saved["reference"])
        with self._lock:
            self._charts[str(path)] = {
                **_signature(path),
                "reference": reference,
                "corners": ordered,
                "transform": [[float(v) for v in row] for row in transform],
                "patches": measured,
            }
            self._save()

    def chart(self, path: Path) -> Optional[dict]:
        """One frame's saved marks, or None."""
        with self._lock:
            chart = self._charts.get(str(path))
            return None if chart is None else json.loads(json.dumps(chart))

    def grey_above_base(self, eligible: Iterable[Path], *, open_editor, base) -> dict:
        """Every grey patch as density above the roll's film base.

        The density is exposure-normalized (scanner exposure adjusted) on the
        negative as scanned, the coordinate of the grey line
        (``nkcolor.nikon.grey_line``). Returns the densities, the film base in
        the builder's density scale of the first chart frame, and that frame's
        Nikon curves (``master``, ``templates``).
        """
        base = np.asarray(base, dtype=np.float64).reshape(3)
        if not np.all(np.isfinite(base)):
            raise ValueError("the roll film base is not measured in every channel")
        with self._lock:
            charts = dict(self._current(eligible))
        densities, builder_base, assets = [], None, None
        for path, chart in charts.items():
            greys = [patch for patch in chart["patches"] if patch["kind"] == "grey"]
            if not greys:
                continue
            editor = open_editor(Path(path))
            editor.set_roll_conversion(roll_negative.RollConversion(base=base))
            codes = np.array([[min(FS16, max(1.0, round(v))) for v in patch["code"]] for patch in greys])
            converted = codes.astype(np.uint16)
            exposures = np.maximum(np.asarray(editor.frame_context.captured_exposures, dtype=np.float64), 1.0)
            density = -np.log10(np.maximum(converted.astype(np.float64), 1.0) / FS16) + np.log10(exposures)
            densities.extend((density - base).tolist())
            if builder_base is None:
                builder_base = editor.builder_film_base()
                assets = editor.precalibration_builder.assets
        if assets is None:
            raise ValueError("mark at least two grey patches")
        return {"densities": densities, "builder_base": builder_base,
                "master": assets.master, "templates": assets.templates}


__all__ = ("ChartMarkService", "FORMAT", "FORMAT_V1", "FORMAT_V2")
