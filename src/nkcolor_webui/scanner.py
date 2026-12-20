"""The boundary between the Web UI and nkscan."""

from __future__ import annotations

import importlib
import logging
import os
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

import numpy as np

from nkcolor.nikon.pipeline import (
    MONOCHROME_NEGATIVE,
    NEGATIVE,
    supports_cms_model,
    supports_nikon_negative_meter,
    supports_scanner_model,
)

from nkcolor.nikon.slides import FILMS as SLIDE_FILMS, slide_family

from .dust import nkscan_dust_supported, selected_mode
from .image_primitives import thumbnail_rows


LOGGER = logging.getLogger("nkcolor.scanner")


def _quiet_flags() -> int:
    """Keep a helper command from opening a console window on Windows."""
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if os.name == "nt" else 0


def running_nkscan_processes() -> Optional[List[str]]:
    """Return one line per nkscan process now running, or None if unknown.

    A scanner stays in use while any nkscan process still holds it, also after
    the server that started it has stopped.
    """
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq nkscan.exe", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=10, creationflags=_quiet_flags(),
            )
            lines = []
            for line in result.stdout.splitlines():
                fields = [field.strip('"') for field in line.split('","')]
                if len(fields) >= 2 and fields[0].lower() == "nkscan.exe":
                    lines.append(f"pid={fields[1]}")
            return lines
        result = subprocess.run(
            ["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=10
        )
        lines = []
        for line in result.stdout.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and Path(parts[1].split(" ", 1)[0]).name == "nkscan":
                lines.append(f"pid={parts[0]} {parts[1]}")
        return lines
    except (OSError, subprocess.SubprocessError) as error:
        LOGGER.warning("scanner lifecycle: could not list nkscan processes: %s", error)
        return None


def log_running_nkscan(reason: str) -> None:
    """Write every running nkscan process to the log, with the reason asked."""
    processes = running_nkscan_processes()
    if processes is None:
        return
    if processes:
        LOGGER.warning(
            "scanner lifecycle: %s; nkscan processes running: %s", reason, "; ".join(processes)
        )
    else:
        LOGGER.info("scanner lifecycle: %s; no nkscan process is running", reason)


class DeviceListWatch:
    """Log the scanner list when it changes, and not on every poll."""

    def __init__(self, source: str):
        self.source = source
        self._last: Optional[Tuple[str, ...]] = None
        self._lock = threading.Lock()

    def observe(self, devices: List[Dict[str, str]]) -> None:
        names = tuple(str(item.get("location", "")) for item in devices)
        with self._lock:
            if names == self._last:
                return
            first = self._last is None
            self._last = names
        if names:
            LOGGER.info(
                "scanner lifecycle: %s scanner list %s: %s",
                self.source, "at start" if first else "changed", ", ".join(names),
            )
        else:
            LOGGER.warning(
                "scanner lifecycle: %s scanner list %s: no scanner",
                self.source, "at start" if first else "changed",
            )
            log_running_nkscan(f"{self.source} found no scanner")


FILMS = ("positive", "negative", "kodachrome", "mono")
FORMATS = ("", "135", "half", "IX240", "16", "645", "66", "67", "68", "69")

# Only these framings measure frames, so only they use a film format
# (nkscan `PyCapabilities::film_formats`).
_FORMAT_FRAMINGS = ("thumbnail", "perforation")


def formats_of_holder(caps: object) -> Optional[Dict[str, object]]:
    """The film formats the loaded holder or adapter accepts, as nkscan reports them.

    ``fixed`` is the one format the holder takes (an SA-21, an FH-835),
    ``choices`` the formats it accepts where it takes more than one (an
    FH-869), and ``used`` is false where the framing takes no format. The
    value is None when nkscan does not report formats.
    """
    if not hasattr(caps, "film_formats"):
        return None
    fixed = getattr(caps, "film_format", None)
    return {
        "fixed": None if fixed is None else str(fixed),
        "choices": [str(value) for value in getattr(caps, "film_formats", None) or ()],
        "used": str(getattr(caps, "framing", "")) in _FORMAT_FRAMINGS,
    }


def _number(value: object, low: int, high: int, name: str) -> int:
    number = int(value)
    if not low <= number <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return number


def _frame_offset(value: object) -> Tuple[int, int]:
    """Convert the one visible feed offset to nkscan's X/Y pair."""
    if isinstance(value, (int, float, str)):
        return 0, int(value)
    values = list(value or (0,))
    if len(values) == 1:
        return 0, int(values[0])
    return int(values[0]), int(values[1])


# The scan form's films that Nikon's negative meter covers, as Nikon's film
# types: colour negative (0x20) and black and white negative (0x21)
NIKON_METER_FILMS = {"negative": NEGATIVE, "mono": MONOCHROME_NEGATIVE}


def uses_nikon_negative_meter(scanner_model: object, film: str) -> bool:
    """Select the recovered meter only for the scanner family and film it came from."""
    nikon_film = NIKON_METER_FILMS.get(film)
    return nikon_film is not None and supports_nikon_negative_meter(scanner_model, nikon_film)


def exact_nikon_film(film: object) -> str:
    """The film an exact Nikon negative scan uses: black and white stays, all
    else is colour negative."""
    return "mono" if film == "mono" else "negative"


def exact_nikon_scan(scanner_model: object, film: object) -> Tuple[str, bool, bool]:
    """The film, whether the scan is exact Nikon, and whether it needs the
    Nikon negative meter.

    A slide (Positive or Kodachrome) keeps its film on a scanner with Nikon's
    slide tables: nkscan meters it with its port of Nikon Scan's slide
    meter, and the render uses the slide tables (2026-11-13). Before, an
    exact Nikon scan was always metered as a negative, also for a slide.
    """
    if film in SLIDE_FILMS and slide_family(scanner_model) is not None:
        return str(film), True, False
    if not supports_scanner_model(scanner_model):
        return str(film), False, False
    nikon_film = exact_nikon_film(film)
    metered = uses_nikon_negative_meter(scanner_model, nikon_film)
    return nikon_film, metered, metered


def frame_table_base_density(items) -> Optional[List[float]]:
    """The film base density that the frame table's thumbnail measured.

    Every rectangle in one table comes from one thumbnail pass, so they carry
    one base. Returns None when the table has no base or more than one.
    """
    found = set()
    for item in items or ():
        value = item.get("base_density") if isinstance(item, Mapping) else None
        if isinstance(value, (list, tuple)) and len(value) == 3:
            found.add(tuple(float(v) for v in value))
    return list(found.pop()) if len(found) == 1 else None


def _base_density(value: object) -> List[float]:
    values = [float(v) for v in value]
    if len(values) != 3 or not all(np.isfinite(v) and 0.0 <= v <= 4.0 for v in values):
        raise ValueError("film base density needs red, green, and blue from 0 to 4")
    return values


def build_scan_command(
    executable: str,
    basename: Path,
    options: Mapping[str, object],
) -> List[str]:
    """Build one nkscan command without invoking a shell."""
    film = str(options.get("film", "negative"))
    if film not in FILMS:
        raise ValueError("unsupported film type")
    command = [executable, "scan", "--basename", str(basename), "--film", film]
    device = str(options.get("device", "")).strip()
    if device:
        command.append(device)

    dpi = options.get("dpi")
    if dpi not in (None, ""):
        command.extend(("--dpi", str(_number(dpi, 1, 65535, "dpi"))))
    overscan = _number(options.get("overscan", 0), 0, 0xFFFFFFFF, "overscan")
    if overscan:
        command.extend(("--overscan", str(overscan)))
    samples = _number(options.get("samples", 1), 1, 16, "samples")
    command.extend(("--samples", str(samples)))

    frame_rects = list(options.get("frame_rects", []))
    frames = [int(value) for value in options.get("frames", [])]
    if frames:
        if any(value < 1 for value in frames):
            raise ValueError("frame numbers start at 1")
        command.extend(("--frames", ",".join(str(value) for value in frames)))
    for item in frame_rects:
        frame = _number(item["frame"], 1, 65535, "frame")
        rect = [int(value) for value in item.get("rect", [])]
        if len(rect) != 4:
            raise ValueError("frame rectangle needs top, left, bottom, and right")
        top, left, bottom, right = rect
        if min(rect) < 0 or bottom <= top or right <= left:
            raise ValueError("frame rectangle must be non-empty and inside the scanner address range")
        command.extend(("--frame-rect-for", f"{frame}:{top}:{left}:{bottom}:{right}"))
    # The thumbnail that found these rectangles also measured the film base.
    # nkscan meters with it, as upstream does when it takes its own thumbnail.
    base_density = options.get("base_density")
    if frame_rects and base_density:
        command.extend(("--base-density", *(repr(v) for v in _base_density(base_density))))
    # Without rectangles, nkscan finds the frames itself. Since 0.19 it can
    # reuse the frames that an earlier run found, and it trusts them while the
    # unit reports no medium change. The Web UI asks the unit whether film is
    # loaded through the Python library, and that question can consume the
    # medium change report. A run could then reuse the frames of a strip that
    # is no longer in the unit, so nkscan always finds the frames again here.
    if not frame_rects:
        command.append("--rediscover")

    film_format = str(options.get("format", ""))
    if film_format:
        if film_format not in FORMATS[1:]:
            float(film_format)
        command.extend(("--format", film_format))

    white_balance = str(options.get("white_balance", "default"))
    if white_balance == "unlocked":
        command.append("--unlock-wb")
    elif white_balance == "locked":
        command.append("--lock-wb")
    elif white_balance != "default":
        raise ValueError("unknown white-balance mode")

    mode = selected_mode(options)
    if mode == "after_scan":
        command.append("--ir")
    if mode == "during_scan":
        command.append("--clean")
        quality = str(options.get("dust_quality", "normal")).lower()
        if quality not in ("normal", "fine"):
            raise ValueError("dust quality must be normal or fine")
        command.extend(("--clean-quality", quality))

    for key, flag in (
        ("lock_ae", "--lock-ae"),
        ("meter", "--meter"),
        ("nikon_meter", "--nikon-meter"),
        ("superfine", "--superfine"),
        ("superfine_pair", "--superfine-pair"),
        ("full_width", "--full-width"),
        ("no_eject", "--no-eject"),
        ("thumbnail", "--thumbnail"),
        ("force_autofocus", "--refocus-before-scan"),
    ):
        if bool(options.get(key, False)):
            command.append(flag)

    exposures = options.get("exposures")
    if exposures:
        values = [_number(value, 1, 0xFFFFFFFF, "exposure") for value in exposures]
        if len(values) != 3:
            raise ValueError("exposures needs red, green, and blue")
        command.extend(("--exposure", *(str(value) for value in values)))

    focus_mode = str(options.get("focus_mode", "default"))
    if focus_mode == "point":
        focus = [float(value) for value in options.get("focus", (.5, .5))]
        if len(focus) != 2 or any(value < 0.0 or value > 1.0 for value in focus):
            raise ValueError("focus point values must be between 0 and 1")
        command.extend(("--focus", str(focus[0]), str(focus[1])))
    elif focus_mode == "position":
        command.extend(
            ("--focus-position", str(_number(options.get("focus_position", 0), 0, 65535, "focus position")))
        )
    elif focus_mode != "default":
        raise ValueError("unknown focus mode")

    offset = _frame_offset(options.get("frame_offset", 0))
    if offset != (0, 0):
        command.extend(("--frame-offset", str(offset[0]), str(offset[1])))
    for item in options.get("frame_offsets", []):
        frame = _number(item["frame"], 1, 65535, "frame")
        x, y = _frame_offset(item.get("offset", 0))
        command.extend(("--frame-offset-for", f"{frame}:{x}:{y}"))
    return command


class NkscanCli:
    def __init__(self, executable: str):
        self.executable = executable
        self._version: Optional[str] = None
        self._version_checked = False
        self._version_lock = threading.Lock()
        self._list_watch = DeviceListWatch("nkscan list")

    def _run(self, command: List[str], timeout: float, quiet: bool = False):
        """Run one nkscan command and log its start, end, and output on failure."""
        text = subprocess.list2cmdline(command)
        if not quiet:
            LOGGER.info("scanner lifecycle: nkscan command start: %s", text)
        started = time.monotonic()
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            LOGGER.warning(
                "scanner lifecycle: nkscan command timed out after %.0f s: %s", timeout, text
            )
            for line in str(error.stderr or "").splitlines()[-20:]:
                LOGGER.warning("scanner lifecycle: nkscan output: %s", line)
            log_running_nkscan("an nkscan command timed out")
            raise
        except OSError as error:
            LOGGER.warning("scanner lifecycle: nkscan command could not start: %s: %s", text, error)
            raise
        elapsed = time.monotonic() - started
        if result.returncode != 0:
            LOGGER.warning(
                "scanner lifecycle: nkscan command failed code=%s elapsed=%.1fs: %s",
                result.returncode, elapsed, text,
            )
            for line in (result.stdout + result.stderr).splitlines()[-20:]:
                LOGGER.warning("scanner lifecycle: nkscan output: %s", line)
        elif not quiet:
            LOGGER.info(
                "scanner lifecycle: nkscan command finished elapsed=%.1fs: %s", elapsed, text
            )
        return result

    def version(self) -> Optional[str]:
        with self._version_lock:
            if self._version is not None:
                return self._version
            try:
                result = subprocess.run(
                    [self.executable, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    creationflags=_quiet_flags(),
                )
            except subprocess.TimeoutExpired:
                # A freshly extracted Windows binary can stall in Defender's
                # first-run scan past a short timeout. Never cache a timeout as
                # a missing executable; let the next status request retry.
                LOGGER.warning(
                    "scanner lifecycle: nkscan --version timed out after 15 s: %s",
                    self.executable,
                )
                return None
            except OSError as error:
                LOGGER.warning(
                    "scanner lifecycle: nkscan --version could not start: %s: %s",
                    self.executable,
                    error,
                )
                return None
            lines = result.stdout.strip().splitlines()
            if result.returncode == 0 and lines:
                self._version = lines[0]
                self._version_checked = True
                return self._version
            LOGGER.warning(
                "scanner lifecycle: nkscan --version failed code=%s: %s",
                result.returncode,
                self.executable,
            )
            return None

    def devices(self) -> List[Dict[str, str]]:
        try:
            result = self._run([self.executable, "list"], timeout=10, quiet=True)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if result.returncode != 0:
            return []
        lines = [line.strip() for line in result.stdout.splitlines()[1:] if line.strip()]
        devices = [{"name": line, "location": line} for line in lines]
        self._list_watch.observe(devices)
        return devices

    def eject(self, device: str = "") -> str:
        command = [self.executable, "eject"]
        if device:
            command.append(device)
        result = self._run(command, timeout=190)
        if result.returncode != 0:
            raise RuntimeError((result.stdout + result.stderr).strip())
        return result.stdout.strip()

    def calibrate(self, device: str = "") -> str:
        """Nikon Scan's Calibrate: the scanner measures its light source again.

        Nikon gives about two minutes on the LS-8000 and LS-9000; nkscan
        allows 180 s for the operation, plus opening and staging.
        """
        command = [self.executable, "calibrate"]
        if device:
            command.append(device)
        result = self._run(command, timeout=240)
        if result.returncode != 0:
            raise RuntimeError((result.stdout + result.stderr).strip())
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        return lines[-1] if lines else ""


# Shown when no scanner answers. Wording approved by the user (2026-10-05).
NO_SCANNER_MESSAGE = "No scanner found"


class DirectNkscan:
    """Long-lived nkscan Python sessions used for framing and previews."""

    #: The film base density the last thumbnail measured, for the meter
    base_density: Optional[List[float]] = None

    def __init__(self):
        # The extension reads this when it installs its logger during import.
        # Keep USB packet logs quiet while retaining nkscan's scanner events.
        os.environ.setdefault("RUST_LOG", "nkscan=debug,nusb=warn")
        try:
            module = importlib.import_module("nkscan")
        except ImportError:
            module = None
        self.module = module if module is not None and hasattr(module, "list_devices") else None
        self.session = None
        self.location = None
        self.frames: List[Tuple[int, int, int, int]] = []
        self.thumbnail: Optional[np.ndarray] = None
        self.thumbnail_bounds: Optional[Tuple[int, int, int, int]] = None
        self.thumbnail_frames: Optional[List[Tuple[int, int, int]]] = None
        # The feed address of each thumbnail column and the X address of each
        # row, from nkscan's discovery. They place a frame on the thumbnail
        # on units without a perforation table, such as the LS-8000.
        self.thumbnail_column_addresses: Optional[List[int]] = None
        self.thumbnail_row_addresses: Optional[List[int]] = None
        self.base_density = None
        # ``lock`` is held while a command runs on the scanner, and opening a
        # session can wait on the unit for a minute. ``state_lock`` guards
        # only the discovered frames and thumbnail above, so a reader of them
        # never waits on the scanner. Take ``lock`` first when both are held.
        self.lock = threading.Lock()
        self.state_lock = threading.Lock()
        self._list_watch = DeviceListWatch("live binding")
        if self.module is None:
            LOGGER.warning("scanner lifecycle: the nkscan Python binding is not installed")
        else:
            LOGGER.info(
                "scanner lifecycle: nkscan Python binding loaded from %s",
                getattr(self.module, "__file__", "?"),
            )

    @property
    def available(self) -> bool:
        return self.module is not None

    def devices(self) -> List[Dict[str, str]]:
        if not self.available:
            return []
        started = time.monotonic()
        try:
            found = self.module.list_devices()
        except Exception as error:
            LOGGER.warning("scanner lifecycle: listing scanners failed: %s", error)
            raise
        elapsed = time.monotonic() - started
        if elapsed >= 2.0:
            LOGGER.warning("scanner lifecycle: listing scanners took %.1f s", elapsed)
        devices = [{"name": item.name, "location": item.location} for item in found]
        self._list_watch.observe(devices)
        return devices

    @staticmethod
    def _closed_error(error: Exception) -> bool:
        return str(error).strip().lower() == "session is closed"

    def _discard_session(self) -> None:
        session = getattr(self, "session", None)
        location = getattr(self, "location", None)
        self.session = None
        self.location = None
        if session is not None:
            LOGGER.info("scanner lifecycle: closing scanner session location=%r", location)
            try:
                session.close()
            except Exception as error:
                LOGGER.warning(
                    "scanner lifecycle: closing scanner session failed location=%r: %s",
                    location, error,
                )
                raise
            LOGGER.info("scanner lifecycle: scanner session closed location=%r", location)

    def _open(self, location: str):
        if self.session is not None and self.location == location:
            return self.session
        self._discard_session()
        LOGGER.info("scanner lifecycle: opening scanner session location=%r", location)
        started = time.monotonic()
        try:
            if location:
                session = self.module.Session(location)
            else:
                devices = self.module.list_devices()
                if not devices:
                    raise RuntimeError(NO_SCANNER_MESSAGE)
                session = self.module.Session.open(devices[0])
        except Exception as error:
            LOGGER.warning(
                "scanner lifecycle: opening scanner session failed location=%r after %.1f s: %s",
                location, time.monotonic() - started, error,
            )
            log_running_nkscan("opening the scanner session failed")
            raise
        LOGGER.info(
            "scanner lifecycle: scanner session open location=%r after %.1f s",
            location, time.monotonic() - started,
        )
        self.session = session
        self.location = location
        return session

    def _use(self, location: str, operation):
        """Run against a live session and reopen one stale closed session."""
        session = self._open(location)
        try:
            return operation(session)
        except Exception as error:
            if not self._closed_error(error):
                LOGGER.warning(
                    "scanner lifecycle: scanner operation failed location=%r: %s", location, error
                )
                raise
            LOGGER.warning(
                "scanner lifecycle: scanner session was closed; opening it again location=%r",
                location,
            )
            self._discard_session()
            return operation(self._open(location))

    def close(self) -> None:
        """Release the scanner before a separate nkscan process opens it."""
        with self.lock:
            self._discard_session()

    @staticmethod
    def _rgb(colors: Mapping[str, np.ndarray]) -> np.ndarray:
        names = ("red", "green", "blue")
        if all(name in colors for name in names):
            return np.stack([colors[name] for name in names], axis=-1).astype(np.uint16)
        first = next(iter(colors.values()))
        return np.repeat(np.asarray(first)[..., None], 3, axis=-1).astype(np.uint16)

    @staticmethod
    def _capabilities_dict(caps) -> Dict[str, object]:
        names = (
            "vendor", "product", "revision", "model", "x_dpi_range", "y_dpi_range",
            "optical_dpi", "max_frames", "thumbnail_dpi", "focus_range", "max_samples",
            "framing", "thumbnail", "multi_line", "eject", "autofocus",
            "hardware_metering", "interleavings",
        )
        result = {name: getattr(caps, name) for name in names}
        result["x_boundary"] = int(getattr(caps, "x_boundary", 0))
        result["y_boundary"] = int(getattr(caps, "y_boundary", 0))
        result["full_width"] = int(getattr(caps, "full_width", 0))
        result["exposure_range"] = getattr(caps, "exposure_range", (1, 0x3FFFFFF))
        result["calibrate"] = bool(getattr(caps, "calibrate", False))
        result["exact_nikon"] = supports_scanner_model(caps.product)
        result["nikon_cms"] = supports_cms_model(caps.product)
        result["nikon_negative_meter"] = supports_nikon_negative_meter(caps.product)
        result["nikon_monochrome_meter"] = uses_nikon_negative_meter(caps.product, "mono")
        result["nkscan_dust"] = nkscan_dust_supported(caps.product)
        formats = formats_of_holder(caps)
        if formats is not None:
            result["holder_formats"] = formats
        return result

    def capabilities(self, location: str) -> Dict[str, object]:
        if not self.available:
            raise RuntimeError("Install the nkscan Python package with Python 3.13 to use live previews")
        with self.lock:
            caps = self._use(location, self._current_capabilities)
            return self._capabilities_dict(caps)

    def cached_capabilities(self, location: str) -> Optional[Dict[str, object]]:
        """Return the session's current capabilities without an extra SCSI command."""
        if not self.available:
            return None
        with self.lock:
            caps = self._use(location, lambda session: session.capabilities)
            return self._capabilities_dict(caps)

    @staticmethod
    def _current_capabilities(session):
        """The session's capabilities after one command to the unit.

        nkscan reads the capabilities again when the unit reports a holder or
        adapter change, and the unit reports it only in answer to a command.
        Without one, a holder put in since the last command keeps the old
        holder's formats.
        """
        try:
            session.media_loaded()
        except Exception as error:
            LOGGER.debug("scanner lifecycle: media check before capabilities failed: %s", error)
        return session.capabilities

    def holder_formats(self, location: str) -> Optional[Dict[str, object]]:
        """The loaded holder's film formats; call it after ``media_loaded``."""
        if not self.available:
            return None
        with self.lock:
            return formats_of_holder(self._use(location, lambda session: session.capabilities))

    def media_loaded(self, location: str) -> bool:
        if not self.available:
            raise RuntimeError("Install the nkscan Python package with Python 3.13 to query the scanner")
        with self.lock:
            try:
                return bool(self._use(location, lambda session: session.media_loaded()))
            except Exception:
                # A powered-off scanner leaves the Python session object open,
                # but its transport can no longer be used.  Drop that session
                # so the next status poll opens the re-enumerated device.
                self._discard_session()
                raise

    def focus_frame(self, location: str, rect, at=(0.5, 0.5)) -> Dict[str, object]:
        """Run autofocus on one frame rectangle and report where it settled."""
        if not self.available:
            raise RuntimeError(
                "Install the nkscan Python package with Python 3.13 to focus a frame"
            )
        values = tuple(int(value) for value in rect)
        if len(values) != 4:
            raise ValueError("a frame rectangle needs top, left, bottom, and right")
        point = tuple(min(1.0, max(0.0, float(value))) for value in at)
        if len(point) != 2:
            raise ValueError("a focus point needs x and y")
        with self.lock:
            outcome, position = self._use(
                location,
                lambda session: session.focus_frame(values, at=point),
            )
            return {
                "outcome": str(outcome),
                "position": None if position is None else int(position),
            }

    def discover(
        self, location: str, film_format: str, progress=None, log=None, film: str = "negative"
    ):
        if not self.available:
            raise RuntimeError("Install the nkscan Python package with Python 3.13 to use framing")
        with self.lock:
            def record(message: str) -> None:
                LOGGER.info(message)
                if log is not None:
                    log(message)

            # Frame discovery is one fresh nkscan session and one discovery
            # call. A framing thumbnail does not need the separate shading
            # calibration used before a full acquisition.
            self._discard_session()
            device = location or "first available scanner"
            record(f"NKSCAN_THUMBNAIL opening device={device}")
            try:
                def run(session):
                    caps = session.capabilities
                    record(
                        "NKSCAN_THUMBNAIL capabilities "
                        f"product={getattr(caps, 'product', '')!r} "
                        f"framing={getattr(caps, 'framing', '')} "
                        f"thumbnail_dpi={getattr(caps, 'thumbnail_dpi', None)} "
                        f"opening={getattr(caps, 'x_boundary', 0)}x"
                        f"{getattr(caps, 'y_boundary', 0)}"
                    )
                    # A holder or adapter that takes one format fixes it. A
                    # format chosen for an earlier holder must not reach it.
                    formats = formats_of_holder(caps) or {}
                    format_arg = formats.get("fixed") or film_format or None
                    progress_arg = "callback" if progress is not None else "None"
                    # The film selects the thumbnail exposure and the frame
                    # search: a negative is inverted through Nikon's lookup
                    # before the search. Without it nkscan treats the strip as
                    # slide film.
                    record(
                        "NKSCAN_THUMBNAIL_CALL session.discover_frames("
                        f"format={format_arg!r}, film={film!r}, progress={progress_arg})"
                    )
                    return session.discover_frames(
                        format=format_arg,
                        film=film,
                        progress=progress,
                    )

                discovery = self._use(location, run)
            except Exception as error:
                record(f"NKSCAN_THUMBNAIL failed error={error}")
                raise
            finally:
                self._discard_session()
                record("NKSCAN_THUMBNAIL session closed")
            frames = [tuple(int(value) for value in frame) for frame in discovery.frames]
            thumbnail = None if discovery.thumbnail is None else self._rgb(discovery.thumbnail)
            bounds = getattr(discovery, "thumbnail_bounds", None)
            thumbnail_frames = getattr(discovery, "thumbnail_frames", None)
            columns = getattr(discovery, "column_addresses", None)
            rows = getattr(discovery, "row_addresses", None)
            base = getattr(discovery, "base_density", None)
            with self.state_lock:
                self.frames = frames
                self.thumbnail = thumbnail
                self.thumbnail_bounds = None if bounds is None else tuple(int(value) for value in bounds)
                self.thumbnail_frames = None if thumbnail_frames is None else [
                    tuple(int(value) for value in item) for item in thumbnail_frames
                ]
                self.thumbnail_column_addresses = None if columns is None else [int(v) for v in columns]
                self.thumbnail_row_addresses = None if rows is None else [int(v) for v in rows]
                self.base_density = None if base is None else [float(value) for value in base]
            offsets = [0 for _frame in self.frames]
            record(f"NKSCAN_THUMBNAIL film base density={self.base_density}")
            record(
                f"NKSCAN_THUMBNAIL complete frames={len(self.frames)} "
                f"pixels={'yes' if thumbnail is not None else 'no'}"
            )
            return self.frames, thumbnail, offsets, self.thumbnail_bounds, self.thumbnail_frames

    def frame_thumbnail(self, frame_index: int, offset: object) -> Optional[np.ndarray]:
        with self.state_lock:
            if self.thumbnail is None or self.thumbnail_bounds is None:
                return None
            if frame_index < 0 or frame_index >= len(self.frames):
                raise ValueError("frame is outside the discovered frame list")
            top, left, bottom, right = self.frames[frame_index]
            _x, feed = _frame_offset(offset)
            thumbnail_frames = getattr(self, "thumbnail_frames", None)
            if thumbnail_frames is not None and frame_index < len(thumbnail_frames):
                column0, column1, extent = thumbnail_frames[frame_index]
                scale = (column1 - column0) / max(1, extent)
                column0 = round(column0 + feed * scale)
                column1 = round(column1 + feed * scale)
            else:
                top, bottom = top + feed, bottom + feed
                bound_top, _bound_left, bound_bottom, _bound_right = self.thumbnail_bounds
                height, width = self.thumbnail.shape[:2]
                # Compatibility with nkscan versions that do not publish the
                # exact thumbnail columns used by frame discovery. The film
                # feed is the thumbnail's column axis. Use that axis's full
                # scanner range so the error cannot accumulate down a strip.
                scale = (bound_bottom - bound_top) / max(1, width)
                if scale <= 0:
                    return None
                column0 = round((top - bound_top) / scale)
                column1 = round((bottom - bound_top) / scale)
            height, width = self.thumbnail.shape[:2]
            row0, row1 = 0, height
            if thumbnail_frames is None or frame_index >= len(thumbnail_frames):
                # Without a perforation table the frame's X range picks its
                # rows too: a holder can hold several strips side by side.
                row0, row1 = thumbnail_rows(
                    left, right, self.thumbnail_bounds, height,
                    getattr(self, "thumbnail_row_addresses", None),
                )
            column0, column1 = sorted((max(0, min(width, column0)), max(0, min(width, column1))))
            if row1 <= row0 or column1 <= column0:
                return None
            return self.thumbnail[row0:row1, column0:column1]

    def preview(
        self,
        location: str,
        frame_index: int,
        offset: object,
        dpi: int,
        film: str,
        overscan: int = 0,
        full_width: bool = False,
    ) -> np.ndarray:
        if not self.available:
            raise RuntimeError("Install the nkscan Python package with Python 3.13 to use previews")
        with self.lock:
            with self.state_lock:
                if not self.frames:
                    raise RuntimeError("Fetch the framing thumbnail first")
                top, left, bottom, right = self.frames[frame_index]
                base = self.base_density
            x, y = _frame_offset(offset)
            frame = (top + y, left + x, bottom + y, right + x)
            lock = film != "negative"
            def run(session):
                return session.scan_frame(
                    frame,
                    dpi=int(dpi),
                    samples=1,
                    lock_white_balance=lock,
                    film=film,
                    base_density=None if base is None else tuple(base),
                    nikon_negative_meter=uses_nikon_negative_meter(
                        session.capabilities.product,
                        film,
                    ),
                    frame_offset=y,
                    overscan=_number(overscan, 0, 0xFFFFFFFF, "overscan"),
                    full_width=bool(full_width),
                )

            result = self._use(location, run)
            return self._rgb(result.colors)
