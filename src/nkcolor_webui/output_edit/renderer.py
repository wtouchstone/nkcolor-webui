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
from .tones import build_tone_tables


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


class OutputRenderer:
    """Apply all normal output controls to an RGB uint16 image."""

    def __init__(self, backend=_AUTO_BACKEND, cache_capacity: int = 16):
        if cache_capacity < 0:
            raise ValueError("the output cache capacity must not be negative")
        self._backend = backend
        self.cache_capacity = int(cache_capacity)
        self._cache = OrderedDict()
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
