"""Edit a TIFF that has no Nikon capture sidecar."""

from __future__ import annotations

from pathlib import Path
import threading
from time import perf_counter
from typing import Callable, Dict, Mapping, Optional, Tuple

import numpy as np
import tifffile

from nkcolor.density_bounds import crop_normalized, shared_relative_density_bounds
from nkcolor.lazy_sources import LazySources
from nkcolor.emulation.curve import (
    HI_PCT,
    LO_BASE_OFFSET,
    LO_BLEND_W,
    LO_PCT,
    NIKON_INSET,
    apply_curve_u16,
    load_curve,
    placement,
)
from nkcolor.emulation.density import to_density
from nkcolor.emulation.io import BitLayout, detect_bit_layout
from nkcolor.emulation.pipeline import DEFAULT_CURVE
from nkcolor.image import build_pyramid, evaluate_curve, is_identity_curve
from nkcolor.nikon.edit import EditSettings, cap_long_edge
from nkcolor.nikon.enhancement import (
    analyze_dee,
    analyze_drag,
    apply_dee,
    apply_drag,
)
from nkcolor.native_core import get_native_core
from nkcolor.nikon.slides import SlideCapture


FS16 = 65535


class FileEditSession:
    """Use pixels-only inversion for a negative. A positive keeps its pixels,
    or gets Nikon's slide tables when ``slide`` names them (2026-11-13)."""

    def __init__(
        self,
        path: Path,
        process: str,
        thumbnail_size: int = 480,
        editor_size: int = 2400,
        preview_sources: Optional[Mapping[str, np.ndarray]] = None,
        layout: Optional[BitLayout] = None,
        density_bounds: Optional[np.ndarray] = None,
        source: Optional[np.ndarray] = None,
        source_transform: Optional[Callable[[np.ndarray], np.ndarray]] = None,
        source_revision: str = "raw",
        slide: Optional[SlideCapture] = None,
    ):
        self.precalibration_lock = threading.Lock()
        self.slide = slide
        self._slide_tables = None
        self._source_path = Path(path)
        self._source_transform = source_transform
        self.source_revision = str(source_revision)
        self.process = process
        self.infrared_available = False
        self.infrared_sources = {}
        self._full_source = None
        self._prepared_density_bounds = None if density_bounds is None else np.asarray(
            density_bounds, dtype=np.float32
        ).reshape(3, 2)
        self._absolute_density_bounds = None
        self._density_reference = None
        if preview_sources is None:
            source = self._read_source() if source is None else np.asarray(source)
            if source.ndim != 3 or source.shape[2] < 3:
                raise ValueError("the TIFF must contain at least three color channels")
            source = source[..., :3]
            if not np.issubdtype(source.dtype, np.integer):
                raise TypeError("the TIFF must contain integer pixels")
            self.raw_source = source
            self.layout = detect_bit_layout(source)
            if self._source_transform is not None:
                source = self._source_transform(source)
            self._full_source = self._normalize_source(source)
            self.full_source_shape = tuple(self._full_source.shape)
            targets = {
                "thumbnail": thumbnail_size,
                "editor": editor_size,
            }
            levels = build_pyramid(self._full_source, targets)
            self.sources = {
                name: cap_long_edge(image, targets[name])
                for name, image in levels.items()
            }
        else:
            if layout is None:
                raise ValueError("prepared file pixels need their saved bit layout")
            self.raw_source = None
            self.layout = layout
            def checked(quality, value):
                prepared = np.asarray(value)[..., :3]
                if prepared.dtype != np.uint16 or prepared.ndim != 3 or prepared.shape[2] != 3:
                    raise TypeError(f"the {quality} source must be an H by W by 3 uint16 image")
                return prepared

            if isinstance(preview_sources, LazySources):
                # Saved previews are read when a step first uses them
                self.sources = preview_sources.with_check(checked)
            else:
                self.sources = {
                    quality: checked(quality, preview_sources[quality])
                    for quality in ("thumbnail", "editor")
                }
            with tifffile.TiffFile(self._source_path) as source_file:
                raw_shape = tuple(int(value) for value in source_file.pages[0].shape[:3])
                self.full_source_shape = (*raw_shape[:2], 3)
        self.curve = load_curve(str(DEFAULT_CURVE))
        codes = np.arange(FS16 + 1, dtype=np.float32) / np.float32(FS16)
        self.density_lut = to_density(
            codes, effective_bits=self.layout.effective_bits
        ).astype(np.float32)
        self.cms_supported = False

    def _read_source(self) -> np.ndarray:
        from nkcolor.nikon.edit import DISK_READS

        with DISK_READS:
            try:
                source = np.asarray(tifffile.memmap(self._source_path, mode="r"))
            except (OSError, ValueError):
                source = np.asarray(tifffile.imread(self._source_path))
        if source.ndim != 3 or source.shape[2] < 3:
            raise ValueError("the TIFF must contain at least three color channels")
        source = source[..., :3]
        if not np.issubdtype(source.dtype, np.integer):
            raise TypeError("the TIFF must contain integer pixels")
        return source

    @staticmethod
    def _normalize_source(source: np.ndarray) -> np.ndarray:
        source = np.asarray(source)
        if source.dtype == np.uint16:
            return source
        output = np.empty(source.shape, dtype=np.uint16)
        maximum = np.iinfo(source.dtype).max
        row_bytes = max(1, source.shape[1] * source.shape[2] * np.dtype(np.float64).itemsize)
        tile_rows = max(1, (16 * 1024 * 1024) // row_bytes)
        for row in range(0, source.shape[0], tile_rows):
            stop = min(source.shape[0], row + tile_rows)
            output[row:stop] = np.rint(
                source[row:stop].astype(np.float64) * FS16 / maximum
            ).astype(np.uint16)
        return output

    @property
    def full_pixels_retained(self) -> bool:
        """Whether the full-resolution source array is currently kept in memory."""
        return self._full_source is not None

    @property
    def full_source(self) -> np.ndarray:
        if self._full_source is None:
            source = self._read_source()
            if self._source_transform is not None:
                source = self._source_transform(source)
            self._full_source = self._normalize_source(source)
            self.full_source_shape = tuple(self._full_source.shape)
        return self._full_source

    @full_source.setter
    def full_source(self, source: np.ndarray) -> None:
        self._full_source = source
        self.full_source_shape = tuple(source.shape)

    def release_full_source(self, *, transformed: bool = False) -> None:
        self.raw_source = None
        self._full_source = None

    @staticmethod
    def _is_identity(settings: EditSettings) -> bool:
        return all(is_identity_curve(curve) for curve in settings.curves) and np.array_equal(
            settings.matrix, np.eye(3, dtype=np.float32)
        )

    def _base(self, source: np.ndarray, settings: EditSettings) -> np.ndarray:
        if settings.infrared_dust != "off":
            raise ValueError("this packed TIFF has no infrared channel")
        if self.process == "positive":
            return self._slide_base(source)
        native = get_native_core("emulation_default")
        if native is not None and self._is_identity(settings):
            height, width = source.shape[:2]
            if NIKON_INSET is None:
                analysis_rect = (0, 0, height, width)
            else:
                dy = min(int(round(height * NIKON_INSET[0])), (height - 1) // 2)
                dx = min(int(round(width * NIKON_INSET[1])), (width - 1) // 2)
                analysis_rect = (dy, dx, height - dy, width - dx)
            return native.emulation_default(
                source,
                self.density_lut,
                self.curve.x,
                self.curve.y,
                analysis_rect,
                0.1,
                LO_PCT,
                HI_PCT,
                LO_BLEND_W,
                LO_BASE_OFFSET,
            )
        with self.precalibration_lock:
            return self._base_with_precalibration(source, settings)

    def _slide_base(self, source: np.ndarray) -> np.ndarray:
        """A slide through Nikon's slide tables and the gamma 2.2 encode, or
        the pixels as they are when the scan has no slide tables."""
        if self.slide is None:
            return source
        if self._slide_tables is None:
            self._slide_tables = self.slide.display_tables()
        native = get_native_core("nikon_tables")
        if native is not None:
            return native.optimized_rgb16_lut(np.ascontiguousarray(source), self._slide_tables)
        tables = self._slide_tables
        return np.stack([tables[c][source[..., c]] for c in range(3)], axis=-1)

    def _base_with_precalibration(
        self, source: np.ndarray, settings: EditSettings
    ) -> np.ndarray:
        linear = source.astype(np.float32) / np.float32(FS16)
        density = to_density(linear, effective_bits=self.layout.effective_bits)
        if self._density_reference is None:
            self._ensure_density_coordinate()
        density = density - self._density_reference.reshape(1, 1, 3)
        if settings.density_bounds is not None:
            low = settings.density_bounds[:, 0].reshape(1, 1, 3)
            span = (settings.density_bounds[:, 1] - settings.density_bounds[:, 0]).reshape(1, 1, 3)
            normalized = (density - low) / span
            for channel, points in enumerate(settings.curves):
                if not is_identity_curve(points):
                    normalized[..., channel] = evaluate_curve(
                        normalized[..., channel], points
                    )
            density = low + normalized * span
        if settings.density_bounds is None:
            for channel, points in enumerate(settings.curves):
                if not is_identity_curve(points):
                    density[..., channel] = evaluate_curve(
                        density[..., channel], points
                    )
        density = np.einsum("kj,hwj->hwk", settings.matrix, density, optimize=True)
        anchors = placement(density, self.curve, applied_crop=0.0)
        return apply_curve_u16(density, self.curve, anchors)

    def _raw_source(self, quality: str, max_pixels: Optional[int] = None) -> np.ndarray:
        if quality not in self.sources:
            raise ValueError("unknown preview quality")
        return cap_long_edge(self.sources[quality], max_pixels)

    def render_post_cms_with_scale(
        self,
        settings: EditSettings,
        quality: str = "thumbnail",
        max_pixels: Optional[int] = None,
    ) -> Tuple[np.ndarray, Optional[np.ndarray], Dict[str, object]]:
        output, metadata = self.render_post_cms(
            settings, quality=quality, max_pixels=max_pixels
        )
        return output, None, metadata

    def render_preview_inversion_with_scale(
        self,
        settings: EditSettings,
        quality: str = "editor",
        max_pixels: Optional[int] = None,
    ) -> Tuple[np.ndarray, Optional[np.ndarray], Dict[str, object]]:
        output, metadata = self.render_preview_inversion(
            settings, quality=quality, max_pixels=max_pixels
        )
        return output, None, metadata

    def render_full_base_with_scale(
        self,
        settings: EditSettings,
        tile_rows: int = 128,
        progress=None,
    ):
        output, metadata = self.render_full_base(
            settings, tile_rows=tile_rows, progress=progress
        )
        return output, None, metadata

    def render_post_cms(
        self,
        settings: EditSettings,
        quality: str = "thumbnail",
        recovery_bounds=None,
        max_pixels: Optional[int] = None,
    ) -> Tuple[np.ndarray, Dict[str, object]]:
        """Render one 16-bit preview before output edits (this path has no CMS)."""
        source = self._raw_source(quality, max_pixels=max_pixels)
        started = perf_counter()
        output = self._base(source, settings)
        output = self.apply_drag_stage(output, settings)
        output = self.apply_dee_stage(output, settings)
        return output, {
            "quality": quality,
            "render_ms": (perf_counter() - started) * 1000.0,
            "shape": list(output.shape),
            "final_exposures": [0, 0, 0],
            "table_words_changed": 0,
            "cms": False,
        }

    def render(
        self,
        settings: EditSettings,
        quality: str = "thumbnail",
        recovery_bounds=None,
        max_pixels: Optional[int] = None,
    ) -> Tuple[np.ndarray, Dict[str, object]]:
        """Render one 8-bit preview before output edits."""
        output, metadata = self.render_post_cms(
            settings,
            quality=quality,
            recovery_bounds=recovery_bounds,
            max_pixels=max_pixels,
        )
        return ((output.astype(np.uint32) + 128) // 257).astype(np.uint8), metadata

    def render_preview_inversion(
        self,
        settings: EditSettings,
        quality: str = "editor",
        recovery_bounds=None,
        max_pixels: Optional[int] = None,
    ) -> Tuple[np.ndarray, Dict[str, object]]:
        source = self._raw_source(quality, max_pixels=max_pixels)
        started = perf_counter()
        output = self._base(source, settings)
        return output, {
            "quality": quality,
            "render_ms": (perf_counter() - started) * 1000.0,
            "shape": list(output.shape),
            "final_exposures": [0, 0, 0],
            "cms": False,
        }

    @staticmethod
    def apply_drag_stage(image: np.ndarray, settings: EditSettings) -> np.ndarray:
        """Return the DRAG result. Never change the cached input image."""
        return apply_drag(image, settings.enhancement, in_place=False)

    @staticmethod
    def apply_dee_stage(image: np.ndarray, settings: EditSettings) -> np.ndarray:
        """Return the DEE result. Never change the cached input image."""
        return apply_dee(image, settings.enhancement, in_place=False)

    @staticmethod
    def apply_cms_stage(image: np.ndarray, settings: EditSettings) -> np.ndarray:
        return image

    def render_preview_base(
        self,
        settings: EditSettings,
        quality: str = "editor",
        recovery_bounds=None,
        max_pixels: Optional[int] = None,
    ) -> Tuple[np.ndarray, Dict[str, object]]:
        output, metadata = self.render_preview_inversion(
            settings,
            quality=quality,
            recovery_bounds=recovery_bounds,
            max_pixels=max_pixels,
        )
        output = self.apply_drag_stage(output, settings)
        output = self.apply_dee_stage(output, settings)
        output = self.apply_cms_stage(output, settings)
        return output, metadata

    def render_full_base(
        self,
        settings: EditSettings,
        tile_rows: int = 128,
        recovery_bounds=None,
        progress=None,
    ):
        started = perf_counter()
        if progress:
            progress("inverting pixels", 0.0)
        source_started = perf_counter()
        full_source = self.full_source
        source_ms = (perf_counter() - source_started) * 1000.0
        inversion_started = perf_counter()
        output = self._base(full_source, settings)
        inversion_ms = (perf_counter() - inversion_started) * 1000.0
        enhancement_analysis_ms = 0.0
        enhancement_ms = 0.0
        if settings.enhancement.gem or settings.enhancement.roc:
            if progress:
                progress("analyzing Digital GEM and ROC", 0.0)
            stage_started = perf_counter()
            drag_analysis = analyze_drag(output, settings.enhancement)
            enhancement_analysis_ms += (perf_counter() - stage_started) * 1000.0
            if progress:
                progress("applying Digital GEM and ROC", 0.0)
            stage_started = perf_counter()
            output = apply_drag(
                output,
                settings.enhancement,
                analysis=drag_analysis,
                tile_rows=tile_rows,
                in_place=True,
            )
            enhancement_ms += (perf_counter() - stage_started) * 1000.0
        if settings.enhancement.dee.enabled:
            if progress:
                progress("analyzing Digital DEE", 0.0)
            stage_started = perf_counter()
            dee_analysis = analyze_dee(output, settings.enhancement)
            enhancement_analysis_ms += (perf_counter() - stage_started) * 1000.0
            if progress:
                progress("applying Digital DEE", 0.0)
            stage_started = perf_counter()
            output = apply_dee(
                output,
                settings.enhancement,
                analysis=dee_analysis,
                tile_rows=tile_rows,
                in_place=True,
            )
            enhancement_ms += (perf_counter() - stage_started) * 1000.0
        if progress:
            progress("complete", 1.0)
        return output, {
            "quality": "full-16-bit",
            "render_ms": (perf_counter() - started) * 1000.0,
            "shape": list(output.shape),
            "final_exposures": [0, 0, 0],
            "cms": False,
            "enhancement": list(settings.enhancement.active_names()),
            "timings_ms": {
                "source": source_ms,
                "inversion": inversion_ms,
                "enhancement_analysis": enhancement_analysis_ms,
                "enhancement": enhancement_ms,
            },
        }

    def absolute_density_bounds(self) -> np.ndarray:
        if self._absolute_density_bounds is not None:
            return self._absolute_density_bounds.copy()
        self._absolute_density_bounds, self._density_reference = shared_relative_density_bounds(
            self.sources["thumbnail"], source_max=FS16
        )
        return self._absolute_density_bounds.copy()

    def _ensure_density_coordinate(self) -> None:
        if self._density_reference is not None:
            return
        self._absolute_density_bounds, self._density_reference = shared_relative_density_bounds(
            self.sources["thumbnail"], source_max=FS16
        )

    def density_bounds_for_crop(self, crop_bounds) -> np.ndarray:
        self._ensure_density_coordinate()
        bounds, _reference = shared_relative_density_bounds(
            crop_normalized(self.sources["thumbnail"], crop_bounds),
            source_max=FS16,
            reference=self._density_reference,
        )
        return bounds

    def histograms(self, bins: int = 128, density_bounds=None, crop_bounds=None) -> Dict[str, object]:
        source = self.sources["thumbnail"]
        if crop_bounds is not None:
            source = crop_normalized(source, crop_bounds)
        source = source.astype(np.float32) / np.float32(FS16)
        values = to_density(source, effective_bits=self.layout.effective_bits)
        self._ensure_density_coordinate()
        values -= self._density_reference.reshape(1, 1, 3)
        bounds = self.absolute_density_bounds() if density_bounds is None else np.asarray(density_bounds, dtype=np.float32).reshape(3, 2)
        payload: Dict[str, object] = {"bounds": bounds.tolist()}
        for channel, name in enumerate(("red", "green", "blue")):
            low, high = bounds[channel]
            counts, _ = np.histogram(values[..., channel], bins=bins, range=(float(low), float(high)))
            shown = counts.astype(np.float64)
            payload[name] = (shown / shown.max() if shown.max() else shown).tolist()
        return payload

    def density_at(self, x: float, y: float, density_bounds, radius: int = 0) -> list[float]:
        """Return one editor-preview pixel on the shared density axis;
        ``radius`` > 0 gives the median of the square around it, as the
        Nikon editor does."""
        source = self.sources["editor"]
        height, width = source.shape[:2]
        column = min(width - 1, max(0, int(float(x) * width)))
        row = min(height - 1, max(0, int(float(y) * height)))
        size = max(0, int(radius))
        patch = source[max(0, row - size) : row + size + 1, max(0, column - size) : column + size + 1]
        linear = patch.reshape(-1, patch.shape[-1])[:, :3].astype(np.float32) / np.float32(FS16)
        density = np.median(to_density(linear, effective_bits=self.layout.effective_bits), axis=0)
        self._ensure_density_coordinate()
        density -= self._density_reference
        bounds = np.asarray(density_bounds, dtype=np.float32).reshape(3, 2)
        return ((density - bounds[:, 0]) / (bounds[:, 1] - bounds[:, 0])).tolist()
