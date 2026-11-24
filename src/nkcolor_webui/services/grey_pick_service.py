"""Project-scoped picked greys (user direction, 2026-11-23: "treat grey
points as an input to neutralization. let's move it up into the top area
near test charts ... in the case of multiple greys nearby, we take an
average").

With the grey dropper on, a click on a Pre-calibration card marks that spot
of the frame as grey. This service saves each pick with the roll: the frame,
the spot on the uncropped scan (so a later crop does not move it) and the
scan codes there (the median of a small square, before any conversion).
Neutralize reads them through each frame's own light and film process
correction, as it reads the roll's frames and the test charts, so a light
change acts at the next Neutralize. Nearby picks become one grey, their
mean (``nkcolor.nikon.grey_line.average_picks``).
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
import uuid
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np

from ..state_store import preserve_unreadable, write_durable

FORMAT = "nkcolor-grey-picks-v1"
FILE = "grey-picks.json"
FS16 = 65535.0


def _signature(path: Path) -> Dict[str, int]:
    stat = Path(path).stat()
    return {"size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}


class GreyPickService:
    """Own one roll's picked greys."""

    def __init__(self):
        self._lock = threading.RLock()
        self._folder: Optional[Path] = None
        self._picks: List[dict] = []

    def bind(self, project_cache: Path) -> None:
        folder = Path(project_cache)
        picks: List[dict] = []
        try:
            value = json.loads((folder / FILE).read_text(encoding="utf-8"))
            if value.get("format") != FORMAT:
                raise ValueError("unknown picked grey format")
            picks = [dict(pick) for pick in value.get("picks", []) if isinstance(pick, dict)]
        except FileNotFoundError:
            picks = []
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
            # The next pick is saved over this file: keep the picks first
            preserve_unreadable(folder / FILE, error)
            picks = []
        with self._lock:
            self._folder = folder
            self._picks = picks

    def clear(self) -> None:
        with self._lock:
            self._folder = None
            self._picks = []

    def _save(self) -> None:
        if self._folder is None:
            raise RuntimeError("open a roll before picking greys")
        write_durable(self._folder / FILE, json.dumps({"format": FORMAT, "picks": self._picks}, indent=2) + "\n")

    def _current(self, eligible: Iterable[Path]) -> List[dict]:
        """Saved picks whose frame file is unchanged and still checked."""
        eligible = {str(path) for path in eligible}
        current = []
        for pick in self._picks:
            if pick.get("path") not in eligible:
                continue
            try:
                if _signature(Path(pick["path"])) != {"size": pick["size"], "mtime_ns": pick["mtime_ns"]}:
                    continue
            except (OSError, KeyError):
                continue
            current.append(pick)
        return current

    def add(self, path: Path, raw_point: Sequence[float], codes: Sequence[float]) -> str:
        """Save one pick: the frame, the spot (0 to 1 of the uncropped scan)
        and its scan codes. Returns the pick's id."""
        point = [float(v) for v in raw_point]
        values = [float(v) for v in codes]
        if len(point) != 2 or not all(0.0 <= v <= 1.0 for v in point):
            raise ValueError("a picked grey must lie inside the scan")
        if len(values) != 3 or not all(np.isfinite(values)):
            raise ValueError("a picked grey needs three scan codes")
        pick = {"id": uuid.uuid4().hex, "path": str(path), **_signature(Path(path)),
                "point": point, "code": values}
        with self._lock:
            self._picks.append(pick)
            self._save()
        return pick["id"]

    def clear_picks(self) -> int:
        """Remove every pick of the roll. Returns how many there were."""
        with self._lock:
            count = len(self._picks)
            self._picks = []
            if self._folder is not None:
                self._save()
            return count

    def count(self, eligible: Iterable[Path]) -> int:
        with self._lock:
            return len(self._current(eligible))

    def status(self, eligible: Iterable[Path]) -> List[dict]:
        """Each current pick: its id, frame and spot on the uncropped scan."""
        with self._lock:
            return [{"id": pick["id"], "path": pick["path"], "point": list(pick["point"])}
                    for pick in self._current(eligible)]

    def densities(self, eligible: Iterable[Path], *, open_editor) -> dict:
        """Every current pick as density above film base, where the density
        curves act: its scan codes through the frame's own light and film
        process correction (``open_editor``), read from the reference of the
        density axis, as Neutralize reads the roll's frames. Also each
        frame's film base in the builder's density scale and the first
        frame's Nikon curves (``master``, ``templates``)."""
        with self._lock:
            picks = [dict(pick) for pick in self._current(eligible)]
        by_path: Dict[str, List[dict]] = {}
        for pick in picks:
            by_path.setdefault(pick["path"], []).append(pick)
        densities, builder_bases, assets = [], [], None
        for path, group in by_path.items():
            editor = open_editor(Path(path))
            if assets is None:
                assets = editor.precalibration_builder.assets
            codes = np.array([[min(FS16, max(1.0, round(v))) for v in pick["code"]] for pick in group])
            converted = np.asarray(editor.light_source(codes.astype(np.uint16), None), dtype=np.float64)
            _tables, reference = editor.density_view()
            density = -np.log10(np.maximum(converted, 1.0) / FS16) - np.asarray(reference, dtype=np.float64)
            densities.extend(density.tolist())
            builder_bases.append(np.asarray(editor.converted_builder_base(), dtype=np.float64))
        return {"densities": densities, "builder_bases": builder_bases,
                "master": None if assets is None else assets.master,
                "templates": None if assets is None else assets.templates}


__all__ = ("FORMAT", "GreyPickService")
