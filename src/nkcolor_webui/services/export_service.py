"""Standalone orchestration for local exports and optional Immich uploads."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import threading
from time import perf_counter
from typing import Callable, Dict, Mapping, Optional, Set
import uuid

import cv2
import numpy as np
import tifffile

from nkcolor_webui.exporting import render_export_name
from nkcolor_webui.immich import ImmichClient
from nkcolor_webui.models import ExportRequest

try:
    import imagecodecs
except ImportError:  # pragma: no cover - exercised by packaged builds without JPEG XL
    imagecodecs = None


EXPORT_EXTENSIONS = {"tiff": ".tiff", "png": ".png", "jxl": ".jxl"}


class _ExportProfile:
    """Collect named elapsed times for one exported image."""

    def __init__(self, clock: Callable[[], float] = perf_counter):
        self._clock = clock
        self._timings_ms: Dict[str, float] = {}

    def measure(self, name: str):
        profile = self

        class Measurement:
            def __enter__(self):
                self.started = profile._clock()
                return self

            def __exit__(self, _type, _value, _traceback):
                profile.add(name, (profile._clock() - self.started) * 1000.0)

        return Measurement()

    def add(self, name: str, elapsed_ms: float) -> None:
        self._timings_ms[str(name)] = self._timings_ms.get(str(name), 0.0) + float(elapsed_ms)

    def merge(self, prefix: str, timings: object) -> None:
        if not isinstance(timings, Mapping):
            return
        for name, elapsed_ms in timings.items():
            if isinstance(elapsed_ms, (int, float)):
                self.add(f"{prefix}{name}", float(elapsed_ms))

    def snapshot(self) -> Dict[str, float]:
        return {name: round(value, 1) for name, value in self._timings_ms.items()}


def _write_export_image_profiled(
    path: Path, image: np.ndarray, format_name: str
) -> Dict[str, float]:
    """Write one RGB image and return internal stage timings."""
    timings: Dict[str, float] = {}
    started = perf_counter()
    image = np.ascontiguousarray(image)
    timings["contiguous"] = (perf_counter() - started) * 1000.0
    if format_name == "tiff":
        started = perf_counter()
        tifffile.imwrite(
            path,
            image,
            photometric="rgb",
            compression="deflate",
            metadata=None,
        )
        timings["encode_write"] = (perf_counter() - started) * 1000.0
        return timings
    if format_name == "png":
        started = perf_counter()
        success, encoded = cv2.imencode(
            ".png",
            cv2.cvtColor(image, cv2.COLOR_RGB2BGR),
            [cv2.IMWRITE_PNG_COMPRESSION, 3],
        )
        if not success:
            raise RuntimeError("could not encode the PNG export")
        timings["encode"] = (perf_counter() - started) * 1000.0
        started = perf_counter()
        path.write_bytes(encoded.tobytes())
        timings["disk_write"] = (perf_counter() - started) * 1000.0
        return timings
    if format_name == "jxl":
        if imagecodecs is None or not imagecodecs.JPEGXL.available:
            raise RuntimeError("JPEG XL support is not available in this build")
        started = perf_counter()
        encoded = imagecodecs.jpegxl_encode(
            image,
            lossless=True,
            bitspersample=8 if image.dtype == np.uint8 else 16,
            photometric="rgb",
        )
        timings["encode"] = (perf_counter() - started) * 1000.0
        started = perf_counter()
        path.write_bytes(encoded)
        timings["disk_write"] = (perf_counter() - started) * 1000.0
        return timings
    raise ValueError("export format must be TIFF, PNG, or JPEG XL")


def write_export_image(path: Path, image: np.ndarray, format_name: str) -> None:
    """Write one RGB image without changing its sample precision."""
    _write_export_image_profiled(path, image, format_name)


class ExportService:
    """Validate and execute one export without access to application state."""

    def __init__(
        self,
        *,
        jpegxl_available: Optional[bool] = None,
        image_writer: Optional[Callable[[Path, np.ndarray, str], object]] = None,
        immich_factory: Optional[Callable[[str, str], object]] = None,
        activity_callback: Optional[Callable[[str, object], None]] = None,
        profile_callback: Optional[Callable[[str, Mapping[str, object]], None]] = None,
        clock: Callable[[], float] = perf_counter,
    ):
        if jpegxl_available is None:
            jpegxl_available = bool(
                imagecodecs is not None and imagecodecs.JPEGXL.available
            )
        self._jpegxl_available = bool(jpegxl_available)
        self._image_writer = image_writer or write_export_image
        self._profiled_image_writer = (
            _write_export_image_profiled
            if image_writer is None or image_writer is write_export_image
            else None
        )
        self._immich_factory = immich_factory or ImmichClient
        self._activity_callback = activity_callback
        self._profile_callback = profile_callback
        self._clock = clock
        self._progress_lock = threading.Lock()
        self._name_lock = threading.Lock()
        self._reserved_paths: Set[Path] = set()

    def _profile(self, stage: str, **details: object) -> None:
        if self._profile_callback is not None:
            try:
                self._profile_callback(stage, details)
            except Exception:
                # Diagnostics must not change an export result.
                pass

    def _activity(self, phase: str, progress) -> None:
        if self._activity_callback is None:
            return
        with self._progress_lock:
            self._activity_callback(phase, progress)

    def _destination(self, requested: str, project_root: Optional[Path]):
        if requested:
            destination = Path(requested).expanduser().resolve()
            existed = destination.exists()
            destination.mkdir(parents=True, exist_ok=True)
        elif project_root is not None:
            destination = Path(project_root).expanduser().resolve() / "exports"
            existed = destination.exists()
            destination.mkdir(parents=True, exist_ok=True)
        else:
            destination = Path(tempfile.mkdtemp(prefix="nkcolor-exports-")).resolve()
            existed = False
        if not destination.is_dir():
            raise NotADirectoryError(destination)
        return destination, not existed

    def _write_collision_safe(
        self,
        destination: Path,
        stem: str,
        extension: str,
        pixels: np.ndarray,
        format_name: str,
        reservations: Set[Path],
        profile: _ExportProfile,
    ) -> tuple[Path, Mapping[str, float]]:
        lock_started = self._clock()
        with self._name_lock:
            profile.add("name_lock_wait", (self._clock() - lock_started) * 1000.0)
            candidate = destination / f"{stem}{extension}"
            number = 2
            while candidate.exists() or candidate in self._reserved_paths:
                candidate = destination / f"{stem}-{number}{extension}"
                number += 1
            self._reserved_paths.add(candidate)
            reservations.add(candidate)
            if self._profiled_image_writer is None:
                timings = self._image_writer(candidate, pixels, format_name)
            else:
                timings = self._profiled_image_writer(candidate, pixels, format_name)
            return candidate, timings if isinstance(timings, Mapping) else {}

    def export(
        self,
        data: Mapping[str, object],
        *,
        project_root: Optional[Path],
        render_item: Callable,
        work_context=None,
        export_id: str = "",
    ) -> Dict[str, object]:
        request = ExportRequest.from_mapping(data)
        if request.format == "jxl" and not self._jpegxl_available:
            raise RuntimeError("JPEG XL support is not available in this build")

        export_id = str(export_id or uuid.uuid4().hex[:12])
        batch_started = self._clock()
        destination_started = self._clock()
        destination, remove_empty_destination = self._destination(
            request.folder, project_root
        )
        destination_ms = (self._clock() - destination_started) * 1000.0
        results = []
        uploads = []
        uploaded_asset_ids = []
        created_files = []
        reservations: Set[Path] = set()
        total = len(request.items)
        active_profile = None
        active_item_started = None
        active_capture_id = None
        active_index = None
        failed_stage = "setup"

        try:
            immich = None
            immich_connect_ms = 0.0
            if request.upload.destination == "immich":
                stage_started = self._clock()
                immich = self._immich_factory(
                    request.upload.server_url,
                    request.upload.api_key,
                )
                immich_connect_ms = (self._clock() - stage_started) * 1000.0
            for item_index, requested_model in enumerate(request.items):
                requested_item = requested_model.to_mapping()
                profile = _ExportProfile(self._clock)
                active_profile = profile
                item_started = self._clock()
                active_item_started = item_started
                active_capture_id = requested_model.id
                active_index = item_index + 1
                failed_stage = "render"

                def progress(phase, amount, *, _index=item_index):
                    fraction = None
                    if amount is not None:
                        fraction = (
                            _index + min(1.0, max(0.0, float(amount))) * 0.95
                        ) / total
                    self._activity(
                        f"Export {_index + 1}/{total} · {phase}", fraction
                    )
                    if work_context is not None:
                        work_context.progress(
                            fraction,
                            f"Image {_index + 1}/{total} · {phase}",
                        )

                progress.export_profile = profile
                with profile.measure("render_callback"):
                    pixels, item_metadata, source_image = render_item(
                        requested_item,
                        request.bit_depth,
                        progress,
                    )
                failed_stage = "render-result"
                if not isinstance(item_metadata, Mapping):
                    raise TypeError("export item metadata must be a mapping")
                source_path = Path(source_image)
                failed_stage = "naming"
                stage_started = self._clock()
                original_name = str(
                    item_metadata.get("name") or source_path.name
                )
                raw_name = Path(original_name).stem
                frame = item_metadata.get("frame")
                if raw_name.lower() in ("scan", "preview") and frame is not None:
                    raw_name = f"frame-{int(frame) + 1:02d}"
                    original_name = raw_name + source_path.suffix
                stem = render_export_name(
                    request.name_template,
                    original_name,
                    index=item_index + 1,
                    frame=frame,
                )
                profile.add("naming", (self._clock() - stage_started) * 1000.0)
                progress("writing file", 0.98)
                failed_stage = "write"
                with profile.measure("write_total"):
                    candidate, writer_timings = self._write_collision_safe(
                        destination,
                        stem,
                        EXPORT_EXTENSIONS[request.format],
                        pixels,
                        request.format,
                        reservations,
                        profile,
                    )
                profile.merge("writer_", writer_timings)
                created_files.append(candidate)
                results.append(
                    {
                        "id": requested_model.id,
                        "path": str(candidate),
                        "width": int(pixels.shape[1]),
                        "height": int(pixels.shape[0]),
                        "bit_depth": request.bit_depth,
                        "format": request.format,
                    }
                )

                if immich is not None:
                    failed_stage = "upload-edited"
                    captured_at = datetime.fromtimestamp(
                        source_path.stat().st_mtime,
                        timezone.utc,
                    ).isoformat(timespec="milliseconds").replace("+00:00", "Z")
                    progress("uploading edited image", 0.99)
                    with profile.measure("upload_edited"):
                        uploaded = immich.upload_asset(
                            candidate,
                            filename=candidate.name,
                            captured_at=captured_at,
                        )
                    uploaded_asset_ids.append(str(uploaded["id"]))
                    uploads.append(
                        {
                            "id": str(uploaded["id"]),
                            "capture_id": requested_model.id,
                            "name": candidate.name,
                            "kind": "export",
                            "status": str(uploaded.get("status", "created")),
                        }
                    )
                    if request.upload.raw_scans:
                        failed_stage = "upload-raw"
                        progress("uploading raw scan", 0.995)
                        with profile.measure("upload_raw"):
                            uploaded_raw = immich.upload_asset(
                                source_path,
                                filename=source_path.name,
                            )
                        uploaded_asset_ids.append(str(uploaded_raw["id"]))
                        uploads.append(
                            {
                                "id": str(uploaded_raw["id"]),
                                "capture_id": requested_model.id,
                                "name": source_path.name,
                                "kind": "raw",
                                "status": str(uploaded_raw.get("status", "created")),
                            }
                        )

                profile.add("total", (self._clock() - item_started) * 1000.0)
                try:
                    output_bytes = candidate.stat().st_size
                except OSError:
                    output_bytes = None
                self._profile(
                    "item",
                    export_id=export_id,
                    capture_id=requested_model.id,
                    index=item_index + 1,
                    images=total,
                    format=request.format,
                    bit_depth=request.bit_depth,
                    width=int(pixels.shape[1]),
                    height=int(pixels.shape[0]),
                    output_bytes=output_bytes,
                    timings_ms=profile.snapshot(),
                )
                active_profile = None
                active_item_started = None
                active_capture_id = None
                active_index = None

            album = None
            if immich is not None and request.upload.create_album:
                self._activity("Creating Immich album", 0.999)
                if work_context is not None:
                    work_context.progress(0.999, "Creating Immich album")
                album_started = self._clock()
                album = immich.create_album(
                    request.upload.album_name, uploaded_asset_ids
                )
                album_ms = (self._clock() - album_started) * 1000.0
            else:
                album_ms = 0.0
            self._activity("complete", 1.0)
            self._profile(
                "batch",
                export_id=export_id,
                images=total,
                format=request.format,
                bit_depth=request.bit_depth,
                destination_setup_ms=round(destination_ms, 1),
                immich_connect_ms=round(immich_connect_ms, 1),
                album_ms=round(album_ms, 1),
                elapsed_ms=round((self._clock() - batch_started) * 1000.0, 1),
            )
            return {
                "folder": str(destination),
                "files": results,
                "uploads": uploads,
                "album": album,
            }
        except Exception as error:
            self._activity("failed", None)
            if active_profile is not None and active_item_started is not None:
                active_profile.add("total", (self._clock() - active_item_started) * 1000.0)
                self._profile(
                    "item-failed",
                    export_id=export_id,
                    capture_id=active_capture_id,
                    index=active_index,
                    images=total,
                    failed_stage=failed_stage,
                    error=str(error),
                    timings_ms=active_profile.snapshot(),
                )
            self._profile(
                "batch-failed",
                export_id=export_id,
                images=total,
                format=request.format,
                bit_depth=request.bit_depth,
                error=str(error),
                elapsed_ms=round((self._clock() - batch_started) * 1000.0, 1),
            )
            for path in reversed(created_files):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            for path in reservations - set(created_files):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            if remove_empty_destination:
                try:
                    destination.rmdir()
                except OSError:
                    pass
            raise
        finally:
            with self._name_lock:
                self._reserved_paths.difference_update(reservations)


__all__ = ("EXPORT_EXTENSIONS", "ExportService", "write_export_image")
