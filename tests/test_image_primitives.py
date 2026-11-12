from __future__ import annotations

import hashlib

import numpy as np
import pytest

import nkcolor_webui.image_primitives as primitives
from nkcolor_webui.image_primitives import display_negative, encode_jpeg


@pytest.mark.parametrize(
    ("display_gamma", "expected_sha256"),
    [
        (1.0, "82cc5df86b81ad3772f98254425587481ebd3703eba09ef64c71f025dd98b2a9"),
        (2.4, "cab3b1677de8ccaa4e828f529c48bb9ee861bdfa6fee170b811b6277c1df9c04"),
    ],
)
def test_display_negative_has_stable_exact_pixels(display_gamma, expected_sha256):
    source = np.arange(9 * 13 * 3, dtype=np.uint16).reshape(9, 13, 3) * 137

    output = display_negative(source, display_gamma=display_gamma)

    assert output.dtype == np.uint8
    assert output.shape == source.shape
    assert hashlib.sha256(output.tobytes()).hexdigest() == expected_sha256


def test_display_negative_measures_the_stretch_on_the_reference_pixels():
    """Reported defect: LS-8000 strip thumbnails looked washed out.

    The bare holder gap is far brighter than film base. Measured over the whole
    strip, the film lands in the pale top of the range; measured on the frames,
    film base comes out black.
    """
    film = np.full((10, 20, 3), 20000, dtype=np.uint16)
    film[:, :10] = 6000  # denser picture area
    gap = np.full((10, 5, 3), 65000, dtype=np.uint16)
    strip = np.concatenate([gap, film, gap], axis=1)

    whole = display_negative(strip, display_gamma=2.4)
    framed = display_negative(strip, display_gamma=2.4, reference=film)

    base_whole = int(whole[0, 5 + 15, 0])
    base_framed = int(framed[0, 5 + 15, 0])
    assert base_whole > 100
    assert base_framed == 0
    assert int(framed[0, 5, 0]) == 255


@pytest.mark.parametrize(
    ("quality", "expected_sha256", "expected_size"),
    [
        (72, "ffbf9b503089128c4a405b7b1ca9b8dcbb584f0db1fa025686d1a91981822d13", 752),
        (86, "c2b3610fcff3e6c8deb0ff1520fa63c7d9aeefe21342c4572665f8e5c9fc6715", 786),
        (92, "a79338de5231cd8028211de2ccd4904927f455e3b6157cd66c3b0045b9ddb285", 826),
    ],
)
def test_encode_jpeg_has_stable_exact_bytes(quality, expected_sha256, expected_size):
    source = np.arange(11 * 17 * 3, dtype=np.uint16).reshape(11, 17, 3)

    encoded = encode_jpeg(source, quality=quality)

    assert len(encoded) == expected_size
    assert hashlib.sha256(encoded).hexdigest() == expected_sha256


def test_encode_jpeg_reads_rgb_pixels_without_a_copy(monkeypatch):
    """The native encoder reads a contiguous uint8 picture in place: no full
    BGR copy and no other copy (2026-11-11)."""
    from nkcolor import native_codecs

    calls = []
    original = native_codecs._call

    def record(core, name, *arguments):
        calls.append(arguments)
        return original(core, name, *arguments)

    monkeypatch.setattr(native_codecs, "_call", record)
    source = np.arange(3 * 5 * 3, dtype=np.uint8).reshape(3, 5, 3)

    encoded = encode_jpeg(source, quality=87)

    assert encoded[:2] == b"\xff\xd8"
    assert calls[0][0] == source.ctypes.data
