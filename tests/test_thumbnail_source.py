import numpy as np
import tifffile

from nkcolor_webui import thumbnail_source


def test_thumbnail_source_round_trips_uint16_pixels(tmp_path):
    capture = tmp_path / "capture"
    pixels = np.arange(6 * 8 * 3, dtype=np.uint16).reshape(6, 8, 3)

    path = thumbnail_source.save(capture, pixels)
    loaded = thumbnail_source.load(capture)

    assert path == capture / "thumbnail-source.npy"
    assert np.array_equal(loaded, pixels)


def test_tiff_shape_reads_metadata_without_loading_pixels(tmp_path):
    path = tmp_path / "image.tiff"
    tifffile.imwrite(path, np.zeros((7, 11, 3), dtype=np.uint16))

    assert thumbnail_source.tiff_shape(path) == (7, 11, 3)
