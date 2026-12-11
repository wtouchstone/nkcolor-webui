"""Small image transforms shared by Web UI components."""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

import numpy as np

from nkcolor import native_codecs, native_prepare
from nkcolor.native_core import get_native_core


def encode_jpeg(rgb8: np.ndarray, quality: int = 92) -> bytes:
    """A 4:2:0 JPEG with the standard Huffman tables, as libjpeg-turbo wrote
    it through OpenCV and imagecodecs. The native library writes it
    (``native_codecs.encode_jpeg``); its Python reference is
    ``nkcolor.codecs_reference.encode_jpeg``."""
    return native_codecs.encode_jpeg(rgb8, quality)


def display_negative(
    source: np.ndarray,
    display_gamma: float = 1.0,
    reference: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Invert a raw negative for display.

    ``reference`` holds the pixels the stretch is measured on. A strip
    thumbnail also covers the open gaps between and around the film, which are
    far brighter than film base; measured there, the film lands in the pale top
    of the range. Pass the film's own pixels to measure on the film alone.

    The native library runs it (port step 5, 2026-11-13: step
    ``display_negative``). The result has three channels."""
    native = get_native_core(native_prepare.DISPLAY_NEGATIVE)
    if native is None:
        return _display_negative_python(source, display_gamma, reference)
    return native_prepare.display_negative(native, source, display_gamma, reference)


def _display_negative_python(
    source: np.ndarray,
    display_gamma: float = 1.0,
    reference: Optional[np.ndarray] = None,
) -> np.ndarray:
    """The Python reference of ``display_negative``.

    The stretch divides in float64. NumPy 2.2, which ships, does so because
    the percentile limits are float64 NumPy scalars; NumPy 1.24 divided in
    float32. The conversion to float64 is written out so that both NumPy
    versions give the NumPy 2.2 result (port step 5, 2026-11-13). Only the
    first three channels are stretched and returned.
    """
    values = np.asarray(source)[..., :3].astype(np.float32)
    measured = values if reference is None or reference.size == 0 else reference.astype(np.float32)
    output = np.empty_like(values)
    for channel in range(3):
        low, high = np.percentile(measured[..., channel], (0.5, 99.5))
        stretched = (values[..., channel].astype(np.float64) - low) / max(high - low, 1.0)
        output[..., channel] = 1.0 - np.clip(stretched, 0, 1)
    encoded = np.power(output, 1 / 2.2)
    if display_gamma != 1.0:
        encoded = np.power(encoded, float(display_gamma))
    return np.rint(np.clip(encoded, 0.0, 1.0) * 255).astype(np.uint8)


def thumbnail_film_pixels(
    thumbnail: np.ndarray,
    frames: Sequence[Tuple[int, int, int, int]],
    column_addresses: Optional[Sequence[int]],
    row_addresses: Optional[Sequence[int]],
    inset: float = 0.05,
) -> Optional[np.ndarray]:
    """The thumbnail pixels inside the discovered frames, as (N, 3).

    A holder thumbnail also shows the open holder around the film, far
    brighter than film base. Measured over the whole strip, the film's own
    thinnest point is not the black point and the strip shows pale (user
    report, 2026-10-31: LS-8000 thumbnails blown out). Each frame is
    ``(top, left, bottom, right)`` in scanner addresses: top and bottom are
    feed addresses (thumbnail columns), left and right are X addresses
    (thumbnail rows). ``inset`` trims each side so frame edges stay out.
    None when the addresses are missing or no frame lands on the thumbnail.
    """
    if column_addresses is None or row_addresses is None or not frames:
        return None
    columns = np.asarray(column_addresses, dtype=np.int64)
    rows = np.asarray(row_addresses, dtype=np.int64)
    height, width = thumbnail.shape[:2]
    if columns.size != width or rows.size != height:
        return None
    parts = []
    for top, left, bottom, right in frames:
        feed_trim = (bottom - top) * inset
        x_trim = (right - left) * inset
        in_columns = np.flatnonzero((columns >= top + feed_trim) & (columns < bottom - feed_trim))
        in_rows = np.flatnonzero((rows >= left + x_trim) & (rows < right - x_trim))
        if in_columns.size and in_rows.size:
            parts.append(thumbnail[np.ix_(in_rows, in_columns)][..., :3].reshape(-1, 3))
    parts = [part for part in parts if not _open_window(part, thumbnail)]
    if not parts:
        return None
    return np.concatenate(parts, axis=0)


#: A frame window is bare light when nearly all of it (all but its darkest
#: 5 %) passes this share of the strip's brightest light in every channel.
#: Film base alone keeps the red channel under it, and a picture has
#: denser parts than its base.
OPEN_WINDOW_SHARE = 0.8


def _open_window(part: np.ndarray, thumbnail: np.ndarray) -> bool:
    """Whether a frame window of a holder shows bare light with no film in it.

    A holder with more windows than film, such as an FH-835S with one strip
    in it, publishes every window as a frame. Bare light through an empty
    window is the brightest light on the thumbnail. Measured with the film,
    it sets the white end of the stretch, and the film shows pale (user
    report, 2026-12-04).
    """
    brightest = np.percentile(np.asarray(thumbnail)[..., :3].reshape(-1, 3), 99.9, axis=0)
    darkest = np.percentile(part, 5, axis=0)
    return bool(np.all(darkest >= OPEN_WINDOW_SHARE * brightest))


def thumbnail_rows(
    left: int,
    right: int,
    bounds: Optional[Sequence[int]],
    height: int,
    row_addresses: Optional[Sequence[int]] = None,
) -> Tuple[int, int]:
    """The thumbnail rows that a frame's X range ``left`` to ``right`` covers.

    The rows of a strip thumbnail run across the film. A holder that takes
    several strips side by side, such as the FH-835S, puts each strip in its
    own band of rows, so a frame is a band of rows as well as a span of
    columns. ``row_addresses`` gives the X address of each row; without it
    the rows are spread evenly over the X range of ``bounds``
    (``top, left, bottom, right``), the first row at the highest X: the
    sensor reads out opposite to increasing X (nkscan
    ``thumbnail::row_addresses``). The result is clamped to the thumbnail.
    """
    if row_addresses is not None and len(row_addresses) == height:
        addresses = np.asarray(row_addresses, dtype=np.int64)
        inside = np.flatnonzero((addresses >= left) & (addresses < right))
        if not inside.size:
            return 0, 0
        return int(inside[0]), int(inside[-1]) + 1
    if bounds is None:
        return 0, height
    _top, bound_left, _bottom, bound_right = (int(value) for value in bounds)
    scale = (bound_right - bound_left) / max(1, height)
    if scale <= 0:
        return 0, height
    row0 = max(0, min(height, round((bound_right - right) / scale)))
    row1 = max(0, min(height, round((bound_right - left) / scale)))
    return min(row0, row1), max(row0, row1)


__all__ = ("display_negative", "encode_jpeg", "thumbnail_film_pixels", "thumbnail_rows")
