from nkcolor_webui.models.route_registry import ROUTES
from nkcolor_webui.routes.dispatcher import GET_HANDLERS, POST_HANDLERS, route_keys


def test_dispatch_table_matches_every_declared_route_exactly():
    assert set(route_keys()) == {route.key for route in ROUTES}
    # 2026-10-29: roll analysis has four routes; roll grey had two.
    # 2026-10-30: +1 for the frame chart override, +1 for the chart picture,
    # +2 for hand-marked test charts (marks and the large frame image),
    # +1 for the test chart chain (analysis, then neutralize).
    # 2026-11-03: +1 for the Edit tab's banding correction switch; -2 for
    # the removed banding status and Calibrate banding routes.
    # 2026-11-05: +1 for the roll's film settings.
    # 2026-11-07: +1 for the negative download.
    # 2026-11-10: +3 for the trace switch, the trace tail and the server log tail.
    # 2026-11-23: +1 for the Pre-calibration card point (hover readout), +2
    # for picked greys (add one, clear all).
    # 2026-12-11: +1 for deleting a saved pre-calibration preset.
    # 2026-12-15: +2 for explicit roll film base re-measure and clear.
    # 2026-12-16: +1 for explicit scan folder command (/api/scanner/scan-folder).
    # 2026-12-16: +1 for optical dust mask overlay (/api/library/dust-mask.jpg).
    # 2026-12-18: +1 for dust training/tuning feedback log (/api/library/dust-feedback).
    # 2026-12-18: +1 for remote server restart (/api/server/restart).
    # 2026-12-25: +1 for cancelling an active export (/api/export/cancel).
    # 2026-12-27: -1 for removing banding diagnostics capture route.
    assert len(route_keys()) == len(ROUTES) == 81


def test_dispatch_table_assigns_each_path_once():
    assert len(GET_HANDLERS) == len(set(GET_HANDLERS))
    assert len(POST_HANDLERS) == len(set(POST_HANDLERS))
    assert GET_HANDLERS["/"] is GET_HANDLERS["/api/status"]
    assert "/api/scanner/preview.jpg" not in GET_HANDLERS
    assert POST_HANDLERS["/api/export"] is not POST_HANDLERS["/api/render"]
