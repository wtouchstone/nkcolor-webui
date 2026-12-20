"""Project-scoped roll film base and film settings.

The film base is measured as the first step of a roll analysis run, never
on open (user direction, 2026-11-04). A roll with no analysis renders as
plain Nikon. The slope match is removed (2026-11-04); a saved roll that
holds it opens without it.

The test chart grey line no longer moves the negative in a step of its own:
Neutralize puts the chart greys into the pre-calibration density curves
(user direction, 2026-11-18). A saved roll that holds a grey line opens
without it.

The film settings (user direction, 2026-11-05) are the roll's film type,
whether C-41 film was developed in ECN-2, and the light the film is
balanced for. With each frame's light they give the frame's film process
correction (``nkcolor.nikon.process_correction``). They are saved with the
roll measurement.
"""

from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import threading
import time
from typing import Callable, Iterable, Optional

import numpy as np
import tifffile

from nkcolor.capture import CaptureBundle, to_nikon_exposures
from nkcolor.nikon import process_correction, roll_negative
from nkcolor.nikon.pipeline import scanner_pipeline

from ..state_store import preserve_unreadable, write_durable


FORMAT = "nkcolor-roll-negative-v2"
#: v1 also measured the film base when a roll opened, with no analysis run.
FORMAT_V1 = "nkcolor-roll-negative-v1"
#: Base readings use every second pixel.
BASE_STEP = 2
#: Each frame's film base reading, by scan file, size and time: a new frame on
#: the roll measures the base again without reading the others (2026-11-21).
_FRAME_READINGS: dict = {}
_FRAME_DMAX_READINGS: dict = {}
#: Shown before the film base is measured (copy waits for approval, 2026-11-04).
IDLE_MESSAGE = ""
DEFAULT_FILM = {
    "align_base": False,
    "anchor_black": False,
    "slopes": "nikon_c41",
    "light_balance": "off",
}


def normalize_film(value) -> dict:
    """Check a film settings mapping and fill in defaults.

    Accepts both the current outcome-based settings (``align_base``,
    ``anchor_black``, ``slopes``, ``light_balance``) and legacy situation
    settings (``type``, ``ecn2_development``, ``balance``).
    """
    if value is None:
        return dict(DEFAULT_FILM)
    if not isinstance(value, dict):
        raise ValueError("the film settings must be an object")
    if any(k in value for k in ("align_base", "anchor_black", "slopes", "light_balance")):
        align_base = bool(value.get("align_base", DEFAULT_FILM["align_base"]))
        anchor_black = bool(value.get("anchor_black", DEFAULT_FILM["anchor_black"]))
        slopes = str(value.get("slopes", DEFAULT_FILM["slopes"]))
        light_balance = str(value.get("light_balance", DEFAULT_FILM["light_balance"]))
        if slopes not in process_correction.SLOPE_MODES:
            raise ValueError("channel slopes must be nikon_c41, ecn2 or measured")
        if light_balance not in process_correction.LIGHT_BALANCES:
            raise ValueError("film light balance must be off, daylight or tungsten")
        return {
            "align_base": align_base,
            "anchor_black": anchor_black,
            "slopes": slopes,
            "light_balance": light_balance,
        }
    film_type = str(value.get("type", "c41"))
    if film_type not in process_correction.FILM_TYPES:
        raise ValueError("the film type must be c41 or ecn2")
    ecn2_dev = bool(value.get("ecn2_development", False)) if film_type == "c41" else False
    balance = str(value.get("balance", "daylight"))
    if balance not in process_correction.LIGHTS:
        raise ValueError("the film balance must be daylight or tungsten")
    return {
        "align_base": film_type == "ecn2" or ecn2_dev,
        "anchor_black": False,
        "slopes": "ecn2" if film_type == "ecn2" else "nikon_c41",
        "light_balance": balance if (film_type == "ecn2" or ecn2_dev or balance != "daylight") else "off",
    }


class RollNegativeService:
    """Own one roll's measured film base and film settings."""

    def __init__(self):
        self._lock = threading.RLock()
        self._path: Optional[Path] = None
        self._calibration: Optional[roll_negative.RollCalibration] = None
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
        analysis or a saved grey line, so a roll with no analysis renders as
        plain Nikon.
        """
        path = Path(project_cache) / "roll-negative.json"
        calibration = None
        had_line = False
        film = dict(DEFAULT_FILM)
        state = "idle"
        message = IDLE_MESSAGE
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if value.get("format") not in (FORMAT, FORMAT_V1):
                raise ValueError("unsupported roll measurement format")
            if value.get("calibration") is not None:
                calibration = roll_negative.RollCalibration.from_mapping(value["calibration"])
            # A grey line saved before 2026-11-18 is dropped on the next save
            had_line = value.get("grey_line") is not None
            film = normalize_film(value.get("film"))
            if value.get("format") == FORMAT_V1 and not analyzed and not had_line:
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

    def clear_measurement(self) -> bool:
        """Clear the saved roll film base while keeping the roll's film settings."""
        with self._lock:
            if self._path is None:
                raise RuntimeError("open a roll before clearing its film base")
            if self._calibration is None and self._state == "idle":
                return False
            previous = self._calibration
            previous_state = self._state
            previous_message = self._message
            self._calibration = None
            self._state = "idle"
            self._message = IDLE_MESSAGE
            self._task_token += 1
            try:
                self._write_locked()
            except Exception:
                self._calibration = previous
                self._state = previous_state
                self._message = previous_message
                raise
            self._revision += 1
            return True

    def _write_locked(self) -> None:
        if self._path is None:
            raise RuntimeError("open a roll before changing the roll measurement")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        value = {
            "format": FORMAT,
            "calibration": None if self._calibration is None else self._calibration.to_mapping(),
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
                "film": dict(self._film),
            }

    def base(self) -> Optional[np.ndarray]:
        """The roll film base, exposure-normalized, or None before a measurement."""
        with self._lock:
            return None if self._calibration is None else self._calibration.base_array()

    def dmax(self) -> Optional[np.ndarray]:
        """The roll Dmax, exposure-normalized, or None before a measurement."""
        with self._lock:
            return None if self._calibration is None else self._calibration.dmax_array()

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
        """One frame's film process correction from the roll's outcome settings."""
        film = self.film()
        return process_correction.for_settings(
            film["align_base"],
            film["anchor_black"],
            film["slopes"],
            film["light_balance"],
            frame_light,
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
        if calibration is None and not process.active:
            return None
        return roll_negative.RollConversion(
            base=np.full(3, np.nan) if calibration is None else calibration.base_array(),
            process=process if process.active else None,
            dmax=None if calibration is None else calibration.dmax_array(),
        )

    def revision(self) -> int:
        """Rises with every change to the roll's conversion."""
        with self._lock:
            return self._revision

    def touch(self) -> None:
        """Mark that a frame's conversion changed (its light), so the browser
        renders again."""
        with self._lock:
            self._revision += 1

    def needs_base(
        self, paths: Optional[Iterable[Path]] = None, *, for_analysis: bool = False
    ) -> bool:
        """The roll settings (or an active analysis/neutralize run) need a
        film base because none is saved, or (with ``paths``) it was measured
        on other frames than the roll has now.
        """
        with self._lock:
            if self._path is None or self._state in ("queued", "measuring"):
                return False
            film = dict(self._film)
            calibration = self._calibration
        needs_for_film = film["align_base"] or film["anchor_black"] or film["slopes"] == "ecn2"
        if not for_analysis and not needs_for_film:
            return False
        if calibration is None:
            return True
        if paths is None:
            return False
        measured = sorted(str(frame.get("name")) for frame in calibration.frames)
        return measured != sorted(Path(path).name for path in paths)

    @staticmethod
    def _read_frame(path: Path, timings: Optional[dict] = None):
        """One frame's film base reading, scan exposures, and scanner.

        ``timings``, when given, receives the time to read the pixels and the
        time to find the film base, in ms.
        """
        started = time.perf_counter()
        try:
            stat = path.stat()
            cache_key = (str(path), stat.st_size, stat.st_mtime_ns)
        except OSError:
            cache_key = None
        cached = None if cache_key is None else _FRAME_READINGS.get(cache_key)
        if cached is not None:
            if timings is not None:
                timings["cached"] = True
            return cached
        bundle = CaptureBundle.load(path, verify=False)
        manifest = bundle.manifest
        profile = scanner_pipeline(manifest.get("scanner", {}).get("model"))
        if profile is None:
            raise ValueError(f"{path.name} comes from an unsupported scanner")

        # Measure from Nikon's low-exposure initial meter pass first when
        # available: it is tiny (0.1-0.8 MP, reads in a few milliseconds) and
        # its fixed low exposure keeps the film base off the sensor rail even
        # on dense frames whose main scan clips the unexposed border.
        meter_candidate = None
        meter_passes = (manifest.get("meter") or {}).get("passes") or []
        if meter_passes:
            first_pass = meter_passes[0]
            try:
                meter_raw = np.asarray(
                    tifffile.imread(BytesIO(bundle.read_bytes(first_pass["file"])))
                )
                if (
                    meter_raw.ndim == 3
                    and meter_raw.shape[2] >= 3
                    and meter_raw.dtype == np.uint16
                ):
                    meter_bits = int(first_pass.get("native_bits", 16))
                    meter_max = float((1 << meter_bits) - 1)
                    meter_codes = np.ascontiguousarray(
                        np.rint(
                            meter_raw[..., :3].astype(np.float64)
                            * roll_negative.FS16
                            / meter_max
                        ).astype(np.uint16)
                    )
                    meter_exposures = np.asarray(
                        [float(first_pass["exposures"][name]) for name in ("red", "green", "blue")]
                    )
                    read_done = time.perf_counter()
                    meter_reading = roll_negative.find_film_base_codes(meter_codes)
                    if meter_reading.ok:
                        if timings is not None:
                            timings["read_ms"] = round((read_done - started) * 1000.0, 1)
                            timings["base_ms"] = round((time.perf_counter() - read_done) * 1000.0, 1)
                            timings["pixels"] = list(meter_raw.shape[:2])
                            timings["source"] = "meter"
                        if cache_key is not None:
                            _FRAME_READINGS[cache_key] = (meter_reading, meter_exposures, profile)
                        return meter_reading, meter_exposures, profile
                    meter_candidate = (meter_reading, meter_exposures, list(meter_raw.shape[:2]))
            except (KeyError, OSError, ValueError):
                meter_candidate = None

        scan = manifest["scan"]
        from nkcolor.nikon.edit import DISK_READS

        with DISK_READS:
            try:
                source = np.asarray(tifffile.memmap(bundle.path(scan["file"]), mode="r"))
            except (OSError, ValueError):
                source = np.asarray(tifffile.imread(bundle.path(scan["file"])))
        if source.ndim != 3 or source.shape[2] < 3 or source.dtype != np.uint16:
            raise ValueError(f"{path.name} must contain 16-bit RGB pixels")
        exposures = np.asarray(
            [float(scan["exposures"][name]) for name in ("red", "green", "blue")]
        )
        # The scan as Nikon Scan's exposures (`scan.exposures`) would give it.
        # Copy the strided view into contiguous RAM in one sequential pass so
        # the native finder never thrashes random NTFS memmap pages.
        codes = np.ascontiguousarray(
            to_nikon_exposures(source[::BASE_STEP, ::BASE_STEP, :3], manifest)
        )
        read = time.perf_counter()
        reading = roll_negative.find_film_base_codes(codes)
        source_name = "scan"
        pixels_shape = list(source.shape[:2])
        if meter_candidate is not None:
            m_reading, m_exposures, m_shape = meter_candidate
            if not reading.ok and int(m_reading.counts().sum()) >= int(reading.counts().sum()):
                reading, exposures, pixels_shape = m_reading, m_exposures, m_shape
                source_name = "meter"
        if timings is not None:
            timings["read_ms"] = round((read - started) * 1000.0, 1)
            timings["base_ms"] = round((time.perf_counter() - read) * 1000.0, 1)
            timings["pixels"] = pixels_shape
            timings["source"] = source_name
        if cache_key is not None:
            # A new frame on the roll measures the base again; the frames
            # read before are not read again.
            _FRAME_READINGS[cache_key] = (reading, exposures, profile)
        return reading, exposures, profile

    @staticmethod
    def _read_frame_dmax(path: Path) -> Optional[tuple[roll_negative.FilmDmaxReading, np.ndarray]]:
        """Measure one frame's macroscopic Dmax from its meter pass (or strided scan)."""
        try:
            stat = path.stat()
            cache_key = (str(path), stat.st_size, stat.st_mtime_ns)
        except OSError:
            cache_key = None
        if cache_key is not None and cache_key in _FRAME_DMAX_READINGS:
            return _FRAME_DMAX_READINGS[cache_key]
        try:
            bundle = CaptureBundle.load(path, verify=False)
            manifest = bundle.manifest
            meter_passes = (manifest.get("meter") or {}).get("passes") or []
            if meter_passes:
                last_pass = meter_passes[-1]
                meter_raw = np.asarray(
                    tifffile.imread(BytesIO(bundle.read_bytes(last_pass["file"])))
                )
                if (
                    meter_raw.ndim == 3
                    and meter_raw.shape[2] >= 3
                    and meter_raw.dtype == np.uint16
                ):
                    meter_bits = int(last_pass.get("native_bits", 16))
                    meter_max = float((1 << meter_bits) - 1)
                    meter_codes = np.ascontiguousarray(
                        np.rint(
                            meter_raw[..., :3].astype(np.float64)
                            * roll_negative.FS16
                            / meter_max
                        ).astype(np.uint16)
                    )
                    meter_exposures = np.asarray(
                        [float(last_pass["exposures"][name]) for name in ("red", "green", "blue")]
                    )
                    reading = roll_negative.find_film_dmax_codes(meter_codes)
                    result = (reading, meter_exposures)
                    if cache_key is not None:
                        _FRAME_DMAX_READINGS[cache_key] = result
                    return result
            scan = manifest["scan"]
            from nkcolor.nikon.edit import DISK_READS

            with DISK_READS:
                try:
                    source = np.asarray(tifffile.memmap(bundle.path(scan["file"]), mode="r"))
                except (OSError, ValueError):
                    source = np.asarray(tifffile.imread(bundle.path(scan["file"])))
            if source.ndim != 3 or source.shape[2] < 3 or source.dtype != np.uint16:
                return None
            step = max(BASE_STEP, int(max(source.shape[:2]) // 1000))
            codes = np.ascontiguousarray(
                to_nikon_exposures(source[::step, ::step, :3], manifest)
            )
            exposures = np.asarray(
                [float(scan["exposures"][name]) for name in ("red", "green", "blue")]
            )
            reading = roll_negative.find_film_dmax_codes(codes)
            result = (reading, exposures)
            if cache_key is not None:
                _FRAME_DMAX_READINGS[cache_key] = result
            return result
        except (OSError, KeyError, TypeError, ValueError):
            return None

    def measure_roll_dmax(self, paths: Iterable[Path]) -> Optional[np.ndarray]:
        """Lazily measure and cache the roll's exposure-normalized Dmax across ``paths``."""
        saved = self.dmax()
        if saved is not None:
            return saved
        readings = []
        for path in paths:
            pair = self._read_frame_dmax(Path(path))
            if pair is not None:
                readings.append(pair)
        if not readings:
            return None
        dm, _used = roll_negative.roll_dmax(readings)
        return dm if np.all(np.isfinite(dm)) else None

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
        dmax_readings = []
        for path in paths:
            p = Path(path)
            timings = {}
            reading, scan_exposures, profile = self._read_frame(p, timings)
            dm_pair = self._read_frame_dmax(p)
            if dm_pair is not None:
                dmax_readings.append(dm_pair)
            names.append(p.name)
            readings.append(reading)
            exposures.append(scan_exposures)
            profiles.add(profile.name)
            if on_frame is not None:
                on_frame(len(names), p.name, {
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
        return roll_negative.measure_roll(
            names, readings, exposures, dmax_readings=dmax_readings or None
        )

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
