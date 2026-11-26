"""The Pre-calibration card point and picked greys (user requests,
2026-11-23: "hover a spot in the clouds, see where those clouds are on the
curves tool"; "treat grey points as an input to neutralization ... in the
case of multiple greys nearby, we take an average"; "make sure the droppers
are temp adjusted")."""

import json

import numpy as np
import pytest

from nkcolor.nikon import grey_line
from nkcolor.nikon.edit import NikonEditSession
from nkcolor_webui.app import PRECAL_POINT_RADIUS
from nkcolor_webui.models import (
    GreyPickRequest, NeutralizeRequest, PrecalPointRequest, PrecalPointResponse, RollAnalysisStatusResponse,
)
from nkcolor_webui.models.route_registry import ROUTES
from nkcolor_webui.services.grey_pick_service import FORMAT, GreyPickService

from tests.test_editor_routes import _State, _json, _post

STATUS = {"available": True, "state": "idle", "task": "", "image_count": 1, "analyzed": False,
          "frames": [], "result": None, "message": ""}


def test_point_request_and_response_round_trip_and_validation():
    request = PrecalPointRequest.from_mapping(
        {"capture_id": "a", "point": [0.25, 0.75], "density_bounds": [[0, 1]] * 3, "later": 1}
    )
    assert request.to_mapping() == {
        "capture_id": "a", "point": [0.25, 0.75], "density_bounds": [[0, 1]] * 3, "later": 1,
    }
    for bad in ({"point": [0, 0], "density_bounds": [[0, 1]] * 3},
                {"capture_id": "a", "point": [2, 0], "density_bounds": [[0, 1]] * 3}):
        with pytest.raises((TypeError, ValueError)):
            PrecalPointRequest.from_mapping(bad)
    response = PrecalPointResponse.from_mapping({"capture_id": "a", "density": [0.1, 0.2, 0.3]})
    assert response.to_mapping() == {"capture_id": "a", "density": [0.1, 0.2, 0.3]}
    paths = {route.path for route in ROUTES}
    assert {"/api/precalibration/point", "/api/precalibration/grey-picks",
            "/api/precalibration/grey-picks/clear"} <= paths


def test_pick_request_status_count_and_neutralize_input():
    assert GreyPickRequest.from_mapping({"capture_id": "a", "point": [0.5, 0.25]}).to_mapping() == {
        "capture_id": "a", "point": [0.5, 0.25]}
    with pytest.raises(ValueError):
        GreyPickRequest.from_mapping({"capture_id": "a", "point": [1.5, 0.25]})
    status = RollAnalysisStatusResponse.from_mapping({**STATUS, "grey_picks": 3}).to_mapping()
    assert status["grey_picks"] == 3
    assert NeutralizeRequest.from_mapping({"greys": True}).greys is True
    assert NeutralizeRequest.from_mapping({}).greys is False


def test_routes_read_points_and_save_picks():
    state = _State()
    seen = []
    state.precalibration_point = lambda payload: {"capture_id": payload["capture_id"], "density": [0.4, 0.5, 0.6]}
    state.add_grey_pick = lambda capture_id, point: seen.append((capture_id, point)) or {**STATUS, "grey_picks": 1}
    state.clear_grey_picks = lambda: {**STATUS, "grey_picks": 0}
    point = _post("/api/precalibration/point",
                  {"capture_id": "frame", "point": [0.5, 0.5], "density_bounds": [[0, 1]] * 3}, state)
    assert _json(point) == {"capture_id": "frame", "density": [0.4, 0.5, 0.6]}
    picked = _post("/api/precalibration/grey-picks", {"capture_id": "frame", "point": [0.2, 0.3]}, state)
    assert _json(picked)["grey_picks"] == 1 and seen == [("frame", (0.2, 0.3))]
    assert _json(_post("/api/precalibration/grey-picks/clear", {}, state))["grey_picks"] == 0


def test_a_point_reads_the_median_of_a_square():
    # One pixel carries grain: the point reads a square of 5 x 5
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
    assert one[0] == pytest.approx(-np.log10(60000 / 65535) / 2.0, abs=1e-6)
    assert square == pytest.approx([-np.log10(10000 / 65535) / 2.0] * 3, abs=1e-6)


class _Editor:
    """A frame editor whose light correction scales the scan codes per channel."""

    def __init__(self, gains):
        self.gains = np.asarray(gains, dtype=np.float64)
        self.precalibration_builder = type("B", (), {"assets": type("A", (), {"master": "m", "templates": "t"})()})()

    def light_source(self, codes, _settings):
        return np.asarray(codes, dtype=np.float64) * self.gains

    @staticmethod
    def density_view():
        return None, np.array([0.1, 0.2, 0.3])

    @staticmethod
    def converted_builder_base():
        return np.array([1.0, 1.1, 1.2])


def test_picks_are_saved_with_the_roll_and_read_through_each_frames_light(tmp_path):
    frame = tmp_path / "frame.tiff"
    frame.write_bytes(b"scan")
    service = GreyPickService()
    service.bind(tmp_path)
    service.add(frame, (0.25, 0.5), (20000, 15000, 12000))
    service.add(frame, (0.3, 0.5), (21000, 15500, 12500))
    assert service.count([frame]) == 2 and service.count([]) == 0
    saved = json.loads((tmp_path / "grey-picks.json").read_text())
    assert saved["format"] == FORMAT and len(saved["picks"]) == 2
    again = GreyPickService()
    again.bind(tmp_path)
    assert [p["point"] for p in again.status([frame])] == [[0.25, 0.5], [0.3, 0.5]]
    # The frame's light correction acts at read time ("temp adjusted")
    warm = again.densities([frame], open_editor=lambda _path: _Editor([1.0, 1.0, 1.0]))
    cool = again.densities([frame], open_editor=lambda _path: _Editor([0.8, 1.0, 1.25]))
    expected = -np.log10(np.array([20000, 15000, 12000]) / 65535.0) - [0.1, 0.2, 0.3]
    assert np.allclose(warm["densities"][0], expected)
    assert np.allclose(np.array(cool["densities"][0]) - warm["densities"][0],
                       [-np.log10(0.8), 0.0, -np.log10(1.25)])
    assert warm["master"] == "m" and len(warm["builder_bases"]) == 1
    # A changed frame file drops its picks
    frame.write_bytes(b"scan again")
    assert again.count([frame]) == 0
    assert again.clear_picks() == 2 and again.count([frame]) == 0


def test_neutralize_uses_the_averaged_picks():
    from nkcolor.nikon import assets, builder
    from nkcolor_webui.services.roll_analysis_service import RollAnalysisService

    master, templates = builder.load_characteristic_resource(assets.ASSETS / "md3-resource-0x100CE578.bin")
    base = builder.DEFAULT_DENSITIES + 0.15
    picks = {"densities": [[0.80, 1.00, 1.10], [0.84, 1.02, 1.12], [0.40, 0.50, 0.55]],
             "builder_bases": [base], "master": master, "templates": templates}
    result = RollAnalysisService.neutralize([], [[-0.1, 2.0]] * 3, open_editor=None, picks=picks)
    sources = {name: [item["source"] for item in result["sources"][name]] for name in ("red", "blue")}
    assert sources["red"] == ["greys", "greys"] and sources["blue"] == ["greys", "greys"]
    # The two nearby picks are one grey, their mean
    expected = grey_line.average_picks(picks["densities"])
    assert len(expected) == 2 and np.allclose(expected[1], [0.82, 1.01, 1.11])


def test_a_neutralize_from_one_picked_grey_reaches_the_browser():
    """User, 2026-11-25: "neutralization is extremely slow after picking ONE
    grey and having that the only thing go into it". The Neutralize took
    0.6 s; its result had no roll grey path, the status route rejected it
    on every poll, and the browser waited for ever."""
    from nkcolor.nikon import assets, builder
    from nkcolor_webui.services.roll_analysis_service import RollAnalysisService

    master, templates = builder.load_characteristic_resource(assets.ASSETS / "md3-resource-0x100CE578.bin")
    picks = {"densities": [[0.80, 1.00, 1.10]], "builder_bases": [builder.DEFAULT_DENSITIES + 0.15],
             "master": master, "templates": templates}
    result = RollAnalysisService.neutralize([], [[-0.1, 2.0]] * 3, open_editor=None, picks=picks)
    assert "green" not in result
    status = RollAnalysisStatusResponse.from_mapping(
        {**STATUS, "analyzed": True, "result": json.loads(json.dumps(result))}
    ).to_mapping()
    assert status["result"]["curves"] == json.loads(json.dumps(result["curves"]))
    # A grey path that is present must still be a list of numbers
    for bad in ({"green": 1.0}, {"green": [float("nan")]}):
        with pytest.raises((TypeError, ValueError)):
            RollAnalysisStatusResponse.from_mapping({**STATUS, "result": {**result, **bad}})
