"""Local-network Web UI for nkscan and nkcolor."""

from __future__ import annotations

import dataclasses

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import socket
import tempfile
import threading
import weakref
import time
import uuid
from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import numpy as np
import tifffile

from nkcolor.capture import CaptureBundle, to_nikon_exposures
from nkcolor.density_bounds import DENSITY_BOUNDS_METHOD, crop_normalized, shared_relative_density_bounds
from nkcolor.lazy_sources import LazySources
from nkcolor import native_codecs, native_core, native_pixels
from nkcolor.image import rgb16_to_rgb8
from nkcolor.nikon import (
    EditSettings,
    NikonEditSession,
    NikonFrameContext,
)
from nkcolor.nikon import ls5000_black
from nkcolor.nikon.edit import DISK_READS, cap_long_edge, full_base_metadata
from nkcolor.nikon.pipeline import (
    has_complete_nikon_evidence,
    supports_scanner_model,
)
from nkcolor.packed_reader import PackedTiffReader
from nkcolor.packed_tiff import is_packed_tiff, reduce_packed_tiff
from nkcolor import density_curves, test_chart
from nkcolor import banding_frame
from nkcolor.banding import CcdGeometry

from .autocrop import CropRecord, expanded_rotation_geometry, inset_bounds, rotate_bounds
from .file_editor import FileEditSession
from . import lens_correction
from .image_primitives import display_negative, encode_jpeg
from .output_edit import OutputSettings, default_output_renderer, lch_is_identity
from .output_edit.hsl import HSL_COLORS
from .output_edit.quick_tones import QUICK_TONE_NAMES
from .level import guided_correction, horizontal_correction, vertical_correction
from .models import (
    ApiError,
    AnalysisImageQuery,
    BuilderViewRequest,
    BuilderViewResponse,
    CaptureIdRequest,
    ClientPrecalModelRequest,
    ClientPrecalSourceRequest,
    DebugEventRequest,
    DebugLogResponse,
    EditedThumbnailQuery,
    EmptyRequest,
    EmptyJsonRequest,
    ExportRequest,
    ExportResponse,
    FolderBrowseResponse,
    FolderBrowseQuery,
    FolderCreateRequest,
    FolderOpenRequest,
    FramePlacementRecord,
    GeometryState,
    GeometryResult,
    HistogramPendingResponse,
    HistogramResponse,
    HtmlResponseMetadata,
    ImageEditRecord,
    LevelRequest,
    LevelResponse,
    LibraryDeleteResponse,
    LibrarySelectionResponse,
    LibraryThumbnailQuery,
    OkResponse,
    PixelProbeRequest,
    PixelProbeResponse,
    PngResponseMetadata,
    PrecalPresetItem,
    PrecalPresetListResponse,
    ProjectOpenResponse,
    ProjectItemApiRecord,
    RenderRequest,
    RootQuery,
    SavePrecalPresetRequest,
    SaveScanPresetRequest,
    ScanPresetItem,
    ScanPresetListResponse,
    ScannerCancelResponse,
    ScannerCapabilitiesRequest,
    ScannerCapabilitiesResponse,
    ScannerEjectResponse,
    ScannerPreviewResponse,
    ScannerStatusResponse,
    ScannerStatusQuery,
    ScannerStripThumbnailQuery,
    RollPrecalibrationRecord,
    ScanJobState,
    ScanSettings,
    SharedStateEnvelope,
    SharedStateFileRecord,
    SharedStateUpdateEnvelope,
    StatusResponse,
    StaticAssetQuery,
    StaticResponseMetadata,
    TextResponseMetadata,
    JpegResponseMetadata,
    ClientPrecalSourceBinaryMetadata,
    ClientPrecalModelBinaryMetadata,
    WorkQueueState,
)
from .presets import PresetStore, ScanPresetStore
from .project import Project, ProjectItem, file_sha256
from .render import (
    CmsKey,
    DeeKey,
    DragKey,
    EncodeKey,
    FringeKey,
    GeometryKey,
    InversionKey,
    OutputKey,
    PrecalibrationKey,
    SourceKey,
    StageCache,
    after_cms,
)
from .runtime_logging import default_log_path
from . import perf_trace
from .status_logging import log_status
from .routes import (
    HttpRequest,
    HttpResponse,
    HttpStatusResponse,
    RouteDispatcher,
    authorize_request,
    read_json_body,
    request_error_status as _request_error_status,
    write_http_response,
)
from .scanner import DirectNkscan, NkscanCli, frame_table_base_density, log_running_nkscan
from .services.editor_service import EditorService, context_key
from .services.banding_record_service import BandingRecordService
from .services.chart_mark_service import ChartMarkService
from .services.grey_pick_service import GreyPickService
from .services.roll_analysis_service import RollAnalysisService
from .services.roll_negative_service import RollNegativeService
from .services.export_service import ExportCancelledError, ExportService, write_export_image
from .models.scan import DEFAULT_SCAN_QUARTER_TURNS
from .nikon_evidence import nikon_monochrome, nikon_note, slide_note
from nkcolor.nikon.slides import capture_slide
from .services.project_service import ProjectService, StaleProjectError
from .services.scan_service import (
    ScanJob,
    ScannerEphemeraReset,
    ScanService,
    exact_nikon_warning,
    nikon_evidence,
    prepare_preview_capture_options,
    rotate_scanner_image,
    scanner_quarter_turns,
    write_frame_placement,
)
from .services.scan_naming import (
    ScanNameConflict,
    existing_conflicts,
    naming_response,
    requested_paths,
)
from .services.shared_state_service import SharedStateService
from .services.thumbnail_service import ThumbnailService
from .edit_repository import (
    ROLL_PRECALIBRATION_KEY,
    SETTINGS_KEY,
    EditRepository,
    image_edit_key,
)
from .json_migration import migrate_json
from .state_store import AtomicJsonStore
from .stage_slot import StageSlotGroup
from .prepared_image import PreparedImageStore, render_build
from .work_queue import PriorityWorkQueue, WorkContext, WorkPriority, worker_limits


SHARED_STATE_SCHEMA = 12
FRAME_PLACEMENT_FILE = "nkcolor-frame-placement.json"

CONTROL_MODULES = (
    "histogram",
    "pre-calibration",
    "crop-rotate",
    "quick-tones",
    "curves",
    "color-balance",
    "lch",
    "basic-adjustments",
    "color-grading",
    "output",
)
QUICK_ACTIONS = ("rotate-ccw", "rotate-cw", "auto-black")
DEFAULT_PREFERENCES = {
    "editPreviewPixels": 1800,
    "openZoom": "buffer",
    # The Edit histogram: shown or hidden in Preferences, and its height
    # scale (user direction, 2026-11-18)
    "showHistogram": True,
    "histogramScale": "log",
    "hotkeys": {},
    "modules": [
        "histogram",
        "pre-calibration",
        "crop-rotate",
        "quick-tones",
        "curves",
        "color-balance",
        "lch",
        "output",
    ],
    "quickActions": list(QUICK_ACTIONS),
    # Edit settings that every newly scanned image starts with. The two
    # LS-5000 black settings change only LS-8000 scans (2026-11-10).
    "defaults": {
        "highlightRecovery": False,
        "bandingCorrection": True,
        "ls5000BlackClip": False,
        "ls5000ChannelMix": False,
    },
    # Pre-calibration is experimental and off by default: the release is
    # "nikonscan but headless" (user direction, 2026-11-09). Off, no
    # pre-calibration code runs and images render with Nikon's inversion only.
    "experimental": {"precalibration": False},
}

#: Render settings that belong to pre-calibration. With pre-calibration off
#: they are dropped from every render request and saved edit.
PRECALIBRATION_KEYS = ("curves", "density_curves", "matrix", "density_bounds", "shadow_rolloff")
#: Pre-calibration settings shared by the roll, saved in the shared edit.
#: "density_curves" is the curves in density above film base (2026-11-18);
#: a render changes them to 0 to 1 over its own density bounds.
SHARED_EDIT_KEYS = ("curves", "density_curves", "matrix", "shadow_rolloff")
DEFAULT_ROLL_PRECALIBRATION = {
    "curves": {
        "red": [[0.0, 0.0], [1.0, 1.0]],
        "green": [[0.0, 0.0], [1.0, 1.0]],
        "blue": [[0.0, 0.0], [1.0, 1.0]],
    },
    "matrix": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
    "shadow_rolloff": False,
}
#: The density axis an image gets when pre-calibration is off. Nothing reads
#: it: with no pre-calibration curves or matrix the axis has no effect. It is
#: saved under its own method name, so it is never taken for a measured axis.
NIKON_ONLY_DENSITY_BOUNDS = ((0.0, 1.0), (0.0, 1.0), (0.0, 1.0))
NIKON_ONLY_DENSITY_METHOD = "nikon-only-no-precalibration"
#: Internal: a pre-calibration call while it is off (the routes answer 404).
PRECALIBRATION_OFF = "not found"


def nikon_only_payload(payload: Mapping[str, object]) -> Dict[str, object]:
    """``payload`` without its pre-calibration settings."""
    return {key: value for key, value in payload.items() if key not in PRECALIBRATION_KEYS}


#: Source revision of a session whose pixels have per-frame banding correction.
BANDING_REVISION = f"banding:{banding_frame.FORMAT}"

#: Minimum full-resolution pixel count before initial fast preview defers a
#: cold optical dust mask build to the background (medium-format 645 and larger).
OPTICAL_DUST_DEFER_MIN_PIXELS = 12_000_000

def _make_empty_transparent_png() -> bytes:
    """Build a valid 1x1 transparent RGBA PNG."""
    import struct
    import zlib

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00\x00", 9)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


#: Valid 1x1 transparent RGBA PNG returned when no dust mask pixels exist.
_EMPTY_TRANSPARENT_PNG = _make_empty_transparent_png()


def _apply_scan_defaults(edit: Dict[str, object], saved: Mapping[str, object]) -> None:
    """Fill a newly scanned image's edit from the Defaults preferences.

    A setting the edit already has stays, so a scan keeps what the user chose
    for its preview. (User request, 2026-11-02: the default reaches every
    image scanned.)
    """
    preferences = saved.get("preferences")
    defaults = preferences.get("defaults") if isinstance(preferences, Mapping) else None
    defaults = defaults if isinstance(defaults, Mapping) else {}
    edit.setdefault("highlight_recovery", defaults.get("highlightRecovery") is True)
    edit.setdefault("fringe_correction", defaults.get("lensCorrection") is True)
    geometry = edit.get("geometry")
    if not isinstance(geometry, dict):
        geometry = {}
        edit["geometry"] = geometry
    geometry.setdefault("autocrop", defaults.get("autocrop") is not False)
    try:
        buffer_px = float(defaults.get("autocropBuffer", 0) or 0)
    except (TypeError, ValueError):
        buffer_px = 0.0
    geometry.setdefault("autocrop_buffer", max(0.0, min(1000.0, buffer_px)))
    scanner = saved.get("scanner")
    if isinstance(scanner, Mapping) and (
        scanner.get("scanOpticalDust") is True
        or scanner.get("optical_dust_detect") is True
        or scanner.get("irDustRemoval") == "optical_ml"
        or scanner.get("ir_dust_removal") == "optical_ml"
    ):
        edit.setdefault("optical_dust_detect", True)
        edit.setdefault("optical_dust_model", "ml")
    # On unless the user turned the default off; a single-line scan has
    # nothing to correct and the server skips it (2026-11-03).
    edit.setdefault("banding_correction", _default_banding(saved))
    edit.setdefault("ls5000_black", _default_ls5000_black(saved))


def _default_banding(saved: Mapping[str, object]) -> bool:
    """The Defaults preference for banding correction: on unless turned off."""
    preferences = saved.get("preferences") if isinstance(saved, Mapping) else None
    defaults = preferences.get("defaults") if isinstance(preferences, Mapping) else None
    return not (isinstance(defaults, Mapping) and defaults.get("bandingCorrection") is False)


def _default_ls5000_black(saved: Mapping[str, object]) -> Dict[str, bool]:
    """The Defaults preference for the LS-5000 black setting: off unless turned on.

    An image with no saved choice takes it (user request, 2026-11-10: "put it
    in prefs as a defaultable setting"). It changes only LS-8000 scans.
    """
    preferences = saved.get("preferences") if isinstance(saved, Mapping) else None
    defaults = preferences.get("defaults") if isinstance(preferences, Mapping) else None
    defaults = defaults if isinstance(defaults, Mapping) else {}
    return {
        "clip": defaults.get("ls5000BlackClip") is True,
        "channel_mix": defaults.get("ls5000ChannelMix") is True,
    }


def _resolve_ls5000_black(payload: Dict[str, object], saved: Mapping[str, object]) -> None:
    """Put the image's LS-5000 black mode in a render payload built from saved state.

    An image with no saved choice takes the Defaults preference, as in the
    Edit tab. Only an active mode stays in the payload, so the cache keys of
    the other images stay the same.
    """
    value = payload["ls5000_black"] if "ls5000_black" in payload else _default_ls5000_black(saved)
    mode = ls5000_black.mode_from_mapping(value)
    if mode == ls5000_black.OFF:
        payload.pop("ls5000_black", None)
    else:
        payload["ls5000_black"] = mode


def _bounded_int(value, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(low, min(high, parsed))


DEFAULT_SCANNER_STATE = {
    "device": "",
    "scanFolder": "",
    "film": "negative",
    "format": "",
    "dpi": "4000",
    "previewDpi": "500",
    "samples": "1",
    "superfine": False,
    "irDustRemoval": "during_scan",
    "dustQuality": "normal",
    "opticalCaptureIr": False,
    "whiteBalance": "default",
    "lockAe": False,
    "meter": True,
    "nikonMeter": True,
    "focusMode": "default",
    "focusX": "0.5",
    "focusY": "0.5",
    "focusPosition": "0",
    "forceAutofocus": False,
    "exposureR": "",
    "exposureG": "",
    "exposureB": "",
    "lockPipeline": True,
    "ejectAfterScan": False,
}

def read_frame_placement(capture: Path) -> Optional[FramePlacementRecord]:
    try:
        capture = Path(capture)
        if capture.is_file():
            data = PackedTiffReader.open(capture).read_member(
                "nikon-metadata/" + FRAME_PLACEMENT_FILE
            )
            payload = json.loads(data)
        else:
            payload = json.loads((capture / FRAME_PLACEMENT_FILE).read_text(encoding="utf-8"))
        return FramePlacementRecord.from_mapping(payload)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def read_frame_adjustment(capture: Path) -> Optional[int]:
    placement = read_frame_placement(capture)
    return None if placement is None else placement.adjustment


def read_frame_rotation(capture: Path) -> Optional[int]:
    placement = read_frame_placement(capture)
    return None if placement is None else placement.quarter_turns


#: Serializes every write of a scan frame's orientation (see set_frame_orientation).
_ORIENTATION_LOCK = threading.RLock()

STATIC = Path(__file__).with_name("static")
LOGGER = logging.getLogger("nkcolor.webui")


def encode_png(rgb8: np.ndarray, compression: int = 3) -> bytes:
    """An 8-bit RGB PNG with filter type 0 on every row and one IDAT chunk.

    The native library writes it (``native_codecs.encode_png_simple``); its
    Python reference is ``nkcolor.codecs_reference.encode_png_simple``.
    """
    return native_codecs.encode_png_simple(rgb8, compression)


#: A request slower than this is logged with its path and time.
SLOW_REQUEST_MS = 500.0


def log_slow_request(
    method: str, path: str, started: float, status, replied: Optional[float] = None,
) -> Optional[str]:
    """Log one request whose server work took longer than ``SLOW_REQUEST_MS``.

    Routine requests write nothing. A slow one names its path, so a log from
    the user's computer shows which step is slow (2026-11-01: the test chart
    window was slow on Windows and fast on the Mac). The time runs from the
    request to the start of the reply (``replied``); sending the reply is
    the network's time, not the server's. Over the Windows machine's Wi-Fi
    the 60 KB shared state poll took longer than the limit to send, and every
    poll was logged (user report, 2026-11-08: "log is spamming /api/ui-state
    stage:"done"").
    """
    now = time.perf_counter()
    end = now if replied is None else replied
    elapsed = (end - started) * 1000.0
    if elapsed < SLOW_REQUEST_MS:
        return None
    return log_status(
        LOGGER, "NKCOLOR_SLOW_REQUEST", "done", method=method, path=path,
        status=status, elapsed_ms=round(elapsed, 1), send_ms=round((now - end) * 1000.0, 1),
    )


def server_timing_header(metadata: Dict[str, object]) -> str:
    timings = metadata.get("timings_ms", {})
    if isinstance(timings, dict) and timings:
        return ", ".join(
            f"{re.sub(r'[^a-zA-Z0-9_-]', '_', str(name))};dur={float(value):.1f}"
            for name, value in timings.items()
        )
    return f"render;dur={float(metadata.get('render_ms', 0.0)):.1f}"


_JSON_SCALARS = (str, bool, int, float, type(None))


def _clone_json(value):
    """Deep-copy a plain JSON structure without JSON encode/decode overhead."""
    kind = type(value)
    if kind in _JSON_SCALARS:
        return value
    if kind is dict or isinstance(value, Mapping):
        return {str(key): _clone_json(item) for key, item in value.items()}
    if kind is list or kind is tuple:
        return [_clone_json(item) for item in value]
    return json.loads(json.dumps(value))


def _json_equal(left, right) -> bool:
    """Compare JSON values across dicts/MappingProxyTypes and lists/tuples."""
    if left is right:
        return True
    if type(left) is type(right):
        return left == right
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        if len(left) != len(right):
            return False
        for key, value in left.items():
            if key not in right or not _json_equal(value, right[key]):
                return False
        return True
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(
            _json_equal(a, b) for a, b in zip(left, right)
        )
    return left == right


def merge_shared_changes(current, base, submitted):
    """Apply only values that a client changed since its last server copy."""
    if _json_equal(submitted, base):
        return _clone_json(current)
    if (
        isinstance(current, Mapping)
        and isinstance(base, Mapping)
        and isinstance(submitted, Mapping)
    ):
        result = {}
        for key, value in current.items():
            if key not in submitted:
                if key in base and _json_equal(value, base[key]):
                    continue
                result[key] = _clone_json(value)
            elif key not in base:
                result[key] = _clone_json(submitted[key])
            else:
                result[key] = merge_shared_changes(value, base[key], submitted[key])
        for key, value in submitted.items():
            if key not in current:
                if key not in base or not _json_equal(value, base[key]):
                    result[key] = _clone_json(value)
        return result
    return _clone_json(submitted)


#: Scan frame fields each browser window keeps for itself: its queue check
#: and the scanner job's progress. The same list is ``localKeys`` in
#: ``static/frame-status.js``.
LOCAL_SCAN_FRAME_KEYS = frozenset({"queued", "state", "progress", "eta_seconds", "activeReplacementStarted"})


def sanitize_shared_state(value):
    """Keep shared settings and image state. Leave browser layout local."""
    if not isinstance(value, Mapping):
        return {}
    schema = int(value.get("schema", 0) or 0)
    result = {
        key: _clone_json(value[key])
        for key in (
            "schema",
            "edit",
            "pre_calibration",
            "frame_edits",
            "scanner",
            "scan_frames",
            "preferences",
        )
        if key in value
    }
    frames = result.get("scan_frames")
    if isinstance(frames, list):
        result["scan_frames"] = [
            {key: item[key] for key in item if key not in LOCAL_SCAN_FRAME_KEYS}
            for item in frames
            if isinstance(item, dict)
        ]
    scanner = result.get("scanner")
    scanner = scanner if isinstance(scanner, dict) else {}
    if "dustQuality" not in scanner and "openiceQuality" in scanner:
        scanner["dustQuality"] = scanner["openiceQuality"]
    if "irDustRemoval" not in scanner:
        driver = str(scanner.get("dustDriver", "")).lower()
        if not any(key in scanner for key in ("dustDriver", "clean", "infrared")):
            scanner["irDustRemoval"] = "during_scan"
        elif driver in ("nkscan", "openice") or bool(scanner.get("clean", False)):
            scanner["irDustRemoval"] = "during_scan"
        elif bool(scanner.get("infrared", False)):
            scanner["irDustRemoval"] = "after_scan"
        else:
            scanner["irDustRemoval"] = "none"
    scanner.pop("clean", None)
    scanner.pop("previewClean", None)
    scanner.pop("dustDriver", None)
    scanner.pop("previewDust", None)
    scanner.pop("infrared", None)
    for key in (
        "openiceKind",
        "openiceQuality",
        "openiceCalibration",
        "openiceCrosstalk",
        "openiceRref",
        "openiceIrRefRaw",
        "openiceRepairMap",
    ):
        scanner.pop(key, None)
    result["scanner"] = {**DEFAULT_SCANNER_STATE, **scanner}
    preferences = result.get("preferences")
    preferences = preferences if isinstance(preferences, dict) else {}
    preview_pixels = _bounded_int(preferences.get("editPreviewPixels"), 1800, 600, 2400)
    modules = preferences.get("modules", DEFAULT_PREFERENCES["modules"])
    modules = list(dict.fromkeys(item for item in modules if item in CONTROL_MODULES)) if isinstance(modules, list) else list(DEFAULT_PREFERENCES["modules"])
    if schema < 12 and "quick-tones" not in modules:
        # Show the new Tone section once in a saved module list (2026-11-10).
        # The user can hide it again in Preferences.
        modules.insert(modules.index("curves") if "curves" in modules else len(modules), "quick-tones")
    quick_actions = preferences.get("quickActions", DEFAULT_PREFERENCES["quickActions"])
    quick_actions = list(dict.fromkeys(item for item in quick_actions if item in QUICK_ACTIONS)) if isinstance(quick_actions, list) else list(DEFAULT_PREFERENCES["quickActions"])
    open_zoom = preferences.get("openZoom")
    hotkeys = preferences.get("hotkeys")
    hotkeys = hotkeys if isinstance(hotkeys, dict) else {}
    defaults = preferences.get("defaults")
    defaults = defaults if isinstance(defaults, dict) else {}
    experimental = preferences.get("experimental")
    experimental = experimental if isinstance(experimental, dict) else {}
    # Keep every preference the browser saves. A dropped field made each save
    # answer differ from what the browser sent, so the browser applied the
    # answer over its own newer edits and reset these two preferences.
    # (User report, 2026-10-30: edits dropped on changing images.)
    result["preferences"] = {
        "editPreviewPixels": preview_pixels,
        "openZoom": open_zoom if open_zoom in ("buffer", "fit") else "buffer",
        "showHistogram": preferences.get("showHistogram") is not False,
        "histogramScale": "linear" if preferences.get("histogramScale") == "linear" else "log",
        "hotkeys": {
            key[:64]: value[:64]
            for key, value in list(hotkeys.items())[:200]
            if isinstance(key, str) and isinstance(value, str)
        },
        "modules": modules,
        "quickActions": quick_actions,
        "defaults": {
            "highlightRecovery": defaults.get("highlightRecovery") is True,
            "bandingCorrection": defaults.get("bandingCorrection") is not False,
            "ls5000BlackClip": defaults.get("ls5000BlackClip") is True,
            "ls5000ChannelMix": defaults.get("ls5000ChannelMix") is True,
        },
        "experimental": {"precalibration": experimental.get("precalibration") is True},
    }
    # Steps whose Python reference the user selects. Only a step whose Rust
    # code is not exact can be selected (user direction, 2026-11-11).
    python_reference = preferences.get("pythonReference")
    if isinstance(python_reference, list):
        selectable = native_core.selectable_steps()
        chosen = sorted({name for name in python_reference if isinstance(name, str) and name in selectable})
        if chosen:
            result["preferences"]["pythonReference"] = chosen
    if schema < 6:
        result["scanner"].update({
            "film": "negative",
            "whiteBalance": "default",
            "irDustRemoval": "during_scan",
            "meter": True,
            "nikonMeter": True,
            "focusMode": "default",
            "lockPipeline": True,
            "ejectAfterScan": False,
        })
    edit = result.get("edit")
    if isinstance(edit, dict) and isinstance(edit.get("geometry"), dict):
        if schema < 7 and edit["geometry"].get("quarter_turns") == 1:
            edit["geometry"]["quarter_turns"] = 3
        edit["geometry"].pop("debug_crop", None)
    frame_edits = result.get("frame_edits")
    if isinstance(frame_edits, dict):
        for saved_edit in frame_edits.values():
            if isinstance(saved_edit, dict) and isinstance(saved_edit.get("geometry"), dict):
                if schema < 7 and saved_edit["geometry"].get("quarter_turns") == 1:
                    saved_edit["geometry"]["quarter_turns"] = 3
                saved_edit["geometry"].pop("debug_crop", None)
    # Unapplied crop work stays in its own page. A refresh returns to the
    # applied crop (user direction, 2026-12-07: "do not apply unapplied crop
    # work on refresh. it should revert to what it was before"). So
    # `geometry_drafts` is neither shared nor saved.
    result["schema"] = SHARED_STATE_SCHEMA
    return result


#: A Pre-calibration point reads the median of a square of 2 r + 1 editor
#: pixels; one pixel carries grain (grey dropper, 2026-11-23).
PRECAL_POINT_RADIUS = 2

from .render.geometry import (
    apply_geometry,
    displayed_point_to_raw,
    geometry_metadata,
    recovery_raw_bounds,
    rotate_bilinear_python as _rotate_bilinear_python,
)


def render_export_pixels(
    editor,
    payload: Dict[str, object],
    detected_crop,
    bit_depth: int,
    progress=None,
    profile=None,
) -> np.ndarray:
    """Render one export through the same recovery and crop path as previews."""
    started = time.perf_counter()
    settings = EditSettings.from_mapping(payload)
    if profile is not None:
        profile.add("settings", (time.perf_counter() - started) * 1000.0)
    stage_started = time.perf_counter()
    recovery_bounds = recovery_raw_bounds(
        payload.get("geometry", {}), detected_crop, editor.full_source_shape
    )
    if profile is not None:
        profile.add("recovery_bounds", (time.perf_counter() - stage_started) * 1000.0)
    stage_started = time.perf_counter()
    if settings.highlight_recovery and hasattr(editor, "render_full_base_with_scale"):
        base, highlight_scale, metadata = editor.render_full_base_with_scale(
            settings,
            progress=progress,
        )
    else:
        highlight_scale = None
        base, metadata = editor.render_full_base(
            settings,
            recovery_bounds=recovery_bounds,
            progress=progress,
        )
    if profile is not None:
        profile.add("base_render", (time.perf_counter() - stage_started) * 1000.0)
        profile.merge("base_", metadata.get("timings_ms", {}))
    if payload.get(lens_correction.TOKEN):
        stage_started = time.perf_counter()
        base = lens_correction.apply_to(editor, base, payload)
        if profile is not None:
            profile.add("fringe_correction", (time.perf_counter() - stage_started) * 1000.0)
    stage_started = time.perf_counter()
    output_settings = OutputSettings.from_edit(payload)
    renderer = default_output_renderer()
    if settings.highlight_recovery:
        if profile is not None:
            profile.add("output_prepare", (time.perf_counter() - stage_started) * 1000.0)
        stage_started = time.perf_counter()
        renderer.apply_hdr_tiled(
            base,
            highlight_scale,
            output_settings,
            knee=payload.get("highlight_recovery_knee", 0.90),
            recovery_bounds=recovery_bounds,
            tile_rows=128,
        )
    else:
        prepared = renderer.prepare(output_settings)
        if profile is not None:
            profile.add("output_prepare", (time.perf_counter() - stage_started) * 1000.0)
        stage_started = time.perf_counter()
        # LCH-only edits have no prepared tables but still change the pixels.
        if prepared is not None or not lch_is_identity(output_settings):
            for row in range(0, base.shape[0], 128):
                base[row : row + 128] = renderer.apply(
                    base[row : row + 128], output_settings, prepared=prepared
                )
    if profile is not None:
        profile.add("output_apply", (time.perf_counter() - stage_started) * 1000.0)
    output = base
    geometry = dict(payload.get("geometry", {}))
    geometry["debug_crop"] = False
    stage_started = time.perf_counter()
    output, _geometry = apply_geometry(
        output, geometry, detected_crop, editor.full_source_shape
    )
    if profile is not None:
        profile.add("geometry", (time.perf_counter() - stage_started) * 1000.0)
    stage_started = time.perf_counter()
    if bit_depth == 8:
        output = rgb16_to_rgb8(output)
    else:
        output = np.ascontiguousarray(output, dtype=np.uint16)
    if profile is not None:
        profile.add("bit_depth", (time.perf_counter() - stage_started) * 1000.0)
    return output


def render_output_preview(
    base: np.ndarray,
    payload: Dict[str, object],
    *,
    highlight_scale: Optional[np.ndarray] = None,
    recovery_bounds=None,
) -> tuple[np.ndarray, Dict[str, object]]:
    """Apply the saved output edits to a post-CMS image; return 8-bit pixels.

    The output-edit stage runs here, after nkcolor. When highlight recovery is
    on, ``highlight_scale`` carries display-space headroom (> 1.0) through
    output edits so one single ratio-preserving shoulder runs at the end.
    """
    settings = EditSettings.from_mapping(payload)
    if settings.highlight_recovery:
        image, metadata = default_output_renderer().render_8bit_hdr(
            base,
            highlight_scale,
            OutputSettings.from_edit(payload),
            knee=payload.get("highlight_recovery_knee", 0.90),
            recovery_bounds=recovery_bounds,
            to_8bit=rgb16_to_rgb8,
        )
    else:
        image, metadata = default_output_renderer().render_8bit(
            base, OutputSettings.from_edit(payload), to_8bit=rgb16_to_rgb8
        )
    metadata["cms"] = settings.cms
    return image, metadata


def render_preview_with_output(
    editor,
    payload: Dict[str, object],
    *,
    quality: str,
    recovery_bounds=None,
) -> tuple[np.ndarray, Dict[str, object]]:
    """Render one reduced preview through CMS, then apply the output edits."""
    settings = EditSettings.from_mapping(payload)
    if settings.highlight_recovery and hasattr(editor, "render_post_cms_with_scale"):
        base, highlight_scale, metadata = editor.render_post_cms_with_scale(
            settings, quality=quality
        )
        base = lens_correction.apply_to(editor, base, payload)
        rendered = default_output_renderer().apply_hdr(
            base,
            highlight_scale,
            OutputSettings.from_edit(payload),
            knee=payload.get("highlight_recovery_knee", 0.90),
            recovery_bounds=recovery_bounds,
        )
        image = rgb16_to_rgb8(rendered)
    else:
        base, metadata = editor.render_post_cms(
            settings,
            quality=quality,
            recovery_bounds=recovery_bounds,
        )
        base = lens_correction.apply_to(editor, base, payload)
        image = rgb16_to_rgb8(default_output_renderer().apply(base, OutputSettings.from_edit(payload)))
    metadata["shape"] = list(image.shape)
    return image, metadata


#: Server frame setups kept for the browser (about 100 kB each).
CLIENT_MODEL_CACHE_ENTRIES = 64


def banding_prepared_key(key: str) -> str:
    """The prepared-store key of a banding-corrected session's previews."""
    return f"{key}-banding-{banding_frame.FORMAT}"


def _resize_scale_map(
    scale_map: Optional[np.ndarray], target_shape: Tuple[int, int]
) -> Optional[np.ndarray]:
    if scale_map is None or scale_map.shape[:2] == target_shape:
        return scale_map
    th, tw = target_shape
    ry = np.linspace(0, scale_map.shape[0] - 1, th).astype(np.intp)
    rx = np.linspace(0, scale_map.shape[1] - 1, tw).astype(np.intp)
    return np.ascontiguousarray(scale_map[np.ix_(ry, rx)], dtype=np.float32)


def render_edited_thumbnail(
    editor,
    payload: Dict[str, object],
    detected_crop,
    quality: str = "thumbnail",
    *,
    preview_cache: Optional["EditorPreviewCache"] = None,
) -> bytes:
    """Render one saved edit at thumbnail resolution, reusing a hot base if available."""
    rec_bounds = recovery_raw_bounds(
        payload.get("geometry", {}), detected_crop, editor.full_source_shape
    )
    image = None
    if preview_cache is not None and isinstance(preview_cache, EditorPreviewCache):
        hot = preview_cache.peek_hot_base(payload, min_pixels=480)
        if hot is not None:
            hot_base, hot_scale, _hot_meta = hot
            small_base = cap_long_edge(hot_base, 480)
            small_scale = _resize_scale_map(hot_scale, small_base.shape[:2])
            if EditSettings.from_mapping(payload).highlight_recovery:
                image, _metadata = render_output_preview(
                    small_base,
                    payload,
                    highlight_scale=small_scale,
                    recovery_bounds=rec_bounds,
                )
            else:
                image, _metadata = render_output_preview(small_base, payload)
    if image is None:
        image, _metadata = render_preview_with_output(
            editor,
            payload,
            quality=quality,
            recovery_bounds=rec_bounds,
        )
    image, _geometry = apply_geometry(
        image, payload.get("geometry", {}), detected_crop, editor.full_source_shape
    )
    return encode_jpeg(image, quality=86)


def _client_model_cache_payload(
    payload: Mapping[str, object], *, unclipped_highlight: bool = False
) -> Dict[str, object]:
    """Keep only inputs that affect Nikon's frame setup and highlight headroom."""
    keys = (
        "curves",
        "matrix",
        "density_bounds",
        "analysis_rect",
        "cms",
        "highlight_recovery",
        "shadow_rolloff",
        "inversion_balance",
        "ls5000_black",
        "infrared_dust",
        "optical_dust_detect",
        "optical_dust_model",
        "dust_strokes",
    )
    slim: Dict[str, object] = {key: payload[key] for key in keys if key in payload}
    if unclipped_highlight:
        slim["unclipped_highlight"] = True
    elif payload.get("highlight_recovery") and isinstance(payload.get("geometry"), Mapping):
        slim["geometry"] = {**dict(payload["geometry"]), "debug_crop": False}
    return slim


@dataclass(frozen=True)
class _CachedStageValue:
    value: object
    nbytes: int


def _stage_value_size(value: object) -> int:
    if isinstance(value, np.ndarray):
        return int(value.nbytes)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return len(value) if not isinstance(value, memoryview) else value.nbytes
    if isinstance(value, (tuple, list)):
        return sum(_stage_value_size(item) for item in value)
    return 0


def _density_bounds_key(editor, crop_bounds, process: str) -> str:
    """What one frame's density bounds depend on, as a short hash.

    The prepared previews are already tied to the scan file. The bounds
    also depend on the crop, the roll conversion (film base, grey line,
    process correction) and the code that measures them (``render_build``).
    """
    conversion = getattr(editor, "roll_conversion", None)
    value = {
        "method": DENSITY_BOUNDS_METHOD,
        "editor": type(editor).__name__,
        "process": process,
        "crop": [round(float(number), 12) for number in crop_bounds],
        "conversion": None if conversion is None else conversion.fingerprint(),
        "build": render_build(),
    }
    packed = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(packed).hexdigest()[:24]


def _source_key(editor, quality: str, max_pixels: Optional[int] = None) -> SourceKey:
    frame = getattr(editor, "frame_context", None)
    identity = (
        str(frame.key)
        if frame is not None
        else str(getattr(editor, "_source_path", id(editor)))
    )
    sources = getattr(editor, "sources", {})
    if isinstance(sources, LazySources) and quality in sources:
        # The key needs only the shape: the saved preview stays unread
        raw_shape = sources.shape(quality)
    else:
        selected = sources.get(quality) if isinstance(sources, Mapping) else None
        raw_shape = (
            selected.shape
            if selected is not None
            else getattr(editor, "full_source_shape", (1, 1, 3))
        )
    shape = tuple(int(value) for value in raw_shape)
    source_revision = str(getattr(editor, "source_revision", "raw"))
    revision = (
        f"{identity}:{shape}"
        if source_revision == "raw"
        else f"{identity}:{source_revision}:{shape}"
    )
    if max_pixels is not None:
        revision = f"{revision}:max={int(max_pixels)}"
    return SourceKey(identity, revision, quality)


def _render_keys(editor, payload, quality: str, apply_output: bool):
    source = _source_key(editor, quality)
    precalibration = PrecalibrationKey.from_payload(source, payload)
    inversion = InversionKey.from_payload(precalibration, payload)
    drag = DragKey.from_payload(inversion, payload)
    dee = DeeKey.from_payload(drag, payload)
    cms = after_cms(CmsKey.from_payload(dee, payload), payload)
    output = OutputKey.from_payload(cms, payload, apply_output=apply_output)
    return source, precalibration, cms, output


class RenderCache:
    def __init__(self, editor: NikonEditSession, detected_crop):
        self.editor = editor
        self.detected_crop = detected_crop
        self.cache = StageCache(128 * 1024 * 1024)

    def get(self, payload: Dict[str, object]):
        quality = str(payload.get("quality", "editor"))
        _source, _precalibration, _base, output = _render_keys(
            self.editor, payload, quality, True
        )
        geometry_key = GeometryKey.from_payload(output, payload)
        key = EncodeKey.from_options(
            geometry_key,
            format="png",
            options={
                "compression": 4,
                "client_geometry": bool(payload.get("client_geometry")),
            },
        )

        def build():
            recovery_bounds = recovery_raw_bounds(
                payload.get("geometry", {}),
                self.detected_crop,
                self.editor.full_source_shape,
            )
            image, metadata = render_preview_with_output(
                self.editor,
                payload,
                quality=quality,
                recovery_bounds=recovery_bounds,
            )
            if payload.get("client_geometry"):
                geometry = geometry_metadata(
                    payload.get("geometry", {}),
                    self.detected_crop,
                    self.editor.full_source_shape,
                )
            else:
                image, geometry = apply_geometry(
                    image,
                    payload.get("geometry", {}),
                    self.detected_crop,
                    self.editor.full_source_shape,
                )
            metadata.update(geometry)
            result = (encode_png(image, 4), metadata)
            return _CachedStageValue(result, _stage_value_size(result))

        return self.cache.get_or_create(key, build).value


class EditorPreviewCache:
    """Cache a responsive exact-color preview without full-resolution work."""

    def __init__(
        self,
        editor: NikonEditSession,
        detected_crop=(0.0, 0.0, 1.0, 1.0),
        full_base_cache: Optional["FullBaseCache"] = None,
    ):
        self.editor = editor
        self.detected_crop = detected_crop
        self.full_base_cache = full_base_cache
        self.values = StageCache(32 * 1024 * 1024)
        self.inversions = StageCache(80 * 1024 * 1024)
        self.highlight_scales = StageCache(64 * 1024 * 1024)
        self.drag_results = StageCache(80 * 1024 * 1024)
        self.dee_results = StageCache(80 * 1024 * 1024)
        self.cms_results = StageCache(80 * 1024 * 1024)
        self.fringe_results = StageCache(80 * 1024 * 1024)

    def peek_hot_base(self, payload: Dict[str, object], *, min_pixels: int = 0):
        """Return an already-cached post-CMS base of at least ``min_pixels`` without rendering."""
        requested = _bounded_int(payload.get("edit_preview_pixels"), 1800, 600, 2400)
        candidates: List[int] = []
        for size in (requested, 600, 1000, 1800, 2400):
            if size >= min_pixels and size not in candidates:
                candidates.append(size)
        for px in candidates:
            settings_payload, inv_key, _drag, _dee, base_key, _key = self.cache_keys(
                {**payload, "edit_preview_pixels": px}, apply_output=False
            )
            entry = (
                self.fringe_results.get(base_key)
                if isinstance(base_key, FringeKey)
                else self.cms_results.get(base_key)
            )
            if entry is None:
                continue
            base, base_metadata = entry.value
            if settings_payload.get("highlight_recovery"):
                scale_entry = self.highlight_scales.get(inv_key)
                if scale_entry is None:
                    continue
                scale_map = scale_entry.value
            else:
                scale_map = None
            return base, scale_map, base_metadata
        if self.full_base_cache is not None:
            return self.full_base_cache.peek_base(payload)
        return None

    def cache_keys(self, payload: Dict[str, object], apply_output: bool):
        settings = EditSettings.from_mapping(payload)
        output_settings = OutputSettings.from_edit(payload)
        preview_pixels = _bounded_int(payload.get("edit_preview_pixels"), 1800, 600, 2400)
        settings_payload = {
            "curves": {
                name: [list(point) for point in settings.curves[index]]
                for index, name in enumerate(("red", "green", "blue"))
            },
            "matrix": settings.matrix.tolist(),
            "density_bounds": None
            if settings.density_bounds is None
            else settings.density_bounds.tolist(),
            "output": {
                "curves": {
                    name: [list(point) for point in output_settings.tone_curves[index]]
                    for index, name in enumerate(("master", "red", "green", "blue"))
                },
                "curve_gamma": dict(
                    zip(("master", "red", "green", "blue"), output_settings.curve_gamma)
                ),
                "brightness": output_settings.brightness,
                "contrast": output_settings.contrast,
                "balance": output_settings.color_balance.tolist(),
                "temperature": output_settings.temperature,
                "luminance": output_settings.luminance,
                "saturation": output_settings.saturation,
                "vibrance": output_settings.vibrance,
                "hue": output_settings.hue,
                "lch": {
                    **{
                        name: [list(point) for point in output_settings.lch_curves[index]]
                        for index, name in enumerate(("lightness", "chroma", "hue"))
                    },
                    "hue_offset": output_settings.hue_offset,
                },
                "grading": {
                    name: output_settings.grading[index].tolist()
                    for index, name in enumerate(("shadows", "midtones", "highlights"))
                },
            },
            "cms": settings.cms,
            "highlight_recovery": settings.highlight_recovery,
            "enhancement": settings.enhancement.to_mapping(),
            "infrared_dust": settings.infrared_dust,
            "optical_dust_detect": settings.optical_dust_detect,
            "optical_dust_model": settings.optical_dust_model,
            "dust_strokes": [
                {
                    "points": [list(point) for point in stroke["points"]],
                    "size": stroke["size"],
                    "erase": stroke["erase"],
                    **({"raw": True} if stroke.get("raw") else {}),
                    **({"polarity": "dark"} if stroke.get("polarity") == "dark" else {}),
                }
                for stroke in settings.dust_strokes
            ],
            "quality": "editor",
            "edit_preview_pixels": preview_pixels,
        }
        if settings.analysis_rect is not None:
            settings_payload["analysis_rect"] = list(settings.analysis_rect)
        if settings.shadow_rolloff:
            settings_payload["shadow_rolloff"] = True
        if settings.highlight_recovery:
            if "highlight_recovery_knee" in payload:
                settings_payload["highlight_recovery_knee"] = payload["highlight_recovery_knee"]
            if isinstance(payload.get("geometry"), Mapping):
                # Highlight recovery samples inside the active crop; include
                # geometry (without debug_crop, which does not change recovery
                # bounds) so InversionKey invalidates when the crop or angle moves
                # without forcing a rebuild just for opening Crop & Rotate.
                settings_payload["geometry"] = {
                    **dict(payload["geometry"]),
                    "debug_crop": False,
                }
        if settings.inversion_balance is not None:
            # Only a manual inversion balance adds the key, as with HSL below.
            red_shift, blue_shift = settings.inversion_balance
            settings_payload["inversion_balance"] = {
                "nikon": False,
                "red": -red_shift,
                "blue": blue_shift,
            }
        if settings.ls5000_black != ls5000_black.OFF:
            # Only an active LS-5000 black setting adds the key, as above.
            settings_payload["ls5000_black"] = settings.ls5000_black
        if payload.get(lens_correction.TOKEN):
            # Only a ready colour fringe measurement adds the key, as above.
            settings_payload[lens_correction.TOKEN] = str(payload[lens_correction.TOKEN])
        if output_settings.hsl.any():
            # Only set HSL values add the key, so older payloads stay the same.
            settings_payload["output"]["hsl"] = {
                name: output_settings.hsl[index].tolist()
                for index, name in enumerate(HSL_COLORS)
            }
        if any(output_settings.quick_tones):
            # Only set quick tone sliders add the key, as with HSL above.
            settings_payload["output"]["quick_tones"] = dict(
                zip(QUICK_TONE_NAMES, output_settings.quick_tones)
            )
        source = _source_key(self.editor, "editor", max_pixels=preview_pixels)
        precalibration = PrecalibrationKey.from_payload(source, settings_payload)
        inversion_key = InversionKey.from_payload(precalibration, settings_payload)
        drag_key = DragKey.from_payload(inversion_key, settings_payload)
        dee_key = DeeKey.from_payload(drag_key, settings_payload)
        # The picture before the output edits: CMS, then the colour fringe
        # correction when it is on.
        base_key = after_cms(CmsKey.from_payload(dee_key, settings_payload), settings_payload)
        output = OutputKey.from_payload(
            base_key, settings_payload, apply_output=apply_output
        )
        geometry = GeometryKey.from_payload(output, {})
        key = EncodeKey.from_options(geometry, format="jpeg", options={"quality": 90})
        return settings_payload, inversion_key, drag_key, dee_key, base_key, key

    def prime(
        self,
        payload: Dict[str, object],
        apply_output: bool,
        image: bytes,
        metadata: Dict[str, object],
    ) -> None:
        _settings_payload, _inversion_key, _drag_key, _dee_key, _cms_key, key = self.cache_keys(
            payload, apply_output
        )
        result = (bytes(image), dict(metadata))
        self.values.put(
            key,
            _CachedStageValue(result, _stage_value_size(result)),
        )

    def has(self, payload: Dict[str, object], apply_output: bool) -> bool:
        _settings_payload, _inversion_key, _drag_key, _dee_key, _cms_key, key = self.cache_keys(
            payload, apply_output
        )
        return self.values.get(key) is not None

    def get(self, payload: Dict[str, object], apply_output: bool):
        settings_payload, inversion_key, drag_key, dee_key, base_key, key = self.cache_keys(
            payload, apply_output
        )
        cms_key = base_key.cms if isinstance(base_key, FringeKey) else base_key
        settings = EditSettings.from_mapping(settings_payload)

        def build_inversion():
            preview_pixels = int(settings_payload.get("edit_preview_pixels", 1800))
            if settings.highlight_recovery and hasattr(
                self.editor, "render_preview_inversion_with_scale"
            ):
                base, scale_map, base_metadata = self.editor.render_preview_inversion_with_scale(
                    settings, quality="editor", max_pixels=preview_pixels
                )
            else:
                scale_map = None
                base, base_metadata = self.editor.render_preview_inversion(
                    settings,
                    quality="editor",
                    recovery_bounds=recovery_raw_bounds(
                        payload.get("geometry", {}),
                        self.detected_crop,
                        self.editor.full_source_shape,
                    ),
                    max_pixels=preview_pixels,
                )
            if scale_map is not None:
                self.highlight_scales.put(
                    inversion_key,
                    _CachedStageValue(scale_map, int(scale_map.nbytes)),
                )
            result = (base, base_metadata)
            return _CachedStageValue(result, _stage_value_size(result))

        def build_drag():
            image, metadata = self.inversions.get_or_create(
                inversion_key, build_inversion
            ).value
            started = time.perf_counter()
            image = self.editor.apply_drag_stage(image, settings)
            metadata = dict(metadata)
            elapsed = (time.perf_counter() - started) * 1000.0
            metadata["drag"] = list(settings.enhancement.drag_names())
            metadata["drag_ms"] = elapsed
            metadata["render_ms"] += elapsed
            result = (image, metadata)
            return _CachedStageValue(result, _stage_value_size(result))

        def build_dee():
            image, metadata = self.drag_results.get_or_create(
                drag_key, build_drag
            ).value
            started = time.perf_counter()
            image = self.editor.apply_dee_stage(image, settings)
            metadata = dict(metadata)
            elapsed = (time.perf_counter() - started) * 1000.0
            metadata["dee"] = settings.enhancement.dee.enabled
            metadata["dee_ms"] = elapsed
            metadata["render_ms"] += elapsed
            result = (image, metadata)
            return _CachedStageValue(result, _stage_value_size(result))

        def build_cms():
            image, metadata = self.dee_results.get_or_create(
                dee_key, build_dee
            ).value
            started = time.perf_counter()
            image = self.editor.apply_cms_stage(image, settings)
            metadata = dict(metadata)
            elapsed = (time.perf_counter() - started) * 1000.0
            # A capture without Nikon CMS renders with CMS off (2026-11-17)
            metadata["cms"] = settings.cms and bool(
                getattr(self.editor, "cms_supported", False)
            )
            metadata["render_ms"] += elapsed
            result = (image, metadata)
            return _CachedStageValue(result, _stage_value_size(result))

        def build_fringe():
            image, metadata = self.cms_results.get_or_create(cms_key, build_cms).value
            started = time.perf_counter()
            image = lens_correction.apply_to(self.editor, image, settings_payload)
            metadata = dict(metadata)
            elapsed = (time.perf_counter() - started) * 1000.0
            metadata["fringe_ms"] = elapsed
            metadata["render_ms"] += elapsed
            result = (image, metadata)
            return _CachedStageValue(result, _stage_value_size(result))

        def build_output():
            target_cache = (
                self.fringe_results if isinstance(base_key, FringeKey) else self.cms_results
            )
            if target_cache.get(base_key) is None:
                preview_pixels = int(settings_payload.get("edit_preview_pixels", 1800))
                hot = self.peek_hot_base(settings_payload, min_pixels=preview_pixels + 1)
                if hot is not None:
                    hot_base, hot_scale, hot_meta = hot
                    reused = cap_long_edge(hot_base, preview_pixels)
                    reused_scale = _resize_scale_map(hot_scale, reused.shape[:2])
                    reused_meta = {**hot_meta, "shape": list(reused.shape), "render_ms": 0.0}
                    target_cache.put(
                        base_key,
                        _CachedStageValue(
                            (reused, reused_meta),
                            _stage_value_size((reused, reused_meta)),
                        ),
                    )
                    if reused_scale is not None:
                        self.highlight_scales.put(
                            inversion_key,
                            _CachedStageValue(reused_scale, int(reused_scale.nbytes)),
                        )
            if isinstance(base_key, FringeKey):
                base, base_metadata = self.fringe_results.get_or_create(base_key, build_fringe).value
            else:
                base, base_metadata = self.cms_results.get_or_create(cms_key, build_cms).value
            scale_entry = (
                self.highlight_scales.get(inversion_key)
                if settings.highlight_recovery
                else None
            )
            if (
                settings.highlight_recovery
                and scale_entry is None
                and hasattr(self.editor, "render_preview_inversion_with_scale")
            ):
                build_inversion()
                scale_entry = self.highlight_scales.get(inversion_key)
            scale_map = None if scale_entry is None else scale_entry.value
            rec_bounds = (
                recovery_raw_bounds(
                    payload.get("geometry", {}),
                    self.detected_crop,
                    self.editor.full_source_shape,
                )
                if settings.highlight_recovery
                else None
            )
            if apply_output:
                if settings.highlight_recovery:
                    image, metadata = render_output_preview(
                        base,
                        settings_payload,
                        highlight_scale=scale_map,
                        recovery_bounds=rec_bounds,
                    )
                else:
                    image, metadata = render_output_preview(base, settings_payload)
                metadata["render_ms"] += base_metadata["render_ms"]
                metadata["final_exposures"] = base_metadata["final_exposures"]
            else:
                if settings.highlight_recovery and scale_map is not None:
                    base_out = default_output_renderer().apply_hdr(
                        base,
                        scale_map,
                        OutputSettings.from_mapping({}),
                        knee=settings_payload.get("highlight_recovery_knee", 0.90),
                        recovery_bounds=rec_bounds,
                    )
                    image = rgb16_to_rgb8(base_out)
                else:
                    image = rgb16_to_rgb8(base)
                metadata = dict(base_metadata)
            result = (encode_jpeg(image), metadata)
            return _CachedStageValue(result, _stage_value_size(result))

        return self.values.get_or_create(key, build_output).value


#: A Raw negative load slower than this logs each step's time
RAW_NEGATIVE_SLOW_MS = 1000.0


class RawPreviewCache:
    """Cache a direct 8-bit view of the unprocessed scanner pixels.

    The JPEG is also saved in ``cache_folder``, named by the scan file's
    size, time and the preview size, so the next open of the frame reads it
    (2026-11-21: the Windows server took 55.8 s for one, waiting for a
    worker; the work itself is 0.4 s on a 60 MP scan).
    """

    def __init__(
        self,
        editor: NikonEditSession,
        source_path: Optional[Path] = None,
        cache_folder: Optional[Path] = None,
    ):
        self.editor = editor
        self.source_path = None if source_path is None else Path(source_path)
        self.cache_folder = None if cache_folder is None else Path(cache_folder)
        self.cache = StageCache(32 * 1024 * 1024)

    def _saved_path(self) -> Optional[Path]:
        if self.cache_folder is None or self.source_path is None:
            return None
        try:
            stat = self.source_path.stat()
        except OSError:
            return None
        height, width = self._editor_shape()[:2]
        return self.cache_folder / f"raw-negative-{stat.st_size}-{stat.st_mtime_ns}-{width}x{height}.jpg"

    def _editor_shape(self) -> Tuple[int, ...]:
        """The editor source's shape, without reading its pixels."""
        shape = getattr(self.editor, "editor_shape", None)
        known = shape() if callable(shape) else None
        if known is not None:
            return tuple(known)
        sources = self.editor.sources
        if isinstance(sources, LazySources):
            return tuple(sources.shape("editor"))
        return tuple(np.asarray(sources["editor"]).shape)

    def get(self) -> bytes:
        started = time.perf_counter()
        steps: Dict[str, float] = {}
        key = _source_key(self.editor, "editor")
        steps["key_ms"] = (time.perf_counter() - started) * 1000.0

        def build():
            mark = time.perf_counter()
            saved = self._saved_path()
            steps["saved_path_ms"] = (time.perf_counter() - mark) * 1000.0
            if saved is not None:
                try:
                    value = saved.read_bytes()
                    steps["saved_read"] = 1.0
                    return _CachedStageValue(value, len(value))
                except OSError:
                    pass
            value = self._encode(steps)
            if saved is not None:
                try:
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    for old in saved.parent.glob("raw-negative-*.jpg"):
                        old.unlink(missing_ok=True)
                    temporary = saved.with_name(f".{saved.name}.{uuid.uuid4().hex}.tmp")
                    temporary.write_bytes(value)
                    os.replace(temporary, saved)
                except OSError as error:
                    LOGGER.warning("raw negative not saved: %s", error)
            return _CachedStageValue(value, len(value))

        value = self.cache.get_or_create(key, build).value
        total = (time.perf_counter() - started) * 1000.0
        if total >= RAW_NEGATIVE_SLOW_MS:
            # 2026-11-23: 40-48 s first loads on the Windows server, 0.09 s
            # on the Mac with a full-size scan. Each step's time, to find it
            LOGGER.info("NKCOLOR_RAW_NEGATIVE %s", json.dumps(
                {"total_ms": round(total, 1), **{k: round(v, 1) for k, v in steps.items()}},
                sort_keys=True))
        return value

    def _encode(self, steps: Optional[Dict[str, float]] = None) -> bytes:
        steps = {} if steps is None else steps
        mark = time.perf_counter()
        target_height, target_width = self._editor_shape()[:2]
        steps["editor_shape_ms"] = (time.perf_counter() - mark) * 1000.0
        kept = getattr(self.editor, "raw_preview", None)
        kept = kept() if callable(kept) else None
        if kept is not None:
            # The frame's full read kept the stored scan at this size: no
            # second read of the scan file
            steps["kept"] = 1.0
            source = kept
        elif self.source_path is not None:
            steps["kept"] = 0.0
            mark = time.perf_counter()
            # One straight read into memory, with the other scan readers.
            # The area reduction on the mapped file read its pages from many
            # threads at once: 40-48 s on the Windows server (2026-11-23),
            # where the full-detail read of the same file takes 3-6 s.
            with DISK_READS:
                try:
                    mapped = tifffile.memmap(self.source_path, mode="r")
                    raw = np.array(mapped[..., :3], order="C")
                    del mapped
                    steps["memmap"] = 1.0
                except (OSError, ValueError):
                    raw = np.asarray(tifffile.imread(self.source_path))[..., :3]
                    steps["memmap"] = 0.0
            steps["read_ms"] = (time.perf_counter() - mark) * 1000.0
            if raw.dtype != np.uint16:
                maximum = np.iinfo(raw.dtype).max
                raw = np.rint(
                    raw.astype(np.float64) * 65535.0 / maximum
                ).astype(np.uint16)
            mark = time.perf_counter()
            if raw.shape[:2] != (target_height, target_width):
                raw = native_codecs.resize_area(raw, (target_width, target_height))
            steps["resize_ms"] = (time.perf_counter() - mark) * 1000.0
            source = raw
        else:
            mark = time.perf_counter()
            source = self.editor.sources["editor"]
            steps["editor_source_ms"] = (time.perf_counter() - mark) * 1000.0
        mark = time.perf_counter()
        shown = rgb16_to_rgb8(source)
        value = encode_jpeg(shown)
        steps["encode_ms"] = (time.perf_counter() - mark) * 1000.0
        return value


# Full detail travels over a home network, where size costs little. Quality 95
# with full colour detail (4:4:4) keeps block artefacts and colour smear out of
# the picture that the browser's output edits then stretch (user, 2026-11-11:
# "bandwidth is mostly free ... let's up the detail on the jpg").
FULL_DETAIL_JPEG_QUALITY = 95


def encode_full_detail_jpeg(rgb8: np.ndarray) -> bytes:
    # The standard Huffman tables: a third faster than optimized ones for a
    # tenth more bytes
    return native_codecs.encode_jpeg(rgb8, FULL_DETAIL_JPEG_QUALITY, "444")


class FullBaseCache:
    """Full detail base image, kept per stage boundary.

    Stages: inversion (pre-calibration, highlight recovery) -> Digital GEM,
    ROC and DEE -> Nikon CMS. Each boundary keeps one finished result, so a
    CMS change re-runs only CMS, and a GEM, ROC or DEE change starts from the
    kept inversion. Output edits run later, in `CropPreviewCache`.
    """

    def __init__(self, editor: NikonEditSession, detected_crop, progress=None):
        self.editor = editor
        self.detected_crop = detected_crop
        self.progress = progress
        self.stages = StageSlotGroup("inversion", "enhancement", "cms", "fringe")
        self._highlight_scales: Dict[object, np.ndarray] = {}
        self._jpegs: Dict[object, bytes] = {}

    def _encode_jpeg(self, base_key: object, image: np.ndarray) -> bytes:
        cached = self._jpegs.get(base_key)
        if cached is not None:
            return cached
        encoded = encode_full_detail_jpeg(rgb16_to_rgb8(image))
        self._jpegs.clear()
        self._jpegs[base_key] = encoded
        return encoded

    def peek_base(self, payload: Dict[str, object]):
        """Return an already-built full-detail post-CMS base without rendering."""
        inversion_key, _dee_key, cms_key = self._keys(payload)
        base_key = after_cms(cms_key, payload)
        if isinstance(base_key, FringeKey):
            if not self.stages["fringe"].has(base_key):
                return None
            image, metadata = self.stages["fringe"].get(base_key)
        else:
            if not self.stages["cms"].has(cms_key):
                return None
            image, metadata = self.stages["cms"].get(cms_key)
        if EditSettings.from_mapping(payload).highlight_recovery:
            scale_map = self._highlight_scales.get(inversion_key)
            if scale_map is None:
                return None
        else:
            scale_map = None
        return image, scale_map, metadata

    def _keys(self, payload: Dict[str, object]):
        source = _source_key(self.editor, "full")
        precalibration = PrecalibrationKey.from_payload(source, payload)
        inversion = InversionKey.from_payload(precalibration, payload)
        drag = DragKey.from_payload(inversion, payload)
        dee = DeeKey.from_payload(drag, payload)
        return inversion, dee, CmsKey.from_payload(dee, payload)

    def get(self, payload: Dict[str, object], *, encode_jpeg: bool = True):
        """The full-size picture before the output edits: CMS, then the
        colour fringe correction when the payload carries a measurement."""
        base_key = after_cms(self._keys(payload)[2], payload)
        if not isinstance(base_key, FringeKey):
            image, metadata = self._cms(payload)
        else:
            self.stages.activate()

            def build_fringe():
                image, metadata = self._cms(payload)
                started = time.perf_counter()
                image = lens_correction.apply_to(self.editor, image, payload)
                metadata = dict(metadata)
                elapsed = (time.perf_counter() - started) * 1000.0
                metadata["render_ms"] = metadata.get("render_ms", 0.0) + elapsed
                metadata["timings_ms"] = {**metadata.get("timings_ms", {}), "fringe_correction": elapsed}
                return image, metadata

            image, metadata = self.stages["fringe"].get_or_create(base_key, build_fringe)
        jpeg = self._encode_jpeg(base_key, image) if encode_jpeg else b""
        return image, jpeg, metadata

    def _staged(self) -> bool:
        return all(
            callable(getattr(self.editor, name, None))
            for name in ("render_full_inversion", "apply_full_enhancements", "apply_full_cms")
        )

    def _cms(self, payload: Dict[str, object]):
        inversion_key, enhancement_key, cms_key = self._keys(payload)
        settings = EditSettings.from_mapping(payload)
        self.stages.activate()

        def build_inversion():
            try:
                if settings.highlight_recovery and hasattr(
                    self.editor, "render_full_inversion_with_scale"
                ):
                    image, scale_map, metadata = (
                        self.editor.render_full_inversion_with_scale(
                            settings,
                            progress=self.progress,
                        )
                    )
                    self._highlight_scales.clear()
                    self._highlight_scales[inversion_key] = scale_map
                else:
                    image, metadata = self.editor.render_full_inversion(
                        settings,
                        recovery_bounds=recovery_raw_bounds(
                            payload.get("geometry", {}),
                            self.detected_crop,
                            self.editor.full_source_shape,
                        ),
                        progress=self.progress,
                    )
            finally:
                self.editor.release_full_source()
            return image, metadata

        def build_enhancement():
            image, metadata = self.stages["inversion"].get_or_create(
                inversion_key, build_inversion
            )
            image, timings = self.editor.apply_full_enhancements(
                image, settings, progress=self.progress
            )
            return image, metadata, timings

        def build_cms():
            started = time.perf_counter()
            image, metadata, enhancement_timings = self.stages["enhancement"].get_or_create(
                enhancement_key, build_enhancement
            )
            image, cms_timings, cms_workers = self.editor.apply_full_cms(
                image, settings, progress=self.progress
            )
            metadata = full_base_metadata(
                metadata,
                settings,
                enhancement_timings,
                cms_timings,
                cms_workers,
                render_ms=(time.perf_counter() - started) * 1000.0,
            )
            return image, metadata

        def build_whole():
            try:
                image, metadata = self.editor.render_full_base(
                    settings,
                    recovery_bounds=recovery_raw_bounds(
                        payload.get("geometry", {}),
                        self.detected_crop,
                        self.editor.full_source_shape,
                    ),
                    progress=self.progress,
                )
            finally:
                self.editor.release_full_source()
            return image, metadata

        if self.stages["cms"].has(cms_key):
            return self.stages["cms"].get(cms_key)
        try:
            result = self.stages["cms"].get_or_create(
                cms_key, build_cms if self._staged() else build_whole
            )
        except Exception:
            if self.progress:
                self.progress("failed", None)
            raise
        if self.progress:
            self.progress("complete", 1.0)
        return result


class CropPreviewCache:
    def __init__(self, editor: NikonEditSession, base_cache: FullBaseCache):
        self.editor = editor
        self.base_cache = base_cache
        self.values = StageCache(64 * 1024 * 1024)

    def get(self, payload: Dict[str, object]):
        _source, _precalibration, _base, output = _render_keys(
            self.editor, payload, "full", True
        )
        geometry = GeometryKey.from_payload(output, {})
        key = EncodeKey.from_options(
            geometry, format="jpeg",
            options={"quality": FULL_DETAIL_JPEG_QUALITY, "chroma": "444"},
        )

        def build():
            base, _base_jpeg, base_metadata = self.base_cache.get(payload, encode_jpeg=False)
            settings = EditSettings.from_mapping(payload)
            if settings.highlight_recovery:
                inv_key = self.base_cache._keys(payload)[0]
                scale_map = self.base_cache._highlight_scales.get(inv_key)
                rec_bounds = recovery_raw_bounds(
                    payload.get("geometry", {}),
                    self.base_cache.detected_crop,
                    self.editor.full_source_shape,
                )
                image, metadata = render_output_preview(
                    base,
                    payload,
                    highlight_scale=scale_map,
                    recovery_bounds=rec_bounds,
                )
            else:
                image, metadata = render_output_preview(base, payload)
            output_ms = metadata["render_ms"]
            metadata["render_ms"] += base_metadata["render_ms"]
            metadata["final_exposures"] = base_metadata["final_exposures"]
            metadata["timings_ms"] = dict(base_metadata.get("timings_ms", {}))
            metadata["timings_ms"]["output_edits"] = output_ms
            result = (encode_full_detail_jpeg(image), metadata)
            return _CachedStageValue(result, _stage_value_size(result))

        return self.values.get_or_create(key, build).value



def _scan_read_multi_line(bundle) -> bool:
    """Whether a capture's stored scan was read with more than one CCD row.

    nkscan's CCD record says so. Captures from before that record (nkscan
    0.17, scanned up to 2026-10-31) carry no record, but the removed
    scan-time banding correction left its evidence (``evidence/banding.json``)
    on each scan it corrected, and it ran only on multi-line scans: 500T
    Canon Beach roll 2, frames 008-014, kept a 36-line pattern of 0.13-0.34%
    in red that the Edit correction never reached (user report, 2026-11-06).
    A Super Fine scan reads one row.
    """
    hashes = bundle.manifest.get("sha256", {})
    record = next((name for name in hashes if str(name).endswith("nkscan-ccd.txt")), None)
    if record is not None:
        try:
            return CcdGeometry.parse(bundle.path(record).read_text()).ccd_rows >= 2
        except (OSError, ValueError):
            return False
    if "evidence/banding.json" not in hashes:
        return False
    try:
        command = json.loads(bundle.path("evidence/command.json").read_text())
    except (OSError, ValueError, KeyError):
        return True
    return "--superfine" not in command

class State:
    @property
    def server_id(self) -> str:
        service = getattr(self, "shared_state_service", None)
        if service is None:
            return str(self.__dict__.get("_legacy_server_id", ""))
        return service.server_id

    @server_id.setter
    def server_id(self, value: str) -> None:
        self.__dict__["_legacy_server_id"] = str(value)

    @property
    def ui_state(self) -> Dict[str, object]:
        service = getattr(self, "shared_state_service", None)
        if service is None:
            return self.__dict__.setdefault("_legacy_ui_state", {})
        return service.snapshot().to_mapping()["state"]

    @ui_state.setter
    def ui_state(self, value: Dict[str, object]) -> None:
        service = getattr(self, "shared_state_service", None)
        if service is None:
            self.__dict__["_legacy_ui_state"] = value
        else:
            service.replace(
                value,
                author=service.snapshot().author,
                sanitize=False,
            )

    @property
    def ui_revision(self) -> int:
        service = getattr(self, "shared_state_service", None)
        if service is None:
            return int(self.__dict__.get("_legacy_ui_revision", 0))
        return service.snapshot().revision

    @ui_revision.setter
    def ui_revision(self, value: int) -> None:
        if getattr(self, "shared_state_service", None) is not None:
            raise AttributeError("ui_revision is owned by SharedStateService")
        self.__dict__["_legacy_ui_revision"] = int(value)

    @property
    def ui_author(self) -> str:
        service = getattr(self, "shared_state_service", None)
        if service is None:
            return str(self.__dict__.get("_legacy_ui_author", ""))
        return service.snapshot().author

    @ui_author.setter
    def ui_author(self, value: str) -> None:
        if getattr(self, "shared_state_service", None) is not None:
            raise AttributeError("ui_author is owned by SharedStateService")
        self.__dict__["_legacy_ui_author"] = str(value)

    def _active_editor_value(self, name: str):
        service = getattr(self, "editor_service", None)
        if service is None:
            return self.__dict__.get(f"_legacy_{name}")
        active = service.active_snapshot()
        if active is None:
            return None
        return active.context.get(name)

    def active_context_snapshot(self):
        """Return ``(capture_id, context)`` atomically for the active capture."""
        service = getattr(self, "editor_service", None)
        if service is not None:
            active = service.active_snapshot()
            if active is None:
                return None, None
            return active.capture_id, active.context
        with self.capture_lock:
            capture_id = self.active_capture_id
            context = {
                "editor": self.editor,
                "autocrop": self.autocrop,
                "render_cache": self.render_cache,
                "editor_preview_cache": self.editor_preview_cache,
                "full_base_cache": self.full_base_cache,
                "crop_preview_cache": self.crop_preview_cache,
                "raw_preview_cache": self.raw_preview_cache,
                "histogram_cache": self.histogram_cache,
            }
            if capture_id is None and all(value is None for value in context.values()):
                return None, None
            return capture_id, context

    def resolve_capture_context(self, capture_id: Optional[str] = None):
        """Return ``(capture_id, context)`` for one capture without changing
        the global active selection.

        When ``capture_id`` is omitted or empty, fall back to the active
        capture for legacy single-session callers.
        """
        if capture_id is None or not str(capture_id).strip():
            return self.active_context_snapshot()
        target = str(capture_id)
        service = getattr(self, "editor_service", None)
        if service is None:
            active_id, context = self.active_context_snapshot()
            if active_id == target:
                return active_id, context
            return target, None
        context = self._prepare_capture_context(target)
        return target, context

    def _set_legacy_editor_value(self, name: str, value) -> None:
        if getattr(self, "editor_service", None) is not None:
            raise AttributeError(f"{name} is owned by EditorService")
        self.__dict__[f"_legacy_{name}"] = value

    @property
    def editor(self):
        return self._active_editor_value("editor")

    @editor.setter
    def editor(self, value) -> None:
        self._set_legacy_editor_value("editor", value)

    @property
    def autocrop(self):
        return self._active_editor_value("autocrop")

    @autocrop.setter
    def autocrop(self, value) -> None:
        self._set_legacy_editor_value("autocrop", value)

    @property
    def render_cache(self):
        return self._active_editor_value("render_cache")

    @render_cache.setter
    def render_cache(self, value) -> None:
        self._set_legacy_editor_value("render_cache", value)

    @property
    def editor_preview_cache(self):
        return self._active_editor_value("editor_preview_cache")

    @editor_preview_cache.setter
    def editor_preview_cache(self, value) -> None:
        self._set_legacy_editor_value("editor_preview_cache", value)

    @property
    def full_base_cache(self):
        return self._active_editor_value("full_base_cache")

    @full_base_cache.setter
    def full_base_cache(self, value) -> None:
        self._set_legacy_editor_value("full_base_cache", value)

    @property
    def crop_preview_cache(self):
        return self._active_editor_value("crop_preview_cache")

    @crop_preview_cache.setter
    def crop_preview_cache(self, value) -> None:
        self._set_legacy_editor_value("crop_preview_cache", value)

    @property
    def raw_preview_cache(self):
        return self._active_editor_value("raw_preview_cache")

    @raw_preview_cache.setter
    def raw_preview_cache(self, value) -> None:
        self._set_legacy_editor_value("raw_preview_cache", value)

    @property
    def histogram_cache(self):
        return self._active_editor_value("histogram_cache")

    @histogram_cache.setter
    def histogram_cache(self, value) -> None:
        self._set_legacy_editor_value("histogram_cache", value)

    @property
    def capture_lock(self):
        service = getattr(self, "project_service", None)
        if service is None:
            return self.__dict__.get("_legacy_capture_lock")
        return service.migration_lock

    @capture_lock.setter
    def capture_lock(self, value) -> None:
        # Some focused tests build a partial State without running __init__.
        self.__dict__["_legacy_capture_lock"] = value

    @property
    def captures(self):
        service = getattr(self, "project_service", None)
        if service is None:
            return self.__dict__.setdefault("_legacy_captures", OrderedDict())
        return service.migration_records

    @captures.setter
    def captures(self, value) -> None:
        service = getattr(self, "project_service", None)
        if service is None:
            self.__dict__["_legacy_captures"] = value
        else:
            service.replace_records(value)

    @property
    def project(self) -> Optional[Project]:
        service = getattr(self, "project_service", None)
        if service is None:
            return self.__dict__.get("_legacy_project")
        return service.current_project

    @project.setter
    def project(self, value: Optional[Project]) -> None:
        service = getattr(self, "project_service", None)
        if service is None:
            self.__dict__["_legacy_project"] = value
            return
        if value is None:
            service.replace_project(None, [])
        else:
            service.replace_project(value, [])

    @property
    def project_generation(self) -> int:
        service = getattr(self, "project_service", None)
        if service is None:
            return int(self.__dict__.get("_legacy_project_generation", 0))
        return service.generation

    @project_generation.setter
    def project_generation(self, value: int) -> None:
        self.__dict__["_legacy_project_generation"] = int(value)

    @property
    def active_capture_id(self) -> Optional[str]:
        service = getattr(self, "project_service", None)
        if service is None:
            return self.__dict__.get("_legacy_active_capture_id")
        return service.selected_id

    @property
    def active_selection(self) -> Tuple[Optional[str], int]:
        """Return the active capture id and its selection change count."""
        service = getattr(self, "project_service", None)
        if service is None:
            return self.__dict__.get("_legacy_active_capture_id"), 0
        return service.selection

    @active_capture_id.setter
    def active_capture_id(self, value: Optional[str]) -> None:
        service = getattr(self, "project_service", None)
        if service is None:
            self.__dict__["_legacy_active_capture_id"] = value
        elif value is None:
            service.clear_selection()
        else:
            service.select(str(value))

    def _scanner_value(self, name: str, legacy_default=None):
        service = getattr(self, "scan_service", None)
        if service is None:
            return self.__dict__.get(f"_legacy_{name}", legacy_default)
        return getattr(service, name)

    @property
    def cli(self):
        return self._scanner_value("cli")

    @cli.setter
    def cli(self, value) -> None:
        self.__dict__["_legacy_cli"] = value

    @property
    def direct(self):
        return self._scanner_value("direct")

    @direct.setter
    def direct(self, value) -> None:
        service = getattr(self, "scan_service", None)
        if service is None:
            self.__dict__["_legacy_direct"] = value
        else:
            service.replace_direct(value)

    @property
    def job(self):
        return self._scanner_value("job")

    @job.setter
    def job(self, value) -> None:
        service = getattr(self, "scan_service", None)
        if service is None:
            self.__dict__["_legacy_job"] = value
        else:
            service.replace_job(value)

    @property
    def preview_roots(self):
        return self._scanner_value("migration_preview_roots", set())

    @preview_roots.setter
    def preview_roots(self, value) -> None:
        service = getattr(self, "scan_service", None)
        if service is None:
            self.__dict__["_legacy_migration_preview_roots"] = value
        else:
            roots = service.migration_preview_roots
            roots.clear()
            roots.update(value)

    @property
    def scanner_preview_ids(self):
        return self._scanner_value("migration_preview_ids", {})

    @scanner_preview_ids.setter
    def scanner_preview_ids(self, value) -> None:
        service = getattr(self, "scan_service", None)
        if service is None:
            self.__dict__["_legacy_migration_preview_ids"] = value
        else:
            values = service.migration_preview_ids
            values.clear()
            values.update(value)

    @property
    def scanner_scan_ids(self):
        return self._scanner_value("migration_scan_ids", {})

    @scanner_scan_ids.setter
    def scanner_scan_ids(self, value) -> None:
        service = getattr(self, "scan_service", None)
        if service is None:
            self.__dict__["_legacy_migration_scan_ids"] = value
        else:
            values = service.migration_scan_ids
            values.clear()
            values.update(value)

    @property
    def scanner_media_loaded(self) -> Optional[bool]:
        service = getattr(self, "scan_service", None)
        if service is None:
            return self.__dict__.get("_legacy_scanner_media_loaded")
        return service.media_loaded

    @scanner_media_loaded.setter
    def scanner_media_loaded(self, value: Optional[bool]) -> None:
        service = getattr(self, "scan_service", None)
        if service is None:
            self.__dict__["_legacy_scanner_media_loaded"] = value
        else:
            service.set_media_loaded(value)

    def __init__(
        self,
        capture: Optional[Path],
        nkscan: str,
        library: Path,
        open_library_project: bool = True,
    ):
        server_id = uuid.uuid4().hex
        self.library = Path(library).expanduser().resolve()
        self.library.mkdir(parents=True, exist_ok=True)
        self.project_service = ProjectService(self.library)
        self.state_store = AtomicJsonStore(server_id)
        # Saved edits and settings live in SQLite with their history (user
        # choice, 2026-11-06); the JSON files before it stay as they were
        self.settings_repository = EditRepository(self.library / "settings.sqlite3")
        self._dust_feedback_lock = threading.Lock()
        self.edit_repository: Optional[EditRepository] = None
        self._edit_repository_root: Optional[Path] = None
        self._repository_lock = threading.Lock()
        # Move every saved JSON edit and settings file at once, the first
        # time (user direction, 2026-11-06). Never block the start on it.
        try:
            migrate_json(self.library, self.settings_repository)
        except Exception:
            LOGGER.exception("could not move the saved JSON edits and settings to SQLite")
        self.persisted_scanner_signature: Optional[str] = None
        self.persisted_roll_precal_signature: Optional[str] = None
        self.persisted_image_signatures: Dict[str, str] = {}
        initial_ui_state = self._load_global_state()
        self.shared_state_service = SharedStateService(
            initial_ui_state,
            sanitize_shared_state,
            merge_shared_changes,
            server_id=server_id,
        )
        # The setting that selects the Python reference for a step whose Rust
        # code is not exact (user direction, 2026-11-11)
        native_core.set_python_reference_selector(self.python_reference_steps)
        self.debug_lock = threading.Lock()
        self.debug_path = self.library / "debug.log"
        self.crash_log_path = default_log_path()
        self.debug_lines = deque(maxlen=5000)
        self.debug_stream = None
        self._restart_lock = threading.Lock()
        self._restart_requested = False
        self._http_server = None
        self._client_cml4_asset_cache: Dict[str, tuple[bytes, List[int]]] = {}
        available_workers = max(2, os.cpu_count() or 2)
        default_workers = min(8, available_workers)
        requested_workers = int(os.environ.get("NKCOLOR_WORKERS", str(default_workers)))
        work_workers, background_workers = worker_limits(
            available_workers, requested_workers
        )
        self.work_queue = PriorityWorkQueue(
            workers=work_workers,
            group_limits={"background": background_workers},
            event=self._record_work_event,
        )
        initial_snapshot = self.shared_state_service.snapshot()
        self.thumbnail_service = ThumbnailService(
            limit=2**31 - 1,
            render_slots=background_workers,
        )
        self.editor_service = EditorService()
        # Banding correction switched in the Edit tab and not yet in the saved
        # edit state, by capture id.
        self._banding_overrides: Dict[str, bool] = {}
        # Whether each capture was read multi-line, by (capture id, path).
        self._banding_applicable: Dict[tuple, bool] = {}
        self.banding_records = BandingRecordService(
            self.library / "banding-records",
            is_busy=lambda: (
                getattr(self, "scan_service", None) is not None
                and self.scan_service.is_busy()
            ),
        )
        # The colour fringe correction: one measurement per frame, made in
        # the background (Edit, Lens correction, 2026-11-11).
        self.fringe_service = lens_correction.FringeService(
            self.work_queue, self._fringe_picture, self._fringe_changed
        )
        # Background warm futures for cold full-resolution optical dust masks.
        self._optical_dust_warm_futures: Dict[Tuple[str, str], object] = {}
        self.roll_negative_service = RollNegativeService()
        self.roll_analysis_service = RollAnalysisService()
        self.chart_mark_service = ChartMarkService()
        # The user's picked greys, a Neutralize input (2026-11-23)
        self.grey_pick_service = GreyPickService()
        # The test chart window's one open frame: (path, size, mtime), session
        self._test_chart_session = None
        self._test_chart_lock = threading.Lock()
        # Frames that were open when a scan began to replace them: opened
        # again when the new scan is in (user report, 2026-12-02: after a
        # rescan "raw negative button is NOT working", as no frame was open)
        self._reopen_after_scan: set = set()
        self.export_service = ExportService(
            activity_callback=self.update_render_activity,
            profile_callback=lambda stage, details: log_status(
                LOGGER, "NKCOLOR_EXPORT_PROFILE", stage, **details
            ),
        )
        cli = NkscanCli(nkscan)
        direct = DirectNkscan()
        job = ScanJob(
            cli,
            self.library,
            self.register_capture,
            lambda: self.clear_scanner_ephemera(media_ejected=True),
            self.work_queue,
            frame_orientation=self.frame_orientation,
            banding_records=self.banding_records,
        )
        self.scan_service = ScanService(
            job,
            direct,
            cli,
            display_negative=display_negative,
            encode_jpeg=encode_jpeg,
            on_ephemera_reset=self._apply_scanner_ephemera_reset,
            publish_capture=self.register_capture,
        )
        self.presets = PresetStore(self.library / "presets")
        self.scan_presets = ScanPresetStore(self.library / "scan-presets")
        if open_library_project:
            if not self.reopen_saved_project(background=True):
                self.open_project(self.library, select_first=False, background=True)
        if capture:
            if not is_packed_tiff(capture):
                raise ValueError(f"nkcolor accepts only packed TIFF files: {capture}")
            capture_id = self.register_capture(capture)
            self.open_capture(capture_id)

    def add_debug_event(self, event: str, details=None, source: str = "browser", client_id: str = "") -> None:
        """Record only the small set of browser stages needed for diagnosis."""
        if event not in {"image.open.browser", "image.preview.browser"}:
            return
        fields = dict(details) if isinstance(details, Mapping) else {"detail": details}
        stage = str(fields.pop("stage", "event"))
        fields["event"] = event
        fields["source"] = source
        if client_id:
            fields["client_id"] = client_id[:80]
        line = log_status(LOGGER, "NKCOLOR_BROWSER_STATUS", stage, **fields)
        with self.debug_lock:
            self.debug_lines.append(line)
            if self.debug_stream is not None:
                try:
                    self.debug_stream.write(line + "\n")
                except OSError:
                    self.debug_stream = None

    def _record_work_event(self, event: str, details: Dict[str, object]) -> None:
        """Record queue boundaries for operations that can hold the open screen."""
        if details.get("name") != "Open selected image":
            return
        log_status(LOGGER, "NKCOLOR_IMAGE_OPEN", f"queue-{event.removeprefix('work.')}", **details)

    def debug_log(self) -> Dict[str, object]:
        with self.debug_lock:
            return {
                "path": str(self.debug_path),
                "server_log_path": None if self.crash_log_path is None else str(self.crash_log_path),
                "lines": list(self.debug_lines),
            }

    def clear_debug_log(self) -> Dict[str, object]:
        with self.debug_lock:
            self.debug_lines.clear()
            try:
                if self.debug_stream is not None:
                    self.debug_stream.close()
                self.debug_path.write_text("")
                self.debug_stream = self.debug_path.open("a", encoding="utf-8", buffering=1)
            except OSError:
                self.debug_stream = None
        return self.debug_log()

    def attach_http_server(self, server) -> None:
        """Register the active HTTP server so a remote restart can stop it cleanly."""
        with self._restart_lock:
            self._http_server = server

    @property
    def restart_requested(self) -> bool:
        lock = getattr(self, "_restart_lock", None)
        if lock is None:
            return bool(getattr(self, "_restart_requested", False))
        with lock:
            return bool(self._restart_requested)

    def request_server_restart(self, *, force: bool = False) -> Dict[str, object]:
        """Schedule a clean HTTP shutdown and signal the launcher to restart."""
        job_status = self.job.status() if getattr(self, "job", None) is not None else {}
        job_state = str(job_status.get("state") or "idle").lower()
        active_job = job_state not in ("idle", "complete", "failed", "cancelled", "")
        if active_job and not force:
            return {
                "ok": False,
                "status": 409,
                "error": (
                    f"A scanner job is active ({job_state}). Wait for it to finish "
                    "before restarting the server."
                ),
            }
        with self._restart_lock:
            already_requested = self._restart_requested
            self._restart_requested = True
            server = self._http_server
        if not already_requested and server is not None:
            def _shutdown() -> None:
                LOGGER.info("server restart requested; shutting down HTTP server")
                try:
                    server.shutdown()
                except Exception:
                    LOGGER.exception("failed to shut down HTTP server for restart")

            timer = threading.Timer(0.15, _shutdown)
            timer.daemon = True
            timer.start()
        return {
            "ok": True,
            "restarting": True,
            "exit_code": RESTART_EXIT_CODE,
            "launcher_managed": bool(os.environ.get("NKCOLOR_LAUNCHER_RESTART")),
        }

    def close(self) -> None:
        # A scan can use the work queue to publish its packed TIFF. Keep the
        # queue alive until all active scanner work has completed.
        scan_service = getattr(self, "scan_service", None)
        if scan_service is None:
            self.job.close()
        else:
            scan_service.close()
        self.work_queue.shutdown(wait=not self.restart_requested)
        repository_lock = getattr(self, "_repository_lock", None)
        if repository_lock is not None:
            with repository_lock:
                for repository in (self.edit_repository, self.settings_repository):
                    if repository is not None:
                        repository.close()
                self.edit_repository = None
                self._edit_repository_root = None
        with self.debug_lock:
            if self.debug_stream is not None:
                try:
                    self.debug_stream.close()
                finally:
                    self.debug_stream = None

    def record_request_performance(
        self,
        method: str,
        path: str,
        elapsed_ms: float,
        status: int,
        response_bytes: int,
        request_bytes: int,
    ) -> None:
        """Routine request performance logging is disabled."""
        return None

    @contextmanager
    def scanner_operation(self):
        with self.scan_service.operation():
            yield

    def _has_scanner_ephemera(self) -> bool:
        with self.capture_lock:
            previews = bool(self.scanner_preview_ids)
        frames = bool(self.shared_state_service.snapshot().state.get("scan_frames"))
        return bool(self.direct.frames or previews or frames)

    def scanner_status(self, location: str) -> Dict[str, object]:
        """Read film presence without disturbing an active scanner operation."""
        frames = bool(self.shared_state_service.snapshot().state.get("scan_frames"))
        result = self.scan_service.status(location, external_ephemera=frames)
        if not result.get("busy") and result.get("media_loaded") is False:
            result.update({
                "active_capture_id": self.active_capture_id,
                "editor": self.editor is not None,
            })
            try:
                result["library"] = self.library_items()
            except Exception as error:
                LOGGER.exception("scanner status could not serialize project items")
                result["project_error"] = str(error)
        return result

    @staticmethod
    def _capture_id(path: Path) -> str:
        return hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:16]

    def _packed_cache_root(self, capture: Path) -> Path:
        """Return the persistent packed-file cache for the capture's project."""
        capture = Path(capture).resolve()
        project = self.project
        if project is not None and capture.parent == project.root:
            return project.sidecar / "packed-cache"
        return self.library / "packed-cache"

    def _clear_active_capture_locked(self, capture_id: str) -> None:
        if self.active_capture_id != capture_id:
            return
        self.active_capture_id = None
        self.editor_service.clear_active(capture_id)

    def _discard_preview_files(self, item: Optional[Dict[str, object]]) -> None:
        if not item or not item.get("preview"):
            return
        capture = Path(item["path"]).resolve()
        for root in self.scan_service.discard_preview_roots_for(capture):
            shutil.rmtree(root, ignore_errors=True)

    def register_capture(
        self,
        capture: Path,
        thumbnail: Optional[Path] = None,
        image: Optional[Path] = None,
        frame: Optional[int] = None,
        *,
        preview: bool = False,
        name: Optional[str] = None,
        frame_offset: Optional[int] = None,
        frame_rotation: Optional[int] = None,
        scanner_result: bool = False,
        prepared_editor=None,
    ) -> str:
        capture = Path(capture)
        image = Path(image) if image else capture if capture.is_file() else capture / "scan.tiff"
        scanner_model = None
        manifest = {}
        try:
            if capture.is_file():
                manifest = PackedTiffReader.open(capture).capture_manifest
            else:
                manifest = json.loads((capture / "manifest.json").read_text())
            scanner_model = manifest.get("scanner", {}).get("model")
        except (OSError, ValueError, TypeError):
            pass
        nikon_available, warning = nikon_evidence(manifest)
        note = nikon_note(manifest)
        monochrome = nikon_monochrome(manifest)
        # A slide scan renders with Nikon's slide tables (2026-11-13)
        slide = capture_slide(manifest)
        if slide is not None:
            nikon_available, warning, note = False, None, slide_note(slide)
            monochrome = False
        infrared_available = manifest.get("scan", {}).get("infrared_channel") == 3
        if frame is None and manifest:
            try:
                frame_number = manifest.get("frame", {}).get("number")
                frame = int(frame_number) - 1 if frame_number is not None else None
            except (OSError, ValueError, TypeError):
                frame = None
        if frame_offset is None or frame_rotation is None:
            placement = read_frame_placement(capture)
            if placement is not None:
                if frame_offset is None:
                    frame_offset = placement.adjustment
                if frame_rotation is None:
                    frame_rotation = placement.quarter_turns
        capture_id = self._capture_id(image)
        if (
            scanner_result
            and not preview
            and self.project is not None
            and image.parent.resolve() != self.project.root.resolve()
        ):
            # The user opened a different folder while this scan was running.
            # The scan file is already saved in its original folder on disk; do
            # not pollute the newly opened folder's filmstrip or cache.
            LOGGER.info(
                "scan %s saved to %s while active project is %s; skipping active-project registration",
                image.name,
                image.parent,
                self.project.root,
            )
            return capture_id
        self._forget_capture_state(capture_id)
        obsolete_preview = None
        preview_id = None
        with self.capture_lock:
            if frame is not None:
                preview_id = self.scan_service.pop_preview(frame)
                if preview_id in self.captures and preview_id != capture_id:
                    obsolete_preview = self.captures.pop(preview_id)
                    self.editor_service.remove_context(preview_id)
                    self._clear_active_capture_locked(preview_id)
            metadata = (
                self.library / "capture-cache" / capture_id
                if capture.is_file()
                else capture
            )
            if self.project is not None and image.parent.resolve() == self.project.root:
                metadata = self.project.metadata_for(image)
            self.captures[capture_id] = {
                "id": capture_id,
                "path": capture,
                "metadata": metadata,
                "image": image,
                "name": name or image.name,
                "thumbnail": thumbnail,
                "process": "positive" if slide is not None else "negative",
                "slide": slide,
                "monochrome": monochrome,
                "nikon_available": nikon_available,
                "nikon_note": note,
                "infrared_available": infrared_available,
                "warning": warning,
                "preview": preview,
                "frame": frame,
                "frame_offset": frame_offset,
                "frame_rotation": frame_rotation,
                "thumbnail_version": 0,
                "thumbnail_final": False,
                "cache_error": None,
                "scan_hash": str(
                    manifest.get("sha256", {}).get(
                        manifest.get("scan", {}).get("file", ""), ""
                    )
                ) or None,
            }
            self.editor_service.invalidate_density_bounds()
            if hasattr(self, "thumbnail_service"):
                self.thumbnail_service.clear()
            previous_scan_id = None
            if preview and frame is not None:
                self.scan_service.associate_preview(frame, capture_id)
            elif scanner_result and frame is not None:
                previous_scan_id = self.scan_service.associate_scan(frame, capture_id)
            generation = self.project_generation
        self._discard_preview_files(obsolete_preview)
        if (scanner_result or preview) and frame is not None:
            self._adopt_frame_edit(
                capture_id, frame + 1, (preview_id, previous_scan_id), frame_rotation
            )
        elif scanner_result:
            self._give_scan_defaults(capture_id)
        if prepared_editor is not None:
            try:
                self._prepare_capture_context(
                    capture_id,
                    generation,
                    prepared_editor=prepared_editor,
                    banding=False,
                )
            except Exception:
                LOGGER.exception(
                    "could not reuse prepared scan pixels for %s", capture_id
                )
        if hasattr(self, "work_queue") and image.is_file():
            self.work_queue.submit(
                f"Prepare {name or image.name}",
                WorkPriority.BACKGROUND,
                lambda _context: self._prepare_and_warm_capture_safely(
                    capture_id, generation
                ),
                category="image-cache",
                key=(
                    f"prepare-project:{generation}:{capture_id}"
                ),
                group="background",
            )
        reopen = False
        if scanner_result:
            with self.capture_lock:
                reopen = capture_id in self._reopen_after_scan
                self._reopen_after_scan.discard(capture_id)
        if reopen and hasattr(self, "work_queue"):
            self.work_queue.submit(
                f"Open {name or image.name}",
                WorkPriority.VISIBLE,
                lambda _context: self.open_capture(capture_id),
                category="image",
                key=f"open-after-scan:{generation}:{capture_id}",
            )
        if not preview and hasattr(self, "work_queue") and self.roll_negative_service.base() is None:
            # Only auto-measure on frame added when the roll has no base yet;
            # otherwise keep the existing roll base and avoid wiping/re-preparing
            # every frame on the roll after each scan.
            self._check_roll_base(generation, "frame added")
        return capture_id

    # A scan frame's orientation has one owner: its saved edit in the shared
    # state. Before a scan that edit is ``pending-frame:<n>`` or the frame's
    # preview; after it, the scan's own ``capture:<id>``. Only the server
    # writes it (set_frame_orientation), and every reader takes the value at
    # the moment it needs it. 2026-11-01: a turn made after Scan was pressed
    # was lost, because the scan kept the value from its request, wrote it
    # over the frame's edit, and baked it into the thumbnail.

    def _frame_edit_keys(self, frame_number: int) -> List[str]:
        """Return every saved-edit key that belongs to one scan frame."""
        frame_index = int(frame_number) - 1
        keys = []
        scan_service = getattr(self, "scan_service", None)
        if scan_service is not None:
            for capture_id in (
                scan_service.preview_capture_id(frame_index),
                scan_service.scan_capture_id(frame_index),
            ):
                if capture_id:
                    keys.append(f"capture:{capture_id}")
        keys.append(f"pending-frame:{int(frame_number)}")
        return keys

    def frame_orientation(self, frame_number: int, fallback=None) -> int:
        """Return a scan frame's orientation as it is now."""
        saved = self.shared_state_service.snapshot().to_mapping()["state"]
        frame_edits = saved.get("frame_edits", {})
        if isinstance(frame_edits, dict):
            for key in self._frame_edit_keys(frame_number):
                edit = frame_edits.get(key)
                geometry = edit.get("geometry") if isinstance(edit, dict) else None
                if isinstance(geometry, dict) and geometry.get("quarter_turns") is not None:
                    return scanner_quarter_turns(geometry["quarter_turns"])
        return scanner_quarter_turns(fallback)

    def _write_frame_edits(self, saved: Dict[str, object]) -> None:
        saved["schema"] = SHARED_STATE_SCHEMA
        snapshot = self.shared_state_service.replace(
            saved, author="server", sanitize=False
        )
        if self.project is not None:
            self._persist_ui_state(snapshot.to_mapping()["state"], snapshot.revision)

    def set_frame_orientation(self, frame_number: int, quarter_turns: int) -> int:
        """Turn one scan frame: its pending edit, its preview, its scan and its card.

        A scan in progress reads the value when it lands, so a turn made after
        Scan was pressed reaches the scanned image.
        """
        turns = scanner_quarter_turns(quarter_turns)
        frame_number = int(frame_number)
        with _ORIENTATION_LOCK:
            saved = self.shared_state_service.snapshot().to_mapping()["state"]
            frame_edits = saved.setdefault("frame_edits", {})
            keys = self._frame_edit_keys(frame_number)
            for key in keys:
                edit = json.loads(json.dumps(frame_edits.get(key, {})))
                edit["geometry"] = {**dict(edit.get("geometry", {})), "quarter_turns": turns}
                frame_edits[key] = edit
            for frame in saved.get("scan_frames", []) or []:
                if isinstance(frame, dict) and frame.get("frame") == frame_number:
                    frame["quarterTurns"] = turns
            self._write_frame_edits(saved)
        capture_ids = [key.split(":", 1)[1] for key in keys if key.startswith("capture:")]
        with self.capture_lock:
            for capture_id in capture_ids:
                item = self.captures.get(capture_id)
                if item is not None:
                    item["frame_rotation"] = turns
        return turns

    def _adopt_frame_edit(
        self,
        capture_id: str,
        frame_number: int,
        replaced_ids,
        fallback,
    ) -> int:
        """Give a new capture its frame's saved edit, turned as the frame is now.

        ``replaced_ids`` are the frame's preview and earlier scan that this
        capture replaces, taken before they were let go. The frame's edit is
        the first of those that has one, or its pending edit. An edit the
        capture already has keeps everything but the orientation.
        """
        with _ORIENTATION_LOCK:
            saved = self.shared_state_service.snapshot().to_mapping()["state"]
            frame_edits = saved.setdefault("frame_edits", {})
            sources = [
                f"capture:{replaced}"
                for replaced in replaced_ids
                if replaced and replaced != capture_id
            ]
            sources.append(f"pending-frame:{int(frame_number)}")
            turns = None
            for key in sources:
                geometry = (frame_edits.get(key) or {}).get("geometry") or {}
                if geometry.get("quarter_turns") is not None:
                    turns = scanner_quarter_turns(geometry["quarter_turns"])
                    break
            if turns is None:
                turns = scanner_quarter_turns(fallback)
            target = f"capture:{capture_id}"
            edit = frame_edits.get(target)
            if not isinstance(edit, dict):
                source = next(
                    (frame_edits[key] for key in sources if isinstance(frame_edits.get(key), dict)),
                    {},
                )
                edit = source
            edit = json.loads(json.dumps(edit))
            edit["geometry"] = {**dict(edit.get("geometry", {})), "quarter_turns": turns}
            _apply_scan_defaults(edit, saved)
            frame_edits[target] = edit
            self._write_frame_edits(saved)
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is not None:
                item["frame_rotation"] = turns
        return turns

    def _give_scan_defaults(self, capture_id: str) -> None:
        """Give a scan with no frame the default edit settings."""
        with _ORIENTATION_LOCK:
            saved = self.shared_state_service.snapshot().to_mapping()["state"]
            frame_edits = saved.setdefault("frame_edits", {})
            target = f"capture:{capture_id}"
            edit = dict(frame_edits.get(target) or {})
            _apply_scan_defaults(edit, saved)
            frame_edits[target] = edit
            self._write_frame_edits(saved)

    def _scan_destination(self, requested: str = "") -> Path:
        if requested.strip():
            return Path(requested).expanduser().resolve()
        if self.project is not None:
            return self.project.root
        return Path(tempfile.mkdtemp(prefix="nkcolor-scan-"))

    def _saved_last_project(self) -> Optional[Path]:
        try:
            record = self.settings_repository.get("last-open-project")
        except Exception:
            return None
        if not isinstance(record, Mapping):
            return None
        path = record.get("path")
        if not isinstance(path, str) or not path.strip():
            return None
        return Path(path).expanduser()

    def _save_last_project(self, root: Path) -> None:
        resolved = Path(root).expanduser().resolve()
        if resolved == self.library:
            return
        try:
            self.settings_repository.put(
                "last-open-project",
                {"path": str(resolved)},
                author="server",
            )
        except Exception:
            LOGGER.exception("could not save the last open project folder")

    def reopen_saved_project(self, background: bool = True) -> bool:
        """Reopen the last open folder after a server restart, falling back to scanFolder."""
        candidates = []
        last_open = self._saved_last_project()
        if last_open is not None:
            candidates.append(last_open)
        requested = self.shared_state_service.scanner_folder()
        if isinstance(requested, str) and requested.strip():
            candidates.append(Path(requested).expanduser())
        for root in candidates:
            if not root.is_dir():
                continue
            self.open_project(
                root,
                select_first=False,
                as_scan_folder=False,
                background=background,
            )
            return True
        return False

    def scanner_options(self, value: Dict[str, object]) -> Dict[str, object]:
        """Attach the model read from the selected scanner to an operation."""
        return self.scan_service.scanner_options(value)

    def scan_name_suggestion(self, options: Dict[str, object]) -> Dict[str, object]:
        destination = self._scan_destination(str(options.get("scan_folder", "")))
        return naming_response(destination, dict(options))

    def _scan_replacements(
        self,
        destination: Path,
        options: Mapping[str, object],
        frame_items: List[Dict[str, object]],
    ) -> Dict[int, Dict[str, str]]:
        """Return the scan each frame position may write over.

        A frame replaces its own completed scan only when it asks for that
        same file name. A new scan index names a different picture, so the
        earlier file stays and the scan writes a new one.
        """
        destination = Path(destination).resolve()
        named = any(
            key in options
            for key in ("name_prefix", "name_digits", "name_suffix", "starting_index")
        )
        requested = (
            requested_paths(destination, dict(options), frame_items) if named else ()
        )
        result: Dict[int, Dict[str, str]] = {}
        with self.capture_lock:
            for position, frame_item in enumerate(frame_items):
                capture_id = str(frame_item.get("replace_scan_capture_id", ""))
                existing = self.captures.get(capture_id)
                expected_frame = int(frame_item.get("frame", 0)) - 1
                if (
                    not existing
                    or existing.get("preview")
                    or existing.get("frame") != expected_frame
                    or not self.scan_service.owns_scan(expected_frame, capture_id)
                ):
                    continue
                capture = Path(existing["path"]).resolve()
                image = Path(existing["image"]).resolve()
                if (
                    capture != image
                    or capture.parent != destination
                    or not is_packed_tiff(capture)
                ):
                    continue
                if named and requested[position].resolve() != image:
                    continue
                result[position] = {
                    "capture_id": capture_id,
                    "image": str(image),
                    "capture": str(capture),
                }
        return result

    def scan_name_conflicts(self, options: Dict[str, object]) -> tuple[Path, ...]:
        """Check exact output paths before closing the live scanner session."""
        if not any(key in options for key in ("name_prefix", "name_digits", "name_suffix", "starting_index")):
            return ()
        options = dict(options)
        destination = self._scan_destination(str(options.get("scan_folder", "")))
        frame_items = [dict(item) for item in options.get("frame_items", [])]
        replacements = {
            Path(record["image"])
            for record in self._scan_replacements(
                destination, options, frame_items
            ).values()
        }
        return existing_conflicts(destination, options, frame_items, replacements=replacements)

    def queue_scanner_thumbnails(self, options: Dict[str, object]) -> Dict[str, object]:
        return self.scan_service.queue_thumbnails(options)

    def capture_scanner_preview(self, options: Dict[str, object]) -> tuple[str, tuple]:
        return self.scan_service.capture_preview(options)

    def queue_scanner_preview(self, options: Dict[str, object]):
        return self.scan_service.queue_preview(options)

    def queue_scanner_focus(self, options: Dict[str, object]) -> Dict[str, object]:
        return self.scan_service.queue_focus(options)

    def _apply_scanner_ephemera_reset(
        self, reset: ScannerEphemeraReset
    ) -> None:
        """Remove application records after ScanService detaches scanner state."""
        preview_ids = set(reset.preview_ids)
        with self.capture_lock:
            for capture_id in preview_ids:
                self.captures.pop(capture_id, None)
            if preview_ids:
                if hasattr(self, "thumbnail_service"):
                    self.thumbnail_service.clear()
            if self.active_capture_id in preview_ids:
                self.active_capture_id = None
        if hasattr(self, "editor_service"):
            for capture_id in preview_ids:
                self.editor_service.remove_context(capture_id)
            if preview_ids:
                self.editor_service.invalidate_density_bounds()
        elif self.active_capture_id is None:
            for name in (
                "editor",
                "autocrop",
                "render_cache",
                "editor_preview_cache",
                "full_base_cache",
                "crop_preview_cache",
                "raw_preview_cache",
                "histogram_cache",
            ):
                self.__dict__[f"_legacy_{name}"] = None
        for root in reset.temp_roots:
            shutil.rmtree(root, ignore_errors=True)
        current = self.shared_state_service.snapshot()
        if current.state:
            saved = current.to_mapping()["state"]
            saved["scan_frames"] = []
            updated = self.shared_state_service.replace(
                saved, author="server", sanitize=False
            )
            revision = updated.revision
            saved = updated.to_mapping()["state"]
        else:
            revision = current.revision
            saved = None
        if saved is not None and self.project is not None:
            self._persist_ui_state(saved, revision)

    def clear_scanner_ephemera(self, media_ejected: bool = False) -> None:
        """Remove framing data and temporary preview captures after ejection."""
        self.scan_service.clear_ephemera(media_ejected=media_ejected)

    def remember_scanner_settings(self, value) -> None:
        """Commit the controls sent with a scanner action before state changes."""
        if not isinstance(value, dict):
            return
        self.add_debug_event(
            "server.scanner-settings.received",
            value,
            source="server",
            client_id="scanner-action",
        )
        self.update_shared_ui_state({
            "author": "scanner-action",
            "base_state": {},
            "state": {"schema": SHARED_STATE_SCHEMA, "scanner": value},
        })

    def register_project_item(self, item: ProjectItem) -> str:
        record = self._project_item_record(item)
        return self.project_service.register_record(record)

    @staticmethod
    def _project_item_record(item: ProjectItem) -> Dict[str, object]:
        thumbnail = None
        frame_offset = None
        if item.capture is not None:
            candidate = Path(item.metadata) / "nkcolor" / "thumbnail.jpg"
            if candidate.is_file():
                thumbnail = candidate
            frame_offset = read_frame_adjustment(item.capture)
        return {
            "id": item.id,
            "path": item.capture or item.image,
            "metadata": item.metadata or item.image,
            "image": item.image,
            "name": item.image.name,
            "thumbnail": thumbnail,
            "process": item.process,
            "scan_hash": item.scan_hash,
            # A slide has Nikon's slide tables, not the negative pipeline
            "nikon_available": item.capture is not None and item.warning is None and item.slide is None,
            "slide": item.slide,
            "monochrome": item.monochrome,
            "nikon_note": item.nikon_note,
            "infrared_available": item.infrared_available,
            "super_fine": item.super_fine,
            "warning": item.warning,
            "preview": False,
            "frame": item.frame,
            "frame_offset": frame_offset,
            # The top-level TIFF is the oriented project image. A saved
            # per-image edit restores a later rotation.
            "frame_rotation": None,
            "thumbnail_version": 0,
            "thumbnail_final": False,
            "cache_error": None,
        }

    def _load_global_state(self) -> Dict[str, object]:
        try:
            record = self.settings_repository.get(SETTINGS_KEY)
            if record is None:
                return {}
            loaded = SharedStateFileRecord.from_mapping(record)
            loaded_mapping = loaded.to_mapping()
            raw = loaded_mapping.get("state", loaded_mapping)
            if not raw:
                return {}
            state = sanitize_shared_state(raw)
            # Pre-calibration belongs to one roll folder's SQLite database, not
            # global settings. Ignore any legacy global pre-calibration fields.
            state.pop("edit", None)
            state.pop("pre_calibration", None)
            state.pop("frame_edits", None)
            state.pop("geometry_drafts", None)
            return state
        except (OSError, ValueError, TypeError) as error:
            # Defaults are saved over it later; the record stays in history
            LOGGER.error("saved settings could not be read error=%s", error)
            return {}

    def _project_repository(self, project) -> Optional[EditRepository]:
        """The open project's edit database (``<project cache>/edits.sqlite3``)."""
        if project is None:
            return None
        with self._repository_lock:
            if self._edit_repository_root != project.sidecar:
                if self.edit_repository is not None:
                    self.edit_repository.close()
                self.edit_repository = EditRepository(project.sidecar / "edits.sqlite3")
                self._edit_repository_root = project.sidecar
            return self.edit_repository

    def _prepared_store_for(self, item: Dict[str, object]):
        return PreparedImageStore(Path(item["metadata"]) / "nkcolor"), "cache"

    def python_reference_steps(self) -> tuple:
        """The steps that the Python reference preference selects.

        ``nkcolor.native_core`` uses only the names of steps whose Rust code
        does not match the Python reference bit for bit.
        """
        value = self.shared_state_service.value("preferences", "pythonReference", default=())
        return tuple(str(name) for name in value) if isinstance(value, (list, tuple)) else ()

    def precalibration_enabled(self) -> bool:
        """Whether the experimental pre-calibration preference is on."""
        return self.shared_state_service.value(
            "preferences", "experimental", "precalibration", default=False
        ) is True

    def require_precalibration(self) -> None:
        """Refuse pre-calibration work while the preference is off. Its routes
        answer as unknown routes then (``routes.dispatcher``); this guards
        direct calls."""
        if not self.precalibration_enabled():
            raise LookupError(PRECALIBRATION_OFF)

    def render_payload(self, payload: Mapping[str, object]) -> Dict[str, object]:
        """A render request as the server runs it: with pre-calibration off,
        without its pre-calibration settings."""
        if self.precalibration_enabled():
            return dict(payload)
        return nikon_only_payload(payload)

    def _roll_conversion_for_item(self, item: Mapping[str, object]):
        """Return the roll film base, grey line and this frame's film process
        correction (the roll's film settings with the frame's light) for a
        Nikon negative. None while pre-calibration is off."""
        if item.get("process") != "negative" or not item.get("nikon_available"):
            return None
        if not self.precalibration_enabled():
            return None
        return self._frame_conversion(Path(str(item["path"])))

    def _conversion_fingerprint(self, item: Mapping[str, object]) -> Optional[str]:
        """The fingerprint of one frame's roll conversion, or None."""
        conversion = self._roll_conversion_for_item(item)
        return None if conversion is None else conversion.fingerprint()

    def _frame_conversion(self, path: Path):
        """One frame's roll conversion: the roll's film settings, the frame's
        light and the roll's measured slope factors (2026-11-12)."""
        return self.roll_negative_service.conversion(
            self.roll_analysis_service.frame_light(Path(path)),
            self.roll_analysis_service.slope_factors(),
        )

    def _default_roll_precalibration(self) -> Dict[str, object]:
        return _clone_json(DEFAULT_ROLL_PRECALIBRATION)

    def _extract_roll_precalibration(self, saved: Mapping[str, object]) -> Dict[str, object]:
        result = self._default_roll_precalibration()
        edit = saved.get("edit")
        precal = saved.get("pre_calibration")
        source: Dict[str, object] = {}
        if isinstance(precal, Mapping):
            source.update(precal)
        if isinstance(edit, Mapping):
            for key in SHARED_EDIT_KEYS:
                if key in edit:
                    source[key] = edit[key]
        if isinstance(source.get("curves"), Mapping):
            result["curves"] = _clone_json(source["curves"])
        if isinstance(source.get("density_curves"), Mapping):
            result["density_curves"] = _clone_json(source["density_curves"])
        if isinstance(source.get("matrix"), (list, tuple)):
            result["matrix"] = _clone_json(source["matrix"])
        result["shadow_rolloff"] = source.get("shadow_rolloff") is True
        return result

    def _roll_precalibration_record(
        self, project: Project, roll_precal: Mapping[str, object]
    ) -> Dict[str, object]:
        raw = {
            "format": "nkcolor-roll-precalibration-v1",
            "folder": str(project.root),
            **roll_precal,
        }
        return RollPrecalibrationRecord.from_mapping(raw).to_mapping()

    def _load_roll_precalibration(self, project: Project) -> Dict[str, object]:
        """Load one roll's saved pre-calibration from its folder SQLite DB.

        A folder without a saved record starts at neutral defaults so manual
        modifications from another roll never leak across folders.
        """
        repository = self._project_repository(project)
        saved = None if repository is None else repository.get(ROLL_PRECALIBRATION_KEY)
        if saved is not None:
            try:
                record = RollPrecalibrationRecord.from_mapping(saved).to_mapping()
                self.persisted_roll_precal_signature = json.dumps(
                    record, sort_keys=True, separators=(",", ":")
                )
                return self._extract_roll_precalibration({"pre_calibration": record})
            except (OSError, ValueError, TypeError) as error:
                LOGGER.error(
                    "saved roll pre-calibration could not be read folder=%s error=%s",
                    project.root,
                    error,
                )
        defaults = self._default_roll_precalibration()
        default_record = self._roll_precalibration_record(project, defaults)
        self.persisted_roll_precal_signature = json.dumps(
            default_record, sort_keys=True, separators=(",", ":")
        )
        return defaults

    def _load_image_edits(self) -> Dict[str, object]:
        # A record saved before 2026-12-07 can hold an unapplied crop
        # (`geometry_draft`). It is not restored: a refresh or a restart
        # returns to the applied crop. The next save of the image drops it.
        edits = {}
        repository = self._project_repository(self.project)
        for item in self.captures.values():
            if item.get("preview"):
                continue
            key = f"capture:{item['id']}"
            try:
                saved = None if repository is None else repository.get(image_edit_key(item["id"]))
                if saved is None:
                    continue
                saved = ImageEditRecord.from_mapping(saved).to_mapping()
                self.persisted_image_signatures[str(item["id"])] = json.dumps(
                    saved, sort_keys=True, separators=(",", ":")
                )
                if isinstance(saved.get("edit"), dict):
                    edits[key] = saved["edit"]
            except (OSError, ValueError, TypeError) as error:
                # The frame's next edit is saved over it; the record stays in history
                LOGGER.error("saved edit could not be read capture=%s error=%s", item["id"], error)
                continue
        return edits

    def shared_ui_state(self) -> Dict[str, object]:
        return self.shared_ui_envelope().to_mapping()

    def shared_ui_envelope(
        self, known_server_id: str = "", known_revision: Optional[int] = None
    ) -> SharedStateEnvelope:
        """The shared state with the live status. A page that already has
        this server's revision gets an empty ``state``: it ignores the state
        of a revision it has, and building it was most of each poll's cost
        (2026-11-12 Windows profile)."""
        snapshot = self.shared_state_service.snapshot()
        revision = snapshot.revision
        author = snapshot.author
        unchanged = known_revision == revision and known_server_id == self.server_id
        render_activity = self.editor_service.render_activity_snapshot()
        active_capture_id, active_serial = self.active_selection
        result = {
            "server_id": self.server_id,
            "revision": revision,
            "author": author,
            "state": {},
            "project_path": None if self.project is None else str(self.project.root),
            "project_generation": int(self.project_generation),
            "active_capture_id": active_capture_id,
            "active_serial": active_serial,
            "library": self.library_items(),
            "job": self.scan_service.job_status(include_log=False),
            "render": render_activity,
            "work": WorkQueueState.from_mapping(self.work_queue.snapshot()).to_mapping(),
        }
        envelope = SharedStateEnvelope.from_mapping(result)
        if unchanged:
            return envelope
        # The snapshot's state is already an immutable copy
        return dataclasses.replace(envelope, state=snapshot.state)

    def _persist_ui_state(
        self,
        saved: Mapping[str, object],
        revision: int,
        changed_paths: Optional[Sequence[str]] = None,
    ) -> Dict[str, object]:
        """Write only the newest state and serialize all state-file changes."""
        started = time.perf_counter()
        total_bytes = 0
        retries = 0
        project_written = False
        scanner_written = False
        changed_frame_keys = None
        check_shared = True
        if changed_paths is not None:
            changed_frame_keys = set()
            check_shared = self.persisted_scanner_signature is None
            for path in changed_paths:
                if path == "frame_edits":
                    changed_frame_keys = None
                elif path.startswith("frame_edits."):
                    if changed_frame_keys is not None:
                        changed_frame_keys.add(path.split(".", 1)[1])
                else:
                    check_shared = True
        with self.state_store.lock:
            current = self.shared_state_service.snapshot()
            if revision != current.revision:
                return {
                    "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
                    "bytes": 0,
                    "replace_retries": 0,
                    "skipped_stale": True,
                }
            project = self.project
            if check_shared:
                shared_value = SharedStateFileRecord(
                    state={
                        "schema": SHARED_STATE_SCHEMA,
                        "scanner": saved.get("scanner", {}),
                        "scan_frames": saved.get("scan_frames", []),
                        "preferences": saved.get("preferences", DEFAULT_PREFERENCES),
                    }
                ).to_mapping()
                signature = json.dumps(shared_value, sort_keys=True, separators=(",", ":"))
                if signature != self.persisted_scanner_signature:
                    scanner_written = self.settings_repository.put(
                        SETTINGS_KEY, shared_value, author=str(current.author or "")
                    )
                    if scanner_written:
                        total_bytes += len(signature)
                    self.persisted_scanner_signature = signature
                if project is not None and (
                    isinstance(saved.get("edit"), Mapping)
                    or isinstance(saved.get("pre_calibration"), Mapping)
                ):
                    roll_precal = self._extract_roll_precalibration(saved)
                    roll_record = self._roll_precalibration_record(project, roll_precal)
                    roll_signature = json.dumps(
                        roll_record, sort_keys=True, separators=(",", ":")
                    )
                    default_signature = json.dumps(
                        self._roll_precalibration_record(
                            project, self._default_roll_precalibration()
                        ),
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                    if self.persisted_roll_precal_signature is None and roll_signature == default_signature:
                        self.persisted_roll_precal_signature = roll_signature
                    elif roll_signature != self.persisted_roll_precal_signature:
                        repository = self._project_repository(project)
                        if repository.put(
                            ROLL_PRECALIBRATION_KEY,
                            roll_record,
                            author=str(current.author or ""),
                        ):
                            total_bytes += len(roll_signature)
                            project_written = True
                        self.persisted_roll_precal_signature = roll_signature
            frame_edits = saved.get("frame_edits", {})
            if project is not None and isinstance(frame_edits, Mapping):
                changed = {}
                signatures = {}
                for item in self.captures.values():
                    if item.get("preview"):
                        continue
                    key = f"capture:{item['id']}"
                    if changed_frame_keys is not None and key not in changed_frame_keys:
                        continue
                    image_edit = frame_edits.get(key)
                    if not isinstance(image_edit, Mapping):
                        continue
                    value = {"format": "nkcolor-image-edits-v1", "edit": image_edit}
                    value = ImageEditRecord.from_mapping(value).to_mapping()
                    signature = json.dumps(value, sort_keys=True, separators=(",", ":"))
                    capture_id = str(item["id"])
                    if signature != self.persisted_image_signatures.get(capture_id):
                        changed[image_edit_key(capture_id)] = value
                        signatures[capture_id] = signature
                if changed:
                    repository = self._project_repository(project)
                    written = repository.put_many(changed, author=str(current.author or ""))
                    total_bytes += sum(len(signatures[key.split(":", 1)[1]]) for key in written)
                    self.persisted_image_signatures.update(signatures)
                    project_written = bool(written)
        return {
            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
            "bytes": total_bytes,
            "replace_retries": retries,
            "project_written": project_written,
            "scanner_written": scanner_written,
            "skipped_stale": False,
        }

    def update_render_activity(self, phase: str, progress) -> None:
        self.editor_service.update_render_activity(phase, progress)
        LOGGER.debug(
            "render phase=%s progress=%s",
            phase,
            "none" if progress is None else f"{float(progress):.3f}",
        )

    def _shared_ui_envelope_for(
        self,
        revision: int,
        author: str,
        state: Mapping[str, object],
    ) -> SharedStateEnvelope:
        """Build a consistent SharedStateEnvelope for a specific revision/state."""
        render_activity = self.editor_service.render_activity_snapshot()
        active_capture_id, active_serial = self.active_selection
        result = {
            "server_id": self.server_id,
            "revision": revision,
            "author": author,
            "state": {},
            "project_path": None if self.project is None else str(self.project.root),
            "project_generation": int(self.project_generation),
            "active_capture_id": active_capture_id,
            "active_serial": active_serial,
            "library": self.library_items(),
            "job": self.scan_service.job_status(include_log=False),
            "render": render_activity,
            "work": WorkQueueState.from_mapping(self.work_queue.snapshot()).to_mapping(),
        }
        envelope = SharedStateEnvelope.from_mapping(result)
        return dataclasses.replace(envelope, state=state)

    def update_shared_ui_state(self, data: Mapping[str, object]) -> Dict[str, object]:
        # Each step's time goes to the trace and to the saved event. One save
        # took 1.2-1.8 s on the Windows server, and the stack samples did
        # not show where (2026-11-12 profile).
        stages: Dict[str, float] = {}

        @contextmanager
        def stage(name: str):
            started = time.perf_counter()
            with perf_trace.span(f"save {name}"):
                yield
            stages[name] = round((time.perf_counter() - started) * 1000.0, 1)

        with stage("check"):
            if isinstance(data, SharedStateUpdateEnvelope):
                envelope = data
            else:
                envelope = SharedStateUpdateEnvelope.from_mapping(data)
            update_mapping = {
                "server_id": envelope.server_id,
                "author": envelope.author,
                "base_revision": envelope.base_revision,
                "base_state": envelope.base_state,
                "state": envelope.state,
            }
            media_loaded = self.scan_service.media_loaded
            precalibration_before = self.precalibration_enabled()
        with stage("update"):
            change = self.shared_state_service.update(update_mapping, media_loaded=media_loaded)
        if not change.changed:
            log_status(LOGGER, "NKCOLOR_STATE_SAVE", "unchanged",
                       author=str(envelope.author)[:80], stage_ms=stages)
            return self.shared_ui_state()
        saved = change.state
        stages["copy"] = 0.0
        revision = change.revision
        author = change.author
        with stage("persist"):
            persistence = self._persist_ui_state(
                saved, revision, changed_paths=change.changed_paths
            )
        if persistence["skipped_stale"]:
            return self.shared_ui_state()
        if self.precalibration_enabled() != precalibration_before:
            # The pre-calibration preference changed: every frame is prepared
            # again, with or without the roll conversion and density axis
            log_status(LOGGER, "NKCOLOR_PRECALIBRATION", "preference changed",
                       on=self.precalibration_enabled())
            self._rebuild_derived_pixels(self.project_generation)
        with stage("crop_bounds"):
            self._refresh_crop_density_bounds(change.changed_crop_ids)
        with stage("answer"):
            result = self._shared_ui_envelope_for(revision, author, saved).to_mapping()
        # One line per save: which window, what it changed, where the time
        # went. A burst of 160 saves a minute on 2026-12-05 could not be
        # traced to a window or a cause from the log (user: "keep diving
        # from trace logs").
        log_status(
            LOGGER, "NKCOLOR_STATE_SAVE", "saved",
            author=str(author)[:80], revision=revision, stage_ms=stages,
            persist_bytes=persistence["bytes"], changed=list(change.changed_paths[:12]),
            changed_count=len(change.changed_paths),
        )
        self.add_debug_event(
            "server.state.saved",
            {
                "revision": revision,
                "schema": saved.get("schema"),
                "stage_ms": stages,
                "persist_ms": persistence["elapsed_ms"],
                "persist_bytes": persistence["bytes"],
                "replace_retries": persistence["replace_retries"],
                "scanner_written": persistence["scanner_written"],
                "frames": {
                    "count": len(saved.get("scan_frames", [])),
                    "queued": sum(
                        1 for item in saved.get("scan_frames", [])
                        if isinstance(item, dict) and item.get("queued", True)
                    ),
                    "offsets": [
                        {"frame": item.get("frame"), "offset": item.get("offset")}
                        for item in saved.get("scan_frames", [])
                        if isinstance(item, dict) and item.get("offset")
                    ],
                },
            },
            source="server",
            client_id=author,
        )
        return result

    def set_scan_folder(self, path: str) -> Dict[str, object]:
        """Explicitly set the scan destination folder from a UI command."""
        cleaned = str(path or "").strip()
        if cleaned:
            cleaned = str(Path(cleaned).expanduser())
        snapshot = self.shared_state_service.set_scanner_folder(
            cleaned, author="ui-scan-folder"
        )
        saved = snapshot.to_mapping()["state"]
        self._persist_ui_state(saved, snapshot.revision)
        log_status(
            LOGGER,
            "NKCOLOR_SCAN_FOLDER_SET",
            "saved",
            folder=cleaned,
            revision=snapshot.revision,
        )
        return self.shared_ui_state()

    def open_project(
        self,
        root: Path,
        select_first: bool = True,
        as_scan_folder: bool = False,
        background: bool = False,
    ) -> None:
        project = Project(root, data_root=self.library / "project-cache")
        self._save_last_project(project.root)
        stored_state = self.shared_state_service.snapshot().to_mapping()["state"]
        discovered = project.provisional_items() if background else project.discover()
        records = [self._project_item_record(item) for item in discovered]
        self.editor_service.reset()
        with self.capture_lock:
            opened = self.project_service.replace_project_records(project, records)
            project_generation = opened.generation
            self.roll_analysis_service.bind(project.sidecar)
            self.roll_negative_service.bind(
                project.sidecar, analyzed=self.roll_analysis_service.has_record()
            )
            self.chart_mark_service.bind(project.sidecar)
            self.grey_pick_service.bind(project.sidecar)
            self.persisted_roll_precal_signature = None
            self.persisted_image_signatures.clear()
            self.thumbnail_service.clear()
            self.scan_service.clear_associations()
            if not background:
                self.add_debug_event("project.discovered", project.last_discovery_stats, source="server")
            had_global_state = bool(stored_state)
            roll_precal = self._load_roll_precalibration(project)
            image_edits = self._load_image_edits()
            stored_state.pop("frame_edits", None)
            stored_state.pop("geometry_drafts", None)
            current_edit = dict(stored_state.get("edit", {})) if isinstance(stored_state.get("edit"), Mapping) else {}
            for key in SHARED_EDIT_KEYS:
                current_edit.pop(key, None)
            current_edit.update(_clone_json(roll_precal))
            stored_state["edit"] = current_edit
            stored_state["pre_calibration"] = _clone_json(roll_precal)
            if as_scan_folder:
                scanner = (
                    dict(stored_state.get("scanner", {}))
                    if isinstance(stored_state.get("scanner"), Mapping)
                    else {}
                )
                scanner["scanFolder"] = str(project.root)
                stored_state["scanner"] = scanner
            if image_edits:
                stored_state["frame_edits"] = image_edits
            first = next((item["id"] for item in self.captures.values() if item["process"] not in ("pending", "unreadable")), None)
        replaced = self.shared_state_service.replace(
            stored_state, author="server", sanitize=had_global_state or as_scan_folder
        )
        if as_scan_folder:
            saved = replaced.to_mapping()["state"]
            self._persist_ui_state(saved, replaced.revision)
            log_status(
                LOGGER,
                "NKCOLOR_SCAN_FOLDER_SET",
                "saved",
                folder=str(project.root),
                revision=replaced.revision,
            )
        if background:
            self._schedule_project_discovery(project, project_generation, select_first)
        else:
            if select_first and first:
                self.open_capture(first)
            self._schedule_project_preparation(project_generation)
            # Frames added outside the app since the base was measured
            self._check_roll_base(project_generation, "roll opened")

    def _schedule_project_discovery(
        self,
        project: Project,
        generation: int,
        select_first: bool,
    ) -> None:
        """Resolve project items away from request and startup threads."""
        with self.capture_lock:
            remaining = {
                capture_id
                for capture_id, item in self.captures.items()
                if not item.get("hidden")
            }
        remaining_lock = threading.Lock()
        first_scheduled = False
        verification_items = []

        def finish_one(capture_id: str) -> None:
            with remaining_lock:
                remaining.discard(capture_id)
                complete = not remaining
            if complete:
                with self.capture_lock:
                    if generation != self.project_generation:
                        return
                self._publish_project_density_ready(generation)

        def publish(item: ProjectItem) -> bool:
            nonlocal first_scheduled
            with self.capture_lock:
                if generation != self.project_generation or self.project is not project:
                    return False
            try:
                self.project_service.register_record(
                    self._project_item_record(item), generation=generation
                )
            except StaleProjectError:
                return False
            if item.process == "unreadable":
                LOGGER.error("packed image rejected path=%s error=%s", item.image, item.warning)
                self.work_queue.record_failure(
                    f"Open {item.image.name}", item.warning or "packed TIFF rejected", "image-cache"
                )
                finish_one(item.id)
                return True
            verification_items.append(item)
            future = self.work_queue.submit(
                f"Prepare {item.image.name}",
                WorkPriority.BACKGROUND,
                lambda _context, selected=item.id: self._prepare_capture_safely(
                    selected, generation
                ),
                category="image-cache",
                key=(
                    f"prepare-project:{generation}:{item.id}"
                ),
                group="background",
            )
            future.add_done_callback(lambda _future, selected=item.id: finish_one(selected))
            if select_first and not first_scheduled:
                first_scheduled = True
                self.work_queue.submit(
                    f"Open {item.image.name}",
                    WorkPriority.VISIBLE,
                    lambda _context, selected=item.id: self.open_capture(selected),
                    category="image",
                    key=f"open-project-first:{generation}:{item.id}",
                )
            return True

        def discover(_context) -> None:
            try:
                project.discover(on_item=publish, verify=False)
                self.add_debug_event("project.discovered", project.last_discovery_stats, source="server")
            except Exception as error:
                LOGGER.exception("could not inspect project folder %s", project.root)
                with remaining_lock:
                    unresolved = list(remaining)
                for capture_id in unresolved:
                    self._mark_capture_prepare_failure(capture_id, error, generation)
                    finish_one(capture_id)
            if not remaining:
                self._publish_project_density_ready(generation)
            self._check_roll_base(generation, "roll opened")
            schedule_verification(0)

        def schedule_verification(index: int) -> None:
            """Queue one disk-heavy check at a time, after higher-priority work."""
            if index >= len(verification_items):
                return
            with self.capture_lock:
                if generation != self.project_generation or self.project is not project:
                    return
            item = verification_items[index]
            try:
                future = self.work_queue.submit(
                    f"Verify {item.image.name}",
                    WorkPriority.INTEGRITY,
                    lambda _context, selected=item: self._verify_project_item_safely(
                        project, selected, generation
                    ),
                    category="image-integrity",
                    key=f"verify-project:{generation}:{item.id}:{item.scan_hash}",
                    group="background",
                )
            except RuntimeError:
                return
            future.add_done_callback(
                lambda _future, next_index=index + 1: schedule_verification(next_index)
            )

        self.work_queue.submit(
            f"Inspect folder {project.root.name}",
            WorkPriority.BACKGROUND,
            discover,
            category="project",
            key=f"discover-project:{generation}",
            group="background",
        )

    def library_items(self):
        return self.project_service.list_items()

    def capture_known(self, capture_id: object) -> bool:
        """Whether the open folder or the scanner still has this capture."""
        return str(capture_id) in self.captures

    def capture_label(self, capture_id: object) -> str:
        """The image's file name for a work status line, or the id if unknown.

        The header shows the task name; an id is long and means nothing to the
        user (user report, 2026-11-13: "use the name not the hash").
        """
        item = self.captures.get(str(capture_id)) or {}
        return str(item.get("name") or capture_id)

    def _rebuild_derived_pixels(self, generation: int) -> None:
        """Discard derived pixels and rebuild them with the current correction."""
        with self.capture_lock:
            if generation != self.project_generation:
                return
            active_id = self.active_capture_id
            for item in self.captures.values():
                if item.get("hidden"):
                    continue
                item["prepared"] = False
                item["cache_ready"] = False
                item["density_bounds"] = None
                item["thumbnail_bytes"] = None
                item["thumbnail_final"] = False
                item["thumbnail_version"] = int(item.get("thumbnail_version", 0)) + 1
        self.editor_service.reset()
        self.thumbnail_service.clear()
        self._client_cml4_asset_cache.clear()
        if active_id is not None:
            context = self._prepare_capture_context(active_id, generation)
            self.editor_service.activate(active_id, context)
        self._schedule_project_preparation(generation)

    def _rebuild_frame_pixels(self, capture_id: str, generation: int) -> None:
        """Discard one frame's derived pixels and prepare that frame again.

        A frame's light changes only that frame's conversion. A light change
        rebuilt every frame of the roll: each change took 70 to 91 s on the
        Windows server and loaded all 14 thumbnails again (server log,
        2026-11-18). The other frames keep their pixels and thumbnails. When
        the frame's new density range changes the roll's shared range, the
        other thumbnails get new versions once the frame is ready
        (``_publish_project_density_ready``).
        """
        with self.capture_lock:
            if generation != self.project_generation:
                return
            item = self.captures.get(str(capture_id))
            if item is None or item.get("hidden"):
                return
            item["prepared"] = False
            item["cache_ready"] = False
            # The frame keeps its old density range until the new one is
            # measured, so the roll's shared range stays known: without it
            # every other thumbnail fell back to a server render while this
            # frame waited in the queue (2026-11-21, North Cascades roll).
            item["thumbnail_bytes"] = None
            item["thumbnail_final"] = False
            item["thumbnail_version"] = int(item.get("thumbnail_version", 0)) + 1
            name = str(item["name"])
            version = item["thumbnail_version"]
            active = self.active_capture_id == str(capture_id)
        self.editor_service.remove_context(capture_id)
        self.thumbnail_service.invalidate_capture(capture_id)
        if active:
            # The open image renders from its new context at once
            context = self._prepare_capture_context(capture_id, generation)
            self.editor_service.activate(capture_id, context)
            self._publish_project_density_ready(generation)
            return

        def prepare(_context) -> None:
            with self.capture_lock:
                if generation != self.project_generation:
                    return
            self._prepare_capture_safely(capture_id, generation)
            self._publish_project_density_ready(generation)

        self.work_queue.submit(
            f"Prepare {name}",
            WorkPriority.BACKGROUND,
            prepare,
            category="image-cache",
            key=f"prepare-frame:{generation}:{capture_id}:{version}",
            group="background",
        )

    def _roll_negative_paths(self) -> List[Path]:
        with self.capture_lock:
            return [
                Path(item["path"])
                for item in self.captures.values()
                if not item.get("hidden")
                and not item.get("preview")
                and item.get("process") == "negative"
                and item.get("nikon_available")
                and Path(item["path"]).is_file()
            ]

    def roll_negative_status(self) -> Dict[str, object]:
        # The film base is measured by an analysis run, never here (user
        # direction, 2026-11-04: it ran on every open of an unmeasured roll).
        return self.roll_negative_service.status(eligible_images=len(self._roll_negative_paths()))

    def _roll_analysis_paths(self) -> List[Path]:
        # Every Nikon negative on the roll: the pre-calibration domain needs
        # each frame's Nikon reference density.
        with self.capture_lock:
            return [
                Path(item["path"])
                for item in self.captures.values()
                if not item.get("hidden")
                and not item.get("preview")
                and item.get("process") == "negative"
                and item.get("nikon_available")
                and Path(item["path"]).is_file()
            ]

    def _roll_analysis_capture_ids(self) -> Dict[str, str]:
        with self.capture_lock:
            return {str(item["path"]): str(capture_id) for capture_id, item in self.captures.items()}

    def roll_analysis_status(self) -> Dict[str, object]:
        paths = self._roll_analysis_paths()
        status = self.roll_analysis_service.status(paths)
        ids = self._roll_analysis_capture_ids()
        status["frames"] = [
            {"capture_id": ids[frame.pop("path")], **frame}
            for frame in status["frames"] if frame["path"] in ids
        ]
        status["test_charts"] = [
            {"capture_id": ids[chart.pop("path")], **chart}
            for chart in self.chart_mark_service.status(paths) if chart["path"] in ids
        ]
        # An excluded chart frame's greys do not count toward Neutralize
        status["chart_greys"] = self.chart_mark_service.grey_count(self.roll_analysis_service.without_excluded(paths))
        # Picks on an excluded frame do not count either (2026-11-23)
        status["grey_picks"] = self.grey_pick_service.count(self.roll_analysis_service.without_excluded(paths))
        return status

    def add_grey_pick(self, capture_id: str, point) -> Dict[str, object]:
        """Mark one spot of a Pre-calibration card as grey (user direction,
        2026-11-23). ``point`` is on the card, which shows the frame's saved
        crop and turns; the spot is saved on the uncropped scan with its scan
        codes (the median of a small square, before any conversion), so a
        later crop or light change does not lose it."""
        self.require_precalibration()
        path = self._roll_analysis_capture_path(capture_id)
        context = self._prepare_capture_context(str(capture_id))
        editor, autocrop = context["editor"], context["autocrop"]
        geometry = {**self._saved_geometry(str(capture_id)), "debug_crop": False}
        raw_x, raw_y = displayed_point_to_raw(point, geometry, autocrop.bounds, editor.full_source_shape)
        source = editor.sources["editor"]
        height, width = source.shape[:2]
        row = min(height - 1, max(0, int(raw_y * height)))
        column = min(width - 1, max(0, int(raw_x * width)))
        size = PRECAL_POINT_RADIUS
        patch = source[max(0, row - size):row + size + 1, max(0, column - size):column + size + 1]
        codes = np.median(patch.reshape(-1, patch.shape[-1])[:, :3].astype(np.float64), axis=0)
        self.grey_pick_service.add(path, (raw_x, raw_y), codes)
        return self.roll_analysis_status()

    def clear_grey_picks(self) -> Dict[str, object]:
        """Remove every picked grey of the roll."""
        self.require_precalibration()
        self.grey_pick_service.clear_picks()
        return self.roll_analysis_status()

    def _roll_analysis_editor(self, path: Path):
        # No preview size is built until a step reads one (2026-11-03). No
        # hash of the whole scan file either, as the Edit tab opens a frame:
        # it took 0.8 s for each 144 MB frame on each open (2026-11-03).
        # The frame's prepared previews, saved when the folder opened, are
        # the same pixels, so the full scan is not read again (performance
        # trace, 2026-11-05: reading 14 full scans took 529 s of a 534 s run).
        prepared = self._prepared_previews(Path(path))
        if prepared is None:
            return NikonEditSession(
                path, cache_root=self._packed_cache_root(path), preview_qualities=(), verify=False
            )
        return NikonEditSession(
            path,
            cache_root=self._packed_cache_root(path),
            preview_sources=prepared.sources,
            preview_infrared_sources=prepared.infrared_sources or None,
            verify=False,
        )

    def _prepared_previews(self, path: Path):
        """The stored-pixel previews saved for a capture, or None."""
        with self.capture_lock:
            item = next(
                (dict(item) for item in self.captures.values() if str(item.get("path")) == str(path)),
                None,
            )
        if item is None or not item.get("image") or not item.get("metadata"):
            return None
        store, key = self._prepared_store_for(item)
        return store.load(key, Path(item["image"]))

    def _test_chart_editor(self, path: Path):
        """The frame open in the test chart window, kept for its next request.

        Marking one chart makes several requests (the frame image, each corner
        and patch save, the chart view). Each opened the frame and built its
        preview again (user report, 2026-11-03: "chart selection ui is still
        slow"). Only this window uses the kept session; it holds the editor
        size preview, never the full scan.
        """
        path = Path(path)
        stat = path.stat()
        key = (str(path), int(stat.st_size), int(stat.st_mtime_ns))
        with self._test_chart_lock:
            kept = self._test_chart_session
            if kept is not None and kept[0] == key:
                return kept[1]
        editor = self._roll_analysis_editor(path)
        # Build the editor size preview once, then drop the full scan
        editor.sources["editor"]
        editor.release_full_source()
        with self._test_chart_lock:
            self._test_chart_session = (key, editor)
        return editor

    def _queue_roll_analysis_task(
        self, task: str, label: str, paths, work, *, from_charts: bool = False,
    ) -> Dict[str, object]:
        generation = self.project_generation
        token = self.roll_analysis_service.begin(task, len(paths), from_charts=from_charts)

        def run(_context) -> None:
            if not self.roll_analysis_service.mark_running(token):
                return
            started = time.perf_counter()
            log_status(LOGGER, "NKCOLOR_ROLL_ANALYSIS", "running", task=task, images=len(paths))
            try:
                # The film base is the first step of every analysis run
                if self._ensure_roll_base(generation) is None:
                    return
                work(token, generation)
                log_status(
                    LOGGER, "NKCOLOR_ROLL_ANALYSIS", "ready", task=task, images=len(paths),
                    elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
                )
            except Exception as error:
                self.roll_analysis_service.fail(token, error)
                log_status(
                    LOGGER, "NKCOLOR_ROLL_ANALYSIS", "failed", level=logging.ERROR, task=task,
                    elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
                    error=str(error),
                )
                raise

        self.work_queue.submit(
            label, WorkPriority.VISIBLE, run, category="image",
            key=f"roll-analysis:{task}:{generation}:{token}",
        )
        return self.roll_analysis_status()

    def queue_roll_analysis(self) -> Dict[str, object]:
        """Collect the roll data that every automatic step uses."""
        self.require_precalibration()
        paths = self._roll_analysis_paths()

        def work(token: int, generation: int) -> None:
            frames, samples = self.roll_analysis_service.collect(
                paths, open_editor=self._roll_analysis_editor
            )
            slopes = self._measure_slope_factors(frames, samples)
            with self.capture_lock:
                if generation != self.project_generation:
                    return
            before = self.roll_analysis_service.slope_factors()
            if self.roll_analysis_service.commit_collection(token, frames, samples, slope_factors=slopes):
                self._slope_factors_changed(before, slopes, generation)

        return self._queue_roll_analysis_task("collect", "Analyze roll", paths, work)

    def queue_roll_neutralize(
        self, daylight: bool = True, tungsten: bool = False, charts: bool = True,
        flash: bool = False, overcast: bool = False, greys: bool = False,
    ) -> Dict[str, object]:
        """Auto neutralize from the inputs the user checks (user direction,
        2026-11-03: "everything auto neutralization in one spot ... check
        boxes for what goes into the algo").

        Every checked input goes into one curve per channel, the
        pre-calibration density curves (user direction, 2026-11-18). Test
        chart greys decide between their thinnest and densest patch, the
        checked frames outside it, and the rest is extended. The result
        replaces the user's curve edits. A checked roll input analyzes the
        roll first when its analysis is missing or out of date.

        Each frame's light (user direction, 2026-11-18) picks whether its
        frame goes in, and its film process correction undoes that light.
        A chart frame's greys are read in its own light, so they aim at the
        plain grey line. A frame set to "exclude" never goes in, chart or not.
        """
        self.require_precalibration()
        eligible = self._roll_analysis_paths()
        checked = (("daylight", daylight), ("tungsten", tungsten), ("flash", flash), ("overcast", overcast))
        lights = [light for light, on in checked if on]
        if not lights and not charts and not greys:
            raise ValueError("select what to neutralize from")
        chart_frames = self.roll_analysis_service.without_excluded(eligible)
        if charts and self.chart_mark_service.grey_count(chart_frames) < 2:
            raise ValueError("mark at least two grey patches")
        if greys and not self.grey_pick_service.count(chart_frames):
            raise ValueError("pick at least one grey")
        collect = bool(lights) and not self.roll_analysis_service.status(eligible)["analyzed"]
        chart_marks = self.chart_mark_service.status(chart_frames) if charts else []

        def work(token: int, generation: int) -> None:
            if collect and not self._collect_for_neutralize(token, generation, eligible):
                return
            shared = self.shared_state_service.snapshot().state or {}
            frames = self.roll_analysis_service.frames_with_light(eligible, lights) if lights else []
            measured = None
            if charts:
                # Read again: a light set during the analysis may exclude a chart
                measured = self.chart_mark_service.grey_densities(
                    self.roll_analysis_service.without_excluded(eligible),
                    open_editor=self._converted_roll_editor,
                )
            picked = None
            if greys:
                # Each frame's own light and film process correction (2026-11-23)
                picked = self.grey_pick_service.densities(
                    self.roll_analysis_service.without_excluded(eligible),
                    open_editor=self._converted_roll_editor,
                )
            result = self.roll_analysis_service.neutralize(
                frames,
                self.measured_density_bounds(),
                open_editor=self._converted_roll_editor,
                precalibration=shared.get("pre_calibration", {}),
                charts=measured,
                picks=picked,
            )
            result["inputs"] = {**{light: bool(on) for light, on in checked}, "charts": bool(charts),
                                "greys": bool(greys)}
            result["frame_count"] = len(frames) + sum(
                any(p["kind"] == "grey" for p in c["patches"]) for c in chart_marks
            )
            result["source"] = " and ".join(
                name for name, used in (("test charts", charts), ("picked greys", bool(greys)),
                                        ("roll frames", bool(lights))) if used
            )
            with self.capture_lock:
                if generation != self.project_generation:
                    return
            self.roll_analysis_service.commit_neutralize(token, result)

        if collect:
            return self._queue_roll_analysis_task(
                "collect", "Analyze roll, then neutralize", eligible, work, from_charts=bool(charts)
            )
        if lights:
            # Checked here too, so a roll without such frames says so at once
            paths = [path for path, _r, _s in self.roll_analysis_service.frames_with_light(eligible, lights)]
        else:
            paths = []
        paths += [Path(chart["path"]) for chart in chart_marks]
        return self._queue_roll_analysis_task(
            "neutralize", "Auto neutralize roll", paths or eligible, work, from_charts=bool(charts)
        )

    def _collect_for_neutralize(self, token: int, generation: int, eligible) -> bool:
        """Analyze the roll inside a neutralize task. False when it is stale."""
        frames, samples = self.roll_analysis_service.collect(eligible, open_editor=self._roll_analysis_editor)
        slopes = self._measure_slope_factors(frames, samples)
        with self.capture_lock:
            if generation != self.project_generation:
                return False
        before = self.roll_analysis_service.slope_factors()
        committed = self.roll_analysis_service.commit_collection(
            token, frames, samples, then="neutralize", slope_factors=slopes
        )
        if committed:
            self._slope_factors_changed(before, slopes, generation)
        return committed

    def _measure_slope_factors(self, frames, samples):
        """The roll's ECN-2 slope factors from a fresh collection, or None.

        User direction, 2026-11-12: measure the slopes on the roll. The film
        base is measured first in every analysis run (``_ensure_roll_base``).
        A failed measurement keeps the constant factors.
        """
        base = self.roll_negative_service.base()
        if base is None or not np.all(np.isfinite(base)):
            return None
        rows = [
            (Path(frame["path"]), np.asarray(frame["reference"], dtype=np.float64), sample)
            for frame, sample in zip(frames, samples)
        ]
        started = time.perf_counter()
        try:
            factors = self.roll_analysis_service.measure_slope_factors(
                rows, open_editor=self._roll_analysis_editor, base=base
            )
        except Exception as error:
            # The analysis itself stands; the roll keeps the constant factors
            log_status(LOGGER, "NKCOLOR_ROLL_SLOPES", "none", level=logging.WARNING, error=str(error))
            return None
        log_status(
            LOGGER, "NKCOLOR_ROLL_SLOPES", "measured" if factors else "none",
            factors=None if factors is None else [round(v, 4) for v in factors],
            elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )
        return factors

    def _slope_factors_changed(self, before, after, generation: int) -> None:
        """Slopes are selected explicitly in the Channel slopes control."""
        return

    def _converted_roll_editor(self, path: Path):
        """A roll analysis editor with the frame's roll conversion: the film
        process correction acts before the curves, so the curves are measured
        after it."""
        editor = self._roll_analysis_editor(path)
        editor.set_roll_conversion(self._frame_conversion(Path(path)))
        return editor

    def _roll_analysis_capture_path(self, capture_id: str) -> Path:
        with self.capture_lock:
            item = self.captures.get(str(capture_id))
            if item is None:
                raise ValueError("unknown image")
            return Path(item["path"])

    def _check_roll_base(self, generation: int, source: str) -> bool:
        """Measure the roll film base again, in the background, when the film
        settings use it and it is missing or came from other frames than the
        roll has now (user direction, 2026-11-21: "whenever fresh data that
        we would source it from comes in, check again"). Called when the
        film settings change, a frame is added and a roll opens; a
        measurement checks again when it ends, for frames added meanwhile.
        """
        try:
            if not self.precalibration_enabled():
                return False
            paths = self._roll_analysis_paths()
            if not paths or not self.roll_negative_service.needs_base(paths):
                return False
            token = self.roll_negative_service.begin_measurement(len(paths))
        except (RuntimeError, ValueError, AttributeError):
            return False
        log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "queued", images=len(paths), token=token,
                   source=source)
        self.work_queue.submit(
            "Measure roll film base", WorkPriority.VISIBLE,
            lambda _context: self._measure_roll_base(token, generation, paths),
            category="image", key=f"roll-film-base:{generation}:{token}",
        )
        return True

    def _ensure_roll_base(self, generation: int):
        """The roll film base; measure it first when the roll has none or it
        came from other frames than the roll has now. None when the roll
        changed meanwhile.
        """
        paths = self._roll_analysis_paths()
        base = self.roll_negative_service.base()
        if base is not None and not self.roll_negative_service.needs_base(paths, for_analysis=True):
            return base
        token = self.roll_negative_service.begin_measurement(len(paths))
        log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "queued", images=len(paths), token=token,
                   source="analysis")
        return self._measure_roll_base(token, generation, paths)

    def _measure_roll_base(self, token: int, generation: int, paths):
        """Measure the roll film base for a begun measurement. None when the
        roll changed meanwhile.

        Every step writes a log line (user, 2026-11-07: "add more verbose
        logging"), so a stall shows where it stopped.
        """
        if not self.roll_negative_service.mark_measuring(token):
            log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "skipped", token=token,
                       reason="a newer measurement or roll replaced this one")
            return None
        started = time.perf_counter()

        def elapsed() -> float:
            return round((time.perf_counter() - started) * 1000.0, 1)

        log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "measuring", images=len(paths),
                   token=token, generation=generation)

        def frame_read(count: int, name: str, details: dict) -> None:
            log_status(
                LOGGER, "NKCOLOR_ROLL_NEGATIVE", "frame read", frame=count, images=len(paths),
                name=name, elapsed_ms=elapsed(), **details,
            )

        try:
            calibration = self.roll_negative_service.measure(paths, on_frame=frame_read)
        except Exception as error:
            self.roll_negative_service.fail_measurement(token, error)
            log_status(
                LOGGER, "NKCOLOR_ROLL_NEGATIVE", "failed", level=logging.ERROR,
                elapsed_ms=elapsed(), error=str(error), error_type=type(error).__name__,
            )
            raise
        log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "measured", elapsed_ms=elapsed(),
                   base=[round(float(v), 5) for v in calibration.base_array()],
                   base_frames=list(calibration.base_frames))
        with self.capture_lock:
            current = self.project_generation
        if generation != current:
            log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "skipped", elapsed_ms=elapsed(),
                       reason="another roll was opened", generation=generation, current=current)
            return None
        saving = time.perf_counter()
        previous_base = self.roll_negative_service.base()
        try:
            committed = self.roll_negative_service.commit_measurement(token, calibration)
        except Exception as error:
            log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "save failed", level=logging.ERROR,
                       elapsed_ms=elapsed(), error=str(error), error_type=type(error).__name__)
            raise
        if not committed:
            log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "skipped", elapsed_ms=elapsed(),
                       reason="a newer measurement or roll replaced this one", token=token)
            return None
        new_base = self.roll_negative_service.base()
        log_status(
            LOGGER, "NKCOLOR_ROLL_NEGATIVE", "ready",
            images=calibration.frame_count, base_frames=list(calibration.base_frames),
            save_ms=round((time.perf_counter() - saving) * 1000.0, 1), elapsed_ms=elapsed(),
        )
        base_changed = (
            previous_base is None
            or new_base is None
            or not np.allclose(previous_base, new_base, atol=1e-4, equal_nan=True)
        )
        if base_changed:
            # Every frame's density axis now starts at the new roll film base
            rebuilding = time.perf_counter()
            self._rebuild_derived_pixels(generation)
            log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "frames rebuilt",
                       rebuild_ms=round((time.perf_counter() - rebuilding) * 1000.0, 1), elapsed_ms=elapsed())
        else:
            log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "frames unchanged", elapsed_ms=elapsed())
        return new_base

    def set_test_chart(self, capture_id: str, corners, patches, rect_transform=None) -> Dict[str, object]:
        """Save one frame's test chart marks and measure its patches."""
        self.require_precalibration()
        self.chart_mark_service.set_chart(
            self._roll_analysis_capture_path(capture_id), corners, patches,
            open_editor=self._test_chart_editor,
            rect_transform=None if rect_transform is None else np.asarray(rect_transform, dtype=np.float64),
        )
        return self.roll_analysis_status()

    def test_chart_image(self, capture_id: str, view: str = "frame") -> bytes:
        """The frame's Nikon render, large, for marking its test chart.

        ``view`` "chart" crops and straightens the chart from its saved
        corners (user direction, 2026-10-30), at the chart's own resolution
        within ``test_chart.VIEW_MIN`` and ``VIEW_MAX`` on the long side.
        """
        self.require_precalibration()
        path = self._roll_analysis_capture_path(capture_id)
        chart = self.chart_mark_service.chart(path) if view == "chart" else None
        if view == "chart" and not (chart and chart.get("corners")):
            raise ValueError("mark the 4 corners of the chart first")
        shared = self.shared_state_service.snapshot().state or {}
        precalibration = shared.get("pre_calibration", {})
        settings = EditSettings.from_mapping({
            "cms": False, "matrix": precalibration.get("matrix", np.eye(3).tolist()),
        })
        editor = self._test_chart_editor(path)
        rendered, _metadata = editor.render_post_cms(settings, quality="editor")
        image = np.round(np.asarray(rendered)[..., :3] / 257.0).astype(np.uint8)
        if chart is not None:
            height, width = image.shape[:2]
            image = test_chart.warp_view(
                image, np.asarray(chart["transform"], dtype=np.float64),
                test_chart.view_size(chart["corners"], width, height),
            )
        return encode_jpeg(image, quality=90)

    def set_roll_frame_light(self, capture_id: str, light: str) -> Dict[str, object]:
        self.require_precalibration()
        generation = self.project_generation
        path = self._roll_analysis_capture_path(capture_id)
        before = self._frame_conversion(path)
        if self.roll_analysis_service.set_light(path, light):
            after = self._frame_conversion(path)
            # The frame's light decides its light shift (2026-11-05)
            if (before is None) != (after is None) or (
                before is not None and before.fingerprint() != after.fingerprint()
            ):
                self.roll_negative_service.touch()
                self._rebuild_frame_pixels(capture_id, generation)
                # Again once the pixels are rebuilt: a browser test that read
                # the frame during the rebuild does not count.
                self.roll_negative_service.touch()
        return self.roll_analysis_status()

    def set_roll_film(self, film: Mapping[str, object]) -> Dict[str, object]:
        """Save the roll's film settings (user direction, 2026-11-05).

        Choosing an ECN-2 film type measures the roll film base at once when
        the roll has none (the film-base step of the analysis only).
        """
        self.require_precalibration()
        generation = self.project_generation
        if self.roll_negative_service.set_film(dict(film)):
            after = self.roll_negative_service.film()
            log_status(LOGGER, "NKCOLOR_ROLL_FILM", "changed", **after)
            self._check_roll_base(generation, "film settings")
            rebuilding = time.perf_counter()
            self._rebuild_derived_pixels(generation)
            log_status(LOGGER, "NKCOLOR_ROLL_FILM", "frames rebuilt",
                       rebuild_ms=round((time.perf_counter() - rebuilding) * 1000.0, 1))
        return self.roll_negative_status()

    def remeasure_roll_base(self) -> Dict[str, object]:
        """Measure the roll film base again right now from Nikon's meter pass."""
        self.require_precalibration()
        generation = self.project_generation
        paths = self._roll_analysis_paths()
        if not paths:
            raise ValueError("the roll has no Nikon captures to measure")
        token = self.roll_negative_service.begin_measurement(len(paths))
        log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "queued", images=len(paths), token=token,
                   source="manual remeasure")
        self.work_queue.submit(
            "Re-measure roll film base", WorkPriority.VISIBLE,
            lambda _context: self._measure_roll_base(token, generation, paths),
            category="image", key=f"roll-film-base:{generation}:{token}",
        )
        return self.roll_negative_status()

    def clear_roll_base(self) -> Dict[str, object]:
        """Clear the saved roll film base measurement while keeping roll settings."""
        self.require_precalibration()
        generation = self.project_generation
        if self.roll_negative_service.clear_measurement():
            log_status(LOGGER, "NKCOLOR_ROLL_NEGATIVE", "cleared", generation=generation)
            self._rebuild_derived_pixels(generation)
        return self.roll_negative_status()

    def _item_density_bounds(self, item: Dict[str, object]) -> np.ndarray:
        """Measure representative scan pixels for the shared density axis."""
        image_path = Path(item["image"])
        scan_hash = str(item.get("scan_hash") or "")
        prepared = self._prepared_previews(Path(item["path"])) if item.get("path") else None
        if prepared is not None and "thumbnail" in prepared.sources:
            pixels = np.asarray(prepared.sources["thumbnail"])[..., :3]
            dtype_max = float(np.iinfo(pixels.dtype).max)
            source_shape = pixels.shape
            if not scan_hash:
                scan_hash = file_sha256(image_path)
            crop_root = Path(item["metadata"]) / "nkcolor"
            crop_record = CropRecord(crop_root)
            autocrop = crop_record.load(image_path, scan_hash)
            if autocrop is None:
                autocrop = crop_record.load_or_detect(image_path, scan_hash, pixels)
            geometry = self._saved_geometry(item["id"])
            crop_bounds = recovery_raw_bounds(geometry, autocrop.bounds, source_shape)
            _full_bounds, reference = shared_relative_density_bounds(
                pixels, source_max=dtype_max
            )
            bounds, _reference = shared_relative_density_bounds(
                crop_normalized(pixels, crop_bounds),
                source_max=dtype_max,
                reference=reference,
            )
            return bounds

        try:
            source = np.asarray(tifffile.memmap(image_path, mode="r"))
        except (OSError, ValueError):
            source = np.asarray(tifffile.imread(image_path))
        if source.ndim != 3 or source.shape[2] < 3 or not np.issubdtype(source.dtype, np.integer):
            raise ValueError(f"{image_path} must contain integer RGB pixels")
        source = source[..., :3]
        height, width = source.shape[:2]
        step = max(1, int(np.ceil(np.sqrt((height * width) / 1_000_000.0))))
        pixels = np.ascontiguousarray(source[::step, ::step, :3])
        dtype_max = float(np.iinfo(source.dtype).max)
        manifest = None
        if item.get("nikon_available"):
            capture_path = Path(item["path"])
            manifest = CaptureBundle.load(
                capture_path,
                verify=False,
                cache_root=self._packed_cache_root(capture_path),
            ).manifest
            # Measure the scan as Nikon Scan's exposures would give it, as the
            # Nikon editor does. The rescale is per pixel.
            pixels = to_nikon_exposures(pixels, manifest)
            if not scan_hash:
                scan_hash = str(manifest["sha256"][manifest["scan"]["file"]])
        if not scan_hash:
            scan_hash = file_sha256(image_path)
        crop_root = Path(item["metadata"]) / "nkcolor"
        crop_record = CropRecord(crop_root)
        autocrop = crop_record.load(image_path, scan_hash)
        if autocrop is None:
            autocrop = crop_record.load_or_detect(image_path, scan_hash, pixels)
        geometry = self._saved_geometry(item["id"])
        crop_bounds = recovery_raw_bounds(geometry, autocrop.bounds, source.shape)
        _full_bounds, reference = shared_relative_density_bounds(
            pixels, source_max=dtype_max
        )
        bounds, _reference = shared_relative_density_bounds(
            crop_normalized(pixels, crop_bounds),
            source_max=dtype_max,
            reference=reference,
        )
        return bounds

    def _saved_geometry(self, capture_id: str) -> Dict[str, object]:
        state = self.shared_state_service.snapshot().state
        frame_edits = state.get("frame_edits", {})
        edit = frame_edits.get(f"capture:{capture_id}", {}) if isinstance(frame_edits, Mapping) else {}
        geometry = edit.get("geometry", {}) if isinstance(edit, Mapping) else {}
        return dict(geometry) if isinstance(geometry, Mapping) else {}

    @staticmethod
    def _crop_geometry_map(state: Dict[str, object]) -> Dict[str, object]:
        frame_edits = state.get("frame_edits", {})
        if not isinstance(frame_edits, dict):
            return {}
        return {
            key[len("capture:"):]: edit.get("geometry", {})
            for key, edit in frame_edits.items()
            if key.startswith("capture:")
            and isinstance(edit, dict)
            and isinstance(edit.get("geometry"), dict)
        }

    def _refresh_crop_density_bounds(self, capture_ids) -> None:
        changed = [str(value) for value in capture_ids]
        if not changed or not self.precalibration_enabled():
            return
        self.editor_service.invalidate_density_bounds()
        with self.capture_lock:
            for capture_id in changed:
                item = self.captures.get(capture_id)
                if item is not None:
                    item["density_bounds"] = None
            active_id = self.active_capture_id
        for capture_id in changed:
            with self.capture_lock:
                if capture_id not in self.captures:
                    continue
            context = self._prepare_capture_context(capture_id, banding=False)
            editor = context["editor"]
            autocrop = context["autocrop"]
            crop_bounds = recovery_raw_bounds(
                self._saved_geometry(capture_id),
                autocrop.bounds,
                editor.full_source_shape,
            )
            bounds = editor.density_bounds_for_crop(crop_bounds)
            with context["histogram_cache"]["lock"]:
                context["histogram_cache"]["values"].clear()
            with self.capture_lock:
                item = self.captures.get(capture_id)
                if item is not None:
                    item["density_bounds"] = bounds.tolist()
        self.editor_service.invalidate_density_bounds()
        self._prepared_density_bounds()

    def project_density_bounds(self) -> np.ndarray:
        """Return one per-channel density range for all negative images: the
        measured range, its top raised to the shared density curves' highest
        output (user direction, 2026-11-23: a curve clipped at the top of its
        axis flattened 014's clouds; ``density_curves.room_for_curves``).

        With pre-calibration off nothing is measured: the unused axis.
        """
        measured = self.measured_density_bounds()
        if not self.precalibration_enabled():
            return measured
        state = self.shared_state_service.snapshot().state or {}
        edit = state.get("edit") if isinstance(state, Mapping) else None
        curves = edit.get("density_curves") if isinstance(edit, Mapping) else None
        if not isinstance(curves, Mapping) or not curves:
            return measured
        return density_curves.room_for_curves(measured, curves).astype(np.float32)

    def measured_density_bounds(self) -> np.ndarray:
        """The density range the negative images' pixels span: the lowest
        and highest measured point of any image, one range for all
        channels. With pre-calibration off nothing is measured: the unused
        axis.
        """
        if not self.precalibration_enabled():
            return np.asarray(NIKON_ONLY_DENSITY_BOUNDS, dtype=np.float32)

        def build() -> np.ndarray:
            with self.capture_lock:
                items = [
                    dict(item) for item in self.captures.values()
                    if not item.get("hidden")
                    and item.get("process") == "negative"
                    and item.get("process") != "unreadable"
                ]
                active_id = self.active_capture_id
                active_editor = self.editor
                active_autocrop = self.autocrop
            ranges = []
            for item in items:
                prepared_bounds = item.get("density_bounds")
                if prepared_bounds is not None:
                    ranges.append(
                        np.asarray(prepared_bounds, dtype=np.float32).reshape(3, 2)
                    )
                elif (
                    item["id"] == active_id
                    and active_editor is not None
                    and active_autocrop is not None
                ):
                    crop_bounds = recovery_raw_bounds(
                        self._saved_geometry(str(item["id"])),
                        active_autocrop.bounds,
                        active_editor.full_source_shape,
                    )
                    ranges.append(
                        active_editor.density_bounds_for_crop(crop_bounds)
                    )
                else:
                    computed = self._item_density_bounds(item)
                    ranges.append(computed)
                    with self.capture_lock:
                        live = self.captures.get(str(item["id"]))
                        if live is not None and live.get("density_bounds") is None:
                            live["density_bounds"] = computed.tolist()
            if not ranges:
                crop_bounds = (
                    recovery_raw_bounds(
                        self._saved_geometry(str(active_id)),
                        active_autocrop.bounds,
                        active_editor.full_source_shape,
                    )
                    if active_editor is not None
                    and active_autocrop is not None
                    and active_id is not None
                    else None
                )
                ranges = [
                    active_editor.density_bounds_for_crop(crop_bounds)
                    if crop_bounds is not None
                    else np.asarray(((0.0, 1.0),) * 3, dtype=np.float32)
                ]
            stacked = np.stack(ranges)
            bounds = np.column_stack((stacked[:, :, 0].min(axis=0), stacked[:, :, 1].max(axis=0)))
            bounds[:, 1] = np.maximum(bounds[:, 1], bounds[:, 0] + 1e-6)
            return bounds.astype(np.float32)

        return self.editor_service.get_or_build_density_bounds(build)

    def _prepared_density_bounds(self) -> Optional[np.ndarray]:
        """Build the shared range when every negative image is prepared."""
        with self.capture_lock:
            items = [
                item for item in self.captures.values()
                if not item.get("hidden") and item.get("process") == "negative"
            ]
            if not items or any(item.get("density_bounds") is None for item in items):
                return None
            stacked = np.stack(
                [np.asarray(item["density_bounds"], dtype=np.float32).reshape(3, 2) for item in items]
            )
            bounds = np.column_stack(
                (stacked[:, :, 0].min(axis=0), stacked[:, :, 1].max(axis=0))
            ).astype(np.float32)
            bounds[:, 1] = np.maximum(bounds[:, 1], bounds[:, 0] + 1e-6)
        self.editor_service.set_density_bounds(bounds)
        return bounds.copy()

    def _publish_project_density_ready(self, generation: int) -> None:
        """Invalidate thumbnail URLs once when the shared range becomes complete."""
        bounds = self._prepared_density_bounds()
        if bounds is None:
            return
        with self.capture_lock:
            if generation != self.project_generation:
                return
            if not self.editor_service.mark_density_published(generation):
                return
            self.thumbnail_service.clear()
            for item in self.captures.values():
                if item.get("prepared") and not item.get("hidden"):
                    item["thumbnail_final"] = False
                    item["thumbnail_version"] = int(item.get("thumbnail_version", 0)) + 1

    def current_histograms(
        self,
        wait_for_project: bool = True,
        capture_id: Optional[str] = None,
    ) -> Dict[str, object]:
        """Measure one frame while using the folder-wide density axis."""
        self.require_precalibration()
        resolved_id, context = self.resolve_capture_context(capture_id)
        editor = None if context is None else context.get("editor")
        histogram_cache = None if context is None else context.get("histogram_cache")
        autocrop = None if context is None else context.get("autocrop")
        if editor is None or resolved_id is None:
            raise RuntimeError("no capture is open")
        bounds = self._prepared_density_bounds()
        if bounds is None:
            if not wait_for_project:
                return {"capture_id": resolved_id, "pending": True}
            bounds = self.project_density_bounds()
        crop_bounds = recovery_raw_bounds(
            self._saved_geometry(resolved_id), autocrop.bounds, editor.full_source_shape
        )
        # The density axis shows the negative after the frame's roll conversion
        conversion = getattr(editor, "roll_conversion", None)
        converted = "off" if conversion is None else conversion.fingerprint()
        cache_key = np.asarray(bounds, dtype=np.float32).tobytes() + np.asarray(
            crop_bounds, dtype=np.float32
        ).tobytes() + converted.encode("utf-8")
        if histogram_cache is None:
            payload = editor.histograms(density_bounds=bounds, crop_bounds=crop_bounds)
        else:
            with histogram_cache["lock"]:
                payload = histogram_cache["values"].get(cache_key)
                if payload is None:
                    payload = editor.histograms(density_bounds=bounds, crop_bounds=crop_bounds)
                    histogram_cache["values"][cache_key] = payload
        result = dict(payload)
        result["capture_id"] = resolved_id
        return result

    def current_analysis_image(
        self, capture_id: Optional[str] = None
    ) -> tuple[bytes, Dict[str, object]]:
        """Return the captured Nikon meter image and its original rectangle."""
        resolved_id, context = self.resolve_capture_context(capture_id)
        editor = None if context is None else context.get("editor")
        if not isinstance(editor, NikonEditSession) or resolved_id is None:
            raise RuntimeError("the open image has no Nikon analysis capture")
        height, width = editor.meter_pixels.shape[:2]
        return encode_jpeg(display_negative(editor.meter_pixels), quality=90), {
            "capture_id": resolved_id,
            "shape": [height, width],
            "default_rect": list(editor.default_analysis_rectangle()),
        }

    def current_pixel_probe(self, payload: Dict[str, object]) -> Dict[str, object]:
        """Read one scan point without starting an image render."""
        requested_id = payload.get("capture_id")
        resolved_id, context = self.resolve_capture_context(
            str(requested_id) if requested_id else None
        )
        editor = None if context is None else context.get("editor")
        autocrop = None if context is None else context.get("autocrop")
        if editor is None or autocrop is None or resolved_id is None:
            raise RuntimeError("no capture is open")
        bounds = np.asarray(payload.get("density_bounds"), dtype=np.float32).reshape(3, 2)
        geometry = payload.get("geometry")
        if not isinstance(geometry, dict):
            raise ValueError("geometry is required")
        raw_x, raw_y = displayed_point_to_raw(
            payload.get("point"), geometry, autocrop.bounds, editor.full_source_shape
        )
        return {
            "capture_id": resolved_id,
            "density": editor.density_at(raw_x, raw_y, bounds),
        }

    def precalibration_point(self, payload: Dict[str, object]) -> Dict[str, object]:
        """One point of a Pre-calibration card (user request, 2026-11-23:
        "hover a spot in the clouds, see where those clouds are on the curves
        tool"; "make sure the droppers are temp adjusted").

        The point is read in the frame's own editor, which carries the
        frame's roll conversion: its light and film process correction, as
        Neutralize reads its frames. ``point`` is on the card, which shows
        the frame's saved crop and turns. The density is the median of a
        small square (``PRECAL_POINT_RADIUS``).
        """
        capture_id = str(payload["capture_id"])
        bounds = np.asarray(payload["density_bounds"], dtype=np.float64).reshape(3, 2)
        context = self._prepare_capture_context(capture_id)
        editor, autocrop = context["editor"], context["autocrop"]
        geometry = {**self._saved_geometry(capture_id), "debug_crop": False}
        raw_x, raw_y = displayed_point_to_raw(
            payload["point"], geometry, autocrop.bounds, editor.full_source_shape
        )
        return {
            "capture_id": capture_id,
            "density": editor.density_at(raw_x, raw_y, bounds, radius=PRECAL_POINT_RADIUS),
        }

    def scanner_strip_thumbnail(self) -> Optional[bytes]:
        """Encode one bounded strip image for instant browser-side frame positioning."""
        return self.scan_service.strip_thumbnail()

    def _forget_capture_state(self, capture_id: str) -> None:
        """Forget everything held in memory for one image id.

        The id comes from the file path. A new scan that takes a deleted or
        replaced image's name has the same id, so nothing of the old pixels
        may stay (user report, 2026-11-18). The saved edits stay with the
        name.
        """
        if hasattr(self, "persisted_image_signatures"):
            self.persisted_image_signatures.pop(capture_id, None)
        if hasattr(self, "editor_service"):
            self.editor_service.remove_context(capture_id)
        if hasattr(self, "thumbnail_service"):
            self.thumbnail_service.invalidate_capture(capture_id)
        applicable = getattr(self, "_banding_applicable", None)
        if applicable is not None:
            for key in [key for key in applicable if key[0] == capture_id]:
                applicable.pop(key, None)

    def delete_capture(self, capture_id: str) -> Dict[str, object]:
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None:
                raise ValueError("unknown scan")
            if item.get("preview"):
                raise ValueError("scanner previews disappear when the strip is ejected")
            if self.project is None:
                raise ValueError("open the scan folder before deleting a scan")
            data_folder = getattr(self, "library", self.project.sidecar)
            trash = data_folder / "trash" / f"{int(time.time())}-{capture_id}"
            trash.mkdir(parents=True, exist_ok=False)
            image = Path(item["image"]).resolve()
            metadata = Path(item.get("metadata") or self.project.metadata_for(image)).resolve()
            project_root = self.project.root.resolve()
            if image.parent != project_root:
                raise ValueError("the scan is outside the open folder")
            shutil.move(str(image), str(trash / image.name))
            if metadata.exists() and metadata.parent == self.project.sidecar.resolve():
                shutil.move(str(metadata), str(trash / "metadata"))
            self.captures.pop(capture_id, None)
            self._forget_capture_state(capture_id)
            if hasattr(self, "scan_service"):
                self.scan_service.forget_capture(capture_id, image)
            if hasattr(self, "editor_service"):
                self.editor_service.invalidate_density_bounds()
            self._clear_active_capture_locked(capture_id)
        return {
            "deleted": capture_id,
            "recoverable_from": str(trash),
            "active_capture_id": self.active_capture_id,
            "library": self.library_items(),
        }

    def _export_edit(
        self, item: Dict[str, object], requested: object
    ) -> Dict[str, object]:
        """The edit one export renders.

        The browser sends only image ids. An empty edit means: use the edit
        the server already holds for this image (its saved frame edit, the
        roll's pre-calibration and the density bounds). A non-empty edit from
        an older client is used as sent.
        """
        if isinstance(requested, Mapping) and requested:
            return dict(requested)
        payload = self._editor_payload_for_item(item)
        return {
            key: value
            for key, value in payload.items()
            if not key.startswith("_") and key != "edit_preview_pixels"
        }

    def snapshot_export_context(self, data: Mapping[str, object]) -> Dict[str, object]:
        """Freeze project, roll conversion, and item metadata before export runs.

        Switching to another folder mid-export replaces ``self.captures`` and
        rebinds ``self.roll_negative_service``; snapshotting up front keeps an
        in-flight export isolated to the folder it started from.
        """
        requested_items = data.get("items", [])
        shared_state = _clone_json(self.shared_state_service.snapshot().state)
        default_banding = _default_banding(shared_state)
        project_root = None if self.project is None else self.project.root
        items_snapshot: Dict[str, Dict[str, object]] = {}
        needs_roll_dmax = False
        if isinstance(requested_items, list):
            for requested_item in requested_items:
                if not isinstance(requested_item, Mapping):
                    continue
                capture_id = str(requested_item.get("id", ""))
                with self.capture_lock:
                    source_item = self.captures.get(capture_id)
                    if source_item is None or source_item.get("hidden"):
                        continue
                    item = dict(source_item)
                capture_path = Path(item["path"])
                requested_edit = self._export_edit(item, requested_item.get("edit"))
                banding = None
                if (
                    item.get("nikon_available")
                    and isinstance(requested_edit, Mapping)
                    and requested_edit.get("banding_correction", default_banding) is True
                ):
                    banding = self._banding_transform(item, capture_path)
                payload = (
                    self.render_payload(dict(requested_edit))
                    if isinstance(requested_edit, Mapping)
                    else {}
                )
                _resolve_ls5000_black(payload, shared_state)
                roll_conversion = (
                    self._roll_conversion_for_item(item)
                    if item.get("nikon_available")
                    else None
                )
                if (
                    item.get("nikon_available")
                    and EditSettings.from_mapping(payload).optical_dust_detect
                    and getattr(roll_conversion, "dmax", None) is None
                ):
                    needs_roll_dmax = True
                items_snapshot[capture_id] = {
                    "item": item,
                    "roll_conversion": roll_conversion,
                    "packed_cache_root": self._packed_cache_root(capture_path),
                    "banding": banding,
                    "payload": payload,
                }
        roll_dmax = self._resolve_roll_dmax() if needs_roll_dmax else None
        return {
            "project_root": project_root,
            "shared_state": shared_state,
            "roll_dmax": None if roll_dmax is None else roll_dmax.tolist(),
            "items": items_snapshot,
        }

    def cancel_export(self) -> Dict[str, object]:
        """Request cancellation of any export currently in progress."""
        cancelled = self.export_service.cancel_active()
        log_status(
            LOGGER,
            "NKCOLOR_EXPORT",
            "cancel-requested",
            active=cancelled,
        )
        return {"state": "cancelling" if cancelled else "idle"}

    def export_images(
        self,
        data: Dict[str, object],
        work_context: Optional[WorkContext] = None,
        *,
        snapshot: Optional[Mapping[str, object]] = None,
    ) -> Dict[str, object]:
        """Render selected captures at full precision and write final files."""
        started = time.perf_counter()
        export_id = uuid.uuid4().hex[:12]
        requested_items = data.get("items", [])
        if snapshot is None:
            snapshot = self.snapshot_export_context(data)
        snapshot_items = snapshot.get("items", {}) if isinstance(snapshot, Mapping) else {}
        snapshot_roll_dmax = snapshot.get("roll_dmax") if isinstance(snapshot, Mapping) else None
        project_root = snapshot.get("project_root") if isinstance(snapshot, Mapping) else (
            None if self.project is None else self.project.root
        )
        log_status(
            LOGGER,
            "NKCOLOR_EXPORT",
            "start",
            export_id=export_id,
            images=len(requested_items) if isinstance(requested_items, list) else 0,
            format=data.get("format"),
            bit_depth=data.get("bit_depth"),
        )

        def render_item(requested_item, bit_depth, progress):
            profile = progress.export_profile
            stage_started = time.perf_counter()
            capture_id = str(requested_item.get("id", ""))
            frozen = snapshot_items.get(capture_id) if isinstance(snapshot_items, Mapping) else None
            if frozen is not None:
                item = dict(frozen["item"])
                roll_conversion = frozen["roll_conversion"]
                packed_cache_root = frozen["packed_cache_root"]
                banding = frozen["banding"]
                payload = _clone_json(frozen["payload"])
            else:
                with self.capture_lock:
                    source_item = self.captures.get(capture_id)
                    if source_item is None or source_item.get("hidden"):
                        raise ValueError("an export image is no longer available")
                    item = dict(source_item)
                capture_path = Path(item["path"])
                requested_edit = self._export_edit(item, requested_item.get("edit"))
                banding = (
                    self._banding_transform(item, capture_path)
                    if item.get("nikon_available")
                    and isinstance(requested_edit, dict)
                    and requested_edit.get(
                        "banding_correction",
                        _default_banding(self.shared_state_service.snapshot().state),
                    ) is True
                    else None
                )
                roll_conversion = (
                    self._roll_conversion_for_item(item)
                    if item.get("nikon_available")
                    else None
                )
                packed_cache_root = self._packed_cache_root(capture_path)
                payload = self.render_payload(requested_edit) if isinstance(requested_edit, dict) else {}
                _resolve_ls5000_black(payload, self.shared_state_service.snapshot().state)
            if item.get("process") == "unreadable":
                raise ValueError(str(item.get("warning") or "the TIFF cannot be read"))
            profile.add("item_lookup", (time.perf_counter() - stage_started) * 1000.0)

            image_path = Path(item["image"])
            capture_path = Path(item["path"])
            stage_started = time.perf_counter()
            if item.get("nikon_available"):
                editor = NikonEditSession(
                    capture_path,
                    cache_root=packed_cache_root,
                    roll_conversion=roll_conversion,
                    raw_transform=banding,
                    source_revision=BANDING_REVISION if banding is not None else "raw",
                    preview_qualities=(),
                )
                if EditSettings.from_mapping(payload).optical_dust_detect:
                    if snapshot_roll_dmax is not None:
                        editor.set_roll_dmax(np.asarray(snapshot_roll_dmax, dtype=np.float64))
                    else:
                        self._ensure_editor_roll_dmax(editor)
                profile.add("editor_open", (time.perf_counter() - stage_started) * 1000.0)
                scan = editor.bundle.manifest["scan"]
                scan_hash = editor.bundle.manifest["sha256"][scan["file"]]
            else:
                editor = FileEditSession(
                    image_path,
                    str(item["process"]),
                    slide=item.get("slide"),
                )
                profile.add("editor_open", (time.perf_counter() - stage_started) * 1000.0)
                stage_started = time.perf_counter()
                scan_hash = file_sha256(image_path)
                profile.add("source_hash", (time.perf_counter() - stage_started) * 1000.0)
            try:
                stage_started = time.perf_counter()
                crop_root = Path(item["metadata"]) / "nkcolor"
                detected = CropRecord(crop_root).load_or_detect(
                    image_path, scan_hash, editor.full_source
                ).bounds
                profile.add("crop_analysis", (time.perf_counter() - stage_started) * 1000.0)

                if not editor.cms_supported:
                    payload["cms"] = False
                # The export follows the frame's colour fringe setting. A frame
                # never measured is measured now.
                payload = self.resolve_fringe(
                    payload, capture_id, schedule=False, wait=True, scan_hash=str(scan_hash)
                )
                output = render_export_pixels(
                    editor,
                    payload,
                    detected,
                    bit_depth,
                    progress=progress,
                    profile=profile,
                )
                return output, item, image_path
            finally:
                if hasattr(editor, "release_full_source"):
                    editor.release_full_source(transformed=True)

        try:
            result = self.export_service.export(
                data,
                project_root=project_root,
                render_item=render_item,
                work_context=work_context,
                export_id=export_id,
            )
        except ExportCancelledError:
            log_status(
                LOGGER,
                "NKCOLOR_EXPORT",
                "cancelled",
                export_id=export_id,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
            raise
        except Exception as error:
            log_status(
                LOGGER,
                "NKCOLOR_EXPORT",
                "failed",
                level=logging.ERROR,
                export_id=export_id,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
                error=str(error),
            )
            raise
        log_status(
            LOGGER, "NKCOLOR_EXPORT", "done",
            export_id=export_id,
            files=len(result.get("files", [])) if isinstance(result, Mapping) else None,
            elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )
        return result

    def start_scan(self, options: Dict[str, object]) -> Dict[str, object]:
        options = dict(options)
        frame_table_items = list(options.pop("frame_table_items", []))
        frame_rects = [
            {"frame": int(item["frame"]), "rect": list(item["rect"])}
            for item in frame_table_items
            if isinstance(item.get("rect"), (list, tuple)) and len(item["rect"]) == 4
        ]
        if frame_rects:
            options["frame_rects"] = frame_rects
            options["base_density"] = frame_table_base_density(frame_table_items)
        requested = str(options.get("scan_folder", "")).strip()
        destination = self._scan_destination(requested)
        frame_items = [dict(item) for item in options.get("frame_items", [])]
        conflicts = self.scan_name_conflicts({**options, "frame_items": frame_items})
        if conflicts and not bool(options.get("overwrite_existing", False)):
            raise ScanNameConflict(conflicts)
        destination.mkdir(parents=True, exist_ok=True)
        if self.project is None:
            self.open_project(destination, select_first=False)
        replacement_ids = set()
        overwritten_ids = set()
        conflict_paths = {Path(path).resolve() for path in conflicts}
        for position, record in self._scan_replacements(
            destination, options, frame_items
        ).items():
            frame_items[position]["_replacement"] = record
            replacement_ids.add(record["capture_id"])
        with self.capture_lock:
            if bool(options.get("overwrite_existing", False)):
                overwritten_ids.update(
                    capture_id
                    for capture_id, existing in self.captures.items()
                    if Path(existing["image"]).resolve() in conflict_paths
                )
        with self.capture_lock:
            if self.active_capture_id in replacement_ids | overwritten_ids:
                self._reopen_after_scan.add(self.active_capture_id)
                self._clear_active_capture_locked(self.active_capture_id)
        for capture_id in replacement_ids | overwritten_ids:
            self._forget_capture_state(capture_id)
        options["frame_items"] = frame_items
        options["scan_folder"] = str(destination)
        return self.scan_service.queue_scan(options)

    def browse_folders(self, requested: str = "") -> Dict[str, object]:
        current = Path(requested).expanduser() if requested else (
            self.project.root if self.project else Path.home()
        )
        current = current.resolve()
        if current.is_file():
            current = current.parent
        while not current.is_dir() and current.parent != current:
            current = current.parent
        if not current.is_dir():
            raise NotADirectoryError(current)
        folders = []
        for child in sorted(current.iterdir(), key=lambda path: path.name.lower()):
            try:
                if child.is_dir() and child.name != "metadata":
                    info = child.stat()
                    created = getattr(info, "st_birthtime", None)
                    if created is None:
                        created = getattr(info, "st_ctime", None)
                    folders.append({
                        "name": child.name,
                        "path": str(child.resolve()),
                        "created_at": float(created) if created is not None else None,
                    })
            except OSError:
                continue
        parent = current.parent
        breadcrumbs = []
        cursor = current
        while True:
            breadcrumbs.append({
                "name": cursor.name or cursor.anchor or str(cursor),
                "path": str(cursor),
            })
            if cursor.parent == cursor:
                break
            cursor = cursor.parent
        breadcrumbs.reverse()

        places = []
        seen = set()

        def add_place(name: str, path: Path) -> None:
            try:
                resolved = path.expanduser().resolve()
                available = resolved.is_dir()
            except OSError:
                return
            key = os.path.normcase(str(resolved))
            if key in seen or not available:
                return
            seen.add(key)
            places.append({"name": name, "path": str(resolved)})

        home = Path.home()
        add_place("Home", home)
        if self.project is not None:
            add_place("Current project", self.project.root)
        for name in ("Desktop", "Documents", "Downloads", "Pictures"):
            add_place(name, home / name)
        if os.name == "nt":
            for code in range(ord("A"), ord("Z") + 1):
                drive = Path(f"{chr(code)}:\\")
                add_place(f"{chr(code)}:", drive)
        else:
            add_place("Computer", Path("/"))
            volumes = Path("/Volumes")
            if volumes.is_dir():
                for volume in sorted(volumes.iterdir(), key=lambda path: path.name.lower()):
                    add_place(volume.name, volume)
        return {
            "path": str(current),
            "parent": None if parent == current else str(parent),
            "folders": folders,
            "breadcrumbs": breadcrumbs,
            "places": places,
            "writable": os.access(current, os.W_OK),
        }

    def create_folder(self, parent: str, name: str) -> Dict[str, object]:
        clean = str(name).strip()
        if not clean or clean in (".", "..") or "/" in clean or "\\" in clean:
            raise ValueError("enter one folder name")
        root = Path(parent).expanduser().resolve()
        if not root.is_dir():
            raise NotADirectoryError(root)
        target = root / clean
        target.mkdir()
        return self.browse_folders(str(target))

    def _prepare_lock(self, capture_id: str) -> threading.Lock:
        return self.editor_service.prepare_lock(capture_id)

    def _editor_payload_for_item(self, item: Dict[str, object]) -> Dict[str, object]:
        saved = self.shared_state_service.snapshot().to_mapping()["state"]
        edit_key = f"capture:{item['id']}"
        frame_edits = saved.get("frame_edits", {})
        payload = dict(frame_edits.get(edit_key, {})) if isinstance(frame_edits, dict) else {}
        _resolve_ls5000_black(payload, saved)
        if item.get("frame_rotation") is not None:
            geometry = dict(payload.get("geometry", {}))
            geometry.setdefault("quarter_turns", scanner_quarter_turns(item["frame_rotation"]))
            payload["geometry"] = geometry
        if self.precalibration_enabled():
            shared_edit = saved.get("edit", {})
            if isinstance(shared_edit, dict):
                for key in SHARED_EDIT_KEYS:
                    if key in shared_edit:
                        payload[key] = shared_edit[key]
            bounds = self._prepared_density_bounds()
            if bounds is None and item.get("density_bounds") is not None:
                bounds = np.asarray(item["density_bounds"], dtype=np.float32).reshape(3, 2)
            if bounds is not None:
                payload["density_bounds"] = bounds.tolist()
        else:
            payload = nikon_only_payload(payload)
        preferences = saved.get("preferences", {})
        if isinstance(preferences, dict):
            payload["edit_preview_pixels"] = _bounded_int(
                preferences.get("editPreviewPixels"), 1800, 600, 2400
            )
        if not item.get("nikon_available"):
            payload["cms"] = False
        else:
            if item.get("process") == "negative":
                conversion = self._roll_conversion_for_item(item)
                payload["_roll_conversion"] = "off" if conversion is None else conversion.fingerprint()
            capture = Path(str(item["path"]))
            if capture.is_file():
                stat = capture.stat()
                payload["_capture_revision"] = f"{stat.st_size}:{stat.st_mtime_ns}"
            else:
                manifest = capture / "manifest.json"
                if manifest.is_file():
                    payload["_capture_revision"] = file_sha256(manifest)
        return payload

    def _banding_enabled(self, capture_id: str) -> bool:
        """Whether the image's edit has banding correction on (Edit tab, 2026-11-03)."""
        override = self._banding_overrides.get(capture_id)
        if override is not None:
            return override
        state = self.shared_state_service.snapshot().state
        frame_edits = state.get("frame_edits", {})
        edit = frame_edits.get(f"capture:{capture_id}", {}) if isinstance(frame_edits, Mapping) else {}
        if not isinstance(edit, Mapping):
            return False
        if "banding_correction" not in edit:
            # No choice saved: the Defaults preference, on unless turned off
            # (user direction, 2026-11-03: on by default for every multi-line scan)
            return _default_banding(state)
        return edit.get("banding_correction") is True

    def _banding_applies(self, capture_id: str) -> bool:
        """Whether the capture is a Nikon scan read multi-line, by nkscan's CCD record."""
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden") or not item.get("nikon_available"):
                return False
            capture = Path(item["path"])
        key = (capture_id, str(capture))
        known = self._banding_applicable.get(key)
        if known is not None:
            return known
        try:
            bundle = CaptureBundle.load(
                capture, verify=False, cache_root=self._packed_cache_root(capture)
            )
            applies = _scan_read_multi_line(bundle)
        except (OSError, ValueError, KeyError, TypeError):
            applies = False
        self._banding_applicable[key] = applies
        return applies

    def _banding_transform(self, item: Mapping[str, object], capture: Path):
        """The per-frame banding correction for one capture.

        None for a scan not known to be read multi-line
        (``_scan_read_multi_line``).

        The measurement is cached beside the image's other app data and is
        tied to the scan's hash.
        """
        capture_id = str(item.get("id") or "")
        key = (capture_id, str(capture))
        known_multi_line = self._banding_applicable.get(key) if capture_id else None
        if known_multi_line is False:
            return None
        bundle = CaptureBundle.load(capture, verify=False, cache_root=self._packed_cache_root(capture))
        hashes = bundle.manifest.get("sha256", {})
        if known_multi_line is None:
            known_multi_line = _scan_read_multi_line(bundle)
            if capture_id:
                self._banding_applicable[key] = known_multi_line
        if not known_multi_line:
            return None
        scan_hash = str(hashes.get(bundle.manifest["scan"]["file"], ""))
        cache = Path(item["metadata"]) / "nkcolor" / "banding-frame.json"

        def transform(rgb: np.ndarray) -> np.ndarray:
            measured = None
            try:
                saved = json.loads(cache.read_text())
                if saved.get("scan_sha256") == scan_hash:
                    measured = banding_frame.FrameBanding.from_mapping(saved["measurement"])
                    if tuple(measured.shape) != tuple(rgb.shape[:2]):
                        measured = None
            except (OSError, ValueError, KeyError, TypeError):
                measured = None
            if measured is None:
                measured = banding_frame.measure(rgb)
                try:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_text(json.dumps({
                        "scan_sha256": scan_hash,
                        "measurement": measured.to_mapping(),
                    }))
                except OSError as error:
                    LOGGER.warning("banding measurement cache not written: %s", error)
            return banding_frame.apply(rgb, measured)

        return transform

    def _fringe_frame(
        self, capture_id: Optional[str], scan_hash: Optional[str] = None
    ) -> Optional[lens_correction.FringeFrame]:
        if not capture_id:
            return None
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden") or item.get("process") == "unreadable":
                return None
            item = dict(item)
        scan_hash = str(scan_hash or item.get("scan_hash") or "")
        if not scan_hash:
            return None
        return lens_correction.FringeFrame(
            capture_id=capture_id,
            name=str(item.get("name", capture_id)),
            scan_hash=scan_hash,
            cache_path=Path(item["metadata"]) / "nkcolor" / lens_correction.CACHE_NAME,
        )

    def _fringe_render_key(self, frame: lens_correction.FringeFrame, payload: Mapping[str, object]) -> str:
        """The settings that change the picture the colour fringe measurement
        reads: every stage up to CMS, the banding correction and the roll's
        film conversion, for this scan."""
        with self.capture_lock:
            item = dict(self.captures.get(frame.capture_id) or {})
        banding = bool(item.get("nikon_available")) and self._banding_enabled(frame.capture_id) \
            and self._banding_applies(frame.capture_id)
        source = SourceKey(frame.capture_id, f"{frame.scan_hash}:{'banding' if banding else 'raw'}", "full")
        precalibration = PrecalibrationKey.from_payload(source, payload)
        inversion = InversionKey.from_payload(precalibration, payload)
        dee = DeeKey.from_payload(DragKey.from_payload(inversion, payload), payload)
        cms = CmsKey.from_payload(dee, payload)
        conversion = self._roll_conversion_for_item(item) if item else None
        fingerprint = "off" if conversion is None else conversion.fingerprint()
        return hashlib.sha256(repr((cms, fingerprint)).encode()).hexdigest()[:24]

    def resolve_fringe(
        self,
        payload: Mapping[str, object],
        capture_id: Optional[str],
        *,
        schedule: bool = True,
        wait: bool = False,
        scan_hash: Optional[str] = None,
    ) -> Dict[str, object]:
        """``payload`` with the colour fringe measurement it renders with.

        Only the server sets the measurement token. A frame with the
        correction on gets its measurement for these settings, or its last
        one while a new one runs; a frame never measured renders without the
        correction until its measurement is ready (``schedule``), or is
        measured now (``wait``, export).
        """
        result = dict(payload)
        result.pop(lens_correction.TOKEN, None)
        if not lens_correction.requested(result):
            return result
        frame = self._fringe_frame(capture_id, scan_hash)
        if frame is None:
            return result
        try:
            key = self._fringe_render_key(frame, result)
        except (TypeError, ValueError) as error:
            LOGGER.warning("The colour fringe settings of %s are not valid: %s", capture_id, error)
            return result
        token = self.fringe_service.token(frame, key, result, schedule=schedule, wait=wait)
        if token:
            result[lens_correction.TOKEN] = token
        return result

    def _fringe_picture(self, capture_id: str, payload: Dict[str, object]):
        """The frame's full-size picture after CMS, for the colour fringe
        measurement, from a session of its own so the open image keeps its
        session, and its pixels per 4000 dpi pixel."""
        with self.capture_lock:
            source_item = self.captures.get(capture_id)
            if source_item is None or source_item.get("hidden"):
                raise ValueError("the image is no longer available")
            item = dict(source_item)
        image_path = Path(item["image"])
        capture_path = Path(item["path"])
        if item.get("nikon_available"):
            banding = (
                self._banding_transform(item, capture_path)
                if self._banding_enabled(capture_id)
                else None
            )
            editor = NikonEditSession(
                capture_path,
                cache_root=self._packed_cache_root(capture_path),
                roll_conversion=self._roll_conversion_for_item(item),
                raw_transform=banding,
                source_revision=BANDING_REVISION if banding is not None else "raw",
            )
            scan = editor.bundle.manifest["scan"]
            scan_hash = editor.bundle.manifest["sha256"][scan["file"]]
        else:
            editor = FileEditSession(image_path, str(item["process"]), slide=item.get("slide"))
            scan_hash = str(item.get("scan_hash") or file_sha256(image_path))
        detected = CropRecord(Path(item["metadata"]) / "nkcolor").load_or_detect(
            image_path, scan_hash, editor.full_source
        ).bounds
        settings_payload = dict(payload)
        if not editor.cms_supported:
            settings_payload["cms"] = False
        parsed_settings = EditSettings.from_mapping(settings_payload)
        if parsed_settings.optical_dust_detect:
            self._ensure_editor_roll_dmax(editor)
        picture, _metadata = editor.render_full_base(
            parsed_settings,
            recovery_bounds=recovery_raw_bounds(
                settings_payload.get("geometry", {}), detected, editor.full_source_shape
            ),
        )
        return picture, lens_correction.picture_px(editor, picture.shape)

    def _fringe_changed(self, capture_id: str, state: str, measured: bool) -> None:
        """Publish a colour fringe measurement state; a new measurement makes
        the browser ask for the picture and the thumbnail again."""
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None:
                return
            item["fringe_state"] = state
            if measured:
                item["fringe_version"] = int(item.get("fringe_version") or 0) + 1
                item["thumbnail_version"] = int(item.get("thumbnail_version", 0)) + 1

    def set_banding_correction(self, capture_id: str, enabled: bool) -> Dict[str, object]:
        """Switch banding correction for one image and prepare its context."""
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden"):
                raise ValueError("unknown scan")
            self._banding_overrides[capture_id] = bool(enabled)
            active = capture_id == self.active_capture_id
        if active:
            self.open_capture(capture_id)
        else:
            self._prepare_capture_context(capture_id)
        return {"capture_id": capture_id, "banding_correction": bool(enabled)}

    def _restore_prepared_renders(
        self,
        item: Dict[str, object],
        context: Dict[str, object],
    ) -> None:
        if context.get("banding"):
            # Prepared renders are of the stored, uncorrected pixels
            return
        payload = self._editor_payload_for_item(item)
        source = Path(item["image"])
        cache = context["editor_preview_cache"]
        prepared_store, prepared_key = self._prepared_store_for(item)
        for apply_output in (False, True):
            if cache.has(payload, apply_output):
                continue
            prepared = prepared_store.load_render(prepared_key, source, payload, apply_output)
            if prepared is not None:
                image, metadata = prepared
                cache.prime(payload, apply_output, image, metadata)

    def _prepare_capture_context(
        self,
        capture_id: str,
        generation: Optional[int] = None,
        *,
        prepared_editor=None,
        operation_id: str = "",
        banding: Optional[bool] = None,
    ) -> Dict[str, object]:
        """Return the image's editing context, building it if needed.

        ``banding`` None follows the image's edit; False asks for the stored
        pixels (background preparation, which fills the shared prepared store).
        A corrected context is cached under its own key.
        """
        if generation is None:
            generation = self.project_generation
        if generation != self.project_generation:
            raise StaleProjectError("the project changed before image preparation")
        wants_banding = (
            self._banding_enabled(capture_id) if banding is None else bool(banding)
        ) and self._banding_applies(capture_id)
        cache_key = context_key(capture_id, banding=wants_banding)
        cached = self.editor_service.get_context(cache_key)
        if cached is not None:
            if operation_id:
                log_status(
                    LOGGER, "NKCOLOR_IMAGE_OPEN", "context-ready",
                    operation_id=operation_id, capture_id=capture_id, cache_layer="memory",
                )
            return cached
        with perf_trace.span("open.prepare-lock-wait", capture_id=capture_id):
            lock = self._prepare_lock(capture_id)
            lock.acquire()
        try:
            return self._prepare_capture_context_locked(
                capture_id, generation, cache_key, wants_banding,
                prepared_editor=prepared_editor, operation_id=operation_id,
            )
        finally:
            lock.release()

    def _prepare_capture_context_locked(
        self, capture_id, generation, cache_key, wants_banding, *, prepared_editor, operation_id,
    ) -> Dict[str, object]:
        cached = self.editor_service.get_context(cache_key)
        if cached is not None:
            if operation_id:
                log_status(
                    LOGGER, "NKCOLOR_IMAGE_OPEN", "context-ready",
                    operation_id=operation_id, capture_id=capture_id,
                    cache_layer="memory-after-wait",
                )
            return cached
        started = time.perf_counter()
        with self.capture_lock:
            if generation != self.project_generation:
                raise StaleProjectError("the project changed before image preparation")
            source_item = self.captures.get(capture_id)
            if source_item is None or source_item.get("hidden"):
                raise ValueError("unknown scan")
            if source_item.get("process") == "unreadable":
                raise ValueError(str(source_item.get("warning") or "the TIFF cannot be read"))
            item = dict(source_item)
            active_id = self.active_capture_id
            project = self.project
            prepared_store, prepared_key = self._prepared_store_for(item)
        # The frame's light decides its conversion. A light change during
        # this preparation clears the frame's contexts; the context built
        # here must not be stored over it (user report, 2026-11-25: 02-3
        # went back to its old light in the Edit tab).
        built_conversion = self._conversion_fingerprint(item)
        image = Path(item["image"])
        capture = Path(item["path"])
        if operation_id:
            log_status(
                LOGGER, "NKCOLOR_IMAGE_OPEN", "prepare-start",
                operation_id=operation_id, capture_id=capture_id,
                image=image.name, nikon=bool(item.get("nikon_available")),
            )
        transform = None
        if wants_banding and item.get("nikon_available"):
            with perf_trace.span("open.banding-transform", capture_id=capture_id):
                transform = self._banding_transform(item, capture)
        if transform is not None:
            # The scan-publication session holds the stored pixels. A
            # corrected session has its own prepared previews, under a key
            # of the banding format (2026-11-21: without them every first
            # open read and corrected the whole 360 MB scan, 8.6-35 s on the
            # Windows server).
            prepared_editor = None
            prepared_key = banding_prepared_key(prepared_key)
        with perf_trace.span("open.prepared-load", capture_id=capture_id) as traced:
            prepared = prepared_store.load(prepared_key, image)
            if traced is not None:
                traced["found"] = prepared is not None
        cache_layer = (
            "scan-publication"
            if prepared_editor is not None
            else "disk" if prepared is not None else "source"
        )
        if prepared_editor is not None:
            editor = prepared_editor
            if isinstance(editor, NikonEditSession):
                editor.set_roll_conversion(self._roll_conversion_for_item(item))
            scan_hash = str(item.get("scan_hash") or file_sha256(image))
            layout = getattr(editor, "layout", None)
            prepared = None
        elif item.get("nikon_available"):
            bundle = CaptureBundle.load(
                capture,
                verify=False,
                cache_root=self._packed_cache_root(capture),
            )
            frame_context = self.editor_service.get_or_create_nikon_context(
                capture_id,
                lambda: NikonFrameContext.from_capture(bundle, key=capture_id),
            )
            with perf_trace.span("open.editor", capture_id=capture_id, prepared=prepared is not None):
                editor = NikonEditSession(
                    capture,
                    preview_sources=None if prepared is None else prepared.sources,
                    preview_infrared_sources=(
                        None if prepared is None else prepared.infrared_sources
                    ),
                    density_bounds=None if prepared is None else prepared.density_bounds,
                    verify=False,
                    cache_root=self._packed_cache_root(capture),
                    bundle=bundle,
                    frame_context=frame_context,
                    roll_conversion=self._roll_conversion_for_item(item),
                    raw_transform=transform,
                    source_revision=BANDING_REVISION if transform is not None else "raw",
                    headroom_source=None if prepared is None else prepared.headroom,
                )
            scan = editor.bundle.manifest["scan"]
            scan_hash = str(editor.bundle.manifest["sha256"][scan["file"]])
            layout = None
        else:
            editor = FileEditSession(
                image,
                str(item["process"]),
                slide=item.get("slide"),
                preview_sources=None if prepared is None else prepared.sources,
                layout=None if prepared is None else prepared.layout,
                density_bounds=None if prepared is None else prepared.density_bounds,
            )
            scan_hash = str(item.get("scan_hash") or file_sha256(image))
            layout = editor.layout
        crop_root = Path(item["metadata"]) / "nkcolor"
        crop_record = CropRecord(crop_root)
        with perf_trace.span("open.autocrop", capture_id=capture_id):
            autocrop = crop_record.load(image, scan_hash)
            if autocrop is None:
                # Autocrop immediately reduces to 1800 px. Prefer the already-
                # built 1800 px editor preview over the 60M-pixel full scan
                # (saved ~6 s per LS-8000 frame in 2026-12-15 trace).
                if "editor" in editor.sources:
                    detect_source = editor.sources["editor"]
                else:
                    full_loaded = getattr(editor, "_full_source", None)
                    detect_source = (
                        full_loaded if full_loaded is not None else editor.full_source
                    )
                autocrop = crop_record.load_or_detect(image, scan_hash, detect_source)
        density_crop = recovery_raw_bounds(
            self._saved_geometry(capture_id),
            autocrop.bounds,
            editor.full_source_shape,
        )
        density_key = None
        if self.precalibration_enabled():
            density_key = _density_bounds_key(editor, density_crop, str(item["process"]))
            if (
                prepared is not None
                and prepared.density_bounds is not None
                and prepared.density_bounds_key == density_key
            ):
                # Same pixels, crop, roll conversion and code: measured
                # before. Measuring again was 39 % of each folder open's
                # prepare time on the Windows server (2026-11-12).
                density_bounds = np.asarray(prepared.density_bounds, dtype=np.float32)
            else:
                with perf_trace.span("open.density-bounds", capture_id=capture_id):
                    density_bounds = editor.density_bounds_for_crop(density_crop)
                if prepared is not None:
                    prepared_store.update_density_bounds(
                        prepared_key, image, density_bounds, density_key
                    )
            density_method = None
        else:
            # No pre-calibration code runs: the frame gets the unused axis
            density_bounds = np.asarray(NIKON_ONLY_DENSITY_BOUNDS, dtype=np.float32)
            density_method = NIKON_ONLY_DENSITY_METHOD
        if prepared is None:
            with perf_trace.span("open.prepared-save", capture_id=capture_id):
                prepared = prepared_store.save(
                    prepared_key,
                    image,
                    editor.sources,
                    density_bounds,
                    editor.full_source_shape,
                    layout,
                    infrared_sources=editor.infrared_sources,
                    density_bounds_method=density_method,
                    density_bounds_key=density_key,
                )
        if prepared_editor is not None:
            # Keep the already-built in-memory preview arrays instead of
            # reloading the .npy files just written to disk (saved ~3.5 s per
            # frame in 2026-12-15 trace).
            editor.sources = {
                name: np.asarray(editor.sources[name])
                for name in ("thumbnail", "editor")
                if name in editor.sources
            }
            editor.infrared_sources = {
                name: np.asarray(editor.infrared_sources[name])
                for name in ("thumbnail", "editor")
                if name in editor.infrared_sources
            }
        self._keep_headroom_grid(editor, prepared, prepared_store, prepared_key, image, transform, capture_id)
        # The previews are saved, so a corrected session gives up its full
        # scan too; Full detail corrects it again from the saved banding
        # measurement. Each corrected session kept 360 MB before.
        editor.release_full_source(transformed=prepared is not None)
        full_base_cache = FullBaseCache(
            editor,
            autocrop.bounds,
            progress=self.update_render_activity,
        )
        context = {
            "banding": transform is not None,
            "editor": editor,
            "autocrop": autocrop,
            "render_cache": RenderCache(editor, autocrop.bounds),
            "editor_preview_cache": EditorPreviewCache(
                editor, autocrop.bounds, full_base_cache=full_base_cache
            ),
            "full_base_cache": full_base_cache,
            "histogram_cache": {"lock": threading.Lock(), "values": {}},
        }
        context["crop_preview_cache"] = CropPreviewCache(
            editor, context["full_base_cache"]
        )
        context["raw_preview_cache"] = RawPreviewCache(editor, image, crop_root)
        # A problem the roll conversion worked around shows on the frame
        # and the frame still renders (user direction, 2026-11-07)
        conversion_warning = getattr(editor, "conversion_warning", None)
        render_warning = None if conversion_warning is None else conversion_warning()
        with self.capture_lock:
            if generation != self.project_generation:
                raise StaleProjectError("the project changed during image preparation")
            current = self.captures.get(capture_id)
            if current is None or current.get("hidden"):
                raise ValueError("the scan is no longer available")
            if Path(current["image"]) != Path(item["image"]):
                raise StaleProjectError("the scan changed during image preparation")
            # An in-place rescan writes to the same path and updates scan_hash.
            # Refuse to overwrite a newer rescan's state with an older preparation.
            initial_hash = item.get("scan_hash")
            current_hash = current.get("scan_hash")
            if initial_hash and current_hash and current_hash != initial_hash:
                raise StaleProjectError("the scan pixels changed during image preparation")
            conversion_changed = self._conversion_fingerprint(current) != built_conversion
            if not conversion_changed:
                current["render_warning"] = render_warning
                current["prepared"] = True
                current["cache_ready"] = True
                current["density_bounds"] = density_bounds.tolist()
                if not current_hash:
                    current["scan_hash"] = scan_hash
        if conversion_changed:
            # Build again with the frame's new conversion
            return self._prepare_capture_context_locked(
                capture_id, generation, cache_key, wants_banding,
                prepared_editor=None, operation_id=operation_id,
            )
        self._prepared_density_bounds()
        self._restore_prepared_renders(item, context)
        self.editor_service.put_context(cache_key, context)
        if self._conversion_fingerprint(item) != built_conversion:
            # The light changed between the check above and the store, and
            # its clearing may have run first: take this context out again
            self.editor_service.remove_context_key(cache_key, context)
            return self._prepare_capture_context_locked(
                capture_id, generation, cache_key, wants_banding,
                prepared_editor=None, operation_id=operation_id,
            )
        if operation_id:
            log_status(
                LOGGER, "NKCOLOR_IMAGE_OPEN", "context-ready",
                operation_id=operation_id,
                capture_id=capture_id,
                cache_layer=cache_layer,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
                full_pixels_retained=bool(getattr(editor, "full_pixels_retained", False)),
            )
        return context

    def _keep_headroom_grid(self, editor, prepared, prepared_store, prepared_key, image, transform, capture_id) -> None:
        """Save the highlight headroom grid with the prepared previews.

        Every render with highlight recovery reads it (2026-11-18: each
        Windows thumbnail page-faulted through the 360 MB scan for its own
        sample). With the full scan in memory the grid costs nothing; a
        frame prepared by an older build reads the grid's rows once, in the
        background, and keeps them.
        """
        # A corrected session saves its own grid, under its own key
        # (2026-11-21), from its corrected pixels.
        if not isinstance(editor, NikonEditSession) or prepared is None:
            return
        if prepared.headroom is not None:
            return
        if editor.full_pixels_retained:
            prepared_store.update_headroom(prepared_key, image, editor.headroom_grid())
            return

        def build(_context) -> None:
            prepared_store.update_headroom(prepared_key, image, editor.headroom_grid())

        self.work_queue.submit(
            f"Save highlight samples {self.capture_label(capture_id)}",
            WorkPriority.THUMBNAIL, build, category="thumbnail",
            key=f"headroom-grid:{capture_id}:{prepared_key}", group="background",
        )

    def _warm_prepared_capture(
        self, capture_id: str, generation: Optional[int] = None
    ) -> None:
        if generation is None:
            generation = self.project_generation
        # Preparation fills the shared store with the stored pixels.
        context = self._prepare_capture_context(capture_id, generation, banding=False)
        final_bounds = self._prepared_density_bounds() is not None
        with self.capture_lock:
            if generation != self.project_generation:
                raise StaleProjectError("the project changed during image cache work")
            item = dict(self.captures[capture_id])
        payload = self._editor_payload_for_item(item)
        source = Path(item["image"])
        cache = context["editor_preview_cache"]
        prepared_store, prepared_key = self._prepared_store_for(item)
        for apply_output in (False, True):
            prepared = prepared_store.load_render(
                prepared_key, source, payload, apply_output
            )
            if prepared is None:
                image, metadata = cache.get(payload, apply_output=apply_output)
                prepared_store.save_render(
                    prepared_key,
                    source,
                    payload,
                    apply_output,
                    image,
                    metadata,
                )
        self.capture_edited_thumbnail(capture_id, allow_unprepared=True)
        with self.capture_lock:
            if generation != self.project_generation:
                raise StaleProjectError("the project changed during image cache work")
            item = self.captures.get(capture_id)
            if item is not None and not item.get("hidden"):
                item["cache_ready"] = True
                item["cache_error"] = None
                item["thumbnail_version"] = int(item.get("thumbnail_version", 0)) + 1
                item["thumbnail_final"] = final_bounds

    def _mark_capture_prepare_failure(
        self,
        capture_id: str,
        error: BaseException,
        generation: Optional[int] = None,
    ) -> None:
        """Publish a terminal image error instead of leaving a dead pending card."""
        with self.capture_lock:
            if generation is not None and generation != self.project_generation:
                return
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden"):
                return
            item["process"] = "unreadable"
            item["warning"] = f"Could not open this packed TIFF: {error}"
            item["prepared"] = False
            item["cache_ready"] = False
            item["thumbnail_final"] = False

    def _verify_project_item_safely(
        self,
        project: Project,
        discovered: ProjectItem,
        generation: int,
    ) -> None:
        """Verify a usable packed TIFF later and publish any integrity failure."""
        try:
            project.verify_item(discovered.image)
        except Exception as error:
            with self.capture_lock:
                if generation != self.project_generation or self.project is not project:
                    return
                item = self.captures.get(discovered.id)
                if (
                    item is None
                    or item.get("hidden")
                    or str(item.get("scan_hash") or "") != str(discovered.scan_hash or "")
                ):
                    return
                item["process"] = "unreadable"
                item["warning"] = f"Packed TIFF integrity check failed: {error}"
                item["prepared"] = False
                item["cache_ready"] = False
                item["thumbnail_final"] = False
                self._clear_active_capture_locked(discovered.id)
                self.editor_service.remove_context(discovered.id)
                self.editor_service.invalidate_density_bounds()
            LOGGER.exception("packed image integrity check failed path=%s", discovered.image)
            raise

    def _mark_capture_cache_failure(
        self,
        capture_id: str,
        error: BaseException,
        generation: Optional[int] = None,
    ) -> None:
        """Keep an openable image available when only its preview cache fails."""
        with self.capture_lock:
            if generation is not None and generation != self.project_generation:
                return
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden"):
                return
            item["cache_ready"] = True
            item["cache_error"] = f"Could not cache this image preview: {error}"
            item["thumbnail_final"] = False

    def _prepare_and_warm_capture_safely(
        self, capture_id: str, generation: Optional[int] = None
    ) -> None:
        try:
            self._prepare_capture_context(capture_id, generation, banding=False)
            # Defer the background 480 MB full-scan banding rebuild while a
            # scan job is actively reading/writing scans on the same disk
            # (2026-12-15 trace: blocked select/precal-context for 30-96 s).
            scanner_busy = (
                getattr(self, "scan_service", None) is not None
                and self.scan_service.is_busy()
            )
            if (
                not scanner_busy
                and self._banding_enabled(capture_id)
                and self._banding_applies(capture_id)
            ):
                self._prepare_capture_context(capture_id, generation, banding=True)
        except StaleProjectError:
            return
        except Exception as error:
            self._mark_capture_prepare_failure(capture_id, error, generation)
            LOGGER.exception("could not open packed image %s", capture_id)
            raise
        try:
            self._prepared_density_bounds()
            self._warm_prepared_capture(capture_id, generation)
        except Exception as error:
            self._mark_capture_cache_failure(capture_id, error, generation)
            LOGGER.exception("could not cache packed image %s", capture_id)
            raise

    def _prepare_capture_safely(
        self, capture_id: str, generation: Optional[int] = None
    ) -> None:
        """Prepare source, crop, and density data without rendering a thumbnail."""
        try:
            self._prepare_capture_context(capture_id, generation, banding=False)
        except StaleProjectError:
            return
        except Exception as error:
            self._mark_capture_prepare_failure(capture_id, error, generation)
            LOGGER.exception("could not open packed image %s", capture_id)
            raise

    def _warm_prepared_capture_safely(self, capture_id: str) -> None:
        generation = self.project_generation
        try:
            self._warm_prepared_capture(capture_id, generation)
        except Exception as error:
            self._mark_capture_cache_failure(capture_id, error, generation)
            LOGGER.exception("could not cache packed image %s", capture_id)
            raise

    def _schedule_project_preparation(self, generation: int) -> None:
        with self.capture_lock:
            items = [
                (capture_id, str(item["name"]))
                for capture_id, item in self.captures.items()
                if not item.get("hidden") and item.get("process") != "unreadable"
            ]
        remaining = {capture_id for capture_id, _name in items}
        remaining_lock = threading.Lock()

        def prepare(capture_id: str) -> None:
            try:
                with self.capture_lock:
                    if generation != self.project_generation:
                        return
                self._prepare_capture_safely(capture_id, generation)
            finally:
                with remaining_lock:
                    remaining.discard(capture_id)
                    complete = not remaining
                if complete:
                    self._publish_project_density_ready(generation)

        for capture_id, name in items:
            self.work_queue.submit(
                f"Prepare {name}",
                WorkPriority.BACKGROUND,
                lambda _context, selected=capture_id: prepare(selected),
                category="image-cache",
                key=f"prepare-project:{generation}:{capture_id}",
                group="background",
            )

    def open_capture(
        self, capture_id: str, operation_id: str = "", *, follow: bool = False
    ) -> None:
        started = time.perf_counter()
        generation = self.project_generation
        log_status(
            LOGGER, "NKCOLOR_IMAGE_OPEN", "open-start",
            operation_id=operation_id, capture_id=capture_id, generation=generation,
        )
        stage = "prepare"
        try:
            context = (
                self._prepare_capture_context(
                    capture_id, generation, operation_id=operation_id
                )
                if operation_id
                else self._prepare_capture_context(capture_id, generation)
            )
            with self.capture_lock:
                selected_item = dict(self.captures[capture_id])
            stage = "restore-renders"
            restore_started = time.perf_counter()
            log_status(
                LOGGER, "NKCOLOR_IMAGE_OPEN", "restore-start",
                operation_id=operation_id, capture_id=capture_id,
            )
            self._restore_prepared_renders(selected_item, context)
            log_status(
                LOGGER, "NKCOLOR_IMAGE_OPEN", "restore-done",
                operation_id=operation_id, capture_id=capture_id,
                elapsed_ms=round((time.perf_counter() - restore_started) * 1000.0, 1),
            )
            if not follow:
                stage = "activate"
                with self.capture_lock:
                    self.project_service.select(capture_id, generation=generation)
                    self.editor_service.activate(capture_id, context)
        except Exception as error:
            log_status(
                LOGGER, "NKCOLOR_IMAGE_OPEN", "failed", level=logging.ERROR,
                operation_id=operation_id, capture_id=capture_id, failed_stage=stage,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
                error=str(error),
            )
            raise
        log_status(
            LOGGER, "NKCOLOR_IMAGE_OPEN", "open-done",
            operation_id=operation_id, capture_id=capture_id,
            elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )

    def capture_negative(self, capture_id: str, max_side: int = 0) -> tuple[bytes, str]:
        """Return one library negative as a packed TIFF and its file name.

        A troubleshooting download (user request, 2026-11-07). ``max_side``
        above zero sends a reduced copy whose long side fits it
        (``reduce_packed_tiff``); the Nikon evidence stays whole.
        """
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden"):
                raise ValueError("unknown scan")
            image = Path(str(item["image"]))
        if not is_packed_tiff(image):
            raise ValueError("only packed TIFF scans can be downloaded")
        stem = "".join(
            character if 32 <= ord(character) < 127 and character not in '"\\' else "_"
            for character in image.stem
        )
        with tifffile.TiffFile(image) as handle:
            long_side = max(int(value) for value in handle.pages[0].shape[:2])
        factor = 0 if max_side <= 0 else -(-long_side // int(max_side))
        if factor < 2:
            return image.read_bytes(), f"{stem}.tiff"
        with tempfile.TemporaryDirectory(prefix="nkcolor-negative-") as work:
            reduced = reduce_packed_tiff(image, Path(work) / "negative.tiff", factor)
            return reduced.path.read_bytes(), f"{stem} (1 in {factor}).tiff"

    def capture_thumbnail(self, capture_id: str) -> bytes:
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None:
                raise ValueError("unknown scan")
            if item.get("thumbnail_bytes"):
                return item["thumbnail_bytes"]
            snapshot = dict(item)
            active_id, active_context = self.active_context_snapshot()
        thumbnail = snapshot.get("thumbnail")
        if thumbnail and Path(thumbnail).is_file():
            return Path(thumbnail).read_bytes()
        sidecar_thumb: Optional[Path] = None
        if snapshot.get("metadata"):
            sidecar_thumb = Path(snapshot["metadata"]) / "nkcolor" / "thumbnail.jpg"
            if sidecar_thumb.is_file():
                cached = sidecar_thumb.read_bytes()
                with self.capture_lock:
                    current = self.captures.get(capture_id)
                    if current is not None and current.get("image") == snapshot.get("image"):
                        current["thumbnail_bytes"] = cached
                return cached
        preview_cache = (
            None
            if active_id != capture_id or not isinstance(active_context, Mapping)
            else active_context.get("editor_preview_cache")
        )
        editor = (
            None
            if active_id != capture_id or not isinstance(active_context, Mapping)
            else active_context.get("editor")
        )
        if preview_cache is None or editor is None:
            from nkcolor.nikon.tile_reader import read_tiff_thumbnail_source

            with DISK_READS:
                image = read_tiff_thumbnail_source(snapshot["image"], max_dim=480)
            image = cap_long_edge(image, 480)
            if snapshot.get("process") != "positive":
                shown = display_negative(image)
            elif image.dtype == np.uint16:
                shown = ((image.astype(np.uint32) + 128) // 257).astype(np.uint8)
            else:
                shown = image.astype(np.uint8)
            cached = encode_jpeg(shown, quality=86)
            if sidecar_thumb is not None:
                try:
                    sidecar_thumb.parent.mkdir(parents=True, exist_ok=True)
                    tmp = sidecar_thumb.with_suffix(".jpg.tmp")
                    tmp.write_bytes(cached)
                    os.replace(tmp, sidecar_thumb)
                except OSError:
                    pass
        else:
            shown, _metadata = editor.render(
                EditSettings.from_mapping({"cms": bool(editor.cms_supported)}),
                quality="thumbnail",
            )
            # The frame's own orientation; the scanner default without one.
            rotation = snapshot.get("frame_rotation")
            shown = np.ascontiguousarray(rotate_scanner_image(
                shown, DEFAULT_SCAN_QUARTER_TURNS if rotation is None else rotation
            ))
            cached = encode_jpeg(shown, quality=86)
        with self.capture_lock:
            current = self.captures.get(capture_id)
            if (
                current is not None
                and current.get("image") == snapshot.get("image")
                and current.get("scan_hash") == snapshot.get("scan_hash")
            ):
                current["thumbnail_bytes"] = cached
        return cached

    def edited_thumbnail_edit(self, capture_id: str) -> Optional[Dict[str, object]]:
        """The edit a frame list thumbnail renders with, for the browser.

        The same edit ``capture_edited_thumbnail`` resolves, without its
        pixels. None when the frame is not prepared yet: the server
        thumbnail prepares it.
        """
        return self._edited_thumbnail_payload(capture_id, allow_unprepared=False, prepare=False)

    def _resolve_roll_dmax(self) -> Optional[np.ndarray]:
        """Return the roll's exposure-normalized Dmax, lazily measuring if needed."""
        service = getattr(self, "roll_negative_service", None)
        if service is None:
            return None
        try:
            dmax = service.dmax()
            if dmax is None and hasattr(self, "_roll_analysis_paths"):
                paths = self._roll_analysis_paths()
                if paths:
                    dmax = service.measure_roll_dmax(paths)
            return None if dmax is None else np.asarray(dmax, dtype=np.float64).reshape(3)
        except Exception:
            return None

    def _ensure_editor_roll_dmax(self, editor: object) -> None:
        """Lazily populate the roll's Dmax density ceiling on ``editor`` for optical dust."""
        if editor is None or not hasattr(editor, "set_roll_dmax"):
            return
        if hasattr(editor, "optical_dmax_ceiling") and editor.optical_dmax_ceiling() is not None:
            return
        dmax = self._resolve_roll_dmax()
        if dmax is not None:
            editor.set_roll_dmax(dmax)

    def ensure_optical_dust_dmax(
        self, editor: object, payload: Mapping[str, object]
    ) -> None:
        """Ensure ``editor`` carries the roll's Dmax ceiling when optical dust detection is on."""
        if editor is None or not isinstance(payload, Mapping):
            return
        if payload.get("optical_dust_detect") is not True:
            return
        ir_mode = str(payload.get("infrared_dust") or "off").strip().lower()
        if ir_mode not in ("off", "optical"):
            return
        self._ensure_editor_roll_dmax(editor)

    def defer_cold_optical_dust(
        self,
        data: Mapping[str, object],
        capture_id: Optional[str],
        context: Optional[Mapping[str, object]],
    ) -> tuple[Dict[str, object], bool]:
        """Defer cold whole-frame optical dust detection on fast previews of large scans.

        Submits a deduplicated background job to compute ``full_optical_mask``
        so initial open of a fresh 645 scan returns immediately without waiting
        seconds for full-resolution detection. Returns ``(render_data, pending)``.
        """
        render_data = dict(data)
        if not capture_id:
            return render_data, False
        if str(render_data.get("preview_resolution", "fast")) == "full":
            return render_data, False
        if render_data.get("optical_dust_detect") is not True:
            return render_data, False
        if str(render_data.get("infrared_dust") or "off") != "off":
            return render_data, False
        editor = (context or {}).get("editor")
        if (
            editor is None
            or not hasattr(editor, "has_cached_full_optical_mask")
            or not hasattr(editor, "_has_readable_full_source")
            or not editor._has_readable_full_source()
        ):
            return render_data, False
        full_shape = getattr(editor, "full_source_shape", None)
        if not full_shape or len(full_shape) < 2:
            return render_data, False
        if int(full_shape[0]) * int(full_shape[1]) < OPTICAL_DUST_DEFER_MIN_PIXELS:
            return render_data, False

        from nkcolor.nikon import optical_heal

        model = optical_heal.normalize_optical_dust_model(
            render_data.get("optical_dust_model")
        )
        self._ensure_editor_roll_dmax(editor)
        if editor.has_cached_full_optical_mask(model):
            return render_data, False

        revision = getattr(editor, "source_revision", "raw")
        warm_key = (capture_id, model)
        with self.capture_lock:
            existing = self._optical_dust_warm_futures.get(warm_key)
            if existing is None or existing.done():
                future = self.work_queue.submit(
                    f"Optical dust mask {self.capture_label(capture_id)}",
                    WorkPriority.THUMBNAIL,
                    lambda _ctx, ed=editor, m=model: ed.full_optical_mask(model=m),
                    category="thumbnail",
                    key=f"optical-dust-mask:{capture_id}:{model}:{revision}",
                    group="background",
                )
                self._optical_dust_warm_futures[warm_key] = future
        render_data["optical_dust_detect"] = False
        return render_data, True

    def capture_dust_mask(self, capture_id: str) -> bytes:
        """A transparent RGBA PNG of the optical dust mask in displayed geometry.

        The mask unions the detected defects with the painted dust strokes
        of the frame's saved edit (left-click adds, right-click erases),
        oriented and cropped identically to the active Edit preview so it
        overlays directly on top of the live image. Raises ``ValueError``
        for an unknown scan.
        """
        import struct
        import zlib
        from nkcolor.nikon import optical_heal
        from nkcolor.nikon.edit import EditSettings
        from nkcolor import native_codecs

        with self.capture_lock:
            if capture_id not in self.captures:
                raise ValueError("unknown scan")
        payload = self.render_payload(
            self._edited_thumbnail_payload(
                capture_id, allow_unprepared=False, prepare=False
            )
            or {}
        )
        settings = EditSettings.from_mapping(payload)
        with self.capture_lock:
            warm_future = self._optical_dust_warm_futures.get(
                (capture_id, settings.optical_dust_model)
            )
        if warm_future is not None:
            try:
                warm_future.result()
            except Exception:
                pass
        if not settings.optical_dust_detect and not settings.dust_strokes:
            return _EMPTY_TRANSPARENT_PNG
        _, context = self.resolve_capture_context(capture_id)
        editor = (context or {}).get("editor")
        autocrop = (context or {}).get("autocrop")
        if editor is None:
            raise ValueError("this scan is not prepared yet")

        geometry = payload.get("geometry", {}) or {}
        strokes_hash = hashlib.sha1(repr(settings.dust_strokes).encode()).hexdigest()
        geom_key = json.dumps(geometry, sort_keys=True, separators=(",", ":"))
        revision = getattr(editor, "source_revision", "raw")
        if settings.optical_dust_detect:
            self._ensure_editor_roll_dmax(editor)
        dmax_key = (
            round(float(dmax_val), 4)
            if settings.optical_dust_detect
            and (dmax_val := (editor.optical_dmax_ceiling() if hasattr(editor, "optical_dmax_ceiling") else None)) is not None
            else None
        )
        cache_key = (
            settings.infrared_dust,
            settings.optical_dust_detect,
            settings.optical_dust_model,
            dmax_key,
            strokes_hash,
            geom_key,
            revision,
        )
        png_cache = context.get("dust_mask_png_cache") if isinstance(context, dict) else None
        if isinstance(png_cache, OrderedDict):
            with self.capture_lock:
                cached_png = png_cache.get(cache_key)
                if cached_png is not None:
                    png_cache.move_to_end(cache_key)
                    return cached_png

        preview_shape = editor.sources["editor"].shape[:2]
        if settings.infrared_dust == "off":
            full_light, full_dark = editor.full_optical_polarity_masks(settings)
            # Match the exact 2-px full-res skirt that optical healing modifies so
            # no healed pixel falls outside the displayed mask.
            light_mask = optical_heal.dilate_and_downsample_mask(
                full_light, preview_shape, iterations=2
            )
            dark_mask = optical_heal.dilate_and_downsample_mask(
                full_dark, preview_shape, iterations=2
            )
        else:
            source = editor.sources["editor"]
            light_mask, dark_mask = editor.optical_polarity_masks(source, settings, "editor")
            light_mask = optical_heal.dilate_mask_cross(light_mask, iterations=2)
            dark_mask = optical_heal.dilate_mask_cross(dark_mask, iterations=2)

        if not light_mask.any() and not dark_mask.any():
            png_bytes = _EMPTY_TRANSPARENT_PNG
        else:
            mask_rgb = np.zeros((*light_mask.shape, 3), dtype=np.uint8)
            mask_rgb[light_mask, 0] = 255  # red channel -> light dust
            mask_rgb[dark_mask, 2] = 255   # blue channel -> dark dust
            detected_bounds = autocrop.bounds if autocrop is not None else (0.0, 0.0, 1.0, 1.0)
            oriented, _geometry = apply_geometry(
                mask_rgb,
                geometry,
                detected_bounds,
                editor.full_source_shape,
            )
            is_dark = oriented[..., 2] > 0
            is_light = (oriented[..., 0] > 0) & ~is_dark
            long_edge = max(oriented.shape[:2])
            if long_edge > 1600:
                scale = 1600.0 / long_edge
                target_shape = (
                    max(1, int(oriented.shape[0] * scale)),
                    max(1, int(oriented.shape[1] * scale)),
                )
                is_dark = optical_heal.downsample_mask(is_dark, target_shape)
                is_light = optical_heal.downsample_mask(is_light, target_shape) & ~is_dark
            if not is_light.any() and not is_dark.any():
                png_bytes = _EMPTY_TRANSPARENT_PNG
            else:
                h, w = is_light.shape[:2]
                rgba = np.zeros((h, w, 4), dtype=np.uint8)
                rgba[is_light] = (255, 48, 48, 180)
                rgba[is_dark] = (48, 176, 255, 195)

                def _chunk(tag: bytes, data: bytes) -> bytes:
                    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
                    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

                raw_rows = b"".join(b"\x00" + rgba[row].tobytes() for row in range(h))
                ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
                png_bytes = (
                    b"\x89PNG\r\n\x1a\n"
                    + _chunk(b"IHDR", ihdr)
                    + _chunk(b"IDAT", zlib.compress(raw_rows, 3))
                    + _chunk(b"IEND", b"")
                )

        if isinstance(context, dict):
            with self.capture_lock:
                png_cache = context.get("dust_mask_png_cache")
                if not isinstance(png_cache, OrderedDict):
                    png_cache = OrderedDict()
                    context["dust_mask_png_cache"] = png_cache
                png_cache[cache_key] = png_bytes
                png_cache.move_to_end(cache_key)
                while len(png_cache) > 4:
                    png_cache.popitem(last=False)
        return png_bytes

    def _get_dust_tile_service(self):
        service = getattr(self, "_dust_tile_service", None)
        if service is None:
            from .services.dust_tile_service import DustTileService

            service = DustTileService()
            self._dust_tile_service = service
        return service

    def capture_dust_tile_plan(
        self,
        capture_id: str,
        geometry: Optional[Dict[str, object]] = None,
        target_size: int = 1000,
    ) -> Dict[str, object]:
        with self.capture_lock:
            capture = self.captures.get(capture_id)
            if capture is None:
                raise ValueError("unknown scan")
            path = Path(capture["path"])
        _, context = self.resolve_capture_context(capture_id)
        editor = (context or {}).get("editor")
        editor_path = getattr(editor, "_full_source_path", None) if editor is not None else None
        if editor_path:
            path = Path(editor_path)
        autocrop = (context or {}).get("autocrop")
        detected_bounds = autocrop.bounds if autocrop is not None else (0.0, 0.0, 1.0, 1.0)
        geom = dict(geometry) if isinstance(geometry, dict) else {}
        if not geom:
            payload = self._edited_thumbnail_payload(
                capture_id, allow_unprepared=False, prepare=False
            ) or {}
            geom = dict(payload.get("geometry", {}) or {})
        return self._get_dust_tile_service().build_plan(
            path, geom, detected_bounds, target_size=target_size
        )

    def record_dust_feedback(
        self, capture_id: str, events: list
    ) -> int:
        """Append dust paint/erase/auto-detect/tile-review events to JSONL.

        Stored alongside ``settings.sqlite3`` in ``dust-feedback.jsonl`` so
        manual dusting sessions produce ground-truth positive and negative
        ("NOT dust") examples for detector tuning and future model training.
        """
        if not events:
            return 0
        with self.capture_lock:
            capture = dict(self.captures.get(capture_id) or {})
        if not capture:
            raise ValueError("unknown scan")
        _, context = self.resolve_capture_context(capture_id)
        editor = (context or {}).get("editor")
        full_shape = (
            list(editor.full_source_shape[:2])
            if editor is not None and getattr(editor, "full_source_shape", None)
            else None
        )
        base_meta = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "project_path": str(self.project_folder) if getattr(self, "project_folder", None) else None,
            "capture_id": capture_id,
            "image": capture.get("image"),
            "path": capture.get("path"),
            "scan_hash": capture.get("scan_hash"),
            "full_shape": full_shape,
            "scanner": capture.get("scanner") or (
                getattr(editor, "scanner_model", None) if editor is not None else None
            ),
            "film_type": capture.get("film_type") or (
                getattr(editor, "film_type", None) if editor is not None else None
            ),
        }
        lines = []
        for raw_event in events[:256]:
            if not isinstance(raw_event, Mapping):
                continue
            record = {**base_meta, **dict(raw_event)}
            lines.append(json.dumps(record, separators=(",", ":"), default=str))
        if not lines:
            return 0
        log_path = self.library / "dust-feedback.jsonl"
        payload = "\n".join(lines) + "\n"
        with self._dust_feedback_lock:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(payload)
        return len(lines)

    def capture_dust_tile(
        self,
        capture_id: str,
        tile_index: int,
        geometry: Optional[Dict[str, object]] = None,
        edit: Optional[Dict[str, object]] = None,
        target_size: int = 1000,
    ) -> bytes:
        with self.capture_lock:
            capture = self.captures.get(capture_id)
            if capture is None:
                raise ValueError("unknown scan")
            path = Path(capture["path"])
        _, context = self.resolve_capture_context(capture_id)
        editor = (context or {}).get("editor")
        autocrop = (context or {}).get("autocrop")
        if editor is None:
            raise ValueError("this scan is not prepared yet")
        editor_path = getattr(editor, "_full_source_path", None)
        if editor_path:
            path = Path(editor_path)
        detected_bounds = autocrop.bounds if autocrop is not None else (0.0, 0.0, 1.0, 1.0)
        base_payload = self._edited_thumbnail_payload(
            capture_id, allow_unprepared=False, prepare=False
        ) or {}
        edit_payload = dict(base_payload)
        if isinstance(edit, dict):
            edit_payload.update(edit)
        edit_payload = self.render_payload(edit_payload)
        if not getattr(editor, "cms_supported", True):
            edit_payload["cms"] = False
        geom = dict(geometry) if isinstance(geometry, dict) else dict(edit_payload.get("geometry", {}) or {})
        from .output_edit import coerce_output_settings

        settings = EditSettings.from_mapping(edit_payload)
        if settings.optical_dust_detect:
            self._ensure_editor_roll_dmax(editor)
        output_settings = coerce_output_settings(edit_payload.get("output"))
        return self._get_dust_tile_service().get_tile(
            capture_id=capture_id,
            path=path,
            editor=editor,
            settings=settings,
            output_settings=output_settings,
            geometry_data=geom,
            edit_payload=edit_payload,
            detected_raw=detected_bounds,
            tile_index=int(tile_index),
            target_size=int(target_size),
            prefetch_next=True,
        )

    def _edited_thumbnail_payload(
        self, capture_id: str, *, allow_unprepared: bool, prepare: bool = True
    ) -> Optional[Dict[str, object]]:
        """Resolve the saved edit of one frame list thumbnail.

        None means the frame is not prepared and ``allow_unprepared`` is
        false.
        """
        generation = self.project_generation
        with self.capture_lock:
            source_item = self.captures.get(capture_id)
            if source_item is None or source_item.get("hidden"):
                raise ValueError("unknown scan")
            item = dict(source_item)
        saved = self.shared_state_service.snapshot().to_mapping()["state"]

        edit_key = f"capture:{capture_id}"
        frame_edits = saved.get("frame_edits", {})
        payload = dict(frame_edits.get(edit_key, {})) if isinstance(frame_edits, dict) else {}
        _resolve_ls5000_black(payload, saved)
        if item.get("frame_rotation") is not None:
            geometry = dict(payload.get("geometry", {}))
            geometry.setdefault("quarter_turns", scanner_quarter_turns(item["frame_rotation"]))
            payload["geometry"] = geometry
        precalibration = self.precalibration_enabled()
        if not precalibration:
            payload = nikon_only_payload(payload)
        shared_edit = saved.get("edit", {})
        if precalibration and isinstance(shared_edit, dict):
            for key in SHARED_EDIT_KEYS:
                if key in shared_edit:
                    payload[key] = shared_edit[key]
        density_bounds = self._prepared_density_bounds()
        if density_bounds is not None:
            self._publish_project_density_ready(generation)
        if density_bounds is None and item.get("density_bounds") is not None:
            density_bounds = np.asarray(item["density_bounds"], dtype=np.float32).reshape(3, 2)
        if density_bounds is None or not item.get("prepared"):
            if not allow_unprepared or not prepare:
                return None
            self._prepare_capture_context(capture_id, banding=False)
            density_bounds = self.project_density_bounds()
        if precalibration:
            payload["density_bounds"] = density_bounds.tolist()
        if not item.get("nikon_available"):
            payload["cms"] = False
        geometry = payload.get("geometry")
        if not isinstance(geometry, dict):
            geometry = {}
        payload["geometry"] = {
            "quarter_turns": 0,
            "flip_horizontal": False,
            "flip_vertical": False,
            "rotation": 0,
            "crop": [0, 0, 1, 1],
            "crop_modified": False,
            "autocrop": True,
            "autocrop_buffer": 0,
            **geometry,
            "debug_crop": False,
        }
        # The thumbnail uses the frame's last colour fringe measurement; only
        # the open image starts a new one.
        return self.resolve_fringe(payload, capture_id, schedule=False)

    def capture_edited_thumbnail(
        self, capture_id: str, allow_unprepared: bool = True, nikon_balance: Optional[bool] = None,
    ) -> bytes:
        """Render a small thumbnail with the saved edit for this image.

        ``nikon_balance`` True or False sets Nikon's color balance over the
        frame's own setting: the Pre-calibration preview (2026-11-27). None
        uses the saved edit, which never changes here.
        """
        generation = self.project_generation
        with self.capture_lock:
            source_item = self.captures.get(capture_id)
            if source_item is None or source_item.get("hidden"):
                raise ValueError("unknown scan")
            item = dict(source_item)
        payload = self._edited_thumbnail_payload(capture_id, allow_unprepared=allow_unprepared)
        if payload is None:
            return self.capture_thumbnail(capture_id)
        if nikon_balance is not None:
            payload = {**payload, "inversion_balance": (
                {"nikon": True} if nikon_balance else {"nikon": False, "red": 0.0, "blue": 0.0})}
        scan_hash = str(item.get("scan_hash") or "")
        conversion_fp = str(self._conversion_fingerprint(item) or "")
        cache_input = (
            capture_id
            + "\0"
            + scan_hash
            + "\0"
            + conversion_fp
            + "\0"
            + ("1" if self.precalibration_enabled() else "0")
            + "\0"
            + json.dumps(payload, sort_keys=True, separators=(",", ":"))
        )
        cache_digest = hashlib.sha256(cache_input.encode()).hexdigest()
        cache_key = f"{capture_id}:{cache_digest}"

        def render_thumbnail() -> bytes:
            # Reuse an already-open in-memory context (including an active
            # banded context) before loading a second banding=False context
            # from disk; when its post-CMS base is already cached, skip
            # repeating inversion and CMS.
            context = self.editor_service.get_context(context_key(capture_id, banding=False))
            if context is None:
                context = self.editor_service.get_context(context_key(capture_id, banding=True))
            if context is None:
                context = self._prepare_capture_context(capture_id, generation, banding=False)
            editor = context["editor"]
            self.ensure_optical_dust_dmax(editor, payload)
            detected = context["autocrop"].bounds
            quality = "thumbnail"
            return render_edited_thumbnail(
                editor,
                payload,
                detected,
                quality,
                preview_cache=context.get("editor_preview_cache"),
            )

        encoded = self.thumbnail_service.get_or_render(
            capture_id, cache_key, render_thumbnail
        )
        with self.capture_lock:
            current = self.captures.get(capture_id)
            if (
                generation == self.project_generation
                and current is not None
                and not current.get("hidden")
            ):
                current["cache_ready"] = True
                current["thumbnail_final"] = (
                    self.editor_service.get_density_bounds() is not None
                )
        return encoded

    def client_precalibration_source(
        self,
        capture_id: str,
        geometry: Dict[str, object],
        *,
        quality: str = "thumbnail",
        apply_source_geometry: bool = True,
        max_pixels: Optional[int] = None,
    ) -> tuple[bytes, Dict[str, object]]:
        """Return one cached 16-bit scan for browser-side work.

        The geometry, fine rotation included, is applied to the scan here, as
        the browser test's server reference applies it
        (``client_precalibration_reference``). ``full`` is the whole scan for
        the Full detail preview; it has no geometry.
        """
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden") or not item.get("nikon_available"):
                raise ValueError("this image has no complete Nikon capture")
        context = self._prepare_capture_context(capture_id)
        editor = context["editor"]
        if quality not in ("thumbnail", "editor", "full"):
            raise ValueError("client processing source quality is invalid")
        if quality == "full":
            if apply_source_geometry:
                raise ValueError("the full client source has no geometry")
            if max_pixels is not None:
                raise ValueError("the full client source cannot set max pixels")
            try:
                source = np.ascontiguousarray(editor.full_source, dtype="<u2")
                body = source.tobytes()
                shape = list(source.shape)
            finally:
                if hasattr(editor, "release_full_source"):
                    editor.release_full_source()
            frame = getattr(editor, "frame_context", editor)
            return body, {
                "shape": shape,
                "native_bits": int(frame.native_bits),
                "captured_exposures": [float(value) for value in frame.captured_exposures],
                "profile": frame.profile.name,
            }
        raw = cap_long_edge(editor.sources[quality], max_pixels)
        if apply_source_geometry:
            transformed, _metadata = apply_geometry(
                raw,
                {**geometry, "debug_crop": False},
                context["autocrop"].bounds,
                editor.full_source_shape,
            )
        else:
            transformed = raw
        source = np.ascontiguousarray(transformed, dtype="<u2")
        frame = getattr(editor, "frame_context", editor)
        return source.tobytes(), {
            "shape": list(source.shape),
            "native_bits": int(frame.native_bits),
            "captured_exposures": [float(value) for value in frame.captured_exposures],
            "profile": frame.profile.name,
        }

    def client_precalibration_context(
        self, capture_id: str
    ) -> tuple[bytes, Dict[str, object]]:
        """Return the exact meter pixels and values needed by the browser builder."""
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden") or not item.get("nikon_available"):
                raise ValueError("this image has no complete Nikon capture")
        # Meter pixels and frame setup parameters do not depend on scan-pixel
        # banding; use banding=False so this never blocks on a 480 MB banding
        # rebuild (2026-12-15 trace: 33-96 s stalls).
        prepared = self._prepare_capture_context(capture_id, banding=False)
        editor = prepared["editor"]
        frame = editor.frame_context
        meter = np.ascontiguousarray(frame.meter_pixels, dtype="<u2")
        return meter.tobytes(), {
            "shape": list(meter.shape),
            "profile": frame.profile.name,
            "variant": int(frame.profile.variant.native_id),
            "native_bits": int(frame.native_bits),
            "analysis_rect": list(frame.analysis_rect),
            "startup_exposures": [float(value) for value in frame.startup_exposures],
            "meter_exposures": [float(value) for value in frame.meter_exposures],
            "exposure_bits": int(frame.meter_exposures.dtype.itemsize * 8),
            "reference": [float(value) for value in frame.reference],
            "span": [float(value) for value in frame.span],
            # A black and white negative ends in Nikon Scan's Grayscale mix,
            # and only a pipeline with Nikon CMS runs CMS (apply_cms_stage).
            "monochrome": bool(getattr(editor, "monochrome", False)),
            "cms_supported": bool(getattr(editor, "cms_supported", False)),
        }

    def client_precalibration_assets(
        self, capture_id: str
    ) -> tuple[bytes, Dict[str, object]]:
        """Return one scanner family's immutable Nikon builder tables."""
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden") or not item.get("nikon_available"):
                raise ValueError("this image has no complete Nikon capture")
        prepared = self._prepare_capture_context(capture_id, banding=False)
        editor = prepared["editor"]
        frame = editor.frame_context
        assets = editor.precalibration_builder.assets
        parts = (
            np.ascontiguousarray(assets.master, dtype="<f8").tobytes(),
            np.ascontiguousarray(assets.templates, dtype="<f8").tobytes(),
            np.ascontiguousarray(assets.fixed, dtype="<u2").tobytes(),
            np.ascontiguousarray(assets.gamma, dtype="<u2").tobytes(),
        )
        return b"".join(parts), {
            "profile": frame.profile.name,
            "lengths": [len(part) for part in parts],
        }

    def client_cml4_assets(
        self, capture_id: str
    ) -> tuple[bytes, Dict[str, object]]:
        """Return the immutable CML4 tables for one scanner profile."""
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden") or not item.get("nikon_available"):
                raise ValueError("this image has no complete Nikon capture")
        prepared = self._prepare_capture_context(capture_id)
        editor = prepared["editor"]
        frame = editor.frame_context
        profile = frame.profile.name
        with self.capture_lock:
            cached = self._client_cml4_asset_cache.get(profile)
        if cached is not None:
            body, lengths = cached
            return body, {"profile": profile, "lengths": lengths}
        cml4 = editor.nikon_renderer._cms_instance()
        parts = (
            np.ascontiguousarray(cml4.atan, dtype="<u2").tobytes(),
            np.ascontiguousarray(cml4.sincos, dtype="<i2").tobytes(),
            np.ascontiguousarray(cml4.reciprocal, dtype="<u2").tobytes(),
            np.ascontiguousarray(cml4.s1_input, dtype="<u2").tobytes(),
            np.ascontiguousarray(cml4.s1_clut, dtype="<u2").tobytes(),
            np.ascontiguousarray(cml4.s1_output, dtype="<u2").tobytes(),
            np.ascontiguousarray(cml4.s2_input, dtype="<u2").tobytes(),
            np.ascontiguousarray(cml4.s2_clut, dtype="<u2").tobytes(),
            np.ascontiguousarray(cml4.s2_output, dtype="<u2").tobytes(),
        )
        body = b"".join(parts)
        lengths = [len(part) for part in parts]
        with self.capture_lock:
            self._client_cml4_asset_cache.setdefault(profile, (body, lengths))
            body, lengths = self._client_cml4_asset_cache[profile]
        return body, {"profile": profile, "lengths": lengths}

    def _client_render_payload(
        self, capture_id: str, editor, payload: Dict[str, object]
    ) -> Dict[str, object]:
        """The settings a browser render's server parts use: the server's
        frame setup and the browser test's reference. One function, so the
        two cannot differ (2026-11-21: right after a restart the browser
        sent no density range; the frame setup filled in the roll's and the
        reference did not, and the test saved "server" for good)."""
        prepared_payload = self.render_payload(payload)
        if not self.precalibration_enabled():
            prepared_payload["density_bounds"] = [list(row) for row in NIKON_ONLY_DENSITY_BOUNDS]
        if prepared_payload.get("density_bounds") is None:
            bounds = self._prepared_density_bounds()
            if bounds is None:
                with self.capture_lock:
                    stored = self.captures.get(capture_id, {}).get("density_bounds")
                bounds = (
                    editor.absolute_density_bounds()
                    if stored is None
                    else np.asarray(stored, dtype=np.float32).reshape(3, 2)
                )
            prepared_payload["density_bounds"] = bounds.tolist()
        return prepared_payload

    def client_precalibration_model(
        self,
        capture_id: str,
        payload: Dict[str, object],
        *,
        unclipped_highlight: bool = False,
    ) -> tuple[bytes, Dict[str, object]]:
        """Build exact Nikon tables while leaving scan-pixel work to the browser."""
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden") or not item.get("nikon_available"):
                raise ValueError("this image has no complete Nikon capture")
            scan_hash = str(item.get("scan_hash") or "")
            stored_bounds = item.get("density_bounds")
        banding_wanted = bool(self._banding_enabled(capture_id))
        revision = self.client_render_revision()
        models, models_lock = self._client_models()

        # Fast-path cache check before preparing/reloading an evicted capture
        # context from disk when density bounds are already known.
        fast_payload = self.render_payload(payload)
        if not self.precalibration_enabled():
            fast_payload["density_bounds"] = [list(row) for row in NIKON_ONLY_DENSITY_BOUNDS]
        if fast_payload.get("density_bounds") is None:
            known_bounds = self._prepared_density_bounds()
            if known_bounds is None and stored_bounds is not None:
                known_bounds = np.asarray(stored_bounds, dtype=np.float32).reshape(3, 2)
            if known_bounds is not None:
                fast_payload["density_bounds"] = known_bounds.tolist()
        if scan_hash and fast_payload.get("density_bounds") is not None:
            fast_digest = hashlib.sha256(
                json.dumps(
                    _client_model_cache_payload(
                        fast_payload, unclipped_highlight=unclipped_highlight
                    ),
                    sort_keys=True,
                    default=str,
                ).encode()
            ).hexdigest()
            fast_key = (capture_id, fast_digest, revision, scan_hash, banding_wanted)
            with models_lock:
                cached = models.get(fast_key)
                if cached is not None:
                    models.move_to_end(fast_key)
                    return cached[1]

        context = self._prepare_capture_context(capture_id)
        editor = context["editor"]
        prepared_payload = self._client_render_payload(capture_id, editor, payload)
        # The same frame setup for the same settings and roll state is built
        # once (2026-11-21: one light click asked for 49, each 1-1.7 s on the
        # Windows server; the Pre-cal card and the frame list thumbnail of a
        # frame ask for the same one). Ignore output-only fields that
        # browser_render_model never reads.
        model_digest = hashlib.sha256(
            json.dumps(
                _client_model_cache_payload(
                    prepared_payload, unclipped_highlight=unclipped_highlight
                ),
                sort_keys=True,
                default=str,
            ).encode()
        ).hexdigest()
        cache_key = (capture_id, model_digest, revision, scan_hash, banding_wanted)
        with models_lock:
            cached = models.get(cache_key)
            if cached is not None and (scan_hash or cached[0]() is editor):
                models.move_to_end(cache_key)
                return cached[1]
        settings = EditSettings.from_mapping(prepared_payload)
        extra: Dict[str, object] = {}
        extended_bytes = b""
        if hasattr(editor, "browser_render_model"):
            # The frame setup and the highlight white point are built here;
            # the browser runs every pixel step (user direction, 2026-11-18).
            # Unclipped Edit renders compute their own post-output peak in WASM,
            # so they skip the server headroom grid scan.
            need_headroom = settings.highlight_recovery and not unclipped_highlight
            browser = editor.browser_render_model(
                settings,
                recovery_bounds=recovery_raw_bounds(
                    payload.get("geometry", {}),
                    context["autocrop"].bounds,
                    editor.full_source_shape,
                ) if need_headroom else None,
                compute_headroom=need_headroom,
            )
            model = browser.model
            selected = model.selected_exposures
            final_reference = model.final_reference
            rendered_tables = np.ascontiguousarray(model.rendered_tables, dtype="<u2")
            extra["span"] = [float(value) for value in browser.span]
            extra["exposure_bits"] = int(np.asarray(final_reference).dtype.itemsize * 8)
            if browser.rolloff is not None:
                extra["rolloff"] = [
                    float(value) for value in native_core.NativeCore.packed_rolloff(browser.rolloff)
                ]
            if browser.source_tables is not None:
                extra["light_key"] = self._client_light_key(capture_id, browser.source_tables)
            if browser.extended is not None:
                extended_bytes = np.ascontiguousarray(browser.extended, dtype="<f8").tobytes()
                if browser.output_lut is not None:
                    extended_bytes += np.ascontiguousarray(browser.output_lut, dtype="<u2").tobytes()
                extra["headroom"] = float(browser.headroom)
        else:
            parameters, _preoutput, tables = editor.build_model(settings)
            selected = np.asarray(parameters.final_exposures, dtype=np.float32)
            final_reference = editor.reference - np.log10(selected / editor.meter_exposures)
            device16 = np.rint(
                tables.astype(np.float32) * (65535.0 / editor.native_max)
            ).astype(np.uint16)
            rendered_tables = np.ascontiguousarray(editor.gamma[device16], dtype="<u2")
        table_bytes = rendered_tables.tobytes()
        result = table_bytes + extended_bytes, {
            "native_bits": int(getattr(editor, "frame_context", editor).native_bits),
            "selected_exposures": [float(value) for value in selected],
            "final_reference": [float(value) for value in final_reference],
            "density_bounds": settings.density_bounds.tolist(),
            "table_length": int(rendered_tables.shape[1]),
            "table_bytes": len(table_bytes),
            **extra,
        }
        with models_lock:
            models[cache_key] = (weakref.ref(editor), result)
            while len(models) > CLIENT_MODEL_CACHE_ENTRIES:
                models.popitem(last=False)
        return result

    def _client_models(self):
        """The cache of server frame setups for the browser, and its lock."""
        models = self.__dict__.setdefault("_client_model_cache", OrderedDict())
        return models, self.__dict__.setdefault("_client_model_lock", threading.Lock())

    def _client_light_key(self, capture_id: str, tables: np.ndarray) -> str:
        """A name for one frame's film process tables; it changes with them."""
        digest = hashlib.sha256(np.ascontiguousarray(tables, dtype="<u2").tobytes()).hexdigest()
        return f"{capture_id}:{digest[:16]}"

    def client_precalibration_light(self, capture_id: str) -> tuple[bytes, Dict[str, object]]:
        """Return one frame's film process tables (3 by 65536, uint16) for the browser."""
        with self.capture_lock:
            item = self.captures.get(capture_id)
            if item is None or item.get("hidden") or not item.get("nikon_available"):
                raise ValueError("this image has no complete Nikon capture")
        editor = self._prepare_capture_context(capture_id)["editor"]
        variant = editor.light_variant() if hasattr(editor, "light_variant") else None
        if variant is None or variant.source_tables is None:
            raise ValueError("this image has no film process correction")
        tables = np.ascontiguousarray(variant.source_tables, dtype="<u2")
        if tables.shape != (3, 65536):
            raise ValueError("the film process tables have an unexpected shape")
        return tables.tobytes(), {"light_key": self._client_light_key(capture_id, tables)}

    def client_render_revision(self) -> str:
        """The roll state a server frame setup and a server reference come
        from. The browser test counts only when both have the same one."""
        return f"{self.project_generation}:{self.roll_negative_service.revision()}"

    def client_precalibration_reference(
        self,
        capture_id: str,
        payload: Dict[str, object],
        *,
        quality: str,
        apply_source_geometry: bool,
        max_pixels: Optional[int] = None,
    ) -> tuple[bytes, Dict[str, object]]:
        """Return exact server tables and rendered pixels for the browser test."""
        context = self._prepare_capture_context(capture_id)
        editor = context["editor"]
        payload = self._client_render_payload(capture_id, editor, payload)
        settings = EditSettings.from_mapping(payload)
        # "full" is the whole scan (the Full detail check)
        try:
            if quality == "full":
                source = editor.full_source
            else:
                source = cap_long_edge(editor.sources[quality], max_pixels)
            if apply_source_geometry:
                source, _metadata = apply_geometry(
                    source,
                    {**payload.get("geometry", {}), "debug_crop": False},
                    context["autocrop"].bounds,
                    editor.full_source_shape,
                )
            model = editor.precalibration_model(settings)
            # The server's own inversion: film process tables, roll-off, the
            # LS-8000 clip, highlight recovery (recovered in the same bounds as
            # the browser's model)
            rendered, *_ = editor.render_inversion_source(
                source,
                settings,
                recovery_bounds=recovery_raw_bounds(
                    payload.get("geometry", {}),
                    context["autocrop"].bounds,
                    editor.full_source_shape,
                ) if settings.highlight_recovery else None,
            )
            settings.enhancement.require_implemented()
            rendered = editor.apply_cms_stage(rendered, settings)
            rgb = rgb16_to_rgb8(rendered)
            rgba = np.empty((*rgb.shape[:2], 4), dtype=np.uint8)
            rgba[..., :3] = rgb
            rgba[..., 3] = 255
            tables = np.ascontiguousarray(model.rendered_tables, dtype="<u2").tobytes()
            return tables + rgba.tobytes(), {
                "shape": list(rgba.shape),
                "table_bytes": len(tables),
            }
        finally:
            if quality == "full" and hasattr(editor, "release_full_source"):
                editor.release_full_source()

RESTART_EXIT_CODE = 75


def serve(
    capture: Optional[Path],
    host: str,
    port: int,
    token: str,
    nkscan: str,
    library: Path,
    project: Optional[Path] = None,
    ready: Optional[Callable[[], None]] = None,
) -> int:
    state = State(capture, nkscan, library, open_library_project=False)
    if project is not None:
        state.open_project(project, select_first=False, as_scan_folder=True)
    elif capture is None:
        state.reopen_saved_project(background=True)
    router = RouteDispatcher(
        state,
        static_root=STATIC,
        token=token,
        geometry_handler=geometry_metadata,
        timing_header=server_timing_header,
    )

    class Handler(BaseHTTPRequestHandler):
        server_version = "nkcolor-webui/0.1"

        def send_response(self, code, message=None):
            self._response_status = int(code)
            # The server's work ends where the reply starts (log_slow_request)
            self._reply_started = time.perf_counter()
            return super().send_response(code, message)

        def log_message(self, format, *args):
            # Performance summaries replace routine per-request console lines.
            # Keep only HTTP failures in the persistent server output.
            status = str(args[1]) if len(args) > 1 else ""
            if status.startswith(("4", "5")):
                LOGGER.warning("http client=%s %s", self.address_string(), format % args)

        def _authorized(self) -> bool:
            return authorize_request(
                token, self.path, self.headers.get("Cookie", "")
            )

        def send_bytes(self, body: bytes, content_type: str, status: int = 200, headers=None):
            write_http_response(
                self,
                HttpResponse.bytes(
                    body, content_type, status=status, headers=headers
                ),
            )

        def send_json(self, value, status: int = 200):
            write_http_response(
                self, HttpResponse.json_response(value, status=status)
            )

        def body(self) -> Dict[str, object]:
            length = int(self.headers.get("Content-Length", "0"))
            self._request_bytes = length
            with perf_trace.span("http read body", bytes=length):
                return read_json_body(self.rfile, length)

        def do_GET(self):  # noqa: N802
            request = urlparse(self.path)
            started = time.perf_counter()
            self._reply_started = None
            try:
                with perf_trace.span(f"http GET {request.path}", query=request.query[:200]) as traced:
                    self._do_GET(request)
                    if traced is not None:
                        traced["status"] = getattr(self, "_response_status", None)
            except (BrokenPipeError, ConnectionResetError):
                # The browser aborted the request (for example when switching frames).
                return
            except Exception as error:
                status = _request_error_status(error)
                if status == HTTPStatus.BAD_REQUEST:
                    LOGGER.warning("bad request path=%s error=%s", request.path, error)
                else:
                    LOGGER.exception("request failed path=%s", request.path)
                try:
                    self.send_json(
                        ApiError.from_mapping({"error": str(error)}).to_mapping(), status
                    )
                except (BrokenPipeError, ConnectionResetError):
                    pass
            finally:
                log_slow_request("GET", request.path, started, getattr(self, "_response_status", None),
                                 getattr(self, "_reply_started", None))

        def _send_route_result(self, result) -> None:
            if result is None:
                self.send_error(HTTPStatus.NOT_FOUND)
            elif isinstance(result, HttpStatusResponse):
                self.send_error(result.status)
            else:
                write_http_response(self, result)

        def _do_GET(self, _request):
            route_request = HttpRequest.from_target("GET", self.path)
            if not self._authorized():
                self.send_json(
                    ApiError.from_mapping(
                        {"error": "invalid access token"}
                    ).to_mapping(),
                    HTTPStatus.FORBIDDEN,
                )
                return
            self._send_route_result(router.dispatch(route_request))

        def do_POST(self):  # noqa: N802
            started = time.perf_counter()
            self._reply_started = None
            path = urlparse(self.path).path
            try:
                if path == "/api/trace" or not perf_trace.enabled():
                    self._do_POST()
                    return
                with perf_trace.span(
                    f"http POST {path}", bytes=int(self.headers.get("Content-Length", "0") or 0)
                ) as traced:
                    self._do_POST()
                    traced["status"] = getattr(self, "_response_status", None)
            finally:
                log_slow_request(
                    "POST", urlparse(self.path).path, started,
                    getattr(self, "_response_status", None),
                    getattr(self, "_reply_started", None),
                )

        def _do_POST(self):
            if not self._authorized():
                self.send_json(
                    ApiError.from_mapping(
                        {"error": "invalid access token"}
                    ).to_mapping(),
                    HTTPStatus.FORBIDDEN,
                )
                return
            request = urlparse(self.path)
            try:
                data = self.body()
                route_request = HttpRequest.from_target("POST", self.path, data)
                self._send_route_result(router.dispatch(route_request))
            except (BrokenPipeError, ConnectionResetError):
                # The browser aborted the request (for example on a newer edit).
                return
            except Exception as error:
                status = _request_error_status(error)
                if status == HTTPStatus.BAD_REQUEST:
                    LOGGER.warning("bad request path=%s error=%s", request.path, error)
                else:
                    LOGGER.exception("request failed path=%s", request.path)
                state.add_debug_event(
                    "server.request.error",
                    {"path": request.path, "error": str(error)},
                    source="server",
                )
                try:
                    self.send_json(
                        ApiError.from_mapping({"error": str(error)}).to_mapping(), status
                    )
                except (BrokenPipeError, ConnectionResetError):
                    pass

    class _NkcolorHTTPServer(ThreadingHTTPServer):
        # The standard library default backlog of 5 drops burst connections
        # when the browser loads thumbnails and previews concurrently.
        request_queue_size = 128
        allow_reuse_address = True
        daemon_threads = True

    server = _NkcolorHTTPServer((host, port), Handler)
    state.attach_http_server(server)
    local_name = socket.gethostname().split(".")[0] + ".local"
    shown_host = local_name if host in ("0.0.0.0", "::") else host
    suffix = f"?token={token}" if token else ""
    LOGGER.info("server listening url=http://%s:%s/%s", shown_host, port, suffix)
    LOGGER.info("live scanner binding=%s", "available" if state.direct.available else "not installed")
    LOGGER.info("scanner lifecycle: server started pid=%s", os.getpid())
    # An nkscan process left over from an earlier server keeps the scanner
    # in use; name any that are still running.
    threading.Thread(
        target=log_running_nkscan,
        args=("server started",),
        name="nkcolor-nkscan-check",
        daemon=True,
    ).start()
    print(f"nkcolor-webui: http://{shown_host}:{port}/{suffix}")
    if capture:
        print(f"capture: {capture}")
    print(f"live scanner binding: {'available' if state.direct.available else 'not installed'}")
    if ready is not None:
        ready()
    try:
        server.serve_forever()
    finally:
        LOGGER.info("scanner lifecycle: server stopping pid=%s", os.getpid())
        server.server_close()
        state.close()
        log_running_nkscan("server stopped")
        LOGGER.info("scanner lifecycle: server stopped pid=%s", os.getpid())
    return RESTART_EXIT_CODE if state.restart_requested else 0


def build_parser() -> argparse.ArgumentParser:
    from .launcher import build_parser as launcher_parser

    return launcher_parser()


def main(argv=None) -> int:
    from .launcher import main as launcher_main

    return launcher_main(argv)
