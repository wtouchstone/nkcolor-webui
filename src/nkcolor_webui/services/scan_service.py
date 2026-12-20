"""Thread-safe ownership of scanner runtime state."""

from __future__ import annotations

import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import traceback
from typing import Callable, Dict, List, Mapping, Optional, Set, Tuple
import uuid
from collections import deque

import numpy as np
import tifffile

from nkcolor import native_codecs
from nkcolor.capture import package_nkscan_frame
from nkcolor.nikon import EditSettings, NikonEditSession
from nkcolor.nikon.slides import capture_slide
from nkcolor.nikon.pipeline import (
    has_complete_nikon_evidence,
    supports_scanner_model,
)
from nkcolor.packed_tiff import pack_capture_tiff

from nkcolor_webui import perf_trace, thumbnail_source
from nkcolor_webui.dust import nkscan_dust_supported, prepare_scan_options, selected_mode
from nkcolor_webui.file_editor import FileEditSession
from nkcolor_webui.image_primitives import encode_jpeg, thumbnail_film_pixels
from nkcolor_webui.models import FramePlacementRecord, ScanFrameRequest, ScanJobState
from nkcolor_webui.project import Project
from nkcolor_webui.services import banding_diagnostics_service as diagnostics
from nkcolor_webui.services.banding_record_service import BandingRecordService
from nkcolor_webui.scanner import (
    NkscanCli,
    build_scan_command,
    exact_nikon_film,
    exact_nikon_scan,
    frame_table_base_density,
    uses_nikon_negative_meter,
)
from nkcolor_webui.status_logging import log_status
from nkcolor_webui.nikon_evidence import exact_nikon_warning, nikon_evidence
from nkcolor_webui.services.scan_naming import (
    publish_without_overwrite,
    requested_index,
    scan_name_spec,
)
from nkcolor_webui.work_queue import PriorityWorkQueue, WorkContext, WorkPriority


#: How long the film status poll reuses one scanner list.
DEVICE_LIST_SECONDS = 3.0
_ACTIVE_JOB_STATES = frozenset(("queued", "starting", "scanning", "processing", "cancelling"))
# Shown when a page asks for the unit's capabilities during a scan before any
# were read. The wording waits for the user's approval (2026-11-18).
SCANNER_BUSY_MESSAGE = (
    "The scanner is busy with a scan. Its settings load when the scan ends."
)
DEFAULT_SCAN_QUARTER_TURNS = 3
FRAME_PLACEMENT_FILE = "nkcolor-frame-placement.json"
#: nkscan writes its first line before it opens the scanner. A process that
#: has written nothing this long after a cancel has not touched the scanner,
#: so the cancel ends it (user report, 2026-11-10: nkscan.exe stopped at
#: start with Windows error 0xc0000142 and the job stayed "cancelling").
UNSTARTED_CANCEL_GRACE = 5.0
#: Windows error mode for nkscan: no critical-error, crash or missing-file
#: dialog. A child inherits it, so a failed start ends at once instead of
#: waiting for someone to click OK.
_SEM_FAILCRITICALERRORS = 0x0001
_SEM_NOGPFAULTERRORBOX = 0x0002
_SEM_NOOPENFILEERRORBOX = 0x8000


LOGGER = logging.getLogger("nkcolor.webui")


def _close_memmap(array) -> None:
    """Release the file mapping behind a TIFF array, including sliced views."""
    current = array
    seen = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, np.memmap):
            mapping = getattr(current, "_mmap", None)
            if mapping is not None:
                mapping.close()
            return
        current = getattr(current, "base", None)


def _diagnostics_build() -> Dict[str, object]:
    """Return what identifies this build of the app, for a diagnostics manifest."""
    import sys

    import nkcolor_webui
    from nkcolor_webui.prepared_image import render_build

    try:
        build = render_build()
    except Exception as error:
        build = f"unknown: {error}"
    return {
        "app_build": build,
        "app_version": getattr(nkcolor_webui, "__version__", None),
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "python": sys.version,
        # platform.platform() can start a child process. sys gives the same
        # facts without one.
        "platform": sys.platform,
        "windows_version": (
            list(sys.getwindowsversion())[:5] if hasattr(sys, "getwindowsversion") else None
        ),
    }


def _nkscan_creation_flags(platform: Optional[str] = None) -> int:
    """Give a Windows nkscan child a group that can receive Ctrl-Break."""
    selected = os.name if platform is None else str(platform)
    if selected != "nt":
        return 0
    return int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


def _quiet_windows_error_dialogs(platform: Optional[str] = None) -> bool:
    """Turn off Windows error dialogs for this process and the nkscan it starts.

    True when the error mode was set. A dialog held nkscan.exe at start with
    error 0xc0000142 until the user clicked OK (2026-11-10).
    """
    selected = os.name if platform is None else str(platform)
    if selected != "nt":
        return False
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetErrorMode(
            _SEM_FAILCRITICALERRORS | _SEM_NOGPFAULTERRORBOX | _SEM_NOOPENFILEERRORBOX
        )
    except (AttributeError, OSError) as error:
        LOGGER.warning("scanner lifecycle: could not turn off Windows error dialogs: %s", error)
        return False
    return True


def _start_nkscan(command: List[str], environment: Dict[str, str]) -> subprocess.Popen:
    """Start nkscan with its output on one pipe and no Windows error dialog."""
    _quiet_windows_error_dialogs()
    return subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=environment,
        creationflags=_nkscan_creation_flags(),
    )


def _log_nkscan_process_start(
    process: subprocess.Popen, purpose: str, command: List[str]
) -> float:
    """Log a started nkscan process and return its start time."""
    LOGGER.info(
        "scanner lifecycle: nkscan %s process started pid=%s: %s",
        purpose, getattr(process, "pid", "?"), subprocess.list2cmdline(command),
    )
    return time.monotonic()


def _log_nkscan_process_end(
    process: subprocess.Popen, purpose: str, code: object, started: float, tail
) -> None:
    """Log how an nkscan process ended, with its last output if it failed."""
    elapsed = time.monotonic() - started
    pid = getattr(process, "pid", "?")
    if code == 0:
        LOGGER.info(
            "scanner lifecycle: nkscan %s process ended pid=%s code=0 elapsed=%.1fs",
            purpose, pid, elapsed,
        )
        return
    LOGGER.warning(
        "scanner lifecycle: nkscan %s process ended pid=%s code=%s elapsed=%.1fs",
        purpose, pid, code, elapsed,
    )
    for line in tail:
        LOGGER.warning("scanner lifecycle: nkscan output: %s", str(line).rstrip())


def _request_nkscan_cancel(
    process: subprocess.Popen,
    platform: Optional[str] = None,
) -> bool:
    """Ask nkscan to stop at its next safe scanner-command boundary."""
    if process.poll() is not None:
        return False
    selected = os.name if platform is None else str(platform)
    requested_signal = (
        getattr(signal, "CTRL_BREAK_EVENT") if selected == "nt" else signal.SIGINT
    )
    try:
        process.send_signal(requested_signal)
    except OSError as error:
        LOGGER.warning(
            "scanner lifecycle: could not ask nkscan pid=%s to stop: %s",
            getattr(process, "pid", "?"), error,
        )
        return False
    LOGGER.info(
        "scanner lifecycle: asked nkscan pid=%s to stop at its next safe point",
        getattr(process, "pid", "?"),
    )
    return True


def prepare_preview_capture_options(
    options: Dict[str, object], scanner_model: Optional[str]
) -> tuple[Dict[str, object], bool]:
    """Require a fresh Nikon meter whenever a preview requests full Nikon data."""
    result = dict(options)
    film = str(result.get("film", "negative"))
    exact_nikon = False
    exact = False
    if bool(result.get("nikon_pipeline", True)):
        # Nikon's two negative film types: black and white keeps its own
        # curves. A slide keeps its film and Nikon's slide tables.
        film, exact, exact_nikon = exact_nikon_scan(scanner_model, film)
    result["film"] = film
    result["meter"] = True
    result["nikon_meter"] = exact_nikon
    result["nikon_pipeline"] = exact
    # A supplied exposure makes nkscan skip metering. A preview must meter its
    # own frame so it can produce both a correctly exposed image and evidence.
    result.pop("exposures", None)
    return result, exact_nikon


def publication_target(
    options: Mapping[str, object],
    frame_item: Mapping[str, object],
    number: int,
    project,
    source_frame: int,
    replacement: object,
) -> Tuple[Path, Optional[Path], Optional[Path]]:
    """Choose the file this frame writes, and the file it writes over.

    A frame writes over its own earlier scan only when it asks for that same
    name. A new scan index names a different picture, so the earlier file
    stays and this scan writes a new one. The third value names the file the
    caller kept, or ``None`` when nothing was kept.
    """
    replace_image = None
    if isinstance(replacement, Mapping) and replacement.get("image"):
        replace_image = Path(str(replacement["image"])).resolve()
    named = None
    if any(
        key in options
        for key in ("name_prefix", "name_digits", "name_suffix", "starting_index")
    ):
        spec = scan_name_spec(dict(options))
        starting = int(options.get("starting_index", 1))
        named = spec.path(
            Path(project.root),
            requested_index(dict(frame_item), number - 1, starting),
        )
    kept = None
    if replace_image is not None and named is not None and named.resolve() != replace_image:
        kept = replace_image
        replace_image = None
    if replace_image is not None:
        return replace_image, replace_image, None
    if named is not None:
        return named, None, kept
    # Keep the wire-compatible name for older clients that do not send the
    # filename controls.
    return project.next_scan_image(f"frame-{source_frame:02d}.tiff"), None, kept


def scanner_quarter_turns(value) -> int:
    try:
        return int(value) % 4
    except (TypeError, ValueError):
        return DEFAULT_SCAN_QUARTER_TURNS


def rotate_scanner_image(image: np.ndarray, quarter_turns) -> np.ndarray:
    turns = scanner_quarter_turns(quarter_turns)
    return np.rot90(image, turns) if turns else image


def write_frame_placement(
    capture: Path,
    frame: int,
    adjustment: int,
    rect=None,
    quarter_turns=DEFAULT_SCAN_QUARTER_TURNS,
) -> None:
    payload = FramePlacementRecord.from_mapping({
        "frame": int(frame),
        "adjustment": int(adjustment),
        "rect": list(rect) if isinstance(rect, (list, tuple)) and len(rect) == 4 else None,
        "quarter_turns": scanner_quarter_turns(quarter_turns),
    }).to_mapping()
    (Path(capture) / FRAME_PLACEMENT_FILE).write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )


@dataclass(frozen=True)
class ScannerEphemeraReset:
    """The application-owned records that must be cleared after scanner reset."""

    preview_ids: Tuple[str, ...]
    temp_roots: Tuple[Path, ...]


class ScanService:
    """Own scanner sessions, transient images, and scanner activity state."""

    def __init__(
        self,
        job,
        direct,
        cli,
        *,
        display_negative: Callable,
        encode_jpeg: Callable,
        on_ephemera_reset: Optional[Callable[[ScannerEphemeraReset], None]] = None,
        publish_capture: Optional[Callable] = None,
    ):
        self._job = job
        self._direct = direct
        self._cli = cli
        self._display_negative = display_negative
        self._encode_jpeg = encode_jpeg
        self._on_ephemera_reset = on_ephemera_reset
        self._publish_capture = publish_capture

        self._state_lock = threading.Lock()
        self._operation_count = 0
        self._media_loaded: Optional[bool] = None
        self._scanner_models: Dict[str, str] = {}
        self._preview_roots: Set[Path] = set()
        self._preview_ids: Dict[int, str] = {}
        self._scan_ids: Dict[int, str] = {}
        # The capabilities each device reported, read while the unit was free
        self._capabilities: Dict[str, Dict[str, object]] = {}
        self._ephemera_generation = 0

        self._strip_lock = threading.Lock()
        self._strip_slots = threading.Semaphore(1)
        self._strip_cache: Optional[bytes] = None

    @property
    def direct_available(self) -> bool:
        return bool(self._direct.available)

    @property
    def cli(self):
        """Return the command-line binding during facade migration."""
        return self._cli

    @property
    def direct(self):
        """Return the direct scanner binding during facade migration."""
        return self._direct

    @property
    def job(self):
        """Return the scanner job during facade migration."""
        return self._job

    def replace_direct(self, direct) -> None:
        """Replace the direct binding in tests that construct scanner doubles."""
        with self._state_lock:
            self._direct = direct

    def replace_job(self, job) -> None:
        """Replace the job in tests that construct scanner doubles."""
        with self._state_lock:
            self._job = job

    @property
    def migration_preview_roots(self) -> Set[Path]:
        """Temporary mutable adapter for the application facade."""
        return self._preview_roots

    @property
    def migration_preview_ids(self) -> Dict[int, str]:
        """Temporary mutable adapter for the application facade."""
        return self._preview_ids

    @property
    def migration_scan_ids(self) -> Dict[int, str]:
        """Temporary mutable adapter for the application facade."""
        return self._scan_ids

    @property
    def media_loaded(self) -> Optional[bool]:
        with self._state_lock:
            return self._media_loaded

    def set_media_loaded(self, value: Optional[bool]) -> None:
        with self._state_lock:
            self._media_loaded = None if value is None else bool(value)

    def is_busy(self) -> bool:
        """Whether a scanner operation or scan job currently holds the unit or is processing."""
        with self._state_lock:
            if self._operation_count > 0:
                return True
        return str(self.job_status(include_log=False).get("state", "idle")) in _ACTIVE_JOB_STATES

    def devices(self):
        with self._state_lock:
            cached = getattr(self, "_device_list", None)
        if self.is_busy():
            # Never open a second scanner session while nkscan holds the unit.
            return copy.deepcopy(cached[1]) if cached is not None else []
        found = copy.deepcopy(
            self._direct.devices() if self._direct.available else self._cli.devices()
        )
        now = time.monotonic()
        with self._state_lock:
            if found:
                self._device_list = (now, copy.deepcopy(found))
            elif cached is None:
                self._device_list = None
        return found

    def cached_devices(self):
        """The scanner list, reusing the cached list for ``DEVICE_LIST_SECONDS``
        and never opening the scanner while a scan or scanner operation runs."""
        now = time.monotonic()
        with self._state_lock:
            cached = getattr(self, "_device_list", None)
            if cached is not None and now - cached[0] < DEVICE_LIST_SECONDS:
                return copy.deepcopy(cached[1])
        if self.is_busy():
            return copy.deepcopy(cached[1]) if cached is not None else []
        devices = self.devices()
        with self._state_lock:
            self._device_list = (now, copy.deepcopy(devices)) if devices else None
        return devices

    def _polled_devices(self):
        """The scanner list for the film status poll, listed at most every
        ``DEVICE_LIST_SECONDS`` and skipped while the scanner is busy."""
        return self.cached_devices()

    def version(self) -> Optional[str]:
        return self._cli.version()

    def capabilities(self, location: str = "") -> Dict[str, object]:
        """The unit's capabilities, read once and kept for each device.

        While a scan runs, nkscan holds the unit. A second session sends
        commands into nkscan's sequence and cuts its pass short (user report,
        2026-11-18: a browser that opened during a scan cut a meter pass to
        140 of 558 lines). So a busy unit answers from the kept copy.
        """
        device = str(location)
        with self._state_lock:
            busy = self._operation_count > 0
            known = self._capabilities.get(device)
        if busy or str(self.job_status(include_log=False).get("state", "idle")) in _ACTIVE_JOB_STATES:
            if known is not None:
                return copy.deepcopy(known)
            raise RuntimeError(SCANNER_BUSY_MESSAGE)
        caps = self._direct.capabilities(device)
        with self._state_lock:
            self._capabilities[device] = copy.deepcopy(caps)
            model = str(caps.get("product") or caps.get("model") or "")
            if model:
                self._scanner_models[device] = model
        return copy.deepcopy(caps)

    def scanner_options(self, value: Mapping[str, object]) -> Dict[str, object]:
        options = copy.deepcopy(dict(value))
        if not self._direct.available:
            return options
        device = str(options.get("device", ""))
        with self._state_lock:
            busy = self._operation_count > 0
            known = self._scanner_models.get(device)
        if known is not None and (
            busy or str(self.job_status(include_log=False).get("state", "idle")) in _ACTIVE_JOB_STATES
        ):
            # A scan queued behind a running one must not open the scanner:
            # nkscan holds it, and a second session breaks nkscan's command
            # sequence. The unit cannot change while the job runs.
            options["scanner_model"] = known
            return options
        caps = self.capabilities(device)
        model = str(caps.get("product") or caps.get("model") or "")
        with self._state_lock:
            self._scanner_models[device] = model
        options["scanner_model"] = model
        # A holder or adapter that takes one format fixes it, whatever the
        # saved settings say (an SA-21 or an FH-835 takes 135 only).
        formats = caps.get("holder_formats")
        if isinstance(formats, Mapping) and formats.get("fixed"):
            options["format"] = str(formats["fixed"])
        return options

    def queue_thumbnails(self, options: Dict[str, object]) -> Dict[str, object]:
        """Queue one nkscan frame-discovery call and return without waiting."""
        request = dict(options)
        result_id = uuid.uuid4().hex

        def discover() -> None:
            self._job.begin_aux("thumbnail", "strip", "opening scanner")
            try:
                self.clear_ephemera()
                with self.operation():
                    frames, thumbnail, offsets, thumbnail_bounds, thumbnail_frames = (
                        self._direct.discover(
                            str(request.get("device", "")),
                            str(request.get("format", "")),
                            progress=lambda phase, pass_number, done, total: self._job.progress_aux(
                                str(phase), int(done), int(total), int(pass_number)
                            ),
                            log=self._job._append,
                            film=str(request.get("film", "negative") or "negative"),
                        )
                    )
                self.set_media_loaded(True)
                result = {
                    "id": result_id,
                    "frames": frames,
                    "thumbnail": thumbnail is not None,
                    "default_offsets": offsets,
                    "thumbnail_bounds": thumbnail_bounds,
                    "thumbnail_frames": thumbnail_frames,
                    "base_density": self._direct.base_density,
                }
                self._job.finish_aux(
                    f"Found {len(frames)} frame{'s' if len(frames) != 1 else ''}.",
                    result,
                )
            except Exception as error:
                self._job.fail_aux(error)

        self._job.enqueue_operation(
            "thumbnail",
            [{"frame": "strip"}],
            discover,
        )
        return self._job.status()

    def queue_focus(self, options: Dict[str, object]) -> Dict[str, object]:
        """Queue one autofocus run on a frame and return without waiting."""
        request = dict(options)
        frame_index = int(request.get("frame", 0))
        source_frame = int(request.get("frame_number", frame_index + 1))
        rect = request.get("frame_rect")
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            if frame_index < 0 or frame_index >= len(self._direct.frames):
                raise RuntimeError("Get thumbnails again before focusing this frame")
            rect = self._direct.frames[frame_index]
        rect = tuple(int(value) for value in rect)
        adjustment = int(request.get("frame_adjustment", 0))
        if adjustment:
            rect = (rect[0] + adjustment, rect[1], rect[2] + adjustment, rect[3])

        def focus() -> None:
            self._job.begin_aux("focus", source_frame, "focusing")
            try:
                with self.operation():
                    result = self._direct.focus_frame(
                        str(request.get("device", "")), rect
                    )
                self.set_media_loaded(True)
                outcome = str(result.get("outcome", ""))
                position = result.get("position")
                where = "" if position is None else f" at position {position}"
                message = {
                    "focused": f"Frame {source_frame} focused{where}.",
                    "not-reached": (
                        f"Frame {source_frame} did not reach focus{where}. "
                        "The lens stayed where the search left it."
                    ),
                }.get(outcome, f"Frame {source_frame} focus reported {outcome}{where}.")
                self._job.finish_aux(
                    message,
                    {"frame": source_frame, "outcome": outcome, "position": position},
                )
            except Exception as error:
                self._job.fail_aux(error)

        self._job.enqueue_operation("focus", [{"frame": source_frame}], focus)
        return self._job.status()

    def _banding_pair_request(
        self, options: Dict[str, object], action: str
    ) -> tuple[str, int, int, Dict[str, object], Dict[str, object]]:
        """Check a banding pair request and build its nkscan options.

        Return the scanner model, the frame, the resolution, the selected
        frame item and the nkscan options of the matched pair. ``action``
        names the work in the error messages.
        """
        request = dict(options)
        scanner_model = str(request.get("scanner_model", "")).strip()
        if not scanner_model:
            raise ValueError(f"select a scanner before you {action}")
        frame_items = [dict(item) for item in request.get("frame_items", [])]
        if not frame_items:
            raise ValueError(f"select a frame to {action}")
        frame_item = frame_items[0]
        source_frame = int(frame_item["frame"])
        dpi = int(request.get("dpi") or 0)
        if dpi < 1:
            raise ValueError(f"set the scan resolution before you {action}")
        frame_rects = [
            {"frame": int(item["frame"]), "rect": list(item["rect"])}
            for item in request.get("frame_table_items", [])
            if isinstance(item.get("rect"), (list, tuple)) and len(item["rect"]) == 4
        ]
        if isinstance(frame_item.get("rect"), (list, tuple)) and not any(
            int(item["frame"]) == source_frame for item in frame_rects
        ):
            frame_rects.append({"frame": source_frame, "rect": list(frame_item["rect"])})
        pair_options = {
            key: value
            for key, value in request.items()
            if key not in (
                "scan_folder", "frame_items", "frame_table_items", "diagnostics_folder"
            )
        }
        pair_options.update({
            "frames": [source_frame],
            "frame_rects": frame_rects,
            "base_density": frame_table_base_density(request.get("frame_table_items", [])),
            "frame_offsets": [
                {"frame": source_frame, "offset": frame_item.get("adjustment", 0)}
            ],
            "superfine": False,
            "superfine_pair": True,
            "ir_dust_removal": "none",
            "thumbnail": False,
            "no_eject": True,
            "meter": True,
            "nikon_meter": False,
        })
        pair_options = prepare_scan_options(pair_options)
        return scanner_model, source_frame, dpi, frame_item, pair_options

    def queue_banding_diagnostics(self, options: Dict[str, object]) -> Dict[str, object]:
        """Queue one matched pair scan and write everything banding needs.

        nkscan scans one frame in the normal multi-line mode and in Super Fine
        with the same window and exposure. The pair, the multi-line scan with
        the per-frame correction (:mod:`nkcolor.banding_frame`), the
        measurements, plots and a manifest go into a new folder under
        ``diagnostics_folder``.
        """
        project = str(options.get("diagnostics_folder", "") or "").strip()
        if not project:
            raise ValueError("open a folder before you capture banding diagnostics")
        scanner_model, source_frame, dpi, frame_item, pair_options = (
            self._banding_pair_request(options, "capture banding diagnostics")
        )
        device = str(options.get("device", ""))

        def diagnose() -> None:
            self._job.begin_aux(
                "banding-diagnostics", source_frame, "starting banding diagnostics"
            )
            started = datetime.now(timezone.utc)
            manifest: Dict[str, object] = {
                # v2 (2026-11-03): the correction is the per-frame one; no
                # saved calibration file.
                "format": "nkcolor-banding-diagnostics-manifest-v2",
                "started_utc": started.isoformat(),
                "scanner_model": scanner_model,
                "device": device,
                "dpi": dpi,
                "frame": source_frame,
                "frame_item": frame_item,
                "frame_rects": pair_options.get("frame_rects"),
                "request": {
                    key: value for key, value in options.items() if key != "ui_scanner"
                },
                "scan_options": pair_options,
            }
            folder: Optional[Path] = None
            try:
                folder = diagnostics.new_diagnostics_folder(Path(project), source_frame, started)
                manifest["folder"] = str(folder)
                manifest.update(_diagnostics_build())
                manifest["nkscan_version"] = self._cli.version()
                with self.operation():
                    manifest["capabilities"] = self._diagnostics_capabilities(device)
                    self._direct.close()
                    command = build_scan_command(self._cli.executable, folder / "scan", pair_options)
                    manifest["nkscan_command"] = command
                    manifest["nkscan_command_line"] = subprocess.list2cmdline(command)
                    self._run_banding_pair(command, folder, "banding diagnostics")
                manifest["scan_finished_utc"] = datetime.now(timezone.utc).isoformat()
                for name in (diagnostics.MULTI_LINE_FILE, diagnostics.SUPER_FINE_FILE):
                    if not (folder / name).is_file():
                        raise RuntimeError(f"nkscan did not write {name}")
                self.set_media_loaded(True)
                self._job.phase_aux("measuring banding")
                manifest.update(
                    diagnostics.analyze_folder(folder)
                )
                manifest["finished_utc"] = datetime.now(timezone.utc).isoformat()
                self._write_diagnostics_manifest(folder, manifest)
                log_status(
                    LOGGER, "NKCOLOR_BANDING", "diagnostics",
                    scanner=scanner_model, dpi=dpi, frame=source_frame, folder=str(folder),
                )
                self._job.finish_aux(
                    f"Banding diagnostics saved in {folder}",
                    {"frame": source_frame, "folder": str(folder)},
                )
            except Exception as error:
                log_status(
                    LOGGER, "NKCOLOR_BANDING", "diagnostics failed", level=logging.ERROR,
                    scanner=scanner_model, error=str(error),
                )
                if folder is not None:
                    manifest["error"] = str(error)
                    manifest["traceback"] = traceback.format_exc()
                    manifest["finished_utc"] = datetime.now(timezone.utc).isoformat()
                    try:
                        self._write_diagnostics_manifest(folder, manifest)
                    except Exception as write_error:
                        LOGGER.warning("could not write the diagnostics manifest: %s", write_error)
                    error = RuntimeError(f"{error}. What was captured is in {folder}")
                self._job.fail_aux(error)

        self._job.enqueue_operation(
            "banding-diagnostics", [{"frame": source_frame}], diagnose
        )
        return self._job.status()

    def _diagnostics_capabilities(self, device: str) -> Dict[str, object]:
        """Read the scanner capabilities for the manifest, or the reason not."""
        if not self._direct.available:
            return {"error": "the direct scanner binding is not available"}
        try:
            return dict(self._direct.capabilities(device))
        except Exception as error:
            return {"error": str(error)}

    def _write_diagnostics_manifest(self, folder: Path, manifest: Dict[str, object]) -> None:
        log = folder / "nkscan.log"
        manifest["nkscan_log"] = (
            log.read_text(encoding="utf-8", errors="replace") if log.is_file() else None
        )
        manifest["job_log"] = list(self._job.status().get("log", []))
        manifest["zip"] = str(diagnostics.zip_path(folder))
        diagnostics.write_manifest(folder, manifest)
        diagnostics.zip_without_scans(folder)

    def _run_banding_pair(
        self, command: List[str], root: Path, purpose: str = "banding diagnostics"
    ) -> None:
        """Run the pair scan and report its two passes as progress."""
        (root / "command.json").write_text(json.dumps(command, indent=2) + "\n")
        self._job._append("NKSCAN_CLI_COMMAND " + subprocess.list2cmdline(command))
        environment = dict(os.environ)
        environment["NKSCAN_PROGRESS_LINES"] = "1"
        environment["RUST_LOG"] = "nkscan=info,nusb=warn"
        with (root / "nkscan.log").open("w") as log:
            process = _start_nkscan(command, environment)
            started = _log_nkscan_process_start(process, purpose, command)
            tail = deque(maxlen=20)
            self._job.attach(process)
            if self._job.cancellation_requested:
                self._job.request_stop(process)
            assert process.stdout is not None
            for line in self._job.lines(process):
                log.write(line)
                tail.append(line)
                self._job._append(line)
                match = re.search(
                    r"NKSCAN_PROGRESS frame=\d+ phase=(\w+) bytes=(\d+) total=(\d+)", line
                )
                if match:
                    phase, done, total = match.groups()
                    # The Super Fine pass is the second of the two scans.
                    pass_number = 2 if phase == "superfine" else 1
                    if not self._job.progress_aux(
                        phase, int(done), int(total), pass_number, log=False
                    ):
                        _request_nkscan_cancel(process)
            code = process.wait()
            _log_nkscan_process_end(process, purpose, code, started, tail)
        with self._job.lock:
            if self._job.process is process:
                self._job.process = None
        if self._job.cancellation_requested:
            raise RuntimeError("scanner operation cancelled")
        if code:
            raise RuntimeError(f"nkscan stopped with exit code {code}")

    def capture_preview(self, options: Dict[str, object]) -> tuple[str, tuple]:
        """Run a low-resolution nkscan capture with complete Nikon evidence."""
        frame_index = int(options.get("frame", 0))
        source_frame = int(options.get("frame_number", frame_index + 1))
        frame_rect = options.get("frame_rect")
        if not isinstance(frame_rect, (list, tuple)) or len(frame_rect) != 4:
            if frame_index < 0 or frame_index >= len(self._direct.frames):
                raise RuntimeError("Get thumbnails again before previewing this frame")
            frame_rect = self._direct.frames[frame_index]
        root = Path(tempfile.mkdtemp(prefix="nkcolor-preview-"))
        self.register_preview_root(root)
        staging = root / "staging"
        capture = root / "capture"
        staging.mkdir(parents=True)
        preview_options = dict(options)
        preview_options.pop("scan_folder", None)
        preview_options.pop("frame_items", None)
        preview_options.pop("frame_offsets", None)
        adjustment = int(options.get("frame_adjustment", 0))
        quarter_turns = scanner_quarter_turns(options.get("quarter_turns"))
        frame_table_items = list(options.get("frame_table_items", []))
        frame_rects = [
            {"frame": int(item["frame"]), "rect": list(item["rect"])}
            for item in frame_table_items
            if isinstance(item.get("rect"), (list, tuple)) and len(item["rect"]) == 4
        ]
        base_density = frame_table_base_density(frame_table_items)
        if not frame_rects:
            frame_rects = [
                {"frame": index + 1, "rect": list(rect)}
                for index, rect in enumerate(self._direct.frames)
            ]
            base_density = self._direct.base_density
        if not any(int(item["frame"]) == source_frame for item in frame_rects):
            frame_rects.append({"frame": source_frame, "rect": list(frame_rect)})
        scanner_model = str(options.get("scanner_model", "")).strip() or None
        preview_options.update({
            "dpi": int(options.get("preview_dpi", 500)),
            "samples": 1,
            "frames": [source_frame],
            "frame_rects": frame_rects,
            "base_density": base_density,
            "frame_offsets": [{"frame": source_frame, "offset": adjustment}],
            "thumbnail": False,
            "no_eject": True,
        })
        preview_options, exact_nikon = prepare_preview_capture_options(
            preview_options, scanner_model
        )
        if (
            scanner_model
            and selected_mode(preview_options) == "during_scan"
            and not nkscan_dust_supported(scanner_model)
        ):
            preview_options["ir_dust_removal"] = "after_scan"
            self._job._append(
                f"NKCOLOR_WARNING nkscan dust removal has no verified profile for {scanner_model}; "
                "keeping infrared without changing the RGB preview"
            )
        preview_options = prepare_scan_options(preview_options, preview=True)
        self._direct.close()
        command = build_scan_command(self._cli.executable, staging / "scan", preview_options)
        (staging / "command.json").write_text(json.dumps(command, indent=2) + "\n")
        self._job._append("NKSCAN_CLI_COMMAND " + subprocess.list2cmdline(command))
        self._job._append("NKCOLOR_PREVIEW_COMMAND " + json.dumps(command))
        self._job._append("NKCOLOR_PREVIEW_FRAME " + json.dumps({
            "frame": source_frame,
            "rect": list(frame_rect),
            "adjustment": options.get("frame_adjustment", 0),
        }))
        log_path = staging / "nkscan.log"
        environment = dict(os.environ)
        environment["NKSCAN_PROGRESS_LINES"] = "1"
        environment["RUST_LOG"] = "nkscan=info,nusb=warn"
        with log_path.open("w") as log:
            process = _start_nkscan(command, environment)
            started = _log_nkscan_process_start(process, "preview", command)
            tail = deque(maxlen=20)
            self._job.attach(process)
            if self._job.cancellation_requested:
                self._job.request_stop(process)
            assert process.stdout is not None
            for line in self._job.lines(process):
                log.write(line)
                log.flush()
                tail.append(line)
                self._job._append(line)
                if "NKSCAN_FRAME_" in line:
                    LOGGER.info("nkscan placement %s", line.rstrip())
                match = re.search(r"NKSCAN_PROGRESS frame=\d+ phase=(\w+) bytes=(\d+) total=(\d+)", line)
                if match:
                    phase, done, total = match.groups()
                    self._job.progress_aux(phase, int(done), int(total), log=False)
            code = process.wait()
            _log_nkscan_process_end(process, "preview", code, started, tail)
        with self._job.lock:
            if self._job.process is process:
                self._job.process = None
        if self._job.cancellation_requested:
            raise RuntimeError("scanner operation cancelled")
        if code:
            last = next(
                (str(line).strip() for line in reversed(tail) if str(line).strip()), ""
            )
            raise RuntimeError(
                f"nkscan stopped with exit code {code}" + (f": {last}" if last else "")
            )
        self._job.phase_aux("processing preview")
        if selected_mode(preview_options) == "during_scan":
            (staging / "scan_1_dust.json").write_text(json.dumps({
                "driver": "nkscan",
                "driver_version": self._cli.version(),
                "quality": str(preview_options.get("dust_quality", "normal")),
                "scanner_profile": "automatic",
            }, indent=2) + "\n")
        bundle = package_nkscan_frame(
            staging,
            capture,
            basename="scan",
            frame=1,
            nkscan_version=self._cli.version(),
            scanner_model=str(options.get("scanner_model", "")).strip() or None,
            source_frame=source_frame,
        )
        write_frame_placement(capture, source_frame, adjustment, frame_rect, quarter_turns)
        full_nikon = has_complete_nikon_evidence(bundle.manifest)
        if exact_nikon and not full_nikon:
            raise RuntimeError("the preview did not capture the Nikon negative meter")
        if full_nikon:
            editor = NikonEditSession(capture)
        else:
            # A slide renders with Nikon's slide tables (2026-11-13)
            slide = capture_slide(bundle.manifest)
            editor = FileEditSession(
                bundle.path(bundle.manifest["scan"]["file"]),
                "positive" if slide is not None else "negative",
                slide=slide,
            )
        try:
            thumbnail_source.save(capture, editor.sources["display"])
        except OSError as error:
            LOGGER.warning("could not save preview thumbnail source: %s", error)
        shown, _metadata = editor.render(
            EditSettings.from_mapping({
                "cms": bool(options.get("cms", True))
                and bool(getattr(editor, "cms_supported", exact_nikon)),
            }),
            quality="display",
        )
        image_shape = editor.full_source_shape
        quarter_turns = scanner_quarter_turns(
            self._job.frame_orientation(source_frame, quarter_turns)
        )
        shown = rotate_scanner_image(shown, quarter_turns)
        thumbnail = capture / "thumbnail.jpg"
        thumbnail.write_bytes(self._encode_jpeg(shown, quality=88))
        if self._publish_capture is None:
            raise RuntimeError("preview capture publisher is not configured")
        capture_id = self._publish_capture(
            bundle.root,
            thumbnail=thumbnail,
            image=bundle.path(bundle.manifest["scan"]["file"]),
            frame=frame_index,
            preview=True,
            name=f"Frame {source_frame} preview",
            frame_offset=adjustment,
            frame_rotation=quarter_turns,
        )
        return capture_id, tuple(int(value) for value in image_shape)

    def queue_preview(self, options: Dict[str, object]):
        """Queue one preview behind all earlier scanner operations."""
        request = dict(options)
        frame = int(request.get("frame", 0))

        def capture():
            self._job.begin_aux("preview", frame + 1, "starting preview")
            try:
                with self.operation():
                    capture_id, shape = self.capture_preview(request)
                self.set_media_loaded(True)
                self._job.finish_aux(f"Frame {frame + 1} preview is ready.")
                return capture_id, shape
            except Exception as error:
                self._job.fail_aux(error)
                raise

        _operation_id, future = self._job.enqueue_operation(
            "preview",
            [{
                "frame": frame + 1,
                "quarter_turns": scanner_quarter_turns(request.get("quarter_turns")),
            }],
            capture,
        )
        return future.result()

    def queue_scan(self, options: Dict[str, object]) -> Dict[str, object]:
        return self._job.enqueue_scan(options)

    def close_direct(self) -> None:
        self._direct.close()

    def cancel(self) -> None:
        self._job.cancel()

    def eject(self, location: str = "") -> str:
        self._direct.close()
        message = self._cli.eject(str(location))
        self.clear_ephemera(media_ejected=True)
        return message

    def calibrate(self, location: str = "") -> str:
        """Run Nikon Scan's Calibrate on the scanner.

        Nikon rewinds the film for it, so earlier frame positions and previews
        no longer match the film and are cleared.
        """
        self._direct.close()
        message = self._cli.calibrate(str(location))
        self.clear_ephemera()
        return message

    def close(self) -> None:
        self._job.close()
        close = getattr(self._direct, "close", None)
        if close is not None:
            close()

    def job_status(self, include_log: bool = True) -> Dict[str, object]:
        return copy.deepcopy(self._job.status(include_log=include_log))

    @contextmanager
    def operation(self):
        with self._state_lock:
            self._operation_count += 1
        try:
            yield
        finally:
            with self._state_lock:
                self._operation_count -= 1

    def _has_ephemera(self) -> bool:
        with self._state_lock:
            transient = bool(self._preview_ids)
        with self._direct.state_lock:
            direct = bool(self._direct.frames)
        return transient or direct

    def status(
        self,
        location: str = "",
        *,
        external_ephemera: bool = False,
    ) -> Dict[str, object]:
        """Poll media only while no scanner operation or job is active."""
        job = self.job_status()
        with self._state_lock:
            busy = self._operation_count > 0
            media_loaded = self._media_loaded
        if busy or str(job.get("state", "idle")) in _ACTIVE_JOB_STATES:
            return {"media_loaded": media_loaded, "busy": True, "job": job}
        if not self._direct.available:
            return {"media_loaded": None, "busy": False, "job": job}
        devices = self._polled_devices()
        locations = {
            str(item.get("location", ""))
            for item in devices
            if isinstance(item, Mapping)
        }
        requested = str(location)
        selected = requested if requested in locations else ""
        if not requested and devices:
            selected = str(devices[0].get("location", ""))
        if not selected:
            with self._state_lock:
                self._device_list = None
            close = getattr(self._direct, "close", None)
            if close is not None:
                close()
            self.set_media_loaded(None)
            return {
                "media_loaded": None,
                "busy": False,
                "devices": devices,
                "job": job,
            }
        try:
            loaded = bool(self._direct.media_loaded(selected))
        except Exception as error:
            if str(error) != getattr(self, "_last_status_error", None):
                self._last_status_error = str(error)
                LOGGER.warning(
                    "scanner lifecycle: media check failed location=%r: %s", selected, error
                )
            return {
                "media_loaded": None,
                "busy": False,
                "devices": devices,
                "error": str(error),
                "job": job,
            }
        if getattr(self, "_last_status_error", None) is not None:
            LOGGER.info("scanner lifecycle: media check works again location=%r", selected)
            self._last_status_error = None
        previous_loaded = self.media_loaded
        if loaded != previous_loaded:
            LOGGER.info(
                "scanner lifecycle: film holder %s location=%r",
                "loaded" if loaded else "not loaded", selected,
            )
        self.set_media_loaded(loaded)
        if not loaded and (external_ephemera or self._has_ephemera()):
            self.clear_ephemera()
        result: Dict[str, object] = {
            "media_loaded": loaded,
            "busy": False,
            "devices": devices,
            "job": job,
        }
        # The media check above is a command, so nkscan has read the holder
        # again if it changed. Report its formats with each poll, and report
        # full updated capabilities whenever a holder is inserted or changed.
        formats = None
        read_formats = getattr(self._direct, "holder_formats", None)
        if read_formats is not None:
            try:
                formats = read_formats(selected)
            except Exception as error:
                LOGGER.debug("scanner lifecycle: holder formats failed location=%r: %s", selected, error)
                formats = None
            if formats is not None:
                result["holder_formats"] = formats
        last_formats = getattr(self, "_last_holder_formats", None)
        holder_changed = (
            (loaded and previous_loaded is not True)
            or (formats is not None and formats != last_formats)
        )
        if formats is not None:
            self._last_holder_formats = formats
        if holder_changed:
            read_caps = getattr(self._direct, "cached_capabilities", None)
            if read_caps is not None:
                try:
                    caps = read_caps(selected)
                except Exception as error:
                    LOGGER.debug("scanner lifecycle: capabilities refresh failed location=%r: %s", selected, error)
                    caps = None
                if caps is not None:
                    result["capabilities"] = caps
        return result

    def register_preview_root(self, root: Path) -> Path:
        value = Path(root)
        with self._state_lock:
            self._preview_roots.add(value)
        return value

    def associate_preview(self, frame_index: int, capture_id: str) -> Optional[str]:
        frame = int(frame_index)
        value = str(capture_id)
        with self._state_lock:
            previous = self._preview_ids.get(frame)
            self._preview_ids[frame] = value
            return previous

    def preview_capture_id(self, frame_index: int) -> Optional[str]:
        with self._state_lock:
            return self._preview_ids.get(int(frame_index))

    def pop_preview(self, frame_index: int) -> Optional[str]:
        with self._state_lock:
            return self._preview_ids.pop(int(frame_index), None)

    def associate_scan(self, frame_index: int, capture_id: str) -> Optional[str]:
        frame = int(frame_index)
        value = str(capture_id)
        with self._state_lock:
            previous = self._scan_ids.get(frame)
            self._scan_ids[frame] = value
            return previous

    def scan_capture_id(self, frame_index: int) -> Optional[str]:
        with self._state_lock:
            return self._scan_ids.get(int(frame_index))

    def owns_scan(self, frame_index: int, capture_id: str) -> bool:
        with self._state_lock:
            return self._scan_ids.get(int(frame_index)) == str(capture_id)

    def forget_capture(self, capture_id: str, capture: Optional[Path] = None) -> None:
        """Forget a deleted image in the frame links and the scan job.

        The browser links each scanner frame to the image the job reports for
        it. A job that still names a deleted image links the frame back to it,
        and the frame shows black (user report, 2026-11-18: "after deleting,
        going to the scan tab, it was trying to use the deleted image").
        """
        value = str(capture_id)
        with self._state_lock:
            for links in (self._preview_ids, self._scan_ids):
                for frame in [frame for frame, linked in links.items() if linked == value]:
                    links.pop(frame, None)
        self._job.forget_capture(value, capture)

    def clear_associations(self) -> None:
        """Forget preview and completed-scan ownership for a replaced project."""
        with self._state_lock:
            self._preview_ids.clear()
            self._scan_ids.clear()

    def discard_preview_roots_for(self, capture: Path) -> Tuple[Path, ...]:
        """Detach safe temporary roots that contain one preview capture."""
        capture = Path(capture).resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        removed = []
        with self._state_lock:
            for root in tuple(self._preview_roots):
                resolved = Path(root).resolve()
                if capture != resolved and resolved not in capture.parents:
                    continue
                self._preview_roots.discard(root)
                if (
                    resolved.parent == temp_root
                    and resolved.name.startswith("nkcolor-preview-")
                ):
                    removed.append(resolved)
        return tuple(sorted(removed, key=str))

    def strip_thumbnail(self) -> Optional[bytes]:
        with self._strip_lock:
            if self._strip_cache is not None:
                return self._strip_cache
        with self._strip_slots:
            with self._strip_lock:
                if self._strip_cache is not None:
                    return self._strip_cache
            with self._state_lock:
                generation = self._ephemera_generation
            with self._direct.state_lock:
                if self._direct.thumbnail is None:
                    return None
                thumbnail = self._direct.thumbnail.copy()
                columns = list(self._direct.thumbnail_frames or [])
                frames = list(getattr(self._direct, "frames", None) or [])
                column_addresses = getattr(self._direct, "thumbnail_column_addresses", None)
                row_addresses = getattr(self._direct, "thumbnail_row_addresses", None)

            # Measure the display stretch on the detected frames: the strip
            # also covers bare holder gaps, which are brighter than film base
            film = [thumbnail[:, int(c0):int(c1)] for c0, c1, _extent in columns if int(c1) > int(c0)]
            if film:
                reference = np.concatenate(film, axis=1)
            else:
                # Units without a perforation table (LS-8000): place the
                # frames by their scanner addresses, in both directions
                reference = thumbnail_film_pixels(
                    thumbnail, frames, column_addresses, row_addresses
                )
            shown = self._display_negative(thumbnail, display_gamma=2.4, reference=reference)
            if shown.shape[1] > 16384:
                scale = 16384.0 / shown.shape[1]
                shown = native_codecs.resize_area(
                    shown, (16384, max(1, round(shown.shape[0] * scale)))
                )
            encoded = self._encode_jpeg(shown, quality=86)
            with self._state_lock:
                if generation != self._ephemera_generation:
                    return None
                with self._strip_lock:
                    if self._strip_cache is None:
                        self._strip_cache = encoded
                    return self._strip_cache

    def clear_ephemera(
        self,
        *,
        media_ejected: bool = False,
    ) -> ScannerEphemeraReset:
        """Atomically detach transient scanner state and report safe cleanup paths."""
        temp_root = Path(tempfile.gettempdir()).resolve()
        with self._state_lock:
            if media_ejected:
                self._media_loaded = False
            preview_ids = tuple(sorted(set(self._preview_ids.values())))
            safe_roots = []
            for root in self._preview_roots:
                resolved = Path(root).resolve()
                if (
                    resolved.parent == temp_root
                    and resolved.name.startswith("nkcolor-preview-")
                ):
                    safe_roots.append(resolved)
            self._preview_roots.clear()
            self._preview_ids.clear()
            self._scan_ids.clear()
            self._ephemera_generation += 1
            with self._direct.state_lock:
                self._direct.frames = []
                self._direct.thumbnail = None
                self._direct.thumbnail_bounds = None
                self._direct.thumbnail_frames = None
                self._direct.thumbnail_column_addresses = None
                self._direct.thumbnail_row_addresses = None
                self._direct.base_density = None
            with self._strip_lock:
                self._strip_cache = None
            result = ScannerEphemeraReset(
                preview_ids=preview_ids,
                temp_roots=tuple(sorted(safe_roots, key=str)),
            )
        if self._on_ephemera_reset is not None:
            self._on_ephemera_reset(result)
        return result


#: The ETA measures speed over this many seconds of nkscan progress lines.
_ETA_WINDOW_SECONDS = 15.0
#: No ETA until the progress lines span this long.
_ETA_MIN_SPAN_SECONDS = 1.0


class ScanJob:
    def __init__(
        self,
        cli: NkscanCli,
        library: Path,
        on_capture=None,
        on_eject=None,
        work_queue: Optional[PriorityWorkQueue] = None,
        frame_orientation=None,
        banding_records: Optional[BandingRecordService] = None,
    ):
        self.cli = cli
        self.banding_records = banding_records
        # The frame's orientation as it is now, by frame number. A turn made
        # after the scan was queued must reach the scan, so the request's
        # value is only the fallback.
        self.frame_orientation = frame_orientation or (lambda _frame, fallback: fallback)
        self.library = Path(library)
        self.on_capture = on_capture
        self.on_eject = on_eject
        self.work_queue = work_queue
        self.lock = threading.Lock()
        self.process: Optional[subprocess.Popen] = None
        # Whether the running nkscan has written a line: it writes one before
        # it opens the scanner
        self.process_spoke = False
        self.state: Dict[str, object] = {"state": "idle", "log": []}
        self.progress_estimates: Dict[object, Dict[str, object]] = {}
        self._publication_lock = threading.Lock()
        self.operation_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="nkcolor-scanner"
        )
        self.pending_operations: List[Dict[str, object]] = []
        self.next_operation_id = 1
        self._cancel_requested = threading.Event()

    @property
    def cancellation_requested(self) -> bool:
        return self._cancel_requested.is_set()

    def attach(self, process: subprocess.Popen) -> None:
        """Make ``process`` the running nkscan; it has written nothing yet."""
        with self.lock:
            self.process = process
            self.process_spoke = False

    def lines(self, process: subprocess.Popen):
        """nkscan's output lines. The first one shows it has started."""
        assert process.stdout is not None
        for line in process.stdout:
            with self.lock:
                if self.process is process:
                    self.process_spoke = True
            yield line

    def _end_if_never_started(self, process: subprocess.Popen, grace: Optional[float] = None) -> bool:
        """After a cancel, end an nkscan that has written nothing.

        nkscan writes its first line before it opens the scanner, so a silent
        process has not touched it. One that has written anything stops at
        its own next safe point: ending it during a stage move grinds the
        mechanism (nkscan ``cancel.rs``). True when it was ended.
        """
        grace = UNSTARTED_CANCEL_GRACE if grace is None else grace
        try:
            process.wait(timeout=grace)
            return False
        except subprocess.TimeoutExpired:
            pass
        with self.lock:
            if self.process is not process or self.process_spoke:
                return False
        LOGGER.warning(
            "scanner lifecycle: nkscan pid=%s wrote nothing %.0fs after the cancel request; ending it",
            getattr(process, "pid", "?"), grace,
        )
        self._append(
            "nkscan did not start, so it was stopped. It had not opened the scanner."
        )
        try:
            process.kill()
        except OSError as error:
            LOGGER.warning("scanner lifecycle: could not end nkscan pid=%s: %s", process.pid, error)
            return False
        return True

    def status(self, include_log: bool = True) -> Dict[str, object]:
        with self.lock:
            result = dict(self.state)
            if not include_log:
                result.pop("log", None)
            items = [dict(item) for item in self.state.get("items", [])]
            for operation in self.pending_operations:
                items.extend(dict(item) for item in operation["items"])
            result["items"] = items
            # Name every folder that active and queued scan work will write
            # to. The Web UI shows these when the user opens another folder.
            folders = []
            if str(result.get("state", "idle")) in _ACTIVE_JOB_STATES:
                active_folder = str(result.get("project", "") or "")
                if active_folder:
                    folders.append(active_folder)
            for operation in self.pending_operations:
                folder = str(operation.get("folder", "") or "")
                if folder and folder not in folders:
                    folders.append(folder)
            result["scan_folders"] = folders
            if self.pending_operations and result.get("state") not in (
                "starting", "scanning", "processing"
            ):
                result["state"] = "queued"
            ScanJobState.from_mapping(result)
            return result

    def enqueue_operation(self, kind: str, items, operation, folder: str = ""):
        with self.lock:
            if not self.pending_operations and self.state.get("state") not in _ACTIVE_JOB_STATES:
                self._cancel_requested.clear()
            operation_id = self.next_operation_id
            self.next_operation_id += 1
            queued = {
                "id": operation_id,
                "kind": kind,
                # Queued work keeps the folder it was queued for. Opening
                # another folder does not move it.
                "folder": str(folder),
                "items": [
                    {
                        **dict(item),
                        "kind": kind,
                        "state": "queued",
                        "phase": "queued",
                        "progress": None,
                    }
                    for item in items
                ],
            }
            self.pending_operations.append(queued)

        def run():
            with self.lock:
                self.pending_operations = [
                    item for item in self.pending_operations if item["id"] != operation_id
                ]
                cancelled = bool(queued.get("cancelled"))
            if cancelled:
                return None
            return operation()

        return operation_id, self.operation_executor.submit(run)

    def enqueue_scan(self, options: Dict[str, object]) -> Dict[str, object]:
        selected = [
            ScanFrameRequest.from_mapping(item).to_mapping()
            for item in options.get("frame_items", [])
        ]
        if not selected:
            raise ValueError("select at least one frame")
        options = {**options, "frame_items": selected}
        queued_items = [
            {
                "frame": int(item["frame"]),
                "quarter_turns": scanner_quarter_turns(item.get("quarter_turns")),
            }
            for item in selected
        ]
        self.enqueue_operation(
            "scan",
            queued_items,
            lambda: self.start(options, background=False),
            folder=str(options.get("scan_folder", "")),
        )
        return self.status()

    def begin_aux(self, kind: str, frame, phase: str) -> None:
        with self.lock:
            if self.state.get("state") in ("starting", "scanning", "processing"):
                raise RuntimeError("the scanner is already active")
            self.state = {
                "state": "scanning",
                "kind": kind,
                "transient": True,
                "log": [f"nkscan {kind}: {phase}"],
                "items": [{
                    "frame": frame,
                    "kind": kind,
                    "state": "scanning",
                    "phase": phase,
                    "progress": None,
                }],
            }
            self.progress_estimates.clear()

    def _progress_eta(
        self,
        key: object,
        phase: str,
        done: int,
        total: int,
        now: Optional[float] = None,
    ) -> Optional[float]:
        """Estimate remaining pass time from nkscan's byte counters.

        The speed is the bytes read over the last ``_ETA_WINDOW_SECONDS``.
        USB data comes in bursts, so the speed between two progress lines
        swings widely; an average of those swings moved the ETA between 38 s
        and 1 m 3 s (user report, 2026-11-02). The window follows a slower
        dense negative within its length.
        """
        now = time.monotonic() if now is None else float(now)
        done = max(0, int(done))
        total = max(0, int(total))
        previous = self.progress_estimates.get(key)
        if (
            previous is None
            or previous["phase"] != phase
            or done < previous["samples"][-1][1]
        ):
            self.progress_estimates[key] = {
                "phase": phase,
                "samples": deque([(now, done)]),
            }
            return 0.0 if total and done >= total else None
        samples = previous["samples"]
        samples.append((now, done))
        # Keep the newest sample that is at least one window old as the start.
        while len(samples) > 2 and now - samples[1][0] >= _ETA_WINDOW_SECONDS:
            samples.popleft()
        if total and done >= total:
            return 0.0
        start_time, start_bytes = samples[0]
        elapsed = now - start_time
        advanced = done - start_bytes
        if elapsed < _ETA_MIN_SPAN_SECONDS or advanced <= 0 or total <= done:
            return None
        return max(0.0, (total - done) * elapsed / advanced)

    def progress_aux(
        self,
        phase: str,
        done: int,
        total: int,
        pass_number: int = 0,
        log: bool = True,
    ) -> bool:
        """Report one auxiliary operation's progress.

        ``log`` is False when the caller already wrote nkscan's own progress
        line to the log, so the line does not appear twice.
        """
        if self.cancellation_requested:
            return False
        fraction = int(done) / max(1, int(total))
        eta = self._progress_eta(("aux", pass_number), phase, done, total)
        with self.lock:
            items = self.state.get("items", [])
            if items:
                items[0].update({
                    "state": "scanning",
                    "phase": phase,
                    "progress": max(0.0, min(1.0, fraction)),
                    "eta_seconds": eta,
                })
        if log:
            suffix = f" pass={pass_number}" if pass_number else ""
            self._append(f"NKSCAN_PROGRESS phase={phase}{suffix} bytes={done} total={total}")
        return not self.cancellation_requested

    def phase_aux(self, phase: str) -> None:
        with self.lock:
            items = self.state.get("items", [])
            if items:
                items[0].update({"state": "processing", "phase": phase, "progress": None})
            self.state["state"] = "processing"
        self._append(phase)

    def finish_aux(self, message: str, result: Optional[Dict[str, object]] = None) -> None:
        if self.cancellation_requested:
            self._finish_cancelled()
            return
        self._append(message)
        with self.lock:
            items = self.state.get("items", [])
            if items:
                items[0].update({
                    "state": "complete",
                    "phase": "complete",
                    "progress": 1.0,
                    "eta_seconds": 0.0,
                })
            self.state["state"] = "complete"
            if result is not None:
                self.state["result"] = result
            self.process = None

    def fail_aux(self, error: Exception) -> None:
        if self.cancellation_requested:
            self._finish_cancelled()
            return
        self._append(str(error))
        with self.lock:
            items = self.state.get("items", [])
            if items:
                items[0]["error"] = str(error)
        self._finish_failed(error)

    def start(self, options: Dict[str, object], background: bool = True) -> Dict[str, object]:
        with self.lock:
            if self.state.get("state") in ("starting", "scanning", "processing", "cancelling"):
                raise RuntimeError("a scan is already active")
            self._cancel_requested.clear()
            requested = str(options.get("scan_folder", "")).strip()
            project_root = Path(requested).expanduser().resolve() if requested else Path(
                tempfile.mkdtemp(prefix="nkcolor-scan-")
            )
            project = Project(project_root, data_root=self.library / "project-cache")
            session = project.sidecar
            staging = Path(tempfile.mkdtemp(prefix="nkcolor-scan-staging-"))
            options = dict(options)
            options.pop("scan_folder", None)
            eject_after_scan = not bool(options.get("no_eject", True))
            # Keep nkscan from deciding when the film leaves the scanner. The
            # server sends a separate eject command only after every scan and
            # every packaging step succeeds. This also keeps cancellation and
            # failed scans from ejecting the film.
            options["no_eject"] = True
            # frame_items is the one scan request. Do not combine it with a
            # stale parallel frames list or infer another frame.
            frame_items = [dict(item) for item in options.get("frame_items", [])]
            if not frame_items:
                raise ValueError("select at least one frame")
            submitted_frames = [int(item["frame"]) for item in frame_items]
            if len(set(submitted_frames)) != len(submitted_frames):
                raise ValueError("each submitted frame must be unique")
            options["frames"] = submitted_frames
            options["frame_offsets"] = [
                {"frame": int(item["frame"]), "offset": item.get("adjustment", 0)}
                for item in frame_items
            ]
            if not options.get("frame_rects"):
                frame_rects = [
                    {"frame": int(item["frame"]), "rect": item["rect"]}
                    for item in frame_items
                    if isinstance(item.get("rect"), (list, tuple))
                ]
                if len(frame_rects) == len(submitted_frames):
                    options["frame_rects"] = frame_rects
            scanner_model = str(options.get("scanner_model", "")).strip() or None
            exact = metered = False
            if bool(options.get("nikon_pipeline", True)):
                film, exact, metered = exact_nikon_scan(scanner_model, options.get("film"))
            notices = []
            if exact:
                # Nikon's two negative film types: black and white keeps its
                # own curves. A slide keeps its film and Nikon's slide tables.
                options.update({"film": film, "meter": True, "nikon_meter": metered})
            else:
                options.update({"nikon_pipeline": False, "meter": True, "nikon_meter": False})
                warning = exact_nikon_warning(scanner_model)
                if warning:
                    notices.append(warning)
            if (
                scanner_model
                and selected_mode(options) == "during_scan"
                and not nkscan_dust_supported(scanner_model)
            ):
                options["ir_dust_removal"] = "after_scan"
                notices.append(
                    f"nkscan dust removal has no verified profile for {scanner_model}. "
                    "The infrared scan will be kept without changing the RGB scan."
                )
            options = prepare_scan_options(options)
            command = build_scan_command(self.cli.executable, staging / "scan", options)
            command_text = subprocess.list2cmdline(command)
            selected = frame_items
            options["frame_items"] = selected
            self.state = {
                "state": "starting",
                "kind": "scan",
                "project": str(project_root),
                "session": str(session),
                "command": command,
                "log": [
                    "NKSCAN_CLI_COMMAND " + command_text,
                    "NKCOLOR_COMMAND " + json.dumps(command),
                    "NKCOLOR_SUBMITTED_FRAMES " + ",".join(map(str, submitted_frames)),
                    "NKCOLOR_FRAME_RECTS " + json.dumps([
                        {
                            "slot": index + 1,
                            "frame": int(item["frame"]),
                            "rect": item.get("rect"),
                            "adjustment": item.get("adjustment", 0),
                            "quarter_turns": scanner_quarter_turns(item.get("quarter_turns")),
                        }
                        for index, item in enumerate(selected)
                    ]),
                    *["NKCOLOR_WARNING " + notice for notice in notices],
                ],
                "items": [
                    {
                        "slot": index + 1,
                        "frame": int(item["frame"]),
                        "kind": "scan",
                        "quarter_turns": scanner_quarter_turns(item.get("quarter_turns")),
                        "offset": int(
                            item.get("adjustment", 0)[-1]
                            if isinstance(item.get("adjustment", 0), (list, tuple))
                            else item.get("adjustment", 0)
                        ),
                        "thumbnail": bool(item.get("thumbnail", False)),
                        "preview": bool(item.get("preview", False)),
                        "state": "queued",
                        "progress": 0.0,
                    }
                    for index, item in enumerate(selected)
                ],
                "captures": [],
            }
        LOGGER.info("scanner NKSCAN_CLI_COMMAND %s", command_text)
        run_args = (project_root, session, staging, command, options, eject_after_scan)
        if background:
            threading.Thread(target=self._run, args=run_args, daemon=True).start()
        else:
            self._run(*run_args)
        return self.status()

    def _append(self, line: str) -> None:
        line = line.rstrip()
        perf_trace.event("nkscan", line=line)
        if (
            line.startswith(("NKSCAN_CLI_COMMAND", "NKSCAN_FRAME_REQUEST", "NKSCAN_FRAME_PLACEMENT"))
            or " WARN " in line
            or " ERROR " in line
            or line.startswith(("warning:", "error:"))
        ):
            LOGGER.info("scanner %s", line)
        with self.lock:
            log = list(self.state.get("log", []))
            log.append(line)
            self.state["log"] = log[-1000:]

    def forget_capture(self, capture_id: str, capture: Optional[Path] = None) -> None:
        """Remove a deleted image from the job's frames and capture list."""
        value = str(capture_id)
        path = None if capture is None else Path(capture).resolve()

        def same_file(entry: object) -> bool:
            return path is not None and bool(entry) and Path(str(entry)).resolve() == path

        with self.lock:
            for item in self.state.get("items", []):
                if item.get("capture_id") == value or same_file(item.get("capture")):
                    item["capture_id"] = None
                    item.pop("capture", None)
            self.state["captures"] = [
                entry for entry in self.state.get("captures", []) if not same_file(entry)
            ]

    def _update_item(self, slot: int, **changes) -> None:
        with self.lock:
            items = self.state.get("items", [])
            if 1 <= slot <= len(items):
                items[slot - 1].update(changes)

    def _finish_frame_logged(
        self,
        project_root: Path,
        session: Path,
        staging: Path,
        number: int,
        cms: str,
        scanner_model: Optional[str],
        options: Dict[str, object],
        work_context: Optional[WorkContext] = None,
    ) -> str:
        """Add one status boundary around the locked publication component."""
        started = time.perf_counter()
        log_status(LOGGER, "NKCOLOR_SCAN_PUBLISH", "start", frame=number)
        try:
            result = self._finish_frame(
                project_root,
                session,
                staging,
                number,
                cms,
                scanner_model,
                options,
                work_context,
            )
        except Exception as error:
            log_status(
                LOGGER, "NKCOLOR_SCAN_PUBLISH", "failed", level=logging.ERROR,
                frame=number,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
                error=str(error),
            )
            raise
        with self.lock:
            items = self.state.get("items", [])
            item = dict(items[number - 1]) if number <= len(items) else {}
        log_status(
            LOGGER, "NKCOLOR_SCAN_PUBLISH", "done",
            frame=number, output=Path(result).name, capture_id=item.get("capture_id"),
            elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
            timings_ms=item.get("processing_times", {}),
        )
        return result

    def _finish_frame(
        self,
        project_root: Path,
        session: Path,
        staging: Path,
        number: int,
        cms: str,
        scanner_model: Optional[str],
        options: Dict[str, object],
        work_context: Optional[WorkContext] = None,
    ) -> str:
        """Publish one completed frame without competing full-image disk work."""
        with self._publication_lock:
            return self._finish_frame_serial(
                project_root,
                session,
                staging,
                number,
                cms,
                scanner_model,
                options,
                work_context,
            )

    def _finish_frame_serial(
        self,
        project_root: Path,
        session: Path,
        staging: Path,
        number: int,
        cms: str,
        scanner_model: Optional[str],
        options: Dict[str, object],
        work_context: Optional[WorkContext] = None,
    ) -> str:
        total_started = time.perf_counter()
        timings: Dict[str, float] = {}
        phase_progress = {
            "nkscan dust removal": 0.05,
            "packaging evidence": 0.10,
            "saving scan": 0.25,
            "building thumbnail": 0.82,
            "writing thumbnail": 0.95,
            "preparing edit cache": 0.98,
        }

        def begin(phase: str) -> float:
            self._update_item(
                number,
                state="processing",
                phase=phase,
                processing_phase=phase,
                processing_times=dict(timings),
                progress=None,
                eta_seconds=None,
            )
            if work_context is not None:
                work_context.progress(phase_progress.get(phase), phase)
            return time.perf_counter()

        def finish(phase: str, started: float) -> None:
            elapsed = (time.perf_counter() - started) * 1000.0
            timings[phase] = elapsed
            self._append(f"NKCOLOR_PROCESS frame={number} phase={phase} ms={elapsed:.1f}")
            self._update_item(number, processing_times=dict(timings))

        def packing_progress(value: float, detail: str) -> None:
            overall = 0.25 + max(0.0, min(1.0, value)) * 0.55
            phase = f"saving scan: {detail}"
            self._update_item(
                number,
                state="processing",
                phase=phase,
                processing_phase=phase,
                progress=overall,
                eta_seconds=None,
            )
            if work_context is not None:
                work_context.progress(overall, phase)
            self._append(
                f"NKCOLOR_PACK frame={number} progress={value:.2f} detail={detail}"
            )

        self._update_item(number, state="processing", progress=None)
        work_parent = None
        try:
            with self.lock:
                items = self.state.get("items", [])
                source_frame = int(items[number - 1]["frame"]) if number <= len(items) else number
            selected_items = list(options.get("frame_items", []))
            frame_item = selected_items[number - 1] if number <= len(selected_items) else {}
            adjustment = int(frame_item.get("adjustment", 0))
            requested_turns = scanner_quarter_turns(frame_item.get("quarter_turns"))
            quarter_turns = scanner_quarter_turns(
                self.frame_orientation(source_frame, requested_turns)
            )
            replacement = frame_item.get("_replacement")
            project = Project(project_root, data_root=self.library / "project-cache")
            visible, replace_image, kept = publication_target(
                options, frame_item, number, project, source_frame, replacement
            )
            if kept is not None:
                self._append(
                    f"NKCOLOR_SCAN frame={number} keeps={kept.name} "
                    f"writes={visible.name}"
                )
            target = visible
            work_parent = project.sidecar / f".{visible.stem}-{uuid.uuid4().hex}.tmp"
            work_target = work_parent / "nikon-metadata"
            mode = selected_mode(options)
            if mode == "during_scan":
                (staging / f"scan_{number}_dust.json").write_text(json.dumps({
                    "driver": "nkscan",
                    "driver_version": self.cli.version(),
                    "quality": str(options.get("dust_quality", "normal")),
                    "scanner_profile": "automatic",
                }, indent=2) + "\n")

            # Banding is corrected in the Edit tab now, from each scan's own
            # pixels; the saved scan stays as read (user, 2026-11-03).

            phase_started = begin("packaging evidence")
            bundle = package_nkscan_frame(
                staging,
                work_target,
                basename="scan",
                frame=number,
                nkscan_version=self.cli.version(),
                scanner_model=scanner_model,
                source_frame=source_frame,
                copy_scan=False,
            )
            write_frame_placement(
                work_target,
                source_frame,
                adjustment,
                frame_item.get("rect"),
                quarter_turns,
            )
            finish("packaging evidence", phase_started)
            phase_started = begin("saving scan")
            packed_target = visible.with_name(
                f".{visible.name}.{uuid.uuid4().hex}.tmp"
            )
            try:
                pack_capture_tiff(
                    bundle, packed_target, progress=packing_progress, verified=True
                )
                if replace_image is not None or bool(options.get("overwrite_existing", False)):
                    os.replace(packed_target, visible)
                else:
                    publish_without_overwrite(packed_target, visible)
            finally:
                packed_target.unlink(missing_ok=True)
            shutil.rmtree(work_parent, ignore_errors=True)
            work_parent = None
            finish("saving scan", phase_started)

            thumbnail = None
            prepared_editor = None
            scan_pixels = None
            try:
                phase_started = begin("building thumbnail")
                try:
                    scan_pixels = tifffile.memmap(target, mode="r")
                except (OSError, ValueError):
                    scan_pixels = tifffile.imread(target)
                scan_source = np.asarray(scan_pixels)
                # A slide renders with Nikon's slide tables (2026-11-13)
                slide = capture_slide(bundle.manifest)
                exact_nikon = slide is None and supports_scanner_model(scanner_model)
                if exact_nikon:
                    editor = NikonEditSession(target, source=scan_source, verify=False)
                else:
                    editor = FileEditSession(
                        target,
                        "positive" if slide is not None else "negative",
                        source=scan_source[..., :3],
                        slide=slide,
                    )
                prepared_editor = editor
                image, _metadata = editor.render(
                    EditSettings.from_mapping({
                        "cms": cms == "nikon-srgb"
                        and bool(getattr(editor, "cms_supported", exact_nikon)),
                    }),
                    quality="display",
                )
                finish("building thumbnail", phase_started)
                phase_started = begin("writing thumbnail")
                app_metadata = project.metadata_for(visible) / "nkcolor"
                app_metadata.mkdir(parents=True, exist_ok=True)
                quarter_turns = scanner_quarter_turns(
                    self.frame_orientation(source_frame, quarter_turns)
                )
                image = rotate_scanner_image(image, quarter_turns)
                scale = min(1.0, 480.0 / max(image.shape[:2]))
                if scale < 1.0:
                    image = native_codecs.resize_area(image, fx=scale, fy=scale)
                thumbnail = app_metadata / "thumbnail.jpg"
                thumbnail.write_bytes(encode_jpeg(image, quality=86))
                finish("writing thumbnail", phase_started)
            except Exception as error:
                self._append(
                    f"NKCOLOR_WARNING frame={number} thumbnail={error}; scan is saved"
                )
            cache_started = (
                begin("preparing edit cache")
                if prepared_editor is not None
                else None
            )
            try:
                capture_id = self.on_capture(
                    target,
                    thumbnail,
                    visible,
                    source_frame - 1,
                    frame_offset=adjustment,
                    frame_rotation=quarter_turns,
                    scanner_result=True,
                    prepared_editor=prepared_editor,
                ) if self.on_capture else None
                if cache_started is not None:
                    finish("preparing edit cache", cache_started)
            finally:
                if prepared_editor is not None:
                    release_full_source = getattr(
                        prepared_editor, "release_full_source", None
                    )
                    if callable(release_full_source):
                        release_full_source()
                _close_memmap(scan_pixels)
            if self.banding_records is not None:
                # Submit after thumbnail and edit cache work finish so the
                # 360 MB scan read does not contend with building the pyramid
                # and previews on the same Windows disk (2026-12-09 trace).
                self.banding_records.submit(target, staging / f"scan_{number}.tiff", {
                    "scanner_model": scanner_model,
                    "dpi": int(options.get("dpi") or 0),
                    "frame": source_frame,
                    "film": str(options.get("film") or ""),
                })
            timings["total"] = (time.perf_counter() - total_started) * 1000.0
            self._append(
                f"NKCOLOR_PROCESS frame={number} phase=total ms={timings['total']:.1f}"
            )
            self._update_item(
                number,
                state="complete",
                progress=1.0,
                phase="complete",
                processing_phase="complete",
                processing_times=dict(timings),
                capture=str(target),
                capture_id=capture_id,
                eta_seconds=0.0,
            )
            if work_context is not None:
                work_context.progress(1.0, "complete")
            with self.lock:
                captures = list(self.state.get("captures", []))
                captures.append(str(target))
                self.state["captures"] = captures
            return str(target)
        except Exception as error:
            if work_parent is not None:
                shutil.rmtree(work_parent, ignore_errors=True)
            self._update_item(number, state="failed", error=str(error))
            raise

    def _run(
        self,
        project_root: Path,
        session: Path,
        staging: Path,
        command,
        options,
        eject_after_scan: bool,
    ) -> None:
        packaged = False
        futures = []
        if self.cancellation_requested:
            shutil.rmtree(staging, ignore_errors=True)
            self._finish_cancelled()
            return
        try:
            with self.lock:
                self.state["state"] = "scanning"
                self.progress_estimates.clear()
            (staging / "command.json").write_text(json.dumps(command, indent=2) + "\n")
            log_path = staging / "nkscan.log"
            cms = "nikon-srgb" if bool(options.get("cms", True)) else "off"
            scanner_model = str(options.get("scanner_model", "")).strip() or None
            submitted = set()
            processor = None if self.work_queue is not None else ThreadPoolExecutor(max_workers=1)

            def submit_frame(number: int):
                if self.work_queue is not None:
                    return self.work_queue.submit(
                        f"Process scanned frame {number}",
                        WorkPriority.BACKGROUND,
                        lambda context, frame_number=number: self._finish_frame_logged(
                            project_root,
                            session,
                            staging,
                            frame_number,
                            cms,
                            scanner_model,
                            options,
                            context,
                        ),
                        category="scan-processing",
                        key=f"scan-process:{session}:{number}",
                        group="background",
                    )
                assert processor is not None
                return processor.submit(
                    self._finish_frame_logged,
                    project_root,
                    session,
                    staging,
                    number,
                    cms,
                    scanner_model,
                    options,
                )

            try:
                with log_path.open("w") as log:
                    environment = dict(os.environ)
                    environment["NKSCAN_PROGRESS_LINES"] = "1"
                    environment["RUST_LOG"] = "nkscan=info,nusb=warn"
                    process = _start_nkscan(command, environment)
                    started = _log_nkscan_process_start(process, "scan", command)
                    tail = deque(maxlen=20)
                    self.attach(process)
                    if self.cancellation_requested:
                        self.request_stop(process)
                    assert process.stdout is not None
                    for line in self.lines(process):
                        log.write(line)
                        log.flush()
                        tail.append(line)
                        self._append(line)
                        if "NKSCAN_FRAME_" in line:
                            LOGGER.info("nkscan placement %s", line.rstrip())
                        progress_match = re.search(
                            r"NKSCAN_PROGRESS frame=(\d+) phase=(\w+) bytes=(\d+) total=(\d+)",
                            line,
                        )
                        if progress_match:
                            number, phase, done, total = progress_match.groups()
                            fraction = int(done) / max(1, int(total))
                            eta = self._progress_eta(
                                int(number), phase, int(done), int(total)
                            )
                            self._update_item(
                                int(number),
                                state="scanning",
                                phase=phase,
                                progress=max(0.0, min(1.0, fraction)),
                                eta_seconds=eta,
                            )
                        frame_match = re.search(r"frame=(\d+)", line)
                        if frame_match and not progress_match:
                            self._update_item(int(frame_match.group(1)), state="scanning")
                        for match in re.finditer(r"scan_(\d+)\.tiff", line):
                            number = int(match.group(1))
                            if number not in submitted:
                                submitted.add(number)
                                futures.append(submit_frame(number))
                    code = process.wait()
                    _log_nkscan_process_end(process, "scan", code, started, tail)
                    if self.cancellation_requested:
                        for future in futures:
                            future.result()
                        packaged = True
                        return
                    if code != 0:
                        raise RuntimeError(f"nkscan stopped with exit code {code}")
                    with self.lock:
                        self.state["state"] = "processing"
                    for path in sorted(staging.glob("scan_*.tiff")):
                        stem = path.stem
                        if stem.startswith("scan_") and stem[5:].isdigit():
                            number = int(stem[5:])
                            if number not in submitted:
                                submitted.add(number)
                                futures.append(submit_frame(number))
                    if not futures:
                        raise RuntimeError("nkscan wrote no full scan")
                    for future in futures:
                        future.result()
                    packaged = True
                    if self.cancellation_requested:
                        return
            finally:
                if processor is not None:
                    processor.shutdown(wait=True)
            with self.lock:
                self.state["state"] = "complete"
            if eject_after_scan:
                self._append("Eject after scan was requested.")
                self.cli.eject(str(options.get("device", "")))
                if self.on_eject:
                    self.on_eject()
        except Exception as error:
            if not self.cancellation_requested:
                # Frames that nkscan finished are still being processed. Let
                # them finish, so they end complete and only the frames that
                # never finished are failed.
                for future in futures:
                    try:
                        future.result()
                    except Exception:
                        # The frame's own item already records this failure.
                        pass
                self._append(str(error))
                self._finish_failed(error)
        finally:
            if packaged or self.cancellation_requested:
                shutil.rmtree(staging, ignore_errors=True)
            if self.cancellation_requested:
                self._finish_cancelled()
            else:
                with self.lock:
                    self.process = None

    def cancel(self) -> None:
        with self.lock:
            active = self.state.get("state") in _ACTIVE_JOB_STATES
            pending = bool(self.pending_operations)
            if not active and not pending and self.process is None:
                return
            self._cancel_requested.set()
            process = self.process
            for operation in self.pending_operations:
                operation["cancelled"] = True
            self.pending_operations = []
            if active:
                self.state["state"] = "cancelling"
                for item in self.state.get("items", []):
                    if item.get("state") not in ("complete", "failed"):
                        item.update({
                            "state": "cancelling",
                            "phase": "stopping at the next safe point",
                            "progress": None,
                            "eta_seconds": None,
                        })
        self._append("Stopping nkscan at the next safe point.")
        if process is not None and not self.request_stop(process):
            self._append("nkscan had already stopped before the cancel request arrived.")

    def request_stop(self, process: subprocess.Popen) -> bool:
        """Ask nkscan to stop at its next safe point, and end it if it never
        started. False when it had already stopped."""
        if not _request_nkscan_cancel(process):
            return False
        threading.Thread(
            target=self._end_if_never_started, args=(process,), daemon=True,
            name="nkcolor-nkscan-cancel",
        ).start()
        return True

    def _finish_cancelled(self) -> None:
        with self.lock:
            already_finished = self.state.get("state") == "cancelled"
            self.process = None
            self.state["state"] = "cancelled"
            self.state.pop("error", None)
            for item in self.state.get("items", []):
                if item.get("state") not in ("complete", "failed"):
                    item.update({
                        "state": "cancelled",
                        "phase": "cancelled",
                        "progress": None,
                        "eta_seconds": None,
                    })
        if not already_finished:
            self._append("nkscan stopped safely and released the scanner.")

    def _finish_failed(self, error: Exception) -> None:
        """Mark the job failed, and every item that did not finish with it.

        Items that are complete, failed, or cancelled keep their state. The
        others stop showing progress, so the job does not look as if it still
        runs (2026-11-10: a failed LS-8000 scan left its last frame at
        "scanning", 99.6 %).
        """
        with self.lock:
            self.process = None
            self.state.update({"state": "failed", "error": str(error)})
            for item in self.state.get("items", []):
                if item.get("state") not in ("complete", "failed", "cancelled"):
                    item.update({
                        "state": "failed",
                        "phase": "failed",
                        "progress": None,
                        "eta_seconds": None,
                    })

    def close(self) -> None:
        """Stop active scanner work safely before the server exits."""
        with self.lock:
            process = self.process
        if process is not None and process.poll() is None:
            LOGGER.warning(
                "scanner lifecycle: server stopping while nkscan pid=%s runs; asking it to stop",
                process.pid,
            )
        self.cancel()
        LOGGER.info("scanner lifecycle: waiting for scanner work to end before the server stops")
        self.operation_executor.shutdown(wait=True)
        LOGGER.info("scanner lifecycle: scanner work ended")




__all__ = (
    "ScanJob",
    "ScannerEphemeraReset",
    "ScanService",
    "exact_nikon_warning",
    "prepare_preview_capture_options",
    "rotate_scanner_image",
    "scanner_quarter_turns",
    "write_frame_placement",
)
