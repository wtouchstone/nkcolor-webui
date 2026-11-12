"""Luminance, saturation, vibrance, hue, and LCH curve edits."""

from __future__ import annotations

import numpy as np

from .curves import (
    evaluate_curve_exact,
    hue_curve_table,
    is_hue_identity_curve,
    is_identity_curve,
    normalize_curve,
)

from .hsl import CENTERS, GAPS, hsl_mix
from .native import native_kernels
from .settings import OutputSettings


FS16 = 65535


def lch_is_identity(settings: OutputSettings) -> bool:
    return (
        settings.luminance == 0.0
        and settings.saturation == 0.0
        and settings.vibrance == 0.0
        and settings.hue == 0.0
        and is_identity_curve(settings.lch_curves[0])
        and is_identity_curve(settings.lch_curves[1])
        and is_hue_identity_curve(settings.lch_curves[2])
        and settings.hue_offset == 0.0
        and not np.any(settings.hsl)
    )


def apply_lch_edits(image: np.ndarray, settings: OutputSettings) -> np.ndarray:
    """Apply the current output color math in its original operation order.

    The server runs the Rust port (``nkcolor.native_pixels.lch``, same
    bytes; reached through ``output_edit.native``). ``_apply_lch_edits_python``
    is the reference.
    """
    native = native_kernels("lch")
    if native is None:
        return _apply_lch_edits_python(image, settings)
    hue_on = not is_hue_identity_curve(settings.lch_curves[2]) or settings.hue_offset
    return native.lch(
        image,
        luminance=settings.luminance,
        saturation=settings.saturation,
        vibrance=settings.vibrance,
        hue=settings.hue,
        hsl=settings.hsl if np.any(settings.hsl) else None,
        centers=CENTERS,
        gaps=GAPS,
        lightness_curve=normalize_curve(settings.lch_curves[0]),
        chroma_curve=normalize_curve(settings.lch_curves[1]),
        hue_table=hue_curve_table(settings.lch_curves[2], settings.hue_offset) if hue_on else None,
    )


def _apply_lch_edits_python(image: np.ndarray, settings: OutputSettings) -> np.ndarray:
    rgb = image.astype(np.float32) / np.float32(FS16)
    lightness = (
        rgb[..., 0] * np.float32(0.2126)
        + rgb[..., 1] * np.float32(0.7152)
        + rgb[..., 2] * np.float32(0.0722)
    )
    first = rgb[..., 0] - lightness
    second = rgb[..., 2] - lightness
    chroma = np.sqrt(first * first + second * second)
    angle = np.arctan2(second, first)
    lightness = np.clip(
        lightness + np.float32(0.25 * settings.luminance), 0.0, 1.0
    )
    saturation_scale = max(0.0, 1.0 + settings.saturation)
    vibrance_scale = np.maximum(
        0.0,
        1.0 + settings.vibrance * (1.0 - np.clip(chroma * 2.0, 0.0, 1.0)),
    )
    chroma *= np.float32(saturation_scale)
    chroma *= vibrance_scale.astype(np.float32)
    angle += np.float32(np.pi * settings.hue)
    if np.any(settings.hsl):
        lightness, chroma, angle = hsl_mix(settings.hsl, lightness, chroma, angle)
    lightness = evaluate_curve_exact(lightness, settings.lch_curves[0])
    chroma_scale = np.float32(np.sqrt(2.0))
    chroma = (
        evaluate_curve_exact(
            np.clip(chroma / chroma_scale, 0.0, 1.0), settings.lch_curves[1]
        )
        * chroma_scale
    )
    red = lightness + chroma * np.cos(angle)
    blue = lightness + chroma * np.sin(angle)
    green = (
        lightness - np.float32(0.2126) * red - np.float32(0.0722) * blue
    ) / np.float32(0.7152)
    edited = np.clip(np.stack((red, green, blue), axis=-1), 0.0, 1.0)
    if not is_hue_identity_curve(settings.lch_curves[2]) or settings.hue_offset:
        edited = apply_hue_curve(edited, settings.lch_curves[2], settings.hue_offset)
    return np.rint(np.clip(edited, 0.0, 1.0) * FS16).astype(np.uint16)


# sRGB (IEC 61966-2-1) to CIE XYZ, D65 white.
_RGB_TO_XYZ = np.array([
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
])
# Its inverse, written out. ``np.linalg.inv`` gives a different last digit
# in one entry with NumPy 1.24 and NumPy 2.2; these are the NumPy 2.2 values
# that the shipped server used (2026-11-11). ``test_native_lch.py`` checks
# that the product with ``_RGB_TO_XYZ`` is the identity.
_XYZ_TO_RGB = np.array([
    [3.2404548360214087, -1.5371388501025751, -0.4985315468684809],
    [-0.9692663898756538, 1.876010928842491, 0.04155608234667354],
    [0.05564341960421366, -0.20402585426769815, 1.0572251624579287],
])
# The row sums of ``_RGB_TO_XYZ``, added left to right.
_WHITE = np.array([0.95047, 1.0000001, 1.08883])


def _matrix(values: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """``values @ matrix.T`` with each row's three products added left to right.

    A matrix product can add in any order (BLAS), so the result can change
    in the last digit from one NumPy build to another. The Rust port adds in
    this order.
    """
    first, second, third = values[..., 0], values[..., 1], values[..., 2]
    return np.stack(
        [first * row[0] + second * row[1] + third * row[2] for row in matrix],
        axis=-1,
    )


def _decode(v):
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def _encode(v):
    v = np.clip(v, 0.0, 1.0)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055)


def _f(t):
    return np.where(t > (6 / 29) ** 3, np.cbrt(t), t / (3 * (6 / 29) ** 2) + 4 / 29)


def _f_inverse(t):
    return np.where(t > 6 / 29, t ** 3, 3 * (6 / 29) ** 2 * (t - 4 / 29))


def apply_hue_curve(rgb: np.ndarray, points, offset: float = 0.0) -> np.ndarray:
    """Turn each pixel's Lab hue through Nikon's hue table. Keep L* and C*.

    Nikon's Hue tab indexes its table with the Lch hue code: 0 at +a*, a
    quarter turn at +b* (yellow), half at -a* (green), three quarters at -b*
    (blue) (docs/research/32-nikon-hue-editor.md). Nikon gets Lab through its
    own profiles inside CML4; this step uses sRGB D65 Lab from the encoded RGB.
    """
    xyz = _matrix(_decode(rgb.astype(np.float64)), _RGB_TO_XYZ) / _WHITE
    fx, fy, fz = (_f(xyz[..., index]) for index in range(3))
    a, b = 500.0 * (fx - fy), 200.0 * (fy - fz)
    chroma = np.hypot(a, b)
    turns = np.mod(np.arctan2(b, a) / (2.0 * np.pi), 1.0)
    code = np.floor(turns * 65536.0 + 0.5).astype(np.int64) & 0xFFFF
    angle = hue_curve_table(points, offset)[code].astype(np.float64) / 65536.0 * 2.0 * np.pi
    a, b = chroma * np.cos(angle), chroma * np.sin(angle)
    fx, fz = fy + a / 500.0, fy - b / 200.0
    xyz = np.stack((_f_inverse(fx), _f_inverse(fy), _f_inverse(fz)), axis=-1) * _WHITE
    return _encode(_matrix(xyz, _XYZ_TO_RGB)).astype(np.float32)
