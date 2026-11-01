import pytest

from nkcolor_webui.level import guided_correction, horizontal_correction, line_direction, vertical_correction


def test_horizontal_line_removes_its_angle():
    assert horizontal_correction((0, 0, 100, 10)) == pytest.approx(-5.710593, abs=1e-5)
    assert horizontal_correction((100, 10, 0, 0)) == pytest.approx(-5.710593, abs=1e-5)


def test_vertical_guides_ignore_edge_convergence():
    lines = ((20, 0, 10, 100), (80, 0, 90, 100))
    assert vertical_correction(lines, center_x=50) == pytest.approx(0.0, abs=1e-8)


def test_vertical_guides_retain_shared_center_lean():
    lines = ((22.5, 0, 17.5, 100), (72.5, 0, 87.5, 100))
    assert vertical_correction(lines, center_x=50) == pytest.approx(2.862405, abs=1e-5)


def test_vertical_guides_reject_lines_from_different_perspective_fields():
    lines = (
        (10, 0, 10, 100),
        (50, 0, 85, 100),
        (90, 0, 90, 100),
    )

    with pytest.raises(ValueError, match="one perspective field"):
        vertical_correction(lines, center_x=50)


def test_line_direction_uses_the_nearest_axis():
    assert line_direction((0, 0, 100, 20)) == "horizontal"
    assert line_direction((0, 0, 20, 100)) == "vertical"


def test_guided_level_averages_same_direction_lines():
    correction, counts = guided_correction(((0, 0, 100, 10), (0, 20, 200, 40)), 100)
    assert correction == pytest.approx(-5.710593, abs=1e-5)
    assert counts == {"horizontal": 2, "vertical": 0}


def test_guided_level_rejects_conflicting_directions():
    with pytest.raises(ValueError, match="disagree"):
        guided_correction(((0, 0, 100, 10), (50, 0, 70, 100)), 50)
