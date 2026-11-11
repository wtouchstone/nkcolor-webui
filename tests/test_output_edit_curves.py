"""Output-edit curve primitives: normal curves and Nikon's hue ring.


Moved from nkcolor (nkcolor/tests/test_image_curves.py) with the output-edit
stage. nkcolor keeps only the normal curve used by Pre-calibration.
"""


from __future__ import annotations


import numpy as np
import pytest


from nkcolor_webui.output_edit.curves import (
    evaluate_curve_exact,
    evaluate_curve_python,
    hue_curve_shift,
    hue_curve_table,
    hue_identity_curve,
    is_hue_identity_curve,
    normalize_curve,
    normalize_hue_curve,
)
from nkcolor_webui.output_edit.curves import _evaluate_curve_python
from nkcolor_webui.output_edit.native import native_kernels


def test_output_curve_validation_matches_nkcolor_precalibration_curves():
    from nkcolor.image.curves import normalize_curve as nkcolor_normalize_curve


    points = ((0, 0), (0.2, 0.1), (0.4, 0.6), (1, 1))
    assert normalize_curve(points) == nkcolor_normalize_curve(points)


def test_output_curve_python_path_matches_the_nkcolor_python_path():
    from nkcolor.image.curves import evaluate_curve_python as nkcolor_python


    values = np.linspace(-0.1, 1.1, 1003, dtype=np.float32).reshape(17, 59)
    points = ((0.0, 0.0), (0.18, 0.05), (0.47, 0.7), (1.0, 1.0))
    assert np.array_equal(evaluate_curve_python(values, points), nkcolor_python(values, points))


def test_output_curve_exact_path_uses_the_native_kernel_when_available():
    values = np.random.default_rng(20260912).random((37, 41, 3), dtype=np.float32)
    points = ((0.0, 0.0), (0.37, 0.37), (0.8, 0.8), (1.0, 1.0))
    native = native_kernels("curve")
    expected = (
        native.curve_f32(values, points)
        if native is not None
        # The Python reference of the exact path also evaluates an identity curve
        else _evaluate_curve_python(values, points)
    )
    assert np.array_equal(evaluate_curve_exact(values, points), expected)


def test_hue_curve_validation_sorts_nikon_points():
    points = ((0.75, -0.2, 0.1), (0.25, 0.3, 0.2))


    assert normalize_hue_curve(points) == ((0.25, 0.3, 0.2), (0.75, -0.2, 0.1))
    assert normalize_hue_curve(()) == hue_identity_curve() == ()


def test_hue_curve_reads_the_old_pair_format():
    assert normalize_hue_curve(((0, 0.5), (1, 0.5))) == ()
    (point,) = normalize_hue_curve(((0, 0.5), (0.4, 0.6), (1, 0.5)))
    assert point == pytest.approx((0.4, 0.2, 0.15))


@pytest.mark.parametrize(
    "points, message",
    [
        (((0.5, float("inf"), 0.1),), "hue points must be finite"),
        (((1.0, 0.1, 0.1),), "hue point positions must be from 0 to below 1"),
        (((0.5, 1.5, 0.1),), "hue point heights must be from -1 to 1"),
        (((0.5, 0.1, 0.6),), "hue point widths must be from 0 to 0.5"),
        (((0.5, 0.1, 0.1), (0.5, 0.2, 0.1)), "hue point positions must differ"),
        (((0.5, 0.1),  (0.2, 0.1, 0.1)), "hue points must have position, height, and width"),
    ],
)
def test_hue_curve_validation_rejects_bad_points(points, message):
    with pytest.raises(ValueError, match=message):
        normalize_hue_curve(points)


def test_hue_curve_passes_through_every_point_and_wraps_as_a_ring():
    points = ((0.3, 0.2, 0.3), (0.5, -0.1, 0.3), (0.95, 0.3, 0.1))


    at_points = hue_curve_shift(np.asarray((0.3, 0.5, 0.95)), points)
    assert at_points == pytest.approx((0.2, -0.1, 0.3))
    # 0.0 lies 0.05 after the last point, reached only by its bump (w = 0.1).
    assert hue_curve_shift(np.asarray((0.0,)), points)[0] == pytest.approx(0.15)
    assert hue_curve_shift(np.asarray((0.2, 0.7)), ((0.45, 0.4, 0.1),)) == pytest.approx((0, 0))


def test_a_flat_hue_point_has_an_exact_zero_shift():
    values = np.linspace(0.0, 1.0, 1001, endpoint=False)
    points = ((0.5, 0.0, 0.2),)


    assert is_hue_identity_curve(normalize_hue_curve(points))
    assert np.count_nonzero(hue_curve_shift(values, points)) == 0


def test_hue_table_matches_nikons_formula():
    table = hue_curve_table(((0.5, 1 / 3, 0.2),))


    assert table.dtype == np.uint16 and table.shape == (65536,)
    assert table[32768] == 32768 + 10923  # +60 degrees at the point
    assert table[0] == 0 and table[16384] == 16384  # outside the bump
    assert np.array_equal(hue_curve_table(()), np.arange(65536, dtype=np.uint16))


def test_hue_offset_turns_every_hue_backward_by_half_the_offset():
    # NikonScan4.ds 0x1010c637: out = x + (s - O) / 2.
    table = hue_curve_table((), offset=1 / 3)
    assert table[32768] == 32768 - 10923
    assert table[0] == 65536 - 10923
