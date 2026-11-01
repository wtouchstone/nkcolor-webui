from pathlib import Path

import cv2
import numpy as np
import tifffile

from nkcolor_webui.app import apply_geometry, write_export_image
from nkcolor_webui.exporting import render_export_name


def test_tiff_and_png_export_keep_selected_bit_depth(tmp_path: Path):
    image16 = np.arange(6 * 8 * 3, dtype=np.uint16).reshape(6, 8, 3) * 257
    tiff = tmp_path / "image.tiff"
    png = tmp_path / "image.png"

    write_export_image(tiff, image16, "tiff")
    write_export_image(png, image16, "png")

    tiff_result = tifffile.imread(tiff)
    png_result = cv2.cvtColor(
        cv2.imread(str(png), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGR2RGB
    )
    assert tiff_result.dtype == np.uint16
    assert png_result.dtype == np.uint16
    np.testing.assert_array_equal(tiff_result, image16)
    np.testing.assert_array_equal(png_result, image16)


def test_full_precision_geometry_does_not_reduce_to_eight_bits():
    image = np.full((8, 10, 3), 50000, dtype=np.uint16)
    output, _metadata = apply_geometry(
        image,
        {
            "quarter_turns": 0,
            "rotation": 3.0,
            "crop": [0, 0, 1, 1],
            "crop_modified": True,
            "autocrop": False,
            "debug_crop": False,
        },
        (0, 0, 1, 1),
        image.shape,
    )

    assert output.dtype == np.uint16
    assert int(output.max()) > 255


def test_export_name_template_uses_supported_placeholders():
    assert render_export_name(
        "{{original name}}-{{frame}}-{{index}}",
        "scan one.tiff",
        index=3,
        frame=1,
    ) == "scan one-2-3"


def test_export_name_template_rejects_unknown_placeholders():
    try:
        render_export_name("{{camera}}", "scan.tiff", index=1)
    except ValueError as error:
        assert "camera" in str(error)
    else:
        raise AssertionError("an unknown placeholder was accepted")
