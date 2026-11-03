"""Project-scoped roll film base, slope-match mode, and test chart grey line.

The grey line (``nkcolor.nikon.grey_line``, user direction 2026-10-30) moves
the roll's test chart greys and film base onto Nikon's grey line. Auto
neutralize fits it from the roll's test charts; the user can switch it off
and on. It is saved with the roll measurement.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import uuid
from typing import Iterable, Optional

import numpy as np
import tifffile

from nkcolor.capture import CaptureBundle, to_nikon_exposures
from nkcolor.nikon import grey_line, roll_negative
from nkcolor.nikon.assets import DEFAULT_ASSET_CACHE
from nkcolor.nikon.pipeline import scanner_pipeline


FORMAT = "nkcolor-roll-negative-v1"
#: Base readings use every second pixel; the slope pool uses every sixth.
BASE_STEP = 2
POOL_STEP = 6


class RollNegativeService:
    """Own one roll's measured film base, slope factors, and slope mode."""

    def __init__(self):
        self._lock = threading.RLock()
        self._path: Optional[Path] = None
        self._mode = "off"
        self._calibration: Optional[roll_negative.RollCalibration] = None
        self._grey_line: Optional[grey_line.GreyPath] = None
        self._grey_line_on = False
        self._grey_line_summary: Optional[dict] = None
        self._revision = 0
        self._task_token = 0
        self._state = "idle"
        self._image_count = 0
        self._message = "Open a roll to measure its film base."

    def bind(self, project_cache: Path) -> None:
        """Load the saved state for one project cache folder."""
        path = Path(project_cache) / "roll-negative.json"
        mode = "off"
        calibration = None
        path_value, path_on, path_summary = None, False, None
        state = "idle"
        message = "Select Measure roll to read the roll's film base and slope."
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if value.get("format") != FORMAT:
                raise ValueError("unsupported roll measurement format")
            if value.get("calibration") is not None:
                calibration = roll_negative.RollCalibration.from_mapping(value["calibration"])
            # 2026-10-29: the roll grey-scale analysis replaced the slope
            # match. A roll saved with the match on opens with it off.
            mode = "off"
            saved_line = value.get("grey_line")
            if saved_line is not None:
                path_value = grey_line.GreyPath.from_mapping(saved_line["path"])
                path_on = bool(saved_line.get("on", True))
                path_summary = dict(saved_line.get("summary") or {})
            if calibration is not None:
                state = "ready"
                message = self._ready_message(calibration)
        except FileNotFoundError:
            pass
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            state = "failed"
            message = f"Could not read the saved roll measurement: {error}"
        with self._lock:
            self._path = path
            self._mode = mode
            self._calibration = calibration
            self._grey_line, self._grey_line_on, self._grey_line_summary = path_value, path_on, path_summary
            self._revision += 1
            self._task_token += 1
            self._state = state
            self._image_count = 0
            self._message = message

    def clear(self) -> None:
        with self._lock:
            self._path = None
            self._mode = "off"
            self._calibration = None
            self._grey_line, self._grey_line_on, self._grey_line_summary = None, False, None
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
            "mode": self._mode,
            "calibration": None if self._calibration is None else self._calibration.to_mapping(),
            "grey_line": None if self._grey_line is None else {
                "path": self._grey_line.to_mapping(),
                "on": self._grey_line_on,
                "summary": self._grey_line_summary,
            },
        }
        temporary = self._path.with_name(f".{self._path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, self._path)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def status(self, *, eligible_images: int = 0) -> dict:
        with self._lock:
            calibration = self._calibration
            return {
                "available": self._path is not None,
                "mode": self._mode,
                "measured": calibration is not None,
                "state": self._state,
                "image_count": int(eligible_images),
                "measured_image_count": 0 if calibration is None else calibration.frame_count,
                "base_frames": [0, 0, 0] if calibration is None else list(calibration.base_frames),
                "factors": None if calibration is None else {
                    light: [round(float(v), 4) for v in values]
                    for light, values in calibration.factors.items()
                },
                "revision": self._revision,
                "message": self._message,
                "grey_line": self._grey_line_status_locked(),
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

    def conversion(self) -> Optional[roll_negative.RollConversion]:
        """Return what edit sessions need, or None before a measurement."""
        with self._lock:
            calibration = self._calibration
            mode = self._mode
            path = self._grey_line if self._grey_line_on else None
        if calibration is None:
            return None
        return roll_negative.RollConversion(
            base=calibration.base_array(),
            factors=dict(calibration.factors) if mode == "roll" else None,
            grey_line=path,
            # With the test chart correction every frame shares the roll's
            # black point (2026-10-30). Nikon's per-frame balance still runs
            # (2026-11-02).
            roll_balance=path is not None,
        )

    def fingerprint(self) -> str:
        conversion = self.conversion()
        return "off" if conversion is None else conversion.fingerprint()

    def set_mode(self, mode: str) -> bool:
        requested = roll_negative.normalize_slope_mode(mode)
        with self._lock:
            if requested == "roll":
                raise ValueError(
                    "the slope match was replaced by Auto neutralize in Pre-calibration"
                )
            if requested == self._mode:
                return False
            previous = self._mode
            self._mode = requested
            try:
                self._write_locked()
            except Exception:
                self._mode = previous
                raise
            self._revision += 1
            return True

    @staticmethod
    def _read_frame(path: Path):
        bundle = CaptureBundle.load(path, verify=False)
        manifest = bundle.manifest
        scan = manifest["scan"]
        try:
            source = np.asarray(tifffile.memmap(bundle.path(scan["file"]), mode="r"))
        except (OSError, ValueError):
            source = np.asarray(tifffile.imread(bundle.path(scan["file"])))
        if source.ndim != 3 or source.shape[2] < 3 or source.dtype != np.uint16:
            raise ValueError(f"{path.name} must contain 16-bit RGB pixels")
        rgb = source[..., :3]
        exposures = np.asarray(
            [float(scan["exposures"][name]) for name in ("red", "green", "blue")]
        )
        profile = scanner_pipeline(manifest.get("scanner", {}).get("model"))
        if profile is None:
            raise ValueError(f"{path.name} comes from an unsupported scanner")
        assets = DEFAULT_ASSET_CACHE.get(profile)
        # The scan as Nikon Scan's exposures (`scan.exposures`) would give it.
        # The rescale is per pixel, so it runs after subsampling.
        reading = roll_negative.find_film_base(
            np.asarray(
                to_nikon_exposures(rgb[::BASE_STEP, ::BASE_STEP], manifest),
                dtype=np.float64,
            )
            / 65535.0
        )
        frame = roll_negative.RollFrame(
            name=path.name,
            source16=np.ascontiguousarray(
                to_nikon_exposures(rgb[::POOL_STEP, ::POOL_STEP], manifest)
            ),
            scan_exposures=exposures,
            nikon_slopes=roll_negative.nikon_slopes(assets.master, assets.templates),
        )
        return frame, reading

    def measure(self, paths: Iterable[Path]) -> roll_negative.RollCalibration:
        """Measure paths without changing the saved state."""
        frames, readings = [], []
        for path in paths:
            frame, reading = self._read_frame(Path(path))
            frames.append(frame)
            readings.append(reading)
        if not frames:
            raise ValueError("the roll has no Nikon captures to measure")
        slopes = {tuple(np.round(frame.nikon_slopes, 6)) for frame in frames}
        if len(slopes) != 1:
            raise ValueError("the roll mixes scanners; measure one scanner's frames at a time")
        return roll_negative.measure_roll(frames, readings)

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

    def needs_initial_measurement(self) -> bool:
        with self._lock:
            return self._path is not None and self._calibration is None and self._state == "idle"


__all__ = ("RollNegativeService", "FORMAT")
