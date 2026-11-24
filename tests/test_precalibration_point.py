"""The Pre-calibration card point: the hover readout on the density curve and
the grey dropper (user request, 2026-11-23: "hover a spot in the clouds, see
where those clouds are on the curves tool"; "add a grey dropper"; "make sure
the droppers are temp adjusted")."""

import numpy as np
import pytest

from nkcolor.nikon import grey_line
from nkcolor.nikon.edit import NikonEditSession
from nkcolor_webui.app import State, PRECAL_GREY_SAMPLES, PRECAL_POINT_RADIUS
from nkcolor_webui.models import PrecalPointRequest, PrecalPointResponse
from nkcolor_webui.models.route_registry import ROUTES

from tests.test_editor_routes import _State, _json, _post


def test_request_and_response_round_trip_and_validation():
    request = PrecalPointRequest.from_mapping(
        {"capture_id": "a", "point": [0.25, 0.75], "density_bounds": [[0, 1]] * 3, "grey": True, "later": 1}
    )
    assert request.to_mapping() == {
        "capture_id": "a", "point": [0.25, 0.75], "density_bounds": [[0, 1]] * 3, "grey": True, "later": 1,
    }
    assert PrecalPointRequest.from_mapping(
        {"capture_id": "a", "point": [0, 0], "density_bounds": [[0, 1]] * 3}
    ).grey is False
    for bad in ({"point": [0, 0], "density_bounds": [[0, 1]] * 3},
                {"capture_id": "a", "point": [2, 0], "density_bounds": [[0, 1]] * 3},
                {"capture_id": "a", "point": [0, 0], "density_bounds": [[0, 1]] * 3, "grey": "yes"}):
        with pytest.raises((TypeError, ValueError)):
            PrecalPointRequest.from_mapping(bad)
    response = PrecalPointResponse.from_mapping(
        {"capture_id": "a", "density": [0.1, 0.2, 0.3], "grey": {"green": [0, 1], "red": [0, 0.9], "blue": [0, 1.1]}}
    )
    assert response.to_mapping()["grey"] == {"green": [0, 1], "red": [0, 0.9], "blue": [0, 1.1]}
    assert "grey" not in PrecalPointResponse.from_mapping({"capture_id": "a", "density": [0, 0, 0]}).to_mapping()
    with pytest.raises(ValueError):
        PrecalPointResponse.from_mapping(
            {"capture_id": "a", "density": [0, 0, 0], "grey": {"green": [0, 1], "red": [0], "blue": [0, 1]}}
        )
    assert any(route.path == "/api/precalibration/point" for route in ROUTES)


def test_route_reads_the_point_through_the_work_queue():
    state = _State()
    seen = []

    def point(payload):
        seen.append(payload)
        return {"capture_id": payload["capture_id"], "density": [0.4, 0.5, 0.6]}

    state.precalibration_point = point
    response = _post(
        "/api/precalibration/point",
        {"capture_id": "frame", "point": [0.5, 0.5], "density_bounds": [[0, 1]] * 3},
        state,
    )
    assert _json(response) == {"capture_id": "frame", "density": [0.4, 0.5, 0.6]}
    assert seen[0]["grey"] is False


def test_a_point_reads_the_median_of_a_square():
    # One pixel carries grain: the dropper reads a square of 5 x 5
    class Fake:
        native_max = 65535
        sources = {"editor": np.full((20, 20, 3), 10000, dtype=np.uint16)}

        @staticmethod
        def density_view():
            return None, np.zeros(3)

        @staticmethod
        def _density_source(source, _tables):
            return source

    Fake.sources["editor"][10, 10] = 60000
    bounds = [[0.0, 2.0]] * 3
    one = NikonEditSession.density_at(Fake, 10.5 / 20, 10.5 / 20, bounds)
    square = NikonEditSession.density_at(Fake, 10.5 / 20, 10.5 / 20, bounds, radius=PRECAL_POINT_RADIUS)
    expected = -np.log10(10000 / 65535) / 2.0
    assert one[0] == pytest.approx(-np.log10(60000 / 65535) / 2.0, abs=1e-6)
    assert square == pytest.approx([expected] * 3, abs=1e-6)


def test_grey_line_is_nikons_line_on_the_curve_axes():
    master = np.linspace(0.0, 3.0, 64)
    templates = np.stack([0.2 + 0.495 * master, 0.3 + 0.59 * master, 0.35 + 0.65 * master])

    class Assets:
        pass

    assets = Assets()
    assets.master, assets.templates = master, templates

    class Editor:
        precalibration_builder = type("B", (), {"assets": assets})()

        @staticmethod
        def converted_builder_base():
            return np.array([0.5, 0.6, 0.7])

    class Service:
        line_base = None

        def saved_line_base(self):
            return self.line_base

    state = State.__new__(State)
    state.roll_analysis_service = Service()
    bounds = np.array([[-0.1, 2.4]] * 3)
    line = State._precalibration_grey_line(state, Editor(), bounds)
    assert len(line["green"]) == PRECAL_GREY_SAMPLES
    green = np.maximum(bounds[1, 0] + np.asarray(line["green"]) * 2.5, 0.0)
    goal = grey_line.line_above_base(master, templates, [0.5, 0.6, 0.7], green)
    assert np.allclose(line["red"], (goal[0] + 0.1) / 2.5)
    assert np.allclose(line["blue"], (goal[2] + 0.1) / 2.5)
    # The last Neutralize's film base wins over the frame's
    state.roll_analysis_service.line_base = [0.4, 0.5, 0.6]
    saved = State._precalibration_grey_line(state, Editor(), bounds)
    goal = grey_line.line_above_base(master, templates, [0.4, 0.5, 0.6], green)
    assert np.allclose(saved["red"], (goal[0] + 0.1) / 2.5)
