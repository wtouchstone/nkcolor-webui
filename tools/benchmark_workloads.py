#!/usr/bin/env python3
"""Measure one-image edits and project-size thumbnail work."""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
from pathlib import Path
try:
    import resource
except ImportError:  # Windows
    resource = None
from statistics import median
import subprocess
import tempfile
import threading
from time import perf_counter

import numpy as np

from nkcolor.native_core import get_native_core
from nkcolor.nikon.edit import EditSettings, NikonEditSession
from nkcolor.packed_tiff import is_packed_tiff, read_packed_tiff
from nkcolor_webui.app import encode_jpeg, render_preview_with_output
from nkcolor_webui.file_editor import FileEditSession
from nkcolor_webui.project import Project
from nkcolor_webui.work_queue import PriorityWorkQueue, WorkPriority


class SavedEdit:
    """One saved edit payload: nkcolor settings plus the output edits."""

    def __init__(self, payload: dict):
        self.payload = payload

    @property
    def settings(self) -> EditSettings:
        return EditSettings.from_mapping(self.payload)


def render_edit(session, edit: SavedEdit, quality: str = "draft"):
    """Render a reduced preview through CMS, then the output-edit stage."""
    return render_preview_with_output(session, edit.payload, quality=quality)


OUTPUT_EDIT = {
    "curves": {
        "master": [[0, 0], [0.45, 0.38], [1, 1]],
        "red": [[0, 0], [1, 1]],
        "green": [[0, 0], [1, 1]],
        "blue": [[0, 0], [1, 1]],
    },
    "brightness": 0.2,
    "contrast": 0.15,
    "balance": [0.1, -0.05, 0],
    "temperature": 0.1,
    "grading": {
        "shadows": [220, 0.2],
        "midtones": [30, 0.15],
        "highlights": [55, 0.1],
    },
}

PRECAL_EDIT = {
    "curves": {
        "red": [[0, 0], [0.4, 0.35], [1, 1]],
        "green": [[0, 0], [1, 1]],
        "blue": [[0, 0], [0.6, 0.7], [1, 1]],
    },
    "matrix": [[1, 0.03, 0], [-0.02, 1, 0.01], [0, 0.02, 1]],
    "cms": False,
    "output": OUTPUT_EDIT,
}


def elapsed_ms(function):
    started = perf_counter()
    result = function()
    return result, (perf_counter() - started) * 1000.0


def median_ms(function, repeats: int):
    function()
    return median(elapsed_ms(function)[1] for _ in range(repeats))


def timing_summary(samples):
    values = [float(value) for value in samples]
    if not values:
        raise ValueError("at least one timing sample is required")
    return {
        "samples_ms": values,
        "min_ms": min(values),
        "median_ms": median(values),
        "max_ms": max(values),
    }


def array_sha256(array) -> str:
    """Hash an array with its shape and data type."""
    value = np.ascontiguousarray(array)
    digest = hashlib.sha256()
    digest.update(str(value.dtype).encode("ascii"))
    digest.update(b"\0")
    digest.update(json.dumps(list(value.shape), separators=(",", ":")).encode("ascii"))
    digest.update(b"\0")
    digest.update(value.tobytes())
    return digest.hexdigest()


def byte_series_sha256(values) -> str:
    """Hash an ordered byte series without boundary ambiguity."""
    digest = hashlib.sha256()
    for value in values:
        digest.update(len(value).to_bytes(8, "little"))
        digest.update(value)
    return digest.hexdigest()


def _sysctl(name: str):
    try:
        return subprocess.check_output(
            ["sysctl", "-n", name], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None


def current_rss_bytes():
    """Return the current resident memory when the host exposes it through ps."""
    try:
        kibibytes = int(
            subprocess.check_output(
                ["ps", "-o", "rss=", "-p", str(os.getpid())],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        )
    except (FileNotFoundError, subprocess.CalledProcessError, ValueError):
        return None
    return kibibytes * 1024


def peak_rss_bytes() -> int:
    if resource is None:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class _Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _Counters()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return int(counters.PeakWorkingSetSize)
        return 0
    value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    # macOS reports bytes. Linux and most other Unix systems report KiB.
    return value if platform.system() == "Darwin" else value * 1024


def machine_details(native) -> dict:
    physical_memory = _sysctl("hw.memsize")
    acceleration = None
    if native is not None:
        configured = native.configure_acceleration()
        acceleration = {
            "cpu_threads": int(native.cpu_threads),
            "gpu": configured["fingerprint"]["gpu"],
            "operations": {
                name: details["backend"]
                for name, details in configured["operations"].items()
            },
        }
    return {
        "system": platform.system(),
        "release": platform.release(),
        "macos": platform.mac_ver()[0] or None,
        "machine": platform.machine(),
        "processor": _sysctl("machdep.cpu.brand_string") or platform.processor() or None,
        "logical_cpu_count": os.cpu_count(),
        "physical_memory_bytes": int(physical_memory) if physical_memory else None,
        "python": platform.python_version(),
        "native": acceleration,
    }


def _memory_sample() -> dict:
    return {
        "current_rss_bytes": current_rss_bytes(),
        "process_peak_rss_bytes": peak_rss_bytes(),
    }


def _measure_repeated(function, repeats: int) -> dict:
    samples = []
    result = None
    for _index in range(repeats):
        result, elapsed = elapsed_ms(function)
        samples.append(elapsed)
    return {**timing_summary(samples), "result": result}


def benchmark_project_discovery(capture: Path, image_count: int, repeats: int) -> dict:
    """Measure project verification with hard-linked copies of one packed capture."""
    with tempfile.TemporaryDirectory(prefix="nkcolor-benchmark-") as temporary:
        root = Path(temporary) / "roll"
        cache = Path(temporary) / "cache"
        root.mkdir()
        try:
            for index in range(image_count):
                os.link(capture, root / f"frame-{index + 1:02d}.tiff")
        except OSError as error:
            return {
                "available": False,
                "reason": f"could not create same-volume hard links: {error}",
            }

        project = Project(root, data_root=cache)
        first_items, first_ms = elapsed_ms(project.discover)
        first_hash = byte_series_sha256(
            [str(item.scan_hash or "").encode("ascii") for item in first_items]
        )
        warm = _measure_repeated(project.discover, repeats)
        warm_items = warm.pop("result")
        return {
            "available": True,
            "fixture": "hard-linked copies of one packed TIFF",
            "image_count": image_count,
            "first_process_open_ms": first_ms,
            "warm_open": warm,
            "verified_count": sum(item.process != "unreadable" for item in warm_items),
            "scan_hash_series_sha256": first_hash,
        }


def run_thumbnail_refresh(sessions, settings, workers: int, background_limit: int = 0):
    """Render one display-size edited thumbnail for every supplied session."""
    selected_background = min(
        max(1, workers),
        background_limit or max(1, workers // 2),
    )
    queue = PriorityWorkQueue(
        workers=workers,
        group_limits={"background": selected_background},
    )
    started = perf_counter()
    try:
        futures = [
            queue.submit(
                f"precal thumbnail {index}",
                WorkPriority.THUMBNAIL,
                lambda _context, session=session: render_thumbnail(
                    session, settings, quality="display"
                ),
                category="thumbnail",
                group="background",
            )
            for index, session in enumerate(sessions, 1)
        ]
        outputs = []
        first_thumbnail_ms = None
        for future in futures:
            outputs.append(future.result())
            if first_thumbnail_ms is None:
                first_thumbnail_ms = (perf_counter() - started) * 1000.0
    finally:
        queue.shutdown()
    return {
        "elapsed_ms": (perf_counter() - started) * 1000.0,
        "first_thumbnail_ms": first_thumbnail_ms,
        "worker_count": workers,
        "background_limit": selected_background,
        "image_count": len(sessions),
        "jpeg_series_sha256": byte_series_sha256(outputs),
        "jpeg_bytes": sum(len(value) for value in outputs),
    }


def run_phase0_baseline(
    capture: Path,
    image_count: int,
    workers: int,
    repeats: int,
    background_limit: int,
) -> dict:
    capture = capture.expanduser().resolve()
    if not capture.is_file() or not is_packed_tiff(capture):
        raise ValueError("the Phase 0 baseline requires one nkcolor packed TIFF")

    native = get_native_core()
    report = {
        "format": "nkcolor-performance-baseline-v1",
        "machine": machine_details(native),
        "fixture": {
            "path": str(capture),
            "bytes": capture.stat().st_size,
            "image_count": image_count,
            "repeated_fixture": True,
        },
        "configuration": {
            "workers": workers,
            "background_limit_requested": background_limit,
            "repeats": repeats,
            "cms": False,
            "thumbnail_quality": "display",
        },
        "limitations": [
            "The first-process result does not clear the macOS file cache.",
            "The 38-image workload repeats one capture and uses hard links for folder discovery.",
            "The memory values cover the complete benchmark process, not one isolated operation.",
            "This process does not run the browser Pre-cal worker.",
        ],
        "memory": {"start": _memory_sample()},
    }

    packed, packed_first_ms = elapsed_ms(lambda: read_packed_tiff(capture, verify=True))
    packed_warm = _measure_repeated(
        lambda: read_packed_tiff(capture, verify=True), repeats
    )
    packed_warm.pop("result")
    report["packed_load"] = {
        "first_process_verify_ms": packed_first_ms,
        "warm_verify": packed_warm,
        "embedded_file_count": len(packed.files),
        "pixel_sha256": packed.descriptor.get("pixel_sha256"),
        "source_scan_sha256": packed.descriptor.get("source_scan_sha256"),
    }
    scan = packed.capture_manifest.get("scan", {})
    scanner = packed.capture_manifest.get("scanner", {})
    report["fixture"].update(
        {
            "scan_shape": scan.get("shape"),
            "native_bits": scan.get("native_bits"),
            "scanner_model": scanner.get("model"),
        }
    )
    del packed
    gc.collect()
    report["memory"]["after_packed_load"] = _memory_sample()

    session, context_ms = elapsed_ms(lambda: NikonEditSession(capture))
    identity_settings = SavedEdit({"cms": False})
    output_settings = SavedEdit({"cms": False, "output": OUTPUT_EDIT})
    precal_settings = SavedEdit(PRECAL_EDIT)

    first_pixels, first_render_ms = elapsed_ms(
        lambda: render_edit(session, identity_settings, "display")[0]
    )
    first_output_pixels, first_output_ms = elapsed_ms(
        lambda: render_edit(session, output_settings, "display")[0]
    )
    cached_output = _measure_repeated(
        lambda: render_edit(session, output_settings, "display")[0], repeats
    )
    cached_output_pixels = cached_output.pop("result")
    precal_model, precal_model_ms = elapsed_ms(lambda: session._build(precal_settings.settings))
    _precal_parameters, precal_preoutput, precal_tables = precal_model
    first_precal_pixels, first_precal_ms = elapsed_ms(
        lambda: render_edit(session, precal_settings, "display")[0]
    )
    cached_precal = _measure_repeated(
        lambda: render_edit(session, precal_settings, "display")[0], repeats
    )
    cached_precal_pixels = cached_precal.pop("result")
    report["single_image"] = {
        "context_setup_ms": context_ms,
        "shape": list(first_pixels.shape),
        "first_display_render_ms": first_render_ms,
        "first_display_sha256": array_sha256(first_pixels),
        "first_output_edit_ms": first_output_ms,
        "first_output_edit_sha256": array_sha256(first_output_pixels),
        "cached_output_edit": cached_output,
        "cached_output_edit_sha256": array_sha256(cached_output_pixels),
        "precal_model_build_ms": precal_model_ms,
        "precal_model_preoutput_sha256": array_sha256(precal_preoutput),
        "precal_model_tables_sha256": array_sha256(precal_tables),
        "server_precal_thumbnail_pixels_ms": first_precal_ms,
        "server_precal_thumbnail_pixels_sha256": array_sha256(first_precal_pixels),
        "cached_precal_display": cached_precal,
        "cached_precal_display_sha256": array_sha256(cached_precal_pixels),
    }
    report["memory"]["after_single_image"] = _memory_sample()

    bounds = session.absolute_density_bounds()
    sessions = [session]
    additional_started = perf_counter()
    sessions.extend(
        NikonEditSession(
            capture,
            preview_sources=session.sources,
            density_bounds=bounds,
            verify=False,
        )
        for _index in range(image_count - 1)
    )
    report["roll_contexts"] = {
        "additional_context_setup_ms": (perf_counter() - additional_started) * 1000.0,
        "image_count": len(sessions),
    }
    report["memory"]["after_roll_contexts"] = _memory_sample()
    report["precal_refresh"] = run_thumbnail_refresh(
        sessions,
        precal_settings,
        workers,
        background_limit,
    )
    report["memory"]["after_precal_refresh"] = _memory_sample()
    report["project_discovery"] = benchmark_project_discovery(
        capture, image_count, repeats
    )
    report["memory"]["end"] = _memory_sample()
    report["memory"]["process_peak_rss_bytes"] = peak_rss_bytes()
    return report


def exact_sessions(capture: Path, count: int):
    master = NikonEditSession(capture)
    bounds = master.absolute_density_bounds()
    sessions = [master]
    sessions.extend(
        NikonEditSession(
            capture,
            preview_sources=master.sources,
            density_bounds=bounds,
            verify=False,
        )
        for _ in range(count)
    )
    return sessions


def emulation_sessions(capture: Path, count: int):
    source = capture / "scan.tiff"
    master = FileEditSession(source, "negative")
    bounds = master.absolute_density_bounds()
    sessions = [master]
    sessions.extend(
        FileEditSession(
            source,
            "negative",
            preview_sources=master.sources,
            layout=master.layout,
            density_bounds=bounds,
        )
        for _ in range(count)
    )
    return sessions


def render_thumbnail(session, settings, quality="draft"):
    image, _metadata = render_edit(session, settings, quality)
    return encode_jpeg(image, quality=88)


def run_project_workload(sessions, settings, workers: int, background_limit: int = 0):
    background_limit = max(1, background_limit or workers // 2)
    queue = PriorityWorkQueue(
        workers=workers,
        group_limits={"background": background_limit},
    )
    release = threading.Event()
    started = threading.Event()
    started_lock = threading.Lock()
    started_count = 0

    def thumbnail(session):
        nonlocal started_count
        with started_lock:
            started_count += 1
            if started_count >= background_limit:
                started.set()
        release.wait()
        return render_thumbnail(session, settings)

    futures = [
        queue.submit(
            f"thumbnail {index}",
            WorkPriority.THUMBNAIL,
            lambda _context, session=session: thumbnail(session),
            category="thumbnail",
            group="background",
        )
        for index, session in enumerate(sessions[1:], 1)
    ]
    started.wait(timeout=5)
    released_at = perf_counter()
    release.set()
    foreground_started = perf_counter()
    foreground = queue.submit(
        "current image",
        WorkPriority.IMMEDIATE,
        lambda _context: render_edit(sessions[0], settings, "display"),
        category="image",
    )
    foreground.result()
    foreground_ms = (perf_counter() - foreground_started) * 1000.0
    for future in futures:
        future.result()
    total_ms = (perf_counter() - released_at) * 1000.0
    queue.shutdown()
    return foreground_ms, total_ms


def report_mode(
    name: str, sessions, settings, precal_settings, workers, repeats, background_limit
):
    current = sessions[0]
    render_edit(current, settings, "display")
    single_ms = median_ms(lambda: render_edit(current, settings, "display"), repeats)
    thumbnail_ms = median_ms(lambda: render_thumbnail(current, settings), repeats)
    precal_ms = median_ms(
        lambda: render_edit(current, precal_settings, "display"), max(3, repeats // 2)
    )
    print(f"{name}.single_display_ms={single_ms:.3f}")
    print(f"{name}.single_thumbnail_ms={thumbnail_ms:.3f}")
    print(f"{name}.single_precal_display_ms={precal_ms:.3f}")
    for worker_count in workers:
        selected_background = min(
            max(1, worker_count - 1),
            background_limit or max(1, worker_count // 2),
        )
        foreground_ms, total_ms = run_project_workload(
            sessions, settings, worker_count, selected_background
        )
        print(
            f"{name}.project workers={worker_count} background={selected_background} "
            f"images={len(sessions) - 1} "
            f"foreground_ms={foreground_ms:.3f} thumbnails_total_ms={total_ms:.3f}"
        )
        precal_foreground_ms, precal_total_ms = run_project_workload(
            sessions, precal_settings, worker_count, selected_background
        )
        print(
            f"{name}.project_precal workers={worker_count} "
            f"background={selected_background} images={len(sessions) - 1} "
            f"foreground_ms={precal_foreground_ms:.3f} "
            f"thumbnails_total_ms={precal_total_ms:.3f}"
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("capture", type=Path)
    parser.add_argument("--images", type=int, default=24)
    parser.add_argument("--workers", default="1,2,4")
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--background-limit", type=int, default=0)
    parser.add_argument("--mode", choices=("exact", "emulation", "both"), default="both")
    parser.add_argument(
        "--phase0-baseline",
        action="store_true",
        help="measure packed loading, first and cached edits, and one roll Pre-cal refresh",
    )
    parser.add_argument(
        "--output-json",
        type=Path,
        help="write the Phase 0 report to this path as JSON",
    )
    args = parser.parse_args()
    workers = tuple(int(value) for value in args.workers.split(",") if value.strip())
    if args.images < 1 or args.repeats < 1 or not workers or min(workers) < 1:
        raise SystemExit("images and workers must be positive")
    if args.phase0_baseline:
        report = run_phase0_baseline(
            args.capture,
            args.images,
            max(workers),
            args.repeats,
            args.background_limit,
        )
        rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output_json is not None:
            args.output_json.parent.mkdir(parents=True, exist_ok=True)
            args.output_json.write_text(rendered, encoding="utf-8")
        print(rendered, end="")
        return 0
    settings = SavedEdit({"cms": False, "output": OUTPUT_EDIT})
    precal_settings = SavedEdit(PRECAL_EDIT)
    native = get_native_core()
    if native is not None:
        acceleration = native.configure_acceleration()
        choices = {
            name: details["backend"]
            for name, details in acceleration["operations"].items()
        }
        print(
            f"cpu_threads={native.cpu_threads} gpu={acceleration['fingerprint']['gpu'] or 'none'} "
            f"selected={choices}"
        )

    if args.mode in ("exact", "both"):
        sessions, setup_ms = elapsed_ms(lambda: exact_sessions(args.capture, args.images))
        print(f"exact.context_setup_ms={setup_ms:.3f}")
        report_mode(
            "exact",
            sessions,
            settings,
            precal_settings,
            workers,
            args.repeats,
            args.background_limit,
        )
    if args.mode in ("emulation", "both"):
        sessions, setup_ms = elapsed_ms(lambda: emulation_sessions(args.capture, args.images))
        print(f"emulation.context_setup_ms={setup_ms:.3f}")
        report_mode(
            "emulation",
            sessions,
            settings,
            precal_settings,
            workers,
            args.repeats,
            args.background_limit,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
