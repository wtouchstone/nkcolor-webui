"""Standalone orchestration for local exports and optional Immich uploads."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import os
import tempfile
import threading
from time import perf_counter
from typing import Callable, Dict, Mapping, Optional, Set
import uuid

import numpy as np

from nkcolor import native_codecs
from nkcolor.nikon.profiles import output_gray_icc_profile, output_icc_profile
from nkcolor_webui.exporting import render_export_name
from nkcolor_webui.immich import ImmichClient
from nkcolor_webui.models import ExportRequest
from nkcolor_webui.models.operations import (
    EXPORT_FORMAT_ERROR,
    EXPORT_FORMATS,
    ExportEncoding,
)

try:
    import imagecodecs
except ImportError:  # pragma: no cover - exercised by builds without imagecodecs
    imagecodecs = None


EXPORT_EXTENSIONS = {name: value.extension for name, value in EXPORT_FORMATS.items()}


class ExportCancelledError(RuntimeError):
    """Raised when an export in progress is cancelled by the user."""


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


#: The codec each format needs from imagecodecs; None means that the native
#: library writes it (TIFF, PNG, JPEG and WebP since 2026-11-11).
_FORMAT_CODECS = {
    "tiff": None,
    "png": None,
    "jxl": "JPEGXL",
    "jpeg": None,
    "webp": None,
    "avif": "AVIF",
}


def export_format_availability() -> Dict[str, bool]:
    """Return which export formats this build can write."""
    return {
        name: codec is None
        or bool(imagecodecs is not None and getattr(imagecodecs, codec).available)
        for name, codec in _FORMAT_CODECS.items()
    }


def _reduce_bits(image: np.ndarray, bits: int) -> np.ndarray:
    """Round 16-bit samples to a smaller unsigned range in a 16-bit array."""
    if image.dtype != np.uint16 or bits >= 16:
        return image
    top = (1 << bits) - 1
    return ((image.astype(np.uint32) * top + 32767) // 65535).astype(np.uint16)


def _encode(image: np.ndarray, encoding: ExportEncoding, bit_depth: int) -> bytes:
    """Encode one RGB or gray image in memory. A two-dimensional image is
    gray: Nikon Scan's Grayscale (2026-11-13).

    The native library writes PNG, JPEG and WebP (``nkcolor.native_codecs``,
    byte for byte the files of OpenCV and imagecodecs). JPEG XL and AVIF
    still come from imagecodecs.

    Every file says it is sRGB (user report, 2026-11-13: exported files had
    no colour profile): PNG, JPEG, WebP and TIFF carry Nikon's sRGB profile;
    JPEG XL and AVIF carry their own sRGB colour description. A gray PNG,
    JPEG or TIFF carries Nikon's gray gamma 2.2 profile. WebP has no gray
    picture, and imagecodecs writes a gray AVIF five times larger than the
    RGB file (measured 2026-11-13: 6.5 MB against 1.3 MB). Both are written
    as RGB with equal channels; chroma sampling makes that 0.98 MB.
    """
    format_name = encoding.format
    height, width = image.shape[:2]
    gray = image.ndim == 2
    profile = output_gray_icc_profile() if gray else output_icc_profile()
    if format_name == "png":
        return native_codecs.embed_icc(
            native_codecs.encode_png(image, int(encoding["level"])),
            "png", profile, width, height,
        )
    if format_name == "jpeg":
        return native_codecs.embed_icc(
            native_codecs.encode_jpeg_export(
                image, int(encoding["quality"]), str(encoding["chroma"])
            ),
            "jpeg", profile, width, height,
        )
    if format_name == "webp":
        if gray:
            image = np.ascontiguousarray(np.repeat(image[:, :, None], 3, axis=2))
        return native_codecs.embed_icc(
            native_codecs.encode_webp(
                image,
                int(encoding["quality"]),
                int(encoding["effort"]),
                bool(encoding["lossless"]),
            ),
            "webp", output_icc_profile(), width, height,
        )
    codec = _FORMAT_CODECS[format_name]
    if imagecodecs is None or not getattr(imagecodecs, codec).available:
        raise RuntimeError(
            f"{EXPORT_FORMATS[format_name].label} support is not available in this build"
        )
    if format_name == "jxl":
        # libjxl: distance 0 is mathematically lossless, the same file as the
        # lossless switch (measured 2026-11-06); 1.0 is "visually lossless"
        lossless = bool(encoding["lossless"]) or float(encoding["distance"]) == 0.0
        # A gray file has a transfer curve and no primaries
        colour = {"photometric": "gray"} if gray else {"photometric": "rgb", "primaries": "srgb"}
        return imagecodecs.jpegxl_encode(
            image,
            effort=int(encoding["effort"]),
            lossless=lossless,
            distance=None if lossless else float(encoding["distance"]),
            bitspersample=8 if image.dtype == np.uint8 else 16,
            # The pixels are sRGB-encoded at every depth (Nikon sRGB, or the
            # CMS-off output read as sRGB like the other formats). Without
            # these imagecodecs labels 16-bit files linear, so viewers show
            # them flat (user report, 2026-11-06). 8-bit bytes are unchanged.
            transfer="srgb",
            **colour,
            # Without it libjxl runs on one core. All cores gave the same
            # bytes, lossy and lossless, about 6 times faster (2026-11-06)
            numthreads=os.cpu_count() or 1,
        )
    if format_name == "avif":
        lossless = bool(encoding["lossless"])
        if gray:
            image = np.ascontiguousarray(np.repeat(image[:, :, None], 3, axis=2))
        return imagecodecs.avif_encode(
            _reduce_bits(image, bit_depth),
            level=100 if lossless else int(encoding["quality"]),
            # AVIF counts speed, the reverse of effort.
            speed=10 - int(encoding["effort"]),
            bitspersample=bit_depth,
            pixelformat="yuv444" if lossless else "yuv" + str(encoding["chroma"]),
            # Mark the file sRGB: without these the file says "unspecified"
            # (2026-11-13). The decoded pixels do not change.
            primaries="srgb",
            transfer="srgb",
        )
    raise ValueError(EXPORT_FORMAT_ERROR)


def _write_export_image_profiled(
    path: Path,
    image: np.ndarray,
    format_name: str,
    encoding: Optional[ExportEncoding] = None,
    bit_depth: Optional[int] = None,
) -> Dict[str, float]:
    """Write one RGB or gray image and return internal stage timings."""
    if format_name not in EXPORT_FORMATS:
        raise ValueError(EXPORT_FORMAT_ERROR)
    if encoding is None:
        encoding = ExportEncoding.from_mapping(format_name, {})
    if bit_depth is None:
        bit_depth = 8 if image.dtype == np.uint8 else 16
    timings: Dict[str, float] = {}
    started = perf_counter()
    image = np.ascontiguousarray(image)
    timings["contiguous"] = (perf_counter() - started) * 1000.0
    if format_name == "tiff":
        # The native library writes the file as tifffile wrote it
        # (``native_codecs.write_tiff``).
        started = perf_counter()
        profile = output_gray_icc_profile() if image.ndim == 2 else output_icc_profile()
        native_codecs.write_tiff(path, image, str(encoding["compression"]), profile)
        timings["encode_write"] = (perf_counter() - started) * 1000.0
        return timings
    started = perf_counter()
    encoded = _encode(image, encoding, bit_depth)
    timings["encode"] = (perf_counter() - started) * 1000.0
    started = perf_counter()
    path.write_bytes(encoded)
    timings["disk_write"] = (perf_counter() - started) * 1000.0
    return timings


def write_export_image(
    path: Path,
    image: np.ndarray,
    format_name: str,
    encoding: Optional[ExportEncoding] = None,
    bit_depth: Optional[int] = None,
) -> None:
    """Write one RGB or gray image without changing its sample precision."""
    _write_export_image_profiled(path, image, format_name, encoding, bit_depth)


class ExportService:
    """Validate and execute one export without access to application state."""

    def __init__(
        self,
        *,
        available_formats: Optional[Mapping[str, bool]] = None,
        image_writer: Optional[Callable[..., object]] = None,
        immich_factory: Optional[Callable[[str, str], object]] = None,
        activity_callback: Optional[Callable[[str, object], None]] = None,
        profile_callback: Optional[Callable[[str, Mapping[str, object]], None]] = None,
        clock: Callable[[], float] = perf_counter,
    ):
        if available_formats is None:
            available_formats = export_format_availability()
        self._available_formats = {
            name: bool(available_formats.get(name, False)) for name in EXPORT_FORMATS
        }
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
        self._cancel_lock = threading.Lock()
        self._active_cancel_events: Set[threading.Event] = set()
        self._reserved_paths: Set[Path] = set()

    def cancel_active(self) -> bool:
        """Signal all active exports to cancel. Returns True if any were active."""
        with self._cancel_lock:
            events = list(self._active_cancel_events)
        for event in events:
            event.set()
        return bool(events)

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
        request: ExportRequest,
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
            writer = self._profiled_image_writer or self._image_writer
            timings = writer(
                candidate, pixels, request.format, request.encoding, request.bit_depth
            )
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
        if not self._available_formats[request.format]:
            raise RuntimeError(
                f"{EXPORT_FORMATS[request.format].label} support is not available in this build"
            )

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
        cancel_event = threading.Event()
        with self._cancel_lock:
            self._active_cancel_events.add(cancel_event)

        def check_cancelled() -> None:
            if cancel_event.is_set() or getattr(work_context, "cancelled", False):
                raise ExportCancelledError("Export cancelled.")

        try:
            check_cancelled()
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
                check_cancelled()
                requested_item = requested_model.to_mapping()
                profile = _ExportProfile(self._clock)
                active_profile = profile
                item_started = self._clock()
                active_item_started = item_started
                active_capture_id = requested_model.id
                active_index = item_index + 1
                failed_stage = "render"

                def progress(phase, amount, *, _index=item_index):
                    check_cancelled()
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
                    # Depths above 8 render at 16 bits; the writer reduces them.
                    pixels, item_metadata, source_image = render_item(
                        requested_item,
                        8 if request.bit_depth == 8 else 16,
                        progress,
                    )
                failed_stage = "render-result"
                if not isinstance(item_metadata, Mapping):
                    raise TypeError("export item metadata must be a mapping")
                if request.color == "gray":
                    # Nikon Scan's Grayscale: one channel from the finished
                    # RGB picture (2026-11-13)
                    failed_stage = "grayscale"
                    with profile.measure("grayscale"):
                        pixels = native_codecs.gray_from_rgb(pixels)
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
                check_cancelled()
                progress("writing file", 0.98)
                failed_stage = "write"
                with profile.measure("write_total"):
                    candidate, writer_timings = self._write_collision_safe(
                        destination,
                        stem,
                        EXPORT_EXTENSIONS[request.format],
                        pixels,
                        request,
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
                    check_cancelled()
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
                        check_cancelled()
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
                    encoding=request.encoding.to_mapping(),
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
                check_cancelled()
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
                encoding=request.encoding.to_mapping(),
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
        except ExportCancelledError:
            self._activity("cancelled", None)
            if active_profile is not None and active_item_started is not None:
                active_profile.add("total", (self._clock() - active_item_started) * 1000.0)
                self._profile(
                    "item-cancelled",
                    export_id=export_id,
                    capture_id=active_capture_id,
                    index=active_index,
                    images=total,
                    failed_stage=failed_stage,
                    timings_ms=active_profile.snapshot(),
                )
            self._profile(
                "batch-cancelled",
                export_id=export_id,
                images=total,
                format=request.format,
                bit_depth=request.bit_depth,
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
            with self._cancel_lock:
                self._active_cancel_events.discard(cancel_event)
            with self._name_lock:
                self._reserved_paths.difference_update(reservations)


__all__ = (
    "EXPORT_EXTENSIONS",
    "ExportCancelledError",
    "ExportService",
    "write_export_image",
)
