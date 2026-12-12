"""One reusable renderer for the edits after the post-CMS image."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import threading
from time import perf_counter
from typing import Callable, Dict, Optional, Tuple

import numpy as np

from .grading import apply_tables_python, build_grading_offsets
from .lch import apply_lch_edits, lch_is_identity
from .native import native_kernels
from .settings import OutputSettings, coerce_output_settings
from .tones import FS16, HDR_TABLE_MAX, build_hdr_tone_tables, build_tone_tables

_HIGHLIGHT_WHITE_PERCENTILE = 99.99
_HIGHLIGHT_BLOCK_SIZE = 4
DEFAULT_HIGHLIGHT_KNEE = 0.90
_HIGHLIGHT_KNEE_MIN = 0.50
_HIGHLIGHT_KNEE_MAX = 0.95


def clamp_highlight_knee(knee: object) -> float:
    try:
        value = float(knee)
    except (TypeError, ValueError):
        return DEFAULT_HIGHLIGHT_KNEE
    if not np.isfinite(value):
        return DEFAULT_HIGHLIGHT_KNEE
    return max(_HIGHLIGHT_KNEE_MIN, min(_HIGHLIGHT_KNEE_MAX, value))


def _mobius_shoulder(values: np.ndarray, knee: float, peak: float) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float64)
    k = clamp_highlight_knee(knee)
    p = float(peak)
    if p <= 1.0 + 1e-9 or k >= 1.0 - 1e-9:
        return np.clip(arr, 0.0, 1.0)
    span_out = 1.0 - k
    span_in = p - k
    big_t = span_in / span_out
    c = 1.0 - 1.0 / big_t
    t = np.maximum(arr - k, 0.0) / span_out
    rolled = np.minimum(1.0, k + span_out * (t / (1.0 + c * t)))
    positive = np.where(arr > 0.0, arr, 0.0)
    return np.where(arr <= k, positive, np.where(arr >= p, 1.0, rolled))


def _stable_highlight_samples(values: np.ndarray) -> np.ndarray:
    samples = np.asarray(values, dtype=np.float64)
    if samples.ndim == 2 and min(samples.shape) >= _HIGHLIGHT_BLOCK_SIZE:
        height = (samples.shape[0] // _HIGHLIGHT_BLOCK_SIZE) * _HIGHLIGHT_BLOCK_SIZE
        width = (samples.shape[1] // _HIGHLIGHT_BLOCK_SIZE) * _HIGHLIGHT_BLOCK_SIZE
        blocks = samples[:height, :width].reshape(
            height // _HIGHLIGHT_BLOCK_SIZE,
            _HIGHLIGHT_BLOCK_SIZE,
            width // _HIGHLIGHT_BLOCK_SIZE,
            _HIGHLIGHT_BLOCK_SIZE,
        )
        rows = (blocks[:, :, :, 0] + blocks[:, :, :, 1]) + (
            blocks[:, :, :, 2] + blocks[:, :, :, 3]
        )
        total = (rows[:, 0, :] + rows[:, 1, :]) + (rows[:, 2, :] + rows[:, 3, :])
        samples = total / 16.0
    return samples.reshape(-1)


_AUTO_BACKEND = object()


@dataclass(frozen=True)
class PreparedOutput:
    tables: np.ndarray
    grading_offsets: Optional[np.ndarray]

    def __iter__(self):
        yield self.tables
        yield self.grading_offsets

    def __getitem__(self, index: int):
        return (self.tables, self.grading_offsets)[index]


@dataclass(frozen=True)
class PreparedHdrOutput:
    tables: Optional[np.ndarray]
    top_slopes: Optional[np.ndarray]
    grading_offsets: Optional[np.ndarray]


def _crop_slice(shape: Tuple[int, int], bounds) -> Tuple[slice, slice]:
    height, width = int(shape[0]), int(shape[1])
    if bounds is None:
        return slice(0, height), slice(0, width)
    left, top, right, bottom = (float(v) for v in bounds)
    row0 = max(0, min(height - 1, int(np.floor(top * height))))
    row1 = max(row0 + 1, min(height, int(np.ceil(bottom * height))))
    col0 = max(0, min(width - 1, int(np.floor(left * width))))
    col1 = max(col0 + 1, min(width, int(np.ceil(right * width))))
    return slice(row0, row1), slice(col0, col1)


def _eval_hdr_python(
    source: np.ndarray,
    scale: Optional[np.ndarray],
    prepared: PreparedHdrOutput,
) -> np.ndarray:
    vals = source.astype(np.float64) / float(FS16)
    if scale is not None:
        vals = vals * scale[..., None].astype(np.float64)
    if prepared.tables is not None and prepared.top_slopes is not None:
        out = np.empty_like(vals)
        max_idx = FS16
        step_inv = float(max_idx) / HDR_TABLE_MAX
        for ch in range(3):
            tbl = prepared.tables[ch].astype(np.float64)
            slope = float(prepared.top_slopes[ch])
            x = vals[..., ch]
            pos = np.clip(x, 0.0, HDR_TABLE_MAX) * step_inv
            idx = np.minimum(pos.astype(np.int64), max_idx - 1)
            frac = pos - idx
            interp = tbl[idx] + (tbl[idx + 1] - tbl[idx]) * frac
            over = tbl[-1] + (x - HDR_TABLE_MAX) * slope
            out[..., ch] = np.maximum(np.where(x >= HDR_TABLE_MAX, over, interp), 0.0)
        vals = out
    if prepared.grading_offsets is not None:
        luma_f = vals[..., 0] * 0.2126 + vals[..., 1] * 0.7152 + vals[..., 2] * 0.0722
        luma = np.rint(np.clip(luma_f, 0.0, 1.0) * float(FS16)).astype(np.int64)
        vals = np.maximum(vals + prepared.grading_offsets[luma].astype(np.float64) / float(FS16), 0.0)
    return vals


class OutputRenderer:
    """Apply all normal output controls to an RGB uint16 image."""

    def __init__(self, backend=_AUTO_BACKEND, cache_capacity: int = 16):
        if cache_capacity < 0:
            raise ValueError("the output cache capacity must not be negative")
        self._backend = backend
        self.cache_capacity = int(cache_capacity)
        self._cache = OrderedDict()
        self._hdr_cache = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _key(settings: OutputSettings):
        return (
            settings.tone_curves,
            settings.curve_gamma,
            settings.brightness,
            settings.contrast,
            settings.color_balance.tobytes(),
            settings.temperature,
            settings.grading.tobytes(),
            settings.quick_tones,
        )

    def prepare(self, value: object) -> Optional[PreparedOutput]:
        settings = coerce_output_settings(value)
        grading_is_zero = not np.any(settings.grading[:, 1])
        key = self._key(settings)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached
        tables = build_tone_tables(settings)
        if tables is None and grading_is_zero:
            return None
        if tables is None:
            inputs = np.arange(65536, dtype=np.uint16)
            tables = np.repeat(inputs.reshape(1, -1), 3, axis=0)
        prepared = PreparedOutput(tables, build_grading_offsets(settings.grading))
        if self.cache_capacity:
            with self._lock:
                self._cache[key] = prepared
                self._cache.move_to_end(key)
                while len(self._cache) > self.cache_capacity:
                    self._cache.popitem(last=False)
        return prepared

    def prepare_hdr(self, value: object) -> PreparedHdrOutput:
        settings = coerce_output_settings(value)
        key = self._key(settings)
        with self._lock:
            cached = self._hdr_cache.get(key)
            if cached is not None:
                self._hdr_cache.move_to_end(key)
                return cached
        tone = build_hdr_tone_tables(settings)
        tables, slopes = (None, None) if tone is None else tone
        prepared = PreparedHdrOutput(
            tables, slopes, build_grading_offsets(settings.grading)
        )
        if self.cache_capacity:
            with self._lock:
                self._hdr_cache[key] = prepared
                self._hdr_cache.move_to_end(key)
                while len(self._hdr_cache) > self.cache_capacity:
                    self._hdr_cache.popitem(last=False)
        return prepared

    def hdr_peak(
        self,
        image: np.ndarray,
        scale: Optional[np.ndarray],
        value: object,
        *,
        prepared: Optional[PreparedHdrOutput] = None,
        recovery_bounds=None,
        tile_rows: int = 256,
    ) -> float:
        """Measure the in-crop 4x4 block-averaged 99.95th percentile peak after
        unclipped output tone edits and grading."""
        settings = coerce_output_settings(value)
        source = np.asarray(image)
        selected = self.prepare_hdr(settings) if prepared is None else prepared
        row_slice, col_slice = _crop_slice(source.shape[:2], recovery_bounds)
        sub_img = source[row_slice, col_slice]
        sub_scale = None if scale is None else scale[row_slice, col_slice]
        backend = self.backend
        samples = []
        step = max(4, (int(tile_rows) // 4) * 4)
        for row in range(0, sub_img.shape[0], step):
            band_img = sub_img[row : row + step]
            band_scale = None if sub_scale is None else sub_scale[row : row + step]
            if backend is not None:
                samples.append(
                    backend.output_edit_hdr_samples(
                        band_img,
                        band_scale,
                        selected.tables,
                        selected.top_slopes,
                        selected.grading_offsets,
                    )
                )
            else:
                vals = _eval_hdr_python(band_img, band_scale, selected)
                samples.append(_stable_highlight_samples(np.max(vals, axis=2)))
        if not samples:
            return 1.0
        merged = samples[0] if len(samples) == 1 else np.concatenate(samples)
        if merged.size == 0:
            return 1.0
        if backend is not None:
            peak = backend.percentile(merged, _HIGHLIGHT_WHITE_PERCENTILE)
        else:
            peak = float(np.percentile(merged, _HIGHLIGHT_WHITE_PERCENTILE))
        return max(1.0, float(peak))

    def apply_hdr(
        self,
        image: np.ndarray,
        scale: Optional[np.ndarray],
        value: object,
        *,
        peak: Optional[float] = None,
        knee: float = DEFAULT_HIGHLIGHT_KNEE,
        prepared: Optional[PreparedHdrOutput] = None,
        recovery_bounds=None,
    ) -> np.ndarray:
        """Apply unclipped output edits + ONE ratio-preserving concave C1
        Mobius shoulder at ``knee`` (`0.50..0.95`, default `0.90`)."""
        settings = coerce_output_settings(value)
        source = np.asarray(image)
        if source.dtype != np.uint16 or source.ndim != 3 or source.shape[2] != 3:
            raise TypeError("output pixels must be an H by W by 3 uint16 image")
        selected = self.prepare_hdr(settings) if prepared is None else prepared
        resolved_peak = (
            self.hdr_peak(
                source,
                scale,
                settings,
                prepared=selected,
                recovery_bounds=recovery_bounds,
            )
            if peak is None
            else float(peak)
        )
        resolved_knee = clamp_highlight_knee(knee)
        backend = self.backend
        if backend is not None:
            output = backend.output_edit_hdr_rgb16(
                source,
                scale,
                selected.tables,
                selected.top_slopes,
                selected.grading_offsets,
                resolved_peak,
                resolved_knee,
            )
        else:
            vals = _eval_hdr_python(source, scale, selected)
            if resolved_peak > 1.0 + 1e-9 and resolved_knee < 1.0 - 1e-9:
                m = np.max(vals, axis=2)
                touch = m > resolved_knee
                if np.any(touch):
                    m_out = _mobius_shoulder(m[touch], resolved_knee, resolved_peak)
                    vals[touch] *= (m_out / m[touch])[:, None]
            output = np.rint(np.clip(vals, 0.0, 1.0) * float(FS16)).astype(np.uint16)
        if lch_is_identity(settings):
            return output
        return apply_lch_edits(output, settings)

    def apply_hdr_tiled(
        self,
        image: np.ndarray,
        scale: Optional[np.ndarray],
        value: object,
        *,
        knee: float = DEFAULT_HIGHLIGHT_KNEE,
        recovery_bounds=None,
        tile_rows: int = 128,
    ) -> np.ndarray:
        """Apply single-shoulder HDR output edits in place, one band at a time."""
        settings = coerce_output_settings(value)
        prepared = self.prepare_hdr(settings)
        peak = self.hdr_peak(
            image,
            scale,
            settings,
            prepared=prepared,
            recovery_bounds=recovery_bounds,
        )
        resolved_knee = clamp_highlight_knee(knee)
        for row in range(0, image.shape[0], tile_rows):
            band_scale = None if scale is None else scale[row : row + tile_rows]
            image[row : row + tile_rows] = self.apply_hdr(
                image[row : row + tile_rows],
                band_scale,
                settings,
                peak=peak,
                knee=resolved_knee,
                prepared=prepared,
            )
        return image

    def render_8bit_hdr(
        self,
        base: np.ndarray,
        scale: Optional[np.ndarray],
        value: object,
        *,
        knee: float = DEFAULT_HIGHLIGHT_KNEE,
        recovery_bounds=None,
        tile_rows: int = 512,
        to_8bit: Optional[Callable[[np.ndarray], np.ndarray]] = None,
    ) -> Tuple[np.ndarray, Dict[str, object]]:
        """Apply single-shoulder HDR output edits at 16-bit precision, then
        convert to 8-bit display pixels."""
        convert = rgb16_to_rgb8 if to_8bit is None else to_8bit
        started = perf_counter()
        settings = coerce_output_settings(value)
        prepared = self.prepare_hdr(settings)
        peak = self.hdr_peak(
            base,
            scale,
            settings,
            prepared=prepared,
            recovery_bounds=recovery_bounds,
        )
        resolved_knee = clamp_highlight_knee(knee)
        output = np.empty(base.shape, dtype=np.uint8)
        for row in range(0, base.shape[0], tile_rows):
            band_scale = None if scale is None else scale[row : row + tile_rows]
            rendered = self.apply_hdr(
                base[row : row + tile_rows],
                band_scale,
                settings,
                peak=peak,
                knee=resolved_knee,
                prepared=prepared,
            )
            output[row : row + len(rendered)] = convert(rendered)
        return output, {
            "quality": "full-8-bit",
            "render_ms": (perf_counter() - started) * 1000.0,
            "shape": list(output.shape),
            "highlight_post_peak": peak,
        }

    @property
    def backend(self):
        """The output kernels, or None for the Python reference.

        The automatic choice asks for the native kernels on each use, so a
        missing native library stops the work with its reason
        (2026-11-11) and does not stop the server from starting.
        """
        if self._backend is _AUTO_BACKEND:
            return native_kernels("output_edit")
        return self._backend

    def apply(
        self,
        image: np.ndarray,
        value: object,
        prepared: Optional[PreparedOutput] = None,
    ) -> np.ndarray:
        settings = coerce_output_settings(value)
        source = np.asarray(image)
        if source.dtype != np.uint16 or source.ndim != 3 or source.shape[2] != 3:
            raise TypeError("output pixels must be an H by W by 3 uint16 image")
        if isinstance(prepared, tuple):
            prepared = PreparedOutput(*prepared)
        selected = self.prepare(settings) if prepared is None else prepared
        if selected is None:
            output = source
        elif (backend := self.backend) is not None:
            output = backend.output_edit(
                source, selected.tables, selected.grading_offsets
            )
        else:
            output = apply_tables_python(
                source, selected.tables, selected.grading_offsets
            )
        if lch_is_identity(settings):
            return output
        return apply_lch_edits(output, settings)

    def apply_tiled(
        self,
        image: np.ndarray,
        value: object,
        tile_rows: int = 128,
    ) -> np.ndarray:
        """Apply the edits in place, one band of rows at a time."""
        settings = coerce_output_settings(value)
        prepared = self.prepare(settings)
        if prepared is None and lch_is_identity(settings):
            return image
        for row in range(0, image.shape[0], tile_rows):
            image[row : row + tile_rows] = self.apply(
                image[row : row + tile_rows], settings, prepared=prepared
            )
        return image

    def render_8bit(
        self,
        base: np.ndarray,
        value: object,
        tile_rows: int = 512,
        to_8bit: Optional[Callable[[np.ndarray], np.ndarray]] = None,
    ) -> Tuple[np.ndarray, Dict[str, object]]:
        """Apply the edits at 16-bit precision, then make an 8-bit display image.

        ``to_8bit`` must give the same bytes as ``rgb16_to_rgb8``. A caller can
        pass a faster exact conversion.
        """
        convert = rgb16_to_rgb8 if to_8bit is None else to_8bit
        started = perf_counter()
        settings = coerce_output_settings(value)
        output = np.empty(base.shape, dtype=np.uint8)
        prepared = self.prepare(settings)
        for row in range(0, base.shape[0], tile_rows):
            rendered = self.apply(base[row : row + tile_rows], settings, prepared=prepared)
            output[row : row + len(rendered)] = convert(rendered)
        return output, {
            "quality": "full-8-bit",
            "render_ms": (perf_counter() - started) * 1000.0,
            "shape": list(output.shape),
        }


def rgb16_to_rgb8(image: np.ndarray) -> np.ndarray:
    """Round 16-bit codes to 8-bit codes: ``(value + 128) // 257``."""
    return ((np.asarray(image).astype(np.uint32) + 128) // 257).astype(np.uint8)


_DEFAULT_RENDERER = OutputRenderer()


def default_output_renderer() -> OutputRenderer:
    """Return the process-wide renderer and its bounded prepared-table cache."""
    return _DEFAULT_RENDERER


def apply_output_edits(
    image: np.ndarray,
    settings: object,
    prepared: Optional[PreparedOutput] = None,
) -> np.ndarray:
    """Apply output edits with the shared process renderer."""
    return _DEFAULT_RENDERER.apply(image, settings, prepared=prepared)
