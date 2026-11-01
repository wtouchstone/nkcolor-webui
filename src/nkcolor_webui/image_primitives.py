"""Small image transforms shared by Web UI components."""

from __future__ import annotations

import cv2
from typing import Optional, Sequence, Tuple

import numpy as np

try:
    import imagecodecs
except ImportError:
    imagecodecs = None


_LARGE_JPEG_BYTES = 128 * 1024 * 1024


def encode_jpeg(rgb8: np.ndarray, quality: int = 92) -> bytes:
    pixels = np.ascontiguousarray(rgb8, dtype=np.uint8)
    if imagecodecs is not None and pixels.nbytes >= _LARGE_JPEG_BYTES:
        encoded = imagecodecs.jpeg8_encode(
            pixels,
            level=quality,
            colorspace="RGB",
            outcolorspace="YCbCr",
        )
        if encoded:
            return bytes(encoded)
        raise RuntimeError("could not encode the crop preview")
    success, encoded = cv2.imencode(
        ".jpg",
        cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR),
        [cv2.IMWRITE_JPEG_QUALITY, quality],
    )
    if not success:
        raise RuntimeError("could not encode the crop preview")
    return encoded.tobytes()


def display_negative(
    source: np.ndarray,
    display_gamma: float = 1.0,
    reference: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Invert a raw negative for display.

    ``reference`` holds the pixels the stretch is measured on. A strip
    thumbnail also covers the open gaps between and around the film, which are
    far brighter than film base; measured there, the film lands in the pale top
    of the range. Pass the film's own pixels to measure on the film alone."""
    values = source.astype(np.float32)
    measured = values if reference is None or reference.size == 0 else reference.astype(np.float32)
    output = np.empty_like(values)
    for channel in range(3):
        low, high = np.percentile(measured[..., channel], (0.5, 99.5))
        output[..., channel] = 1.0 - np.clip((values[..., channel] - low) / max(high - low, 1.0), 0, 1)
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
    if not parts:
        return None
    return np.concatenate(parts, axis=0)


__all__ = ("display_negative", "encode_jpeg", "thumbnail_film_pixels")
