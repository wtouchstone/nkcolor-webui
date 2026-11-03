"""Project-scoped roll analysis: one data collection, then automatic steps.

User direction (2026-10-29): "Analyze roll" collects every piece of roll
data that an automatic step uses, and does nothing else. Each automatic step
works from that saved data only; a new step must extend the collection, not
read the roll again. The collection holds, for each Nikon negative, a fixed
sample of its picture pixels as scanned and its pre-calibration reference
density, and a small image of its picture area. From them the light of each
frame (``nkcolor.roll_light``) and any color test chart
(``nkcolor.roll_chart``) are detected and shown on the frame; the user can
override both. A chart frame keeps its light (user direction, 2026-10-30).

"Auto neutralize" is the first automatic step. It finds the roll's grey
scale from the daylight frames only (``nkcolor.roll_grey``), in the
pre-calibration density domain: each image's density on the editor's
density axis (the roll film base, scanner exposure adjusted, once it is
measured), between the global dmin and dmax. Greys are the pixels
that Nikon's inversion renders close to neutral; rendering is computation on
the frame and reads no new roll data.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import uuid
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from nkcolor import roll_chart, roll_grey, roll_light
from nkcolor.nikon import grey_line, roll_negative
from nkcolor.nikon.edit import EditSettings
from nkcolor.nikon.frame_context import NikonFrameContext


# v2 (2026-10-30): each frame also has a chart image and a chart detection.
# v3 (2026-10-30): chart patches are sampled in a square along the grid axes,
# and each detection carries its sample size. An older analysis reads as not
# analyzed.
FORMAT = "nkcolor-roll-analysis-v3"
IDENTITY = {name: [[0.0, 0.0], [1.0, 1.0]] for name in ("red", "green", "blue")}
LIGHTS = ("daylight", "tungsten")
#: Keep every this-many-th picture pixel. The analyses use histograms and
#: medians, so a quarter of the display pixels gives the same result.
STRIDE = 4
TASKS = ("collect", "neutralize")


def frame_signature(path: Path) -> Dict[str, object]:
    """The file identity that says whether a saved frame is still current."""
    stat = Path(path).stat()
    return {"path": str(path), "size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}


def picture_sample(image: np.ndarray) -> np.ndarray:
    """The fixed sample of a display-size image's picture pixels, one row each."""
    rows = roll_negative.picture(np.asarray(image)[..., :3]).reshape(-1, 3)
    return rows[::STRIDE]


def readable(rows: np.ndarray) -> np.ndarray:
    """Which 16-bit pixel rows are neither clipped, film base, nor too dense."""
    rows = np.asarray(rows)
    return np.all((rows > roll_grey.LOW_CODE) & (rows < roll_grey.HIGH_CODE), axis=1)


class RollAnalysisService:
    """Own one roll's collected data, frame lights, and automatic steps."""

    def __init__(self):
        self._lock = threading.RLock()
        self._folder: Optional[Path] = None
        self._record: Optional[dict] = None
        self._task_token = 0
        self._task = ""
        self._state = "idle"
        self._image_count = 0
        self._error = ""
        self._from_charts = False
        # The last result of this session; a roll neutralized from test
        # charts alone has no collection to save it in.
        self._last_result: Optional[dict] = None

    # Files -----------------------------------------------------------------

    def _json_path(self) -> Path:
        return self._folder / "roll-analysis.json"

    def _pixels_path(self) -> Path:
        return self._folder / "roll-analysis.npz"

    def bind(self, project_cache: Path) -> None:
        """Load the saved analysis for one project cache folder."""
        folder = Path(project_cache)
        record = None
        state = "idle"
        error = ""
        try:
            value = json.loads((folder / "roll-analysis.json").read_text(encoding="utf-8"))
            if value.get("format") == FORMAT:
                record = value
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as caught:
            state = "failed"
            error = f"Could not read the saved roll analysis: {caught}"
        with self._lock:
            self._folder = folder
            self._record = record
            self._task_token += 1
            self._task = ""
            self._state = state
            self._image_count = 0
            self._error = error
            self._last_result = None

    def clear(self) -> None:
        with self._lock:
            self._folder = None
            self._record = None
            self._task_token += 1
            self._task = ""
            self._state = "idle"
            self._image_count = 0
            self._error = ""

    def _write_json(self, record: dict) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._json_path()
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def _write_pixels(self, samples: Sequence[np.ndarray], charts: Sequence[np.ndarray]) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._pixels_path()
        temporary = path.with_name(f".{path.stem}.{uuid.uuid4().hex}.tmp.npz")
        try:
            arrays = {f"frame{index}": np.asarray(rows, dtype=np.uint16)
                      for index, rows in enumerate(samples)}
            arrays.update({f"chart{index}": np.asarray(image, dtype=np.uint16)
                           for index, image in enumerate(charts)})
            # Stored, not compressed: 16-bit film pixels compress by 2% and
            # the compression took half of Analyze roll (2026-11-03).
            np.savez(temporary, **arrays)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    # Frames ----------------------------------------------------------------

    @staticmethod
    def _light(frame: Mapping[str, object], overrides: Mapping[str, str]) -> str:
        return overrides.get(str(frame["path"]), str(frame["detected"]))

    @staticmethod
    def _chart(frame: Mapping[str, object], overrides: Mapping[str, bool]) -> bool:
        return bool(overrides.get(str(frame["path"]), frame["chart"]["found"]))

    def _current_frames(self, eligible: Iterable[Path]) -> Tuple[List[dict], bool]:
        """Saved frames whose file is unchanged, and whether they are the roll."""
        record = self._record
        if record is None:
            return [], False
        signatures = {}
        for path in eligible:
            try:
                signatures[str(path)] = frame_signature(Path(path))
            except OSError:
                continue
        current = []
        for frame in record["frames"]:
            signature = signatures.get(str(frame["path"]))
            if signature and signature["size"] == frame["size"] and signature["mtime_ns"] == frame["mtime_ns"]:
                current.append(frame)
        complete = bool(current) and len(current) == len(record["frames"]) == len(signatures)
        return current, complete

    def frame_states(self, eligible: Iterable[Path]) -> List[dict]:
        """The light and chart of each current saved frame, by path."""
        with self._lock:
            frames, _complete = self._current_frames(eligible)
            record = self._record or {}
            overrides = record.get("overrides", {})
            charts = record.get("chart_overrides", {})
            return [{
                "path": str(frame["path"]),
                "light": self._light(frame, overrides),
                "detected": str(frame["detected"]),
                "warmth": float(frame["warmth"]),
                "chart": self._chart(frame, charts),
                "chart_detected": bool(frame["chart"]["found"]),
                # Where the grey scale and primaries are, for the user to see
                "chart_target": dict(frame["chart"]) if frame["chart"]["found"] else None,
            } for frame in frames]

    def _frame(self, path: Path) -> dict:
        if self._record is None:
            raise RuntimeError("analyze the roll before marking its images")
        frame = next((f for f in self._record["frames"] if f["path"] == str(path)), None)
        if frame is None:
            raise ValueError("this image is not in the roll analysis")
        return frame

    def set_chart(self, path: Path, chart: bool) -> bool:
        """Switch a detected chart on or off. True on change.

        Only a detected chart can be switched (user direction, 2026-10-30).
        """
        if not isinstance(chart, bool):
            raise ValueError("chart must be true or false")
        with self._lock:
            frame = self._frame(path)
            if not frame["chart"]["found"]:
                raise ValueError("no color chart was detected on this image")
            overrides = dict(self._record.get("chart_overrides", {}))
            if chart == bool(frame["chart"]["found"]):
                overrides.pop(str(path), None)
            else:
                overrides[str(path)] = chart
            if overrides == self._record.get("chart_overrides", {}):
                return False
            record = {**self._record, "chart_overrides": overrides}
            self._write_json(record)
            self._record = record
            return True

    def set_light(self, path: Path, light: str) -> bool:
        """Override the detected light of one frame. Returns True on change."""
        if light not in LIGHTS:
            raise ValueError("light must be daylight or tungsten")
        with self._lock:
            frame = self._frame(path)
            overrides = dict(self._record.get("overrides", {}))
            before = self._light(frame, overrides)
            if light == frame["detected"]:
                overrides.pop(str(path), None)
            else:
                overrides[str(path)] = light
            if before == light and overrides == self._record.get("overrides", {}):
                return False
            record = {**self._record, "overrides": overrides}
            self._write_json(record)
            self._record = record
            return True

    # Status ----------------------------------------------------------------

    def _message(self, frames: List[dict], complete: bool) -> str:
        if self._folder is None:
            return "Open a roll to analyze it."
        if self._state == "failed":
            return self._error
        if self._state in ("queued", "running"):
            if self._task == "collect":
                if self._state == "queued":
                    return f"Analysis queued for {self._image_count} images."
                return f"Analyzing {self._image_count} images."
            if self._from_charts:
                return "Finding the grey scale from the test charts."
            return f"Finding the grey scale from {self._image_count} daylight images."
        if self._record is None:
            return "Not analyzed."
        if not complete:
            return "The roll changed since the analysis. Analyze it again."
        overrides = self._record.get("overrides", {})
        tungsten = sum(self._light(frame, overrides) == "tungsten" for frame in frames)
        return f"Analyzed {len(frames)} images: {len(frames) - tungsten} daylight, {tungsten} tungsten."

    def status(self, eligible: Iterable[Path] = ()) -> dict:
        eligible = list(eligible)
        with self._lock:
            frames, complete = self._current_frames(eligible)
            result = (self._record or {}).get("neutralize") if complete else None
            if result is None and self._last_result and self._last_result.get("source") == "test charts":
                result = self._last_result
            return {
                "available": self._folder is not None,
                "state": self._state,
                "task": self._task,
                "image_count": len(eligible),
                "analyzed": complete,
                "from_charts": self._from_charts and self._state in ("queued", "running"),
                "frames": self.frame_states(eligible),
                "result": None if result is None else json.loads(json.dumps(result)),
                "message": self._message(frames, complete),
            }

    # Tasks -----------------------------------------------------------------

    def begin(self, task: str, image_count: int, *, from_charts: bool = False) -> int:
        if task not in TASKS:
            raise ValueError("unknown roll analysis task")
        with self._lock:
            if self._folder is None:
                raise RuntimeError("open a roll before analyzing it")
            if int(image_count) < 1:
                raise ValueError("the roll has no negatives to analyze")
            if self._state in ("queued", "running"):
                raise RuntimeError("a roll analysis is already running")
            self._task_token += 1
            self._task = task
            self._state = "queued"
            self._image_count = int(image_count)
            self._from_charts = bool(from_charts)
            self._error = ""
            return self._task_token

    def mark_running(self, token: int) -> bool:
        with self._lock:
            if token != self._task_token:
                return False
            self._state = "running"
            return True

    def fail(self, token: int, error: BaseException) -> bool:
        with self._lock:
            if token != self._task_token:
                return False
            self._state = "failed"
            self._error = str(error)
            return True

    def commit_collection(
        self, token: int, frames: List[dict], samples: Sequence[np.ndarray],
        charts: Sequence[np.ndarray], *, then: str = "",
    ) -> bool:
        """Save a finished collection. Overrides of frames still on the roll stay.

        ``then`` names the task that runs next under the same token (the
        test chart chain: analysis, then neutralize); the state stays running.
        """
        with self._lock:
            if token != self._task_token or self._folder is None:
                return False
            paths = {str(frame["path"]) for frame in frames}
            previous = self._record or {}
            overrides = {
                path: light for path, light in previous.get("overrides", {}).items()
                if path in paths
            }
            chart_overrides = {
                path: chart for path, chart in previous.get("chart_overrides", {}).items()
                if path in paths
            }
            record = {"format": FORMAT, "stride": STRIDE, "frames": frames,
                      "overrides": overrides, "chart_overrides": chart_overrides,
                      "neutralize": None}
            self._write_pixels(samples, charts)
            self._write_json(record)
            self._record = record
            if then:
                if then not in TASKS:
                    raise ValueError("unknown roll analysis task")
                self._task = then
            else:
                self._task = ""
                self._state = "idle"
            return True

    def commit_neutralize(self, token: int, result: dict) -> bool:
        with self._lock:
            if token != self._task_token or self._folder is None:
                return False
            self._last_result = result
            if self._record is not None:
                record = {**self._record, "neutralize": result}
                self._write_json(record)
                self._record = record
            self._task = ""
            self._state = "idle"
            return True

    def daylight_frames(self, eligible: Iterable[Path]) -> List[Tuple[Path, np.ndarray, np.ndarray]]:
        """The saved data of each daylight frame: path, reference, pixel sample."""
        return self.frames_with_light(eligible, "daylight")

    def chart_light(self, eligible: Iterable[Path], chart_paths: Iterable[Path]) -> str:
        """The light of most test chart frames, from the analysis."""
        chart_paths = {str(Path(path)) for path in chart_paths}
        with self._lock:
            frames, complete = self._current_frames(list(eligible))
            if not complete:
                raise RuntimeError("analyze the roll before neutralizing it")
            overrides = self._record.get("overrides", {})
            lights = [self._light(frame, overrides) for frame in frames if str(frame["path"]) in chart_paths]
        return "tungsten" if lights.count("tungsten") > lights.count("daylight") else "daylight"

    def frames_with_light(self, eligible: Iterable[Path], light: str) -> List[Tuple[Path, np.ndarray, np.ndarray]]:
        """The saved data of each frame in this light: path, reference, pixel sample."""
        with self._lock:
            frames, complete = self._current_frames(list(eligible))
            if not complete:
                raise RuntimeError("analyze the roll before neutralizing it")
            overrides = self._record.get("overrides", {})
            indexes = [
                index for index, frame in enumerate(self._record["frames"])
                if frame in frames and self._light(frame, overrides) == light
            ]
            if not indexes:
                raise ValueError(
                    f"No {light} images on this roll. Mark at least one image as {light}."
                )
            with np.load(self._pixels_path()) as saved:
                return [
                    (Path(self._record["frames"][index]["path"]),
                     np.asarray(self._record["frames"][index]["reference"], dtype=np.float64),
                     np.asarray(saved[f"frame{index}"]))
                    for index in indexes
                ]

    def chart_frames(self, eligible: Iterable[Path]) -> List[Tuple[Path, np.ndarray, dict]]:
        """The saved data of each chart frame: path, chart image, detection.

        For the automatic steps that will read the charts; none does yet.
        """
        with self._lock:
            frames, complete = self._current_frames(list(eligible))
            if not complete:
                raise RuntimeError("analyze the roll before reading its charts")
            overrides = self._record.get("chart_overrides", {})
            indexes = [
                index for index, frame in enumerate(self._record["frames"])
                if frame in frames and self._chart(frame, overrides)
            ]
            with np.load(self._pixels_path()) as saved:
                return [
                    (Path(self._record["frames"][index]["path"]),
                     np.asarray(saved[f"chart{index}"]),
                     dict(self._record["frames"][index]["chart"]))
                    for index in indexes
                ]

    # Work ------------------------------------------------------------------

    @staticmethod
    def collect(paths: Iterable[Path], *, open_editor) -> Tuple[List[dict], List[np.ndarray], List[np.ndarray]]:
        """Read every frame once: pixel sample, reference, chart image, light, chart."""
        frames, samples, charts, densities = [], [], [], []
        for path in [Path(path) for path in paths]:
            editor = open_editor(path)
            display = editor.sources["display"]
            rows = picture_sample(display).astype(np.uint16)
            image = roll_chart.chart_image(roll_negative.picture(np.asarray(display)[..., :3]))
            reference = np.asarray(
                NikonFrameContext.from_capture(editor.bundle).scan_density_reference(),
                dtype=np.float64,
            )
            keep = readable(rows)
            densities.append(-np.log10(rows[keep] / roll_grey.FS16) - reference)
            samples.append(rows)
            charts.append(image)
            frames.append({
                **frame_signature(path), "reference": reference.tolist(),
                "chart": roll_chart.detect(image).to_mapping(),
            })
        if not frames:
            raise ValueError("the roll has no Nikon negatives to analyze")
        light = roll_light.detect(densities)
        for index, frame in enumerate(frames):
            frame.update({
                "red_shift": light.red_shift[index],
                "blue_shift": light.blue_shift[index],
                "warmth": light.warmth[index],
                "detected": "tungsten" if light.tungsten[index] else "daylight",
            })
        return frames, samples, charts

    @staticmethod
    def chart_picture(path: Path, *, open_editor, precalibration=None) -> np.ndarray:
        """The frame's Nikon render over the area its chart image covers, 8-bit RGB.

        It shows the user the chart targets. Chart-image pixel (x, y) covers
        this picture's block at (x * block, y * block).
        """
        shared = dict(precalibration or {})
        settings = EditSettings.from_mapping({
            "cms": False, "light": str(shared.get("light", "tungsten")),
            "matrix": shared.get("matrix", np.eye(3).tolist()),
        })
        rendered, _metadata = open_editor(Path(path)).render_post_cms(settings, quality="display")
        picture = roll_negative.picture(np.asarray(rendered)[..., :3])
        block = roll_chart.chart_block(picture.shape)
        height = picture.shape[0] // block * block
        width = picture.shape[1] // block * block
        return np.round(picture[:height, :width] / 257.0).astype(np.uint8)

    @staticmethod
    def population_path(frames, *, open_editor, light: str, base) -> roll_grey.GreyScale:
        """The roll's near-neutral population path, as density above film base.

        ``frames`` holds (path, reference, pixel sample) per frame, from the
        analysis. Each sample is read after the light conversion only, as
        exposure-normalized density above the roll's film base: the grey
        line's coordinate. Below the chart's black patch the grey line follows
        this path (``nkcolor.nikon.grey_line``).
        """
        base = np.asarray(base, dtype=np.float64).reshape(3)
        densities = []
        for path, _reference, rows in frames:
            editor = open_editor(Path(path))
            editor.set_roll_conversion(roll_negative.RollConversion(base=base, factors=None))
            converted = editor.light_only_source(np.asarray(rows, dtype=np.uint16), light)
            keep = readable(converted)
            exposures = np.maximum(np.asarray(editor.frame_context.captured_exposures, dtype=np.float64), 1.0)
            density = -np.log10(converted[keep].astype(np.float64) / roll_grey.FS16) + np.log10(exposures)
            densities.append(density - base)
        if not densities:
            raise ValueError("the roll has no images to read its shadows from")
        return roll_grey.grey_scale(densities)

    @staticmethod
    def neutralize_from_charts(measured: dict, *, light: str, chart_frames: int, population=None):
        """Fit the grey line to hand-marked test chart grey patches.

        User direction (2026-10-30): when a roll has test charts, only their
        grey patches decide. The grey patches and the film base move onto
        Nikon's grey line (``nkcolor.nikon.grey_line``) on the raw negative,
        so the curves stay straight. ``measured`` holds the grey patches as
        density above the roll film base, the film base in the builder's
        density scale, and Nikon's curves. Returns (result, grey path).
        """
        toe = None if population is None else (population.green, population.red, population.blue)
        path = grey_line.fit_path(measured["densities"], toe=toe)
        result = grey_line.summary(path, measured["master"], measured["templates"], measured["builder_base"])
        result["frame_count"] = int(chart_frames)
        result["curves"] = IDENTITY
        result["light"] = light
        result["source"] = "test charts"
        return result, path

    @staticmethod
    def neutralize(frames, bounds, *, open_editor, precalibration=None) -> dict:
        """Find the grey scale of the daylight frames from their saved data.

        ``frames`` holds (path, reference, pixel sample) per daylight frame.
        ``precalibration`` holds the shared light conversion and crosstalk
        matrix, which act around the curves in the render. Each pass renders
        every frame through Nikon's inversion, weighs each sampled pixel by
        how grey it comes out, and finds the grey scale with those weights.
        """
        bounds = np.asarray(bounds, dtype=np.float64).reshape(3, 2)
        shared = dict(precalibration or {})
        light = str(shared.get("light", "tungsten"))
        matrix = shared.get("matrix", np.eye(3).tolist())

        def settings(curves) -> EditSettings:
            return EditSettings.from_mapping({
                "cms": False, "light": light, "matrix": matrix,
                "curves": curves, "density_bounds": bounds.tolist(),
            })

        # Each frame is opened once and kept for every pass; its full scan is
        # released at once. Each pass renders only the saved sample, which
        # gives the same values as the sample of a full display render
        # (2026-11-03: was five opens and four full renders per frame).
        prepared = []
        for path, _reference, rows in frames:
            # The curves act after the light conversion, on the editor's
            # density axis (the roll film base once it is measured), so
            # measure there
            editor = open_editor(path)
            editor.release_full_source()
            rows = np.asarray(rows, dtype=np.uint16)
            converted = editor.light_source(rows, settings(IDENTITY))
            _tables, reference = editor.density_view(light)
            keep = readable(converted)
            prepared.append((editor, rows, keep, -np.log10(converted[keep] / roll_grey.FS16) - reference))
        if not prepared:
            raise ValueError("the roll has no daylight images to neutralize")
        curves = IDENTITY
        scale = None
        for _pass in range(roll_grey.PASSES):
            weights = []
            for editor, rows, keep, _density in prepared:
                rendered = editor.render_pixels(rows, settings(curves))
                weights.append(roll_grey.neutral_weights_codes(rendered)[keep])
            scale = roll_grey.grey_scale([density for *_rest, density in prepared], weights=weights)
            curves = roll_grey.neutralizing_curves(scale, bounds[:, 0], bounds[:, 1])
        result = scale.to_mapping()
        result["bounds"] = bounds.tolist()
        result["curves"] = curves
        result["light"] = light
        return result


__all__ = ("RollAnalysisService", "FORMAT", "STRIDE", "frame_signature", "picture_sample")
