"""Project-scoped roll film base and test chart grey line.

The film base is measured as the first step of a roll analysis run, never
on open (user direction, 2026-11-04). A roll with no analysis renders as
plain Nikon. The slope match is removed (2026-11-04); a saved roll that
holds it opens without it.

The grey line (``nkcolor.nikon.grey_line``, user direction 2026-10-30) moves
the roll's test chart greys and film base onto Nikon's grey line. Auto
neutralize fits it from the roll's test charts; the user can switch it off
and on. It is saved with the roll measurement.

The film settings (user direction, 2026-11-05) are the roll's film type,
whether C-41 film was developed in ECN-2, and the light the film is
balanced for. With each frame's light they give the frame's film process
correction (``nkcolor.nikon.process_correction``). They are saved with the
roll measurement.
"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import threading
import time
from typing import Callable, Iterable, Optional

import numpy as np
import tifffile

from nkcolor.capture import CaptureBundle, to_nikon_exposures
from nkcolor.nikon import grey_line, process_correction, roll_negative
from nkcolor.nikon.pipeline import scanner_pipeline

from ..state_store import preserve_unreadable, write_durable


FORMAT = "nkcolor-roll-negative-v2"
#: v1 also measured the film base when a roll opened, with no analysis run.
FORMAT_V1 = "nkcolor-roll-negative-v1"
#: Base readings use every second pixel.
BASE_STEP = 2
#: Shown before the film base is measured (copy waits for approval, 2026-11-04).
IDLE_MESSAGE = "The film base is measured when you analyze or neutralize the roll."
DEFAULT_FILM = {"type": "c41", "ecn2_development": False, "balance": "daylight", "chart_light": "sunlight"}


def normalize_film(value) -> dict:
    """Check a film settings mapping and fill in the defaults."""
    if value is None:
        return dict(DEFAULT_FILM)
    if not isinstance(value, dict):
        raise ValueError("the film settings must be an object")
    film = {
        "type": str(value.get("type", DEFAULT_FILM["type"])),
        "ecn2_development": bool(value.get("ecn2_development", False)),
        "balance": str(value.get("balance", DEFAULT_FILM["balance"])),
    }
    if film["type"] not in process_correction.FILM_TYPES:
        raise ValueError("the film type must be c41 or ecn2")
    if film["balance"] not in process_correction.LIGHTS:
        raise ValueError("the film balance must be daylight or tungsten")
    # The light the roll's test charts were shot in (user direction,
    # 2026-11-09). A roll saved before it has the film's own light.
    film["chart_light"] = str(value.get("chart_light", process_correction.BALANCE_LIGHT[film["balance"]]))
    if film["chart_light"] not in process_correction.CHART_LIGHTS:
        raise ValueError("the test chart light must be tungsten, sunlight, flash or overcast")
    if film["type"] == "ecn2":
        film["ecn2_development"] = False
    return film


class RollNegativeService:
    """Own one roll's measured film base and test chart grey line."""

    def __init__(self):
        self._lock = threading.RLock()
        self._path: Optional[Path] = None
        self._calibration: Optional[roll_negative.RollCalibration] = None
        self._grey_line: Optional[grey_line.GreyPath] = None
        self._grey_line_on = False
        self._grey_line_summary: Optional[dict] = None
        self._film = dict(DEFAULT_FILM)
        self._revision = 0
        self._task_token = 0
        self._state = "idle"
        self._image_count = 0
        self._message = "Open a roll to measure its film base."

    def bind(self, project_cache: Path, *, analyzed: bool = False) -> None:
        """Load the saved state for one project cache folder.

        ``analyzed``: the roll has a saved analysis. A v1 file also holds a
        film base measured on open; it is kept only when the roll has an
        analysis or a grey line, so a roll with no analysis renders as plain
        Nikon.
        """
        path = Path(project_cache) / "roll-negative.json"
        calibration = None
        path_value, path_on, path_summary = None, False, None
        film = dict(DEFAULT_FILM)
        state = "idle"
        message = IDLE_MESSAGE
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if value.get("format") not in (FORMAT, FORMAT_V1):
                raise ValueError("unsupported roll measurement format")
            if value.get("calibration") is not None:
                calibration = roll_negative.RollCalibration.from_mapping(value["calibration"])
            saved_line = value.get("grey_line")
            if saved_line is not None:
                path_value = grey_line.GreyPath.from_mapping(saved_line["path"])
                path_on = bool(saved_line.get("on", True))
                path_summary = dict(saved_line.get("summary") or {})
            film = normalize_film(value.get("film"))
            if value.get("format") == FORMAT_V1 and not analyzed and path_value is None:
                calibration = None
            if calibration is not None:
                state = "ready"
                message = self._ready_message(calibration)
        except FileNotFoundError:
            pass
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            # The next change is saved over this file: keep the film settings first
            preserve_unreadable(path, error)
            state = "failed"
            message = f"Could not read the saved roll measurement: {error}"
        with self._lock:
            self._path = path
            self._calibration = calibration
            self._grey_line, self._grey_line_on, self._grey_line_summary = path_value, path_on, path_summary
            self._film = film
            self._revision += 1
            self._task_token += 1
            self._state = state
            self._image_count = 0
            self._message = message

    def clear(self) -> None:
        with self._lock:
            self._path = None
            self._calibration = None
            self._grey_line, self._grey_line_on, self._grey_line_summary = None, False, None
            self._film = dict(DEFAULT_FILM)
            self._revision += 1
            self._task_token += 1
            self._state = "idle"
            self._image_count = 0
            self._message = "Open a roll to measure its film base."

    @staticmethod
    def _ready_message(calibration: roll_negative.RollCalibration) -> str:
        missing = [name for name, used in zip("RGB", calibration.base_frames) if used == 0]
        text = (
            f"Measured {calibration.frame_count} images. Film base from "
            f"{min(calibration.base_frames)}-{max(calibration.base_frames)} images per channel."
        )
        if missing:
            text += f" No usable film base in {', '.join(missing)}: each frame uses its own reading."
        return text

    def _write_locked(self) -> None:
        if self._path is None:
            raise RuntimeError("open a roll before changing the roll measurement")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        value = {
            "format": FORMAT,
            "calibration": None if self._calibration is None else self._calibration.to_mapping(),
            "grey_line": None if self._grey_line is None else {
                "path": self._grey_line.to_mapping(),
                "on": self._grey_line_on,
                "summary": self._grey_line_summary,
            },
            "film": self._film,
        }
        write_durable(self._path, json.dumps(value, indent=2) + "\n")

    def status(self, *, eligible_images: int = 0) -> dict:
        with self._lock:
            calibration = self._calibration
            return {
                "available": self._path is not None,
                "measured": calibration is not None,
                "state": self._state,
                "image_count": int(eligible_images),
                "measured_image_count": 0 if calibration is None else calibration.frame_count,
                "base_frames": [0, 0, 0] if calibration is None else list(calibration.base_frames),
                "revision": self._revision,
                "message": self._message,
                "grey_line": self._grey_line_status_locked(),
                "film": dict(self._film),
            }

    def _grey_line_status_locked(self) -> Optional[dict]:
        if self._grey_line is None:
            return None
        return {"on": self._grey_line_on, "summary": self._grey_line_summary}

    def grey_line_status(self) -> Optional[dict]:
        with self._lock:
            return self._grey_line_status_locked()

    def base(self) -> Optional[np.ndarray]:
        """The roll film base, exposure-normalized, or None before a measurement."""
        with self._lock:
            return None if self._calibration is None else self._calibration.base_array()

    def set_grey_line(self, path: grey_line.GreyPath, summary: dict) -> None:
        """Keep a newly fitted grey line and switch it on."""
        with self._lock:
            previous = (self._grey_line, self._grey_line_on, self._grey_line_summary)
            self._grey_line, self._grey_line_on, self._grey_line_summary = path, True, dict(summary)
            try:
                self._write_locked()
            except Exception:
                self._grey_line, self._grey_line_on, self._grey_line_summary = previous
                raise
            self._revision += 1

    def set_grey_line_on(self, on: bool) -> bool:
        """Switch the grey line on or off. True on change."""
        with self._lock:
            if self._grey_line is None:
                raise ValueError("Auto neutralize the roll from its test charts first")
            if bool(on) == self._grey_line_on:
                return False
            self._grey_line_on = bool(on)
            try:
                self._write_locked()
            except Exception:
                self._grey_line_on = not bool(on)
                raise
            self._revision += 1
            return True

    def film(self) -> dict:
        with self._lock:
            return dict(self._film)

    def set_film(self, value) -> bool:
        """Save the roll's film settings. True on change."""
        film = normalize_film(value)
        with self._lock:
            if film == self._film:
                return False
            previous = self._film
            self._film = film
            try:
                self._write_locked()
            except Exception:
                self._film = previous
                raise
            self._revision += 1
            return True

    def process_for(self, frame_light, slope_factors=None) -> process_correction.ProcessCorrection:
        """One frame's film process correction; ``frame_light`` and the
        roll's measured ``slope_factors`` may be None."""
        film = self.film()
        return process_correction.for_frame(
            film["type"], film["ecn2_development"], film["balance"], frame_light, slope_factors
        )

    def conversion(self, frame_light=None, slope_factors=None) -> Optional[roll_negative.RollConversion]:
        """Return what one frame's edit session needs, or None for plain Nikon.

        ``frame_light`` is the frame's light from the roll analysis, or None.
        ``slope_factors`` are the roll's measured ECN-2 slope factors from
        the analysis, or None for the constant ones. Before a measurement
        only the process correction can need a conversion; each frame then
        uses its own film base reading.
        """
        process = self.process_for(frame_light, slope_factors)
        with self._lock:
            calibration = self._calibration
            path = self._grey_line if self._grey_line_on else None
            film = dict(self._film)
        if path is not None:
            # A grey in the film's own light goes on Nikon's line, so the
            # charts keep their light's change (user direction, 2026-11-09)
            path = replace(path, light=process_correction.chart_light_change(
                film["chart_light"], film["balance"]
            ))
        if calibration is None and not process.active:
            return None
        return roll_negative.RollConversion(
            base=np.full(3, np.nan) if calibration is None else calibration.base_array(),
            grey_line=path,
            # With the test chart correction every frame shares the roll's
            # black point (2026-10-30). Nikon's per-frame balance still runs
            # (2026-11-02).
            roll_balance=path is not None,
            # The grey line, when on, replaces the process correction
            process=process if process.active and path is None else None,
        )

    def touch(self) -> None:
        """Mark that a frame's conversion changed (its light), so the browser
        renders again."""
        with self._lock:
            self._revision += 1

    def needs_base(self) -> bool:
        """The film settings ask for the film base and the roll has none."""
        with self._lock:
            if self._path is None or self._calibration is not None:
                return False
            if self._state in ("queued", "measuring"):
                return False
            film = dict(self._film)
        return film["type"] == "ecn2" or film["ecn2_development"]

    @staticmethod
    def _read_frame(path: Path, timings: Optional[dict] = None):
        """One frame's film base reading, scan exposures, and scanner.

        ``timings``, when given, receives the time to read the pixels and the
        time to find the film base, in ms.
        """
        started = time.perf_counter()
        bundle = CaptureBundle.load(path, verify=False)
        manifest = bundle.manifest
        scan = manifest["scan"]
        try:
            source = np.asarray(tifffile.memmap(bundle.path(scan["file"]), mode="r"))
        except (OSError, ValueError):
            source = np.asarray(tifffile.imread(bundle.path(scan["file"])))
        if source.ndim != 3 or source.shape[2] < 3 or source.dtype != np.uint16:
            raise ValueError(f"{path.name} must contain 16-bit RGB pixels")
        exposures = np.asarray(
            [float(scan["exposures"][name]) for name in ("red", "green", "blue")]
        )
        profile = scanner_pipeline(manifest.get("scanner", {}).get("model"))
        if profile is None:
            raise ValueError(f"{path.name} comes from an unsupported scanner")
        # The scan as Nikon Scan's exposures (`scan.exposures`) would give it.
        # The rescale is per pixel, so it runs after subsampling. The native
        # film base finder reads the codes as `code / 65535`.
        codes = to_nikon_exposures(source[::BASE_STEP, ::BASE_STEP, :3], manifest)
        read = time.perf_counter()
        reading = roll_negative.find_film_base_codes(codes)
        if timings is not None:
            timings["read_ms"] = round((read - started) * 1000.0, 1)
            timings["base_ms"] = round((time.perf_counter() - read) * 1000.0, 1)
            timings["pixels"] = list(source.shape[:2])
        return reading, exposures, profile

    def measure(
        self, paths: Iterable[Path], on_frame: Optional[Callable[[int, str, dict], None]] = None,
    ) -> roll_negative.RollCalibration:
        """Measure paths without changing the saved state.

        ``on_frame(count, name, details)`` is called after each frame is
        read, so a long roll shows that it moves (user report, 2026-11-07:
        "stuck on measuring 39 roll images"). ``details`` holds the times,
        the reading and the scanner.
        """
        names, readings, exposures, profiles = [], [], [], set()
        for path in paths:
            timings = {}
            reading, scan_exposures, profile = self._read_frame(Path(path), timings)
            names.append(Path(path).name)
            readings.append(reading)
            exposures.append(scan_exposures)
            profiles.add(profile.name)
            if on_frame is not None:
                on_frame(len(names), Path(path).name, {
                    **timings,
                    "scanner": profile.name,
                    "base": [round(float(v), 5) for v in reading.value],
                    "ok": bool(reading.ok),
                    "reason": reading.reason,
                    "clipped": [round(float(v), 3) for v in reading.clipped],
                    "counts": [bool(v) for v in reading.counts()],
                })
        if not readings:
            raise ValueError("the roll has no Nikon captures to measure")
        if len(profiles) != 1:
            raise ValueError("the roll mixes scanners; measure one scanner's frames at a time")
        return roll_negative.measure_roll(names, readings, exposures)

    def begin_measurement(self, image_count: int) -> int:
        with self._lock:
            if self._path is None:
                raise RuntimeError("open a roll before measuring it")
            if int(image_count) < 1:
                raise ValueError("the roll has no Nikon captures to measure")
            if self._state in ("queued", "measuring"):
                raise RuntimeError("a roll measurement is already running")
            self._task_token += 1
            self._state = "queued"
            self._image_count = int(image_count)
            self._message = f"Roll measurement queued for {image_count} images."
            return self._task_token

    def mark_measuring(self, token: int) -> bool:
        with self._lock:
            if token != self._task_token:
                return False
            self._state = "measuring"
            self._message = f"Measuring {self._image_count} roll images."
            return True

    def commit_measurement(self, token: int, calibration: roll_negative.RollCalibration) -> bool:
        with self._lock:
            if token != self._task_token:
                return False
            previous = self._calibration
            self._calibration = calibration
            self._state = "ready"
            self._message = self._ready_message(calibration)
            try:
                self._write_locked()
            except Exception:
                self._calibration = previous
                self._state = "failed"
                self._message = "Could not save the roll measurement."
                raise
            self._revision += 1
            return True

    def fail_measurement(self, token: int, error: BaseException) -> bool:
        with self._lock:
            if token != self._task_token:
                return False
            self._state = "failed"
            self._message = str(error)
            return True


__all__ = ("RollNegativeService", "DEFAULT_FILM", "FORMAT", "FORMAT_V1", "IDLE_MESSAGE", "normalize_film")
