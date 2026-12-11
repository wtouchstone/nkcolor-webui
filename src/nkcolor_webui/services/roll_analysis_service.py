"""Project-scoped roll analysis: one data collection, then automatic steps.

User direction (2026-10-29): "Analyze roll" collects every piece of roll
data that an automatic step uses, and does nothing else. Each automatic step
works from that saved data only; a new step must extend the collection, not
read the roll again. The collection holds, for each Nikon negative, a fixed
sample of its picture pixels as scanned and its pre-calibration reference
density. The collection still records a light detection for each frame
(``nkcolor.roll_light``), but it no longer sets the frame's light: every
frame is daylight until the user marks it, with or without an analysis
(user direction, 2026-11-27). The automatic
color chart detection is removed (user direction, 2026-11-03: "remove auto
chart detection"); test charts are marked by hand (``chart_mark_service``).

"Auto neutralize" is the first automatic step. It finds the roll's grey
scale (``nkcolor.roll_grey``) in the pre-calibration density domain: each
image's density on the editor's density axis (the roll film base, scanner
exposure adjusted, once it is measured), between the global dmin and dmax.
Greys are the pixels Nikon Scan's own analyzer takes as neutral, in one pass
(user direction, 2026-11-03).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import uuid
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from nkcolor import density_curves, roll_grey, roll_light
from nkcolor.nikon import grey_line, process_correction, roll_negative
from nkcolor.nikon.edit import EditSettings
from nkcolor.nikon.frame_context import NikonFrameContext

from ..state_store import preserve_unreadable, write_durable


# v2 (2026-10-30): each frame also has a chart image and a chart detection.
# v3 (2026-10-30): chart patches are sampled in a square along the grid axes,
# and each detection carries its sample size.
# v4 (2026-11-03): no chart image and no chart detection. A v3 analysis still
# reads: its chart data is ignored. An older analysis reads as not analyzed.
FORMAT = "nkcolor-roll-analysis-v4"
READABLE_FORMATS = (FORMAT, "nkcolor-roll-analysis-v3")
IDENTITY = {name: [[0.0, 0.0], [1.0, 1.0]] for name in ("red", "green", "blue")}
#: A frame's light (user direction, 2026-11-18): the four lights, or
#: "exclude", which keeps the frame out of Neutralize.
LIGHTS = process_correction.FRAME_LIGHTS + (process_correction.EXCLUDE,)
#: Keep every this-many-th picture pixel. The analyses use histograms and
#: medians, so a quarter of the display pixels gives the same result.
STRIDE = 4
TASKS = ("collect", "neutralize")
#: The frame lights, saved apart from the analysis (user direction,
#: 2026-11-27: "auto-populate daylight into all the films without the need
#: for a roll analysis ... our roll analysis SUCKS"). Only lights other than
#: the default are saved.
LIGHTS_FORMAT = "nkcolor-frame-lights-v1"
#: Every frame's light until the user marks it.
DEFAULT_LIGHT = "daylight"


def _uses_roll_frames(result: dict) -> bool:
    """Whether a neutralize result read the roll frames, so that it holds
    only while the roll analysis is current.

    Test chart greys and picked greys are read from their frames when
    Neutralize runs, so a result from them alone holds without an analysis.
    It held only for test charts alone, so charts with picked greys showed
    no result (user report, 2026-12-04: "it just says roll changed since
    analysis").
    """
    inputs = result.get("inputs")
    if isinstance(inputs, dict):
        return any(bool(inputs.get(light)) for light in ("daylight", "tungsten", "flash", "overcast"))
    # A result that names no inputs is taken to have read the roll frames
    source = str(result.get("source", ""))
    return not source or "roll frames" in source


def frame_signature(path: Path) -> Dict[str, object]:
    """The file identity that says whether a saved frame is still current."""
    stat = Path(path).stat()
    return {"path": str(path), "size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}


def picture_sample(image: np.ndarray) -> np.ndarray:
    """The fixed sample of a display-size image's picture pixels, one row each."""
    rows = roll_negative.picture(np.asarray(image)[..., :3]).reshape(-1, 3)
    return rows[::STRIDE]


def readable(rows: np.ndarray) -> np.ndarray:
    """Which 16-bit pixel rows are neither clipped, film base, nor too dense
    (``roll_grey.readable_rows``, native)."""
    return roll_grey.readable_rows(rows)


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
        # Each frame's light other than daylight, by path
        self._lights: Dict[str, str] = {}

    # Files -----------------------------------------------------------------

    def _json_path(self) -> Path:
        return self._folder / "roll-analysis.json"

    def _pixels_path(self) -> Path:
        return self._folder / "roll-analysis.npz"

    @staticmethod
    def _read_lights(folder: Path, record: Optional[dict]) -> Tuple[Dict[str, str], bool]:
        """The saved frame lights, and whether they must be written.

        A roll saved before 2026-11-27 kept its lights in the analysis: the
        detected light, or the user's mark. Those lights move to their own
        file once, so every frame keeps the light it had.
        """
        path = folder / "frame-lights.json"
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if value.get("format") != LIGHTS_FORMAT or not isinstance(value.get("lights"), dict):
                raise ValueError("unsupported frame lights format")
            return {str(k): str(v) for k, v in value["lights"].items()
                    if v in LIGHTS and v != DEFAULT_LIGHT}, False
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as caught:
            preserve_unreadable(path, caught)
            return {}, False
        if record is None:
            return {}, False
        overrides = record.get("overrides", {})
        lights = {}
        for frame in record.get("frames", []):
            light = overrides.get(str(frame["path"]), str(frame.get("detected", DEFAULT_LIGHT)))
            if light in LIGHTS and light != DEFAULT_LIGHT:
                lights[str(frame["path"])] = light
        return lights, True

    def _write_lights(self, lights: Mapping[str, str]) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        value = {"format": LIGHTS_FORMAT, "lights": dict(sorted(lights.items()))}
        write_durable(self._folder / "frame-lights.json", json.dumps(value, indent=2) + "\n")

    def bind(self, project_cache: Path) -> None:
        """Load the saved analysis for one project cache folder."""
        folder = Path(project_cache)
        record = None
        state = "idle"
        error = ""
        try:
            value = json.loads((folder / "roll-analysis.json").read_text(encoding="utf-8"))
            if value.get("format") in READABLE_FORMATS:
                record = value
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as caught:
            # The next analysis is saved over this file: keep the light marks first
            preserve_unreadable(folder / "roll-analysis.json", caught)
            state = "failed"
            error = f"Could not read the saved roll analysis: {caught}"
        lights, migrate = self._read_lights(folder, record)
        with self._lock:
            self._folder = folder
            self._record = record
            self._lights = lights
            if migrate:
                self._write_lights(lights)
            self._task_token += 1
            self._task = ""
            self._state = state
            self._image_count = 0
            self._error = error
            self._last_result = None

    def has_record(self) -> bool:
        """True when the open roll has a saved analysis."""
        with self._lock:
            return self._record is not None

    def clear(self) -> None:
        with self._lock:
            self._folder = None
            self._record = None
            self._lights = {}
            self._task_token += 1
            self._task = ""
            self._state = "idle"
            self._image_count = 0
            self._error = ""

    def _write_json(self, record: dict) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        write_durable(self._json_path(), json.dumps(record, indent=2) + "\n")

    def _write_pixels(self, samples: Sequence[np.ndarray]) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._pixels_path()
        temporary = path.with_name(f".{path.stem}.{uuid.uuid4().hex}.tmp.npz")
        try:
            arrays = {f"frame{index}": np.asarray(rows, dtype=np.uint16)
                      for index, rows in enumerate(samples)}
            # Stored, not compressed: 16-bit film pixels compress by 2% and
            # the compression took half of Analyze roll (2026-11-03).
            np.savez(temporary, **arrays)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    # Frames ----------------------------------------------------------------

    def _light(self, path) -> str:
        """One frame's light: the user's mark, or daylight."""
        return self._lights.get(str(path), DEFAULT_LIGHT)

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
        """The light of every frame on the roll, by path, with or without an
        analysis (2026-11-27). ``detected`` is the default light, daylight:
        a light that differs from it is the user's mark. ``warmth`` is the
        analysis reading, or 0 without one."""
        with self._lock:
            analyzed = {str(frame["path"]): frame for frame in (self._record or {}).get("frames", [])}
            return [{
                "path": str(path),
                "light": self._light(path),
                "detected": DEFAULT_LIGHT,
                "warmth": float(analyzed.get(str(path), {}).get("warmth", 0.0)),
            } for path in eligible]

    def slope_factors(self) -> Optional[Tuple[float, float, float]]:
        """The roll's measured ECN-2 slope factors, or None.

        Read on every render, so it checks no file signature, as
        ``frame_light``.
        """
        with self._lock:
            value = (self._record or {}).get("slope_factors")
        return None if value is None else tuple(float(v) for v in value)

    def frame_light(self, path: Path) -> str:
        """One frame's light: the user's mark, or daylight. No analysis is
        needed (user direction, 2026-11-27). Read on every render of the
        frame (its film process correction)."""
        with self._lock:
            return self._light(path)

    def set_light(self, path: Path, light: str) -> bool:
        """Set one frame's light. Returns True on change. No analysis is
        needed (user direction, 2026-11-27)."""
        if light not in LIGHTS:
            raise ValueError("light must be daylight, tungsten, flash, overcast or exclude")
        with self._lock:
            if self._folder is None:
                raise RuntimeError("open a roll before marking its images")
            if self._light(path) == light:
                return False
            lights = dict(self._lights)
            if light == DEFAULT_LIGHT:
                lights.pop(str(path), None)
            else:
                lights[str(path)] = light
            self._write_lights(lights)
            self._lights = lights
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
            return f"Finding the grey scale from {self._image_count} images."
        if self._record is None:
            return "Not analyzed."
        if not complete:
            return "The roll changed since the analysis. Analyze it again."
        lights = [self._light(frame["path"]) for frame in frames]
        counts = [f"{lights.count('daylight')} daylight", f"{lights.count('tungsten')} tungsten"]
        counts += [f"{lights.count(name)} {name}" for name in ("flash", "overcast") if name in lights]
        if process_correction.EXCLUDE in lights:
            counts.append(f"{lights.count(process_correction.EXCLUDE)} excluded")
        return f"Analyzed {len(frames)} images: {', '.join(counts)}."

    def status(self, eligible: Iterable[Path] = ()) -> dict:
        eligible = list(eligible)
        with self._lock:
            frames, complete = self._current_frames(eligible)
            saved = (self._record or {}).get("neutralize")
            result = saved if complete or (saved and not _uses_roll_frames(saved)) else None
            if result is None and self._last_result and not _uses_roll_frames(self._last_result):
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
                "slope_factors": (self._record or {}).get("slope_factors") if complete else None,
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
        self, token: int, frames: List[dict], samples: Sequence[np.ndarray], *, then: str = "",
        slope_factors: Optional[Sequence[float]] = None,
    ) -> bool:
        """Save a finished collection. The frame lights do not change: they
        are saved apart from the analysis (2026-11-27).

        ``then`` names the task that runs next under the same token (the
        test chart chain: analysis, then neutralize); the state stays running.
        ``slope_factors`` are the roll's measured ECN-2 slope factors
        (``measure_slope_factors``), or None.
        """
        with self._lock:
            if token != self._task_token or self._folder is None:
                return False
            record = {"format": FORMAT, "stride": STRIDE, "frames": frames,
                      "neutralize": None,
                      "slope_factors": None if slope_factors is None else [float(v) for v in slope_factors]}
            self._write_pixels(samples)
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

    def frames_with_light(self, eligible: Iterable[Path], light) -> List[Tuple[Path, np.ndarray, np.ndarray]]:
        """The saved data of each frame in this light, or in any of these
        lights: path, reference, pixel sample."""
        lights = (light,) if isinstance(light, str) else tuple(light)
        with self._lock:
            frames, complete = self._current_frames(list(eligible))
            if not complete:
                raise RuntimeError("analyze the roll before neutralizing it")
            indexes = [
                index for index, frame in enumerate(self._record["frames"])
                if frame in frames and self._light(frame["path"]) in lights
            ]
            if not indexes:
                named = " or ".join(lights)
                raise ValueError(
                    f"No {named} images on this roll. Mark at least one image as {lights[0]}."
                )
            with np.load(self._pixels_path()) as saved:
                return [
                    (Path(self._record["frames"][index]["path"]),
                     np.asarray(self._record["frames"][index]["reference"], dtype=np.float64),
                     np.asarray(saved[f"frame{index}"]))
                    for index in indexes
                ]

    def without_excluded(self, paths: Iterable[Path]) -> List[Path]:
        """The paths whose frame light is not "exclude" (user direction,
        2026-11-18: a hard block for solid colour and other odd frames)."""
        return [Path(path) for path in paths if self.frame_light(Path(path)) != process_correction.EXCLUDE]

    # Work ------------------------------------------------------------------

    @staticmethod
    def collect(paths: Iterable[Path], *, open_editor) -> Tuple[List[dict], List[np.ndarray]]:
        """Read every frame once: pixel sample, reference, light."""
        frames, samples, densities = [], [], []
        for path in [Path(path) for path in paths]:
            editor = open_editor(path)
            display = editor.sources["display"]
            rows = picture_sample(display).astype(np.uint16)
            reference = np.asarray(
                NikonFrameContext.from_capture(editor.bundle).scan_density_reference(),
                dtype=np.float64,
            )
            _keep, density = roll_grey.readable_densities(rows, reference)
            densities.append(density)
            samples.append(rows)
            frames.append({**frame_signature(path), "reference": reference.tolist()})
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
        return frames, samples

    @staticmethod
    def population_path(frames, *, open_editor, base) -> roll_grey.GreyScale:
        """The roll's near-neutral population path, as density above film base.

        ``frames`` holds (path, reference, pixel sample) per frame, from the
        analysis. Each sample is read as scanned, as exposure-normalized
        density above the roll's film base. The ECN-2 slope factors are
        measured on it (``measure_slope_factors``).
        """
        base = np.asarray(base, dtype=np.float64).reshape(3)
        densities = []
        for path, _reference, rows in frames:
            editor = open_editor(Path(path))
            editor.set_roll_conversion(roll_negative.RollConversion(base=base))
            converted = np.asarray(rows, dtype=np.uint16)
            exposures = np.maximum(np.asarray(editor.frame_context.captured_exposures, dtype=np.float64), 1.0)
            _keep, density = roll_grey.readable_densities(converted, base, exposures)
            densities.append(density)
        if not densities:
            raise ValueError("the roll has no images to read its shadows from")
        return roll_grey.grey_scale(densities)

    @staticmethod
    def measure_slope_factors(frames, *, open_editor, base) -> Optional[Tuple[float, float, float]]:
        """The roll's ECN-2 slope factors, measured on its raw grey scale.

        User direction, 2026-11-12 ("1. yes"): the ECN-2 correction uses
        slopes measured on the roll, not the factors of one 500T roll.
        ``frames`` holds (path, reference, pixel sample) per frame, as
        ``population_path``. None when the grey scale gives no measurement.
        """
        frames = list(frames)
        if not frames:
            return None
        scale = RollAnalysisService.population_path(frames, open_editor=open_editor, base=base)
        assets = open_editor(Path(frames[0][0])).precalibration_builder.assets
        return process_correction.measured_factors(
            scale.green, scale.red, scale.blue, scale.share, assets.master, assets.templates
        )

    @staticmethod
    def neutralize(frames, bounds, *, open_editor, precalibration=None, charts=None, light=None,
                   picks=None) -> dict:
        """Make the roll's one neutralizing curve from every checked input.

        User direction (2026-11-18): one curve, from the checked inputs; a
        new Neutralize replaces the user's edits. ``frames`` holds (path,
        reference, pixel sample) per checked frame; it may be empty when
        only test chart greys are checked. ``charts`` is the chart grey
        measurement (``ChartMarkService.grey_densities``) or None, read in
        each chart frame's own light, so ``light`` is None; a light change
        (``process_correction.chart_light_change``) moves the charts' goal
        when the greys were read without one. ``precalibration`` holds the shared
        crosstalk matrix. ``open_editor`` gives each frame's editor with its
        roll conversion (film process correction), so the grey pixels are
        read after it, where the curves act. The roll's grey pixels are the
        ones Nikon Scan's analyzer takes as neutral
        (``roll_grey.nikon_neutral_mask``, user direction 2026-11-03), read
        after the roll conversion as Nikon reads its meter.

        ``picks`` is the user's picked greys (``GreyPickService.densities``)
        or None, read in each frame's own light (user direction, 2026-11-23).

        Chart greys decide between their thinnest and densest patch, the
        roll's pixels outside it, moved to pass through each picked grey,
        and the rest is extended
        (``nkcolor.nikon.grey_line.neutral_points``). ``sources`` gives,
        per channel, the stretch of the curve's input each one decides, from
        0 to 1 on the curve's axis.
        """
        bounds = np.asarray(bounds, dtype=np.float64).reshape(3, 2)
        frames = list(frames)
        pick_densities = None if picks is None else list(picks.get("densities", []))
        if not frames and charts is None and not pick_densities:
            raise ValueError("select what to neutralize from")
        shared = dict(precalibration or {})
        settings = EditSettings.from_mapping({
            "cms": False, "matrix": shared.get("matrix", np.eye(3).tolist()),
            "curves": IDENTITY, "density_bounds": bounds.tolist(),
        })
        densities, weights, builder_bases = [], [], []
        assets = None
        for path, _reference, rows in frames:
            # The curves act after the roll conversion, on the editor's
            # density axis (the roll film base once it is measured), so
            # measure there
            editor = open_editor(path)
            editor.release_full_source()
            rows = np.asarray(rows, dtype=np.uint16)
            converted = editor.light_source(rows, settings)
            _tables, reference = editor.density_view()
            context = editor.frame_context
            neutral = roll_grey.nikon_neutral_mask(
                converted,
                roll_grey.nikon_gate_exposure(
                    context.captured_exposures, context.meter_exposures,
                    context.startup_exposures, context.profile,
                ),
                variant=context.profile.variant,
            )
            keep, density = roll_grey.readable_densities(converted, reference)
            densities.append(density)
            weights.append(neutral[keep].astype(np.float64))
            builder_bases.append(editor.converted_builder_base())
            assets = editor.precalibration_builder.assets
        result = {}
        scale = None
        if densities:
            scale = roll_grey.grey_scale(densities, weights=weights)
            result.update(scale.to_mapping())
            result["neutral_share"] = float(
                sum(float(w.sum()) for w in weights) / max(1, sum(w.size for w in weights))
            )
        chart = None
        master = None if assets is None else assets.master
        templates = None if assets is None else assets.templates
        if charts is not None:
            chart = grey_line.fit_path(charts["densities"])
            builder_bases.extend(charts["builder_bases"])
            if master is None:
                master, templates = charts["master"], charts["templates"]
        # A grey leaves on Nikon's grey line, where Nikon's colour gate and
        # fixed curves expect it (user direction, 2026-11-07). Equal densities
        # put red too dense and blue too thin for Nikon: its gate then kept
        # 6-36 % of the meter on 13 of 39 Berlin 500T frames.
        if pick_densities:
            builder_bases.extend(picks.get("builder_bases", []))
            if master is None:
                master, templates = picks.get("master"), picks.get("templates")
        line_base = np.median(np.asarray(builder_bases, dtype=np.float64), axis=0)
        points = grey_line.neutral_points(
            master, templates, line_base, population=scale, chart=chart,
            light=light if chart is not None else None, picks=pick_densities or None,
        )
        unclipped = roll_grey.neutralizing_curves(
            points, bounds[:, 0], bounds[:, 1], goal=points["goal"],
            knots=points["greys"] if points.get("greys") is not None and np.size(points["greys"]) else None,
            clip=False,
        )
        # The saved form: density above film base, which no crop moves
        # (2026-11-18). Its outputs may pass the top of the measured range;
        # the render range grows to hold them (user direction, 2026-11-23:
        # a curve clipped at the top of its axis flattened 014's clouds).
        result["density_curves"] = density_curves.density_curves(unclipped, bounds)
        render_bounds = density_curves.room_for_curves(bounds, result["density_curves"])
        result["curves"] = density_curves.unit_curves(result["density_curves"], render_bounds)
        result["sources"] = curve_sources(points, render_bounds)
        # The bounds the curves above are drawn over: the measured range
        # with room for the curves' output
        result["bounds"] = render_bounds.tolist()
        result["line_base"] = [float(v) for v in line_base]
        if chart is not None:
            result["chart"] = chart.to_mapping()
        return result


def curve_sources(points: dict, bounds) -> dict:
    """Per channel, the stretch of the curve's input each input decides.

    The curve's axis runs from each channel's low density bound (0) to its
    high one (1). A green range of the grey path maps to the channel's own
    densities along that path. Stretches outside every range are extended.
    """
    bounds = np.asarray(bounds, dtype=np.float64).reshape(3, 2)
    span = np.maximum(bounds[:, 1] - bounds[:, 0], 1e-9)
    green = np.asarray(points["green"], dtype=np.float64)
    result = {}
    for channel, name in enumerate(grey_line.CHANNELS):
        values = green if channel == 1 else np.maximum.accumulate(
            np.asarray(points[name], dtype=np.float64)
        )
        stretches = []
        for item in points["ranges"]:
            low, high = (float(np.interp(g, green, values)) for g in item["green"])
            start, end = (float(np.clip((v - bounds[channel, 0]) / span[channel], 0.0, 1.0)) for v in (low, high))
            if end > start:
                # "density": the same stretch in density above film base, so a
                # plot over other bounds can place it (2026-11-18)
                stretches.append({"source": item["source"], "range": [round(start, 6), round(end, 6)],
                                  "density": [round(max(low, float(bounds[channel, 0])), 6),
                                              round(min(high, float(bounds[channel, 1])), 6)]})
        result[name] = stretches
    return result


__all__ = ("RollAnalysisService", "FORMAT", "STRIDE", "curve_sources", "frame_signature", "picture_sample")
