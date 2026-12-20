"""Hand-marked test charts (user direction, 2026-10-30).

"Identify test charts" opens a frame; the user clicks the chart's 4 corners,
which crop and straighten the chart into a large view; grey, red, green, and
blue patches are drag rectangles on that view, averaged over the scan pixels.
When a roll has test charts, Auto neutralize uses only their grey patches,
and "Neutralize from test charts" runs the roll analysis first when needed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from browser_harness import CHROME, running_blank_browser
from nkcolor_webui.models import TestChartMarksRequest
from nkcolor_webui.models.route_registry import ROUTES
from nkcolor_webui.routes.dispatcher import GET_HANDLERS, POST_HANDLERS
from nkcolor_webui.services import chart_mark_service
from nkcolor_webui.services.chart_mark_service import FORMAT, FORMAT_V1, ChartMarkService
from nkcolor_webui.services.roll_analysis_service import RollAnalysisService
from nkcolor import test_chart
from nkcolor.nikon import assets as nikon_assets, builder as nikon_builder


@pytest.fixture(autouse=True)
def precalibration_on(monkeypatch):
    """These tests cover pre-calibration, an experimental preference that is
    off by default (user direction, 2026-11-09)."""
    from nkcolor_webui import app

    monkeypatch.setattr(app.State, "precalibration_enabled", lambda self: True)


REPO = Path(__file__).resolve().parents[2]
STATIC = Path(__file__).resolve().parents[1] / "src/nkcolor_webui/static"
needs_chrome = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


def test_routes_are_registered():
    paths = {(b.method, b.path) for b in ROUTES}
    # The separate test chart correction is gone (2026-11-18)
    assert ("POST", "/api/precalibration/grey-line") not in paths
    assert "/api/precalibration/grey-line" not in POST_HANDLERS
    assert ("POST", "/api/precalibration/test-chart") in paths
    # One neutralize for every input (2026-11-03): no separate chart route
    assert ("POST", "/api/precalibration/test-chart/neutralize") not in paths
    assert ("GET", "/api/precalibration/test-chart/image.jpg") in paths
    assert "/api/precalibration/test-chart" in POST_HANDLERS
    assert "/api/precalibration/test-chart/neutralize" not in POST_HANDLERS
    assert "/api/precalibration/test-chart/image.jpg" in GET_HANDLERS


def test_the_request_checks_corners_and_patches():
    value = {"capture_id": "a", "corners": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
             "patches": [{"id": "p", "kind": "grey", "rect": [0.1, 0.1, 0.2, 0.2]}],
             "rect_transform": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}
    assert TestChartMarksRequest.from_mapping(value).to_mapping() == {
        **value, "corners": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
        "patches": [{"id": "p", "kind": "grey", "rect": [0.1, 0.1, 0.2, 0.2]}],
        "rect_transform": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}
    assert TestChartMarksRequest.from_mapping({"capture_id": "a"}).corners == ()
    for bad in ({"corners": [[0, 0, 1]]}, {"corners": [[0, 0], [1, 0], [1, 1]]},
                {"patches": [{"kind": "cyan", "rect": [0, 0, 1, 1]}]}, {"rect_transform": [[1, 0], [0, 1]]}):
        with pytest.raises((ValueError, TypeError)):
            TestChartMarksRequest.from_mapping({**value, **bad})


def test_the_image_query_picks_the_frame_or_the_chart_view():
    from nkcolor_webui.models.http_boundaries import TestChartImageQuery

    assert TestChartImageQuery.from_mapping({"id": "a", "v": "1"}).view == "frame"
    query = TestChartImageQuery.from_mapping({"id": "a", "view": "chart", "v": "1"})
    assert query.view == "chart" and query.id == "a" and query.to_mapping() == {"id": "a", "v": "1", "view": "chart"}
    with pytest.raises(ValueError):
        TestChartImageQuery.from_mapping({"id": "a", "view": "guides"})


class FakeEditor:
    """A frame with a grey ramp of square patches: density rises to the right."""

    def __init__(self):
        image = np.full((200, 300, 3), 2000, np.uint16)
        self.levels = []
        for index in range(6):
            density = np.array([0.4, 0.5, 0.45]) + 0.15 * index
            code = (65535 * 10 ** -density).round()
            image[80:120, 20 + 45 * index:55 + 45 * index] = code
            self.levels.append(-np.log10(code / 65535))
        self.sources = {"editor": image}
        self.bundle = None
        self.roll_conversion = None
        self.frame_context = type("Context", (), {"captured_exposures": np.ones(3)})()
        master, templates = nikon_builder.load_characteristic_resource(
            nikon_assets.ASSETS / "md3-resource-0x100CE578.bin")
        self.precalibration_builder = type("Builder", (), {
            "assets": type("Assets", (), {"master": master, "templates": templates})()})()

    def set_roll_conversion(self, conversion):
        self.roll_conversion = conversion

    #: The reference of the density axis: film base 0.05 above full scale
    REFERENCE = np.full(3, 0.05)

    def light_source(self, rows, settings):
        return rows

    def density_view(self):
        return None, self.REFERENCE

    def converted_builder_base(self):
        return nikon_builder.DEFAULT_DENSITIES + 0.15

    def builder_film_base(self):
        return nikon_builder.DEFAULT_DENSITIES + 0.15


@pytest.fixture
def service(tmp_path, monkeypatch):
    class Context:
        @staticmethod
        def from_capture(bundle):
            return Context()

        def scan_density_reference(self):
            return np.array([0.1, 0.1, 0.1])

    monkeypatch.setattr(chart_mark_service, "NikonFrameContext", Context)
    result = ChartMarkService()
    result.bind(tmp_path / "cache")
    return result


def _frame(tmp_path, name="frame.tiff"):
    path = tmp_path / name
    path.write_bytes(b"scan")
    return path


#: The whole frame as the chart: the chart view is the frame, inset by the margin.
FULL = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]


def _view(rect, corners=FULL):
    """A source rectangle in chart view coordinates (an upright box of corners)."""
    (left, top), (right, bottom) = corners[0], corners[2]
    m = test_chart.MARGIN
    x = lambda v: m + (1 - 2 * m) * (v - left) / (right - left)
    y = lambda v: m + (1 - 2 * m) * (v - top) / (bottom - top)
    return [x(rect[0]), y(rect[1]), x(rect[2]), y(rect[3])]


def _grey_rects(corners=FULL):
    return [{"id": f"g{i}", "kind": "grey",
             "rect": _view([(25 + 45 * i) / 300, 85 / 200, (50 + 45 * i) / 300, 115 / 200], corners)}
            for i in range(6)]


def test_patches_are_measured_saved_and_used_for_the_grey_scale(service, tmp_path):
    path = _frame(tmp_path)
    editor = FakeEditor()
    patches = _grey_rects() + [{"id": "r", "kind": "red", "rect": _view([0.0, 0.0, 0.05, 0.05])}]
    service.set_chart(path, FULL, patches, open_editor=lambda p: editor)
    status = service.status([path])
    assert len(status) == 1 and status[0]["path"] == str(path)
    assert status[0]["corners"] == FULL
    greys = [p for p in status[0]["patches"] if p["kind"] == "grey"]
    for patch, level in zip(greys, editor.levels):
        assert np.allclose(patch["density"], level, atol=1e-4)
    assert service.grey_count([path]) == 6
    # Saved with the roll, in format v2
    again = ChartMarkService()
    again.bind(tmp_path / "cache")
    assert again.grey_count([path]) == 6
    assert json.loads((tmp_path / "cache/test-charts.json").read_text())["format"] == FORMAT
    # Density above film base where the density curves act (2026-11-18)
    measured = service.grey_densities([path], open_editor=lambda p: editor)
    assert np.allclose(measured["densities"], np.array(editor.levels) - editor.REFERENCE, atol=1e-4)
    assert len(measured["builder_bases"]) == 1
    from nkcolor.nikon import process_correction

    bounds = np.array([[-0.1, 2.0]] * 3)
    light = process_correction.chart_light_change("flash", "daylight")
    result = RollAnalysisService.neutralize([], bounds, open_editor=None, charts=measured, light=light)
    # The chart greys go into the density curves: one curve per channel
    # Green stays straight; the range's top may grow to hold the red and
    # blue curves' output (2026-11-23)
    assert result["chart"]["patches"] == 6
    assert all(abs(x - y) < 1e-9 for x, y in result["curves"]["green"])
    assert result["bounds"][0][1] >= 2.0
    assert result["curves"]["red"] != [[0.0, 0.0], [1.0, 1.0]]
    # The charts decide one stretch of each curve; the rest is extended
    for name in ("red", "green", "blue"):
        assert [item["source"] for item in result["sources"][name]] == ["charts"]
        start, end = result["sources"][name][0]["range"]
        assert 0.0 < start < end < 1.0
    # No marks removes the chart
    service.set_chart(path, [], [], open_editor=lambda p: editor)
    assert service.status([path]) == [] and service.grey_count([path]) == 0


def test_patches_need_the_corners_first(service, tmp_path):
    path = _frame(tmp_path)
    with pytest.raises(ValueError, match="4 corners"):
        service.set_chart(path, [], _grey_rects(), open_editor=lambda p: FakeEditor())
    with pytest.raises(ValueError, match="4 corners"):
        service.set_chart(path, FULL[:3], _grey_rects(), open_editor=lambda p: FakeEditor())


def test_a_changed_frame_drops_its_chart(service, tmp_path):
    path = _frame(tmp_path)
    service.set_chart(path, FULL, _grey_rects(), open_editor=lambda p: FakeEditor())
    os.utime(path, ns=(1, 1))
    assert service.status([path]) == [] and service.grey_count([path]) == 0


def test_new_corners_keep_the_rectangles_on_their_patches(service, tmp_path):
    path = _frame(tmp_path)
    editor = FakeEditor()
    service.set_chart(path, FULL, _grey_rects()[:2], open_editor=lambda p: editor)
    before = service.status([path])[0]
    # The user clicks the corners again, closer around the patches and a little skewed
    corners = [[0.05, 0.35], [0.95, 0.36], [0.94, 0.65], [0.04, 0.64]]
    service.set_chart(path, corners, before["patches"], open_editor=lambda p: editor,
                      rect_transform=np.asarray(before["transform"]))
    after = service.status([path])[0]
    assert after["corners"] == corners
    assert after["patches"][0]["rect"] != before["patches"][0]["rect"]
    for patch, level in zip(after["patches"], editor.levels):
        assert np.allclose(patch["density"], level, atol=0.01)



def test_a_patch_marked_grey_keeps_its_value_and_a_grey_square_is_measured(service, tmp_path):
    """User direction (2026-11-09): "need manual grey square" on the test
    chart. A found patch the user marks grey keeps its measured value; a new
    grey square is measured from its histogram peak."""
    path = _frame(tmp_path)
    editor = FakeEditor()
    rects = _grey_rects()
    service.set_chart(path, FULL, [{**rects[0], "kind": "color"}, rects[1]], open_editor=lambda p: editor)
    before = service.status([path])[0]
    assert service.grey_count([path]) == 1
    marked = [{**before["patches"][0], "kind": "grey"}, before["patches"][1], rects[2]]
    service.set_chart(path, FULL, marked, open_editor=lambda p: editor,
                      rect_transform=np.asarray(before["transform"]))
    after = service.status([path])[0]
    assert [p["kind"] for p in after["patches"]] == ["grey", "grey", "grey"]
    assert after["patches"][0]["density"] == before["patches"][0]["density"]
    assert np.allclose(after["patches"][2]["density"], editor.levels[2], atol=1e-4)
    assert service.grey_count([path]) == 3

def test_marks_saved_with_level_guides_still_load_and_measure(service, tmp_path):
    """Format v1 (level guides) moves to corners over the same scan pixels."""
    path = _frame(tmp_path)
    editor = FakeEditor()
    shear = [[0.98, -0.02, 0.02], [-0.01, 0.98, 0.015], [0.0, 0.0, 1.0]]
    rects = [[(25 + 45 * i) / 300, 85 / 200, (50 + 45 * i) / 300, 115 / 200] for i in range(6)]
    old = [test_chart.move_rect(rect, np.eye(3), np.asarray(shear)) for rect in rects]
    source = editor.sources["editor"]
    patches = []
    for index, rect in enumerate(old):
        code, pixels = test_chart.patch_mean(source, np.asarray(shear), rect)
        patches.append({"id": f"g{index}", "kind": "grey", "rect": rect,
                        "code": [float(v) for v in code], "pixels": pixels})
    cache = tmp_path / "cache"
    cache.mkdir(exist_ok=True)
    signature = chart_mark_service._signature(path)
    (cache / "test-charts.json").write_text(json.dumps({"format": FORMAT_V1, "charts": {str(path): {
        **signature, "reference": [0.1, 0.1, 0.1], "guides": [[0.1, 0.4, 0.9, 0.42]],
        "transform": shear, "patches": patches}}}))
    service.bind(cache)
    [chart] = service.status([path])
    assert len(chart["corners"]) == 4 and "guides" not in chart
    assert service.grey_count([path]) == 6
    for patch, level in zip(chart["patches"], editor.levels):
        assert np.allclose(patch["density"], level, atol=1e-4)
    # Measured again through the new map, each rectangle reads the same pixels
    transform = np.asarray(chart["transform"])
    for patch, saved in zip(chart["patches"], patches):
        code, pixels = test_chart.patch_mean(source, transform, patch["rect"])
        assert pixels == saved["pixels"] and np.allclose(code, saved["code"])
    # The next change saves format v2
    service.set_chart(path, chart["corners"], chart["patches"], open_editor=lambda p: editor)
    assert json.loads((cache / "test-charts.json").read_text())["format"] == FORMAT


def test_neutralize_needs_two_grey_patches():
    editor = FakeEditor()
    measured = {"densities": [[0.5, 0.5, 0.5]], "builder_bases": [editor.converted_builder_base()],
                "master": editor.precalibration_builder.assets.master,
                "templates": editor.precalibration_builder.assets.templates}
    with pytest.raises(ValueError, match="at least two grey patches"):
        RollAnalysisService.neutralize([], np.array([[-0.1, 2.0]] * 3), open_editor=None, charts=measured)
    with pytest.raises(ValueError, match="select what to neutralize from"):
        RollAnalysisService.neutralize([], np.array([[-0.1, 2.0]] * 3), open_editor=None)


@pytest.fixture(scope="module")
def page():
    with running_blank_browser(profile_prefix="nkcolor-chart-marks-") as browser_page:
        for name in ("glyphs.js", "image-viewport.js", "features/roll-analysis.js", "features/test-chart-identifier.js"):
            browser_page.evaluate(f"(0, eval)({json.dumps((STATIC / name).read_text())})")
        yield browser_page


POPOUT = """
(() => {
  document.body.innerHTML = `<div id="d" class="hidden" tabindex="-1"><h2 id="t"></h2><span id="h"></span>
    <button data-tool="corners"></button><button id="reset"></button>
    <button id="x"></button>
    <div id="v" style="position:relative;width:400px;height:300px;overflow:hidden">
      <div id="s" style="position:relative"><div id="f" style="position:absolute">
        <div id="l" style="position:absolute"><img id="i"></div>
        <svg id="m" style="position:absolute;overflow:visible"></svg></div></div></div></div>`;
  const $ = id => document.getElementById(id);
  globalThis.saves = [];
  globalThis.urls = [];
  globalThis.chart = null;
  globalThis.gate = null;
  const M = 0.04;
  // The server's map for an upright box of corners: the box goes to the view, inset by the margin
  const boxMap = corners => {
    const xs = corners.map(c => c[0]), ys = corners.map(c => c[1]);
    const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
    const sx = (1 - 2 * M) / (right - left), sy = (1 - 2 * M) / (bottom - top);
    return [[sx, 0, M - sx * left], [0, sy, M - sy * top], [0, 0, 1]];
  };
  globalThis.identifier = new NkcolorTestChartIdentifier.TestChartIdentifier({
    elements: {dialog: $('d'), title: $('t'), close: $('x'), viewer: $('v'), stage: $('s'), frame: $('f'),
      layer: $('l'), image: $('i'), marks: $('m'), tools: document.querySelectorAll('[data-tool]'),
      reset: $('reset'), hint: $('h')},
    services: {
      imageUrl: (id, view) => { urls.push(view); return 'data:image/gif;base64,R0lGODlhAQABAAAAACw='; },
      read: () => globalThis.chart,
      save: async (id, marks) => { saves.push(JSON.parse(JSON.stringify(marks)));
        if (globalThis.gate) await globalThis.gate;
        // Without patches the server finds them inside the corners
        const found = [{id: 'g1', kind: 'grey', rect: [0.1, 0.1, 0.2, 0.2]}, {id: 'c1', kind: 'color', rect: [0.4, 0.1, 0.5, 0.2]}];
        return marks.corners.length ? {corners: marks.corners, transform: boxMap(marks.corners), patches: marks.patches || found} : null; },
      name: id => `Frame ${id}`,
    },
  });
})()
"""


def _at(page, point):
    return page.evaluate(
        "(([x,y])=>{const f=document.getElementById('f').getBoundingClientRect();"
        "return {clientX:f.left+x*f.width,clientY:f.top+y*f.height,pointerId:1,button:0,bubbles:true}})"
        f"({json.dumps(point)})"
    )


def _drag(page, start, end):
    page.evaluate(
        "(([a,b])=>{const v=document.getElementById('v'),f=document.getElementById('f').getBoundingClientRect();"
        "const at=([x,y])=>({clientX:f.left+x*f.width,clientY:f.top+y*f.height,pointerId:1,button:0,bubbles:true});"
        "v.dispatchEvent(new PointerEvent('pointerdown',at(a)));v.dispatchEvent(new PointerEvent('pointermove',at(b)));"
        "v.dispatchEvent(new PointerEvent('pointerup',at(b)));})"
        f"({json.dumps([start, end])})"
    )


def _click(page, point):
    _drag(page, point, point)


def _settle(page):
    page.evaluate("new Promise(r => setTimeout(r, 0))")


@needs_chrome
def test_the_popout_takes_four_corners_then_shows_the_found_patches(page):
    """User direction (2026-10-30): select the 4 corners of the chart; crop
    and skew it so the patches are big. User direction (2026-11-03): no
    patch boxes; the server finds the patches."""
    page.evaluate(POPOUT)
    page.evaluate("identifier.open({id: '7'}); identifier.viewport.setSource({width: 300, height: 200});")
    copy = page.evaluate("({hint: NkcolorTestChartIdentifier.COPY.hint, one: NkcolorTestChartIdentifier.COPY.found(1)})")
    state = page.evaluate(
        "({title: document.getElementById('t').textContent, hint: document.getElementById('h').textContent,"
        "corners: document.querySelector('[data-tool=corners]').getAttribute('aria-pressed'),"
        "tools: document.querySelectorAll('[data-tool]').length,"
        "reset: document.getElementById('reset').classList.contains('hidden'), urls: [...urls]})")
    # Without corners the popout shows the whole frame and asks for them
    assert state == {"title": "Frame 7", "hint": copy["hint"], "corners": "true", "tools": 1,
                     "reset": True, "urls": ["frame"]}
    # A drag pans and places nothing; clicks place corners
    _drag(page, [0.2, 0.2], [0.6, 0.6])
    _settle(page)
    assert page.evaluate("identifier.marks.corners.length") == 0
    for point in ([0.3, 0.2], [0.7, 0.2], [0.7, 0.8]):
        _click(page, point)
    assert page.evaluate("document.querySelectorAll('#m .chart-corner-handle').length") == 3
    assert page.evaluate("saves.length") == 0
    _click(page, [0.3, 0.8])
    _settle(page)
    first = page.evaluate("saves[0]")
    # The corners go alone: the server finds the patches
    assert "patches" not in first and "rect_transform" not in first
    assert np.allclose(first["corners"], [[0.3, 0.2], [0.7, 0.2], [0.7, 0.8], [0.3, 0.8]], atol=0.01)
    # The 4th corner opens the chart view with the found patches
    page.evaluate("identifier.viewport.setSource({width: 400, height: 600})")
    state = page.evaluate(
        "({view: identifier.view, tool: identifier.tool, urls: [...urls], hint: document.getElementById('h').textContent,"
        "grey: document.querySelectorAll('#m rect.chart-patch-grey').length,"
        "color: document.querySelectorAll('#m rect.chart-patch-color').length,"
        "remove: document.querySelectorAll('#m [data-mark-action=remove]').length})")
    assert state == {"view": "chart", "tool": None, "urls": ["frame", "chart"], "hint": copy["one"],
                     "grey": 1, "color": 1, "remove": 2}
    # Removing a found patch keeps the others as saved, without a new render
    page.evaluate("document.querySelector('#m [data-mark-action=remove]').dispatchEvent(new MouseEvent('click', {bubbles: true}))")
    _settle(page)
    second = page.evaluate("saves[1]")
    assert [p["id"] for p in second["patches"]] == ["c1"] and len(second["corners"]) == 4
    assert second["rect_transform"] == page.evaluate("identifier.marks.transform")
    assert page.evaluate("urls.length") == 2
    assert page.evaluate("document.getElementById('h').textContent") == page.evaluate("NkcolorTestChartIdentifier.COPY.noneFound")
    page.evaluate("identifier.close()")
    assert page.evaluate("document.getElementById('d').classList.contains('hidden')")


@needs_chrome
def test_a_corner_drags_and_the_corners_reset(page):
    page.evaluate(POPOUT)
    page.evaluate("globalThis.chart = {corners: [[0.3, 0.2], [0.7, 0.2], [0.7, 0.8], [0.3, 0.8]],"
                  "transform: [[2.3, 0, -0.65], [0, 1.53, -0.267], [0, 0, 1]],"
                  "patches: [{id: 'g', kind: 'grey', rect: [0.4, 0.4, 0.5, 0.5]}]}")
    page.evaluate("identifier.open({id: '7'}); identifier.viewport.setSource({width: 400, height: 600});")
    # Saved corners open on the chart view
    assert page.evaluate("[identifier.view, identifier.tool, urls.join()]") == ["chart", None, "chart"]
    page.evaluate("document.querySelector('[data-tool=corners]').click(); identifier.viewport.setSource({width: 300, height: 200});")
    assert page.evaluate("[identifier.view, urls.join()]") == ["frame", "chart,frame"]
    # The frame view shows the corners and where the patches are
    assert page.evaluate("document.querySelectorAll('#m .chart-corner-handle').length") == 4
    assert page.evaluate("document.querySelectorAll('#m polygon.chart-patch-grey').length") == 1
    # Drag one corner: the new corners go alone, so the server finds the patches again
    start, end = _at(page, [0.7, 0.8]), _at(page, [0.75, 0.85])
    page.evaluate(
        "(([a,b])=>{const h=document.querySelectorAll('#m .chart-corner-handle')[2],v=document.getElementById('v');"
        "h.dispatchEvent(new PointerEvent('pointerdown',a));v.dispatchEvent(new PointerEvent('pointermove',b));"
        "v.dispatchEvent(new PointerEvent('pointerup',b));})"
        f"({json.dumps([start, end])})"
    )
    _settle(page)
    moved = page.evaluate("saves[0]")
    assert moved["corners"][2] == pytest.approx([0.75, 0.85], abs=0.01)
    assert "patches" not in moved and "rect_transform" not in moved
    assert page.evaluate("identifier.view") == "frame"
    # Reset clears the corners; 4 new clicks save them
    page.evaluate("document.getElementById('reset').click()")
    assert page.evaluate("[identifier.marks.corners.length, document.getElementById('h').textContent !== '']") == [0, True]
    # Until then the chart view waits for the corners
    page.evaluate("identifier.setTool(null)")
    assert page.evaluate("[identifier.view, identifier.tool]") == ["frame", "corners"]
    for point in ([0.2, 0.1], [0.8, 0.1], [0.8, 0.9], [0.2, 0.9]):
        _click(page, point)
    _settle(page)
    again = page.evaluate("saves[1]")
    assert len(again["corners"]) == 4 and "patches" not in again
    assert page.evaluate("[identifier.view, identifier.tool, urls[urls.length - 1]]") == ["chart", None, "chart"]
    page.evaluate("identifier.close()")


@needs_chrome
def test_a_reset_during_a_save_is_not_undone_by_its_reply(page):
    """Seen in the real app (2026-10-30): a corner drag saved, the user
    pressed Reset corners, and the save's reply put the old corners back."""
    page.evaluate(POPOUT)
    page.evaluate("globalThis.chart = {corners: [[0.3, 0.2], [0.7, 0.2], [0.7, 0.8], [0.3, 0.8]],"
                  "transform: [[2.3, 0, -0.65], [0, 1.53, -0.267], [0, 0, 1]], patches: []}")
    page.evaluate("identifier.open({id: '7'}); document.querySelector('[data-tool=corners]').click();"
                  "identifier.viewport.setSource({width: 300, height: 200});")
    page.evaluate("globalThis.release = null; globalThis.gate = new Promise(r => { globalThis.release = r; });"
                  "identifier.marks.corners[2] = [0.75, 0.85]; globalThis.pending = identifier._save({cornersChanged: true}); 0")
    page.evaluate("document.getElementById('reset').click()")
    _click(page, [0.2, 0.1])
    page.evaluate("globalThis.release(); globalThis.gate = null; pending")
    assert page.evaluate("identifier.marks.corners") == [[pytest.approx(0.2, abs=0.01), pytest.approx(0.1, abs=0.01)]]
    assert page.evaluate("identifier.view") == "frame"
    page.evaluate("identifier.close()")


@needs_chrome
def test_identify_mode_and_marked_greys_reach_the_neutralize_inputs(page):
    """Marking is in the roll section; marked greys become an input of the
    one Neutralize button (user direction, 2026-11-03)."""
    setup = (Path(__file__).with_name("test_roll_analysis.py").read_text()
             .split("SETUP = ", 1)[1].split("\n", 1)[0])
    result = page.evaluate(
        "(async()=>{" + json.loads(setup) +
        "let saved={available:true,state:'idle',task:'',image_count:2,analyzed:false,frames:[],result:null,message:'Not analyzed.',"
        "test_charts:[],chart_greys:0};const modes=[];"
        "inputs.daylight.box.checked=false;inputs.flash.box.checked=false;inputs.overcast.box.checked=false;"
        "const feature=new NkcolorRollAnalysisFeature.RollAnalysisFeature({elements:{identify,neutralize,neutralizeHost:host,status,chart,lines,inputs},"
        "services:{requestStatus:async()=>saved,requestNeutralize:async()=>saved,storage,"
        "requestLight:async()=>saved,applyCurves:()=>{},"
        "requestTestChart:async marks=>{saved={...saved,chart_greys:2,test_charts:[{capture_id:marks.capture_id,corners:marks.corners,transform:[[1,0,0],[0,1,0],[0,0,1]],"
        "patches:[{id:'g1',kind:'grey',rect:[0,0,.1,.1],density:[1,1,1]},{id:'g2',kind:'grey',rect:[.2,0,.3,.1],density:[1,1,1]}]}]};return saved},"
        "onIdentifyChanged:on=>modes.push(on)}});"
        "await feature.refresh();"
        "const before={identify:identify.textContent,...look()};"
        "identify.click();const pressed=identify.getAttribute('aria-pressed');"
        "const saved1=await feature.saveTestChart('a',{capture_id:'a',corners:[[0,0],[1,0],[1,1],[0,1]]});"
        "const after={...look(),chart:feature.testChart('a')?.patches.length,saved:saved1?.patches.length};"
        "identify.click();feature.dispose();return {before,pressed,after,modes};})()"
    )
    copy = page.evaluate("({...NkcolorRollAnalysisFeature.COPY, counted: null, noFrames: null})")
    assert result["before"]["identify"] == "Identify test charts"
    assert result["before"]["disabled"] is True and result["before"]["help"] == copy["chooseInput"]
    assert result["pressed"] == "true" and result["modes"] == [True, False]
    # Two marked greys: charts alone can neutralize, with no analysis
    assert result["after"]["disabled"] is False and result["after"]["button"] == copy["neutralize"]
    assert result["after"]["labels"]["charts"] == "Test chart greys (2)"
    assert result["after"]["chart"] == 2 and result["after"]["saved"] == 2


class _ImmediateQueue:
    def __init__(self):
        self.labels = []

    def submit(self, label, _priority, run, **_options):
        self.labels.append(label)
        run(None)


def _chain_state(tmp_path, monkeypatch, *, analyzed):
    """The web state with the test chart chain's collaborators faked."""
    import threading
    from types import SimpleNamespace
    from nkcolor_webui.app import State

    paths = []
    for index in range(2):
        path = tmp_path / f"f{index}.tiff"
        path.write_bytes(b"x" * (index + 1))
        paths.append(path)
    calls = []
    analysis = RollAnalysisService()
    analysis.bind(tmp_path / "cache")

    def collect(eligible, *, open_editor):
        from nkcolor_webui.services.roll_analysis_service import frame_signature

        calls.append(("collect", analysis.status(paths)["state"]))
        frames = [{**frame_signature(path), "reference": [0.1, 0.2, 0.3], "red_shift": 0.0, "blue_shift": 0.0,
                   "warmth": -0.1, "detected": "daylight"} for path in eligible]
        return frames, [np.full((8, 3), 1000, np.uint16) for _ in eligible]

    monkeypatch.setattr(analysis, "collect", collect)
    if analyzed:
        token = analysis.begin("collect", 2)
        analysis.commit_collection(token, *collect(paths, open_editor=None))
        calls.clear()
    def neutralize(frames, bounds, *, charts=None, light=None, **kw):
        calls.append(("fit", analysis.status(paths)["task"], analysis.status(paths)["analyzed"],
                      len(frames), charts is not None, light))
        return {"curves": {}}

    monkeypatch.setattr(analysis, "neutralize", neutralize)
    # The chart is on frame 0: only a list holding frame 0 has its greys
    has_chart = lambda eligible: str(paths[0]) in {str(p) for p in eligible}
    charts = SimpleNamespace(
        grey_count=lambda eligible: 6 if has_chart(eligible) else 0,
        status=lambda eligible: [{"path": str(paths[0]), "patches": [{"kind": "grey"}] * 6}] if has_chart(eligible) else [],
        grey_densities=lambda eligible, **kw: calls.append(
            ("measure", kw["open_editor"].__name__, [str(p) for p in eligible])) or {"densities": []},
    )
    negative = SimpleNamespace(base=lambda: np.zeros(3), status=lambda **kw: {"state": "ready"},
                               needs_base=lambda paths=None, **_kw: False,
                               film=lambda: {"type": "c41", "ecn2_development": True, "balance": "daylight"})
    state = object.__new__(State)
    state.__dict__.update(
        chart_mark_service=charts, roll_analysis_service=analysis, roll_negative_service=negative,
        # No picked greys on these rolls (2026-11-23)
        grey_pick_service=SimpleNamespace(count=lambda eligible: 0),
        shared_state_service=SimpleNamespace(snapshot=lambda: SimpleNamespace(state={})),
        work_queue=_ImmediateQueue(),
    )
    state.capture_lock = threading.RLock()
    state.project_generation = 1
    monkeypatch.setattr(state, "_roll_analysis_paths", lambda: list(paths), raising=False)
    monkeypatch.setattr(state, "_roll_analysis_capture_ids",
                        lambda: {str(p): f"id{i}" for i, p in enumerate(paths)}, raising=False)
    monkeypatch.setattr(state, "_roll_analysis_editor", lambda path: None, raising=False)
    def _converted_roll_editor(path):
        return None

    monkeypatch.setattr(state, "_converted_roll_editor", _converted_roll_editor, raising=False)
    state.project_density_bounds = lambda: np.array([[-0.1, 2.0]] * 3)
    state.measured_density_bounds = state.project_density_bounds
    monkeypatch.setattr(state, "_rebuild_derived_pixels", lambda generation: calls.append("rebuild"), raising=False)
    return state, calls


def test_the_chain_analyzes_a_roll_without_an_analysis_then_neutralizes(tmp_path, monkeypatch):
    """User direction (2026-11-18): the chart greys and the checked frames
    make one curve, in one task."""
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=False)
    status = state.queue_roll_neutralize(daylight=True, tungsten=False, charts=True)
    # One task: the analysis runs, then the fit, with the state running throughout
    assert calls[0] == ("collect", "running")
    # The chart greys are read in their frame's own light, aimed at the plain line (2026-11-18)
    assert ("fit", "neutralize", True, 2, True, None) in calls
    assert ("measure", "_converted_roll_editor", [str(p) for p in state._roll_analysis_paths()]) in calls
    assert state.work_queue.labels == ["Analyze roll, then neutralize"]
    assert status["analyzed"] is True and status["state"] == "idle" and status["from_charts"] is False
    assert status["result"]["source"] == "test charts and roll frames"
    # No separate step moves the negative, so nothing is rebuilt
    assert "rebuild" not in calls


def test_chart_greys_are_read_in_their_frames_light_and_an_excluded_chart_is_skipped(tmp_path, monkeypatch):
    """User direction (2026-11-18): each chart frame's own card light, no
    "Test charts shot in". The greys are read with the frame's conversion,
    which undoes its light, so their goal is the plain grey line (no
    light). A chart frame set to "exclude" stays out of Neutralize."""
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=True)
    paths = state._roll_analysis_paths()
    state.queue_roll_neutralize(daylight=False, tungsten=False, charts=True)
    assert ("measure", "_converted_roll_editor", [str(p) for p in paths]) in calls
    assert ("fit", "neutralize", True, 0, True, None) in calls
    assert state.roll_analysis_service.set_light(paths[0], "exclude")
    with pytest.raises(ValueError, match="at least two grey patches"):
        state.queue_roll_neutralize(daylight=False, tungsten=False, charts=True)
    assert state.roll_analysis_status()["chart_greys"] == 0


def test_the_chain_skips_a_current_analysis(tmp_path, monkeypatch):
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=True)
    state.queue_roll_neutralize(daylight=True, tungsten=False, charts=True)
    assert not any(isinstance(call, tuple) and call[0] == "collect" for call in calls)
    assert ("fit", "neutralize", True, 2, True, None) in calls
    assert state.work_queue.labels == ["Auto neutralize roll"]


def test_charts_alone_need_no_analysis_and_meet_the_film_base(tmp_path, monkeypatch):
    """User direction (2026-11-03): with only test charts checked, neutralize
    from their greys alone: no analysis and no roll frames, so the curve
    runs straight to film base below the thinnest patch."""
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=False)
    status = state.queue_roll_neutralize(daylight=False, tungsten=False, charts=True)
    assert not any(isinstance(call, tuple) and call[0] == "collect" for call in calls)
    assert ("fit", "neutralize", False, 0, True, None) in calls
    assert state.work_queue.labels == ["Auto neutralize roll"]
    assert status["result"]["inputs"] == {"daylight": False, "tungsten": False, "flash": False, "overcast": False,
                                          "charts": True, "greys": False}
    assert status["result"]["source"] == "test charts"


def test_charts_and_picked_greys_show_their_result_on_a_roll_changed_since_its_analysis(
    tmp_path, monkeypatch
):
    """User report (2026-12-04): with test charts and picked greys checked on a
    roll that changed since its analysis, Neutralize ran but showed no
    result, only "The roll changed since the analysis"."""
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=True)
    from types import SimpleNamespace

    state.grey_pick_service = SimpleNamespace(count=lambda eligible: 4, densities=lambda eligible, **kw: {})
    added = tmp_path / "f2.tiff"
    added.write_bytes(b"xyz")
    paths = state._roll_analysis_paths() + [added]
    monkeypatch.setattr(state, "_roll_analysis_paths", lambda: list(paths), raising=False)
    monkeypatch.setattr(state, "_roll_analysis_capture_ids",
                        lambda: {str(p): f"id{i}" for i, p in enumerate(paths)}, raising=False)

    status = state.queue_roll_neutralize(daylight=False, tungsten=False, charts=True, greys=True)

    assert not any(isinstance(call, tuple) and call[0] == "collect" for call in calls)
    assert status["analyzed"] is False
    assert status["result"]["source"] == "test charts and picked greys"
    # A result that read the roll frames still needs a current analysis
    service = state.roll_analysis_service
    token = service.begin("neutralize", 1)
    service.commit_neutralize(token, {"curves": {}, "source": "roll frames",
                                      "inputs": {"daylight": True, "charts": False, "greys": False}})
    assert state.roll_analysis_status()["result"] is None


def test_roll_frames_alone_analyze_first_then_fit_the_curves(tmp_path, monkeypatch):
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=False)
    state.project_density_bounds = lambda: np.array([[-0.1, 2.0]] * 3)
    state.measured_density_bounds = state.project_density_bounds
    seen = []

    def neutralize(frames, bounds, **kw):
        seen.append((len(frames), state.roll_analysis_service.status(state._roll_analysis_paths())["task"]))
        return {"curves": {"red": [[0, 0], [1, 1]]}, "green": [], "adjustments": {}}

    monkeypatch.setattr(state.roll_analysis_service, "neutralize", neutralize)
    status = state.queue_roll_neutralize(daylight=True, tungsten=False, charts=False)
    assert calls[0] == ("collect", "running") and seen == [(2, "neutralize")]
    assert state.work_queue.labels == ["Analyze roll, then neutralize"]
    assert status["result"]["inputs"] == {"daylight": True, "tungsten": False, "flash": False, "overcast": False,
                                          "charts": False, "greys": False}
    with pytest.raises(ValueError, match="No tungsten images"):
        state.queue_roll_neutralize(daylight=False, tungsten=True, charts=False)
    with pytest.raises(ValueError, match="select what to neutralize from"):
        state.queue_roll_neutralize(daylight=False, tungsten=False, charts=False)


def test_the_chain_needs_two_grey_patches(tmp_path, monkeypatch):
    state, _calls = _chain_state(tmp_path, monkeypatch, analyzed=True)
    state.chart_mark_service.grey_count = lambda eligible: 1
    with pytest.raises(ValueError, match="at least two grey patches"):
        state.queue_roll_neutralize(daylight=True, tungsten=False, charts=True)


def _unmeasured(state, calls):
    from types import SimpleNamespace

    negative = state.roll_negative_service
    measured = []
    negative.base = lambda: np.zeros(3) if measured else None
    negative.begin_measurement = lambda count: calls.append(("measure base", count)) or 7
    negative.mark_measuring = lambda token: token == 7
    negative.measure = lambda paths, on_frame=None: SimpleNamespace(
        frame_count=len(paths), base_frames=(2, 2, 2), base_array=lambda: np.ones(3))
    negative.commit_measurement = lambda token, calibration: measured.append(calibration.frame_count) or True
    return measured


@pytest.mark.parametrize("inputs", [
    {"daylight": True, "tungsten": False, "charts": True},
    {"daylight": False, "tungsten": False, "charts": True},
    {"daylight": True, "tungsten": False, "charts": False},
])
def test_every_analysis_run_measures_the_film_base_first(tmp_path, monkeypatch, inputs):
    """User direction (2026-11-04): the film base is measured as the first
    step of an analysis run, and never on open."""
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=False)
    state.project_density_bounds = lambda: np.array([[-0.1, 2.0]] * 3)
    state.measured_density_bounds = state.project_density_bounds
    monkeypatch.setattr(state.roll_analysis_service, "neutralize",
                        lambda frames, bounds, **kw: calls.append("neutralize") or {"curves": {}})
    measured = _unmeasured(state, calls)
    state.queue_roll_neutralize(**inputs)
    assert calls[0] == ("measure base", 2) and calls[1] == "rebuild"
    assert measured == [2]


def test_analyze_roll_measures_the_film_base_first_and_only_once(tmp_path, monkeypatch):
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=False)
    measured = _unmeasured(state, calls)
    state.queue_roll_analysis()
    assert calls[:3] == [("measure base", 2), "rebuild", ("collect", "running")]
    state.queue_roll_analysis()
    assert calls.count(("measure base", 2)) == 1 and measured == [2]


def test_the_roll_status_measures_nothing(tmp_path, monkeypatch):
    """User report (2026-11-04): opening a roll said it was measuring film
    base and slope. The status request started the measurement."""
    state, calls = _chain_state(tmp_path, monkeypatch, analyzed=False)
    _unmeasured(state, calls)
    state.roll_negative_service.status = lambda **kw: {"state": "idle", **kw}
    monkeypatch.setattr(state, "_roll_negative_paths", lambda: [tmp_path / "f0.tiff"], raising=False)
    assert state.roll_negative_status() == {"state": "idle", "eligible_images": 1}
    assert calls == [] and state.work_queue.labels == []


def test_the_test_chart_window_keeps_one_frame_open_without_its_full_scan(tmp_path, monkeypatch):
    """User report (2026-11-03): "chart selection ui is still slow as shit.
    make sure we aren't loading an entire image". Each request of the window
    opened the frame again and hashed the whole scan file. Now the window
    keeps its one frame open, with its editor size preview only, and opens
    it again only when the file changes."""
    import threading
    from types import SimpleNamespace

    import nkcolor_webui.app as app_module

    opened = []

    class Session:
        def __init__(self, path, cache_root=None, preview_qualities=None, verify=True):
            opened.append(verify)
            self._full_source = np.zeros((40, 60, 3), np.uint16)
            self.sources = {"editor": np.zeros((10, 15, 3), np.uint16)}

        def release_full_source(self):
            self._full_source = None

    monkeypatch.setattr(app_module, "NikonEditSession", Session)
    frame = tmp_path / "frame.tiff"
    frame.write_bytes(b"one")
    state = SimpleNamespace(_test_chart_session=None, _test_chart_lock=threading.Lock(),
                            _packed_cache_root=lambda path: tmp_path / "cache",
                            _prepared_previews=lambda path: None)
    state._roll_analysis_editor = lambda path: app_module.State._roll_analysis_editor(state, path)
    first = app_module.State._test_chart_editor(state, frame)
    assert app_module.State._test_chart_editor(state, frame) is first
    assert opened == [False] and first._full_source is None
    frame.write_bytes(b"changed")
    assert app_module.State._test_chart_editor(state, frame) is not first
    assert opened == [False, False]


def test_the_analysis_opens_a_frame_from_its_saved_previews(tmp_path, monkeypatch):
    """Performance trace (2026-11-05): an analysis of 14 frames read each full
    375 MB scan again, 529 s of 534 s. The previews saved when the folder
    opened hold the same pixels; the full scan is read only without them."""
    import threading
    from types import SimpleNamespace

    import nkcolor_webui.app as app_module
    from nkcolor_webui.prepared_image import PreparedImageStore

    opened = []

    class Session:
        def __init__(self, path, **options):
            opened.append(options)

    monkeypatch.setattr(app_module, "NikonEditSession", Session)
    frame = tmp_path / "frame.tiff"
    frame.write_bytes(b"scan")
    item = {"path": str(frame), "image": str(frame), "metadata": str(tmp_path / "meta")}
    state = SimpleNamespace(capture_lock=threading.RLock(), captures={"a": item},
                            _packed_cache_root=lambda path: tmp_path / "cache")
    state._prepared_store_for = lambda record: app_module.State._prepared_store_for(state, record)
    state._prepared_previews = lambda path: app_module.State._prepared_previews(state, path)
    app_module.State._roll_analysis_editor(state, frame)
    assert opened[-1]["preview_qualities"] == () and "preview_sources" not in opened[-1]
    previews = {name: np.full((4 * size, 6 * size, 3), size, np.uint16)
                for name, size in (("draft", 1), ("display", 2), ("editor", 3))}
    PreparedImageStore(tmp_path / "meta" / "nkcolor").save(
        "cache", frame, previews, np.zeros((3, 2), np.float32), (40, 60, 3), None,
    )
    app_module.State._roll_analysis_editor(state, frame)
    sources = opened[-1]["preview_sources"]
    assert {name: np.asarray(sources[name]).tolist() for name in sources} == {
        name: value.tolist() for name, value in previews.items()
    }
    assert opened[-1]["preview_infrared_sources"] is None
    assert app_module.State._prepared_previews(state, tmp_path / "other.tiff") is None


def test_the_server_finds_the_patches_and_a_removal_keeps_the_rest(service, tmp_path):
    """User direction (2026-11-03): no patch boxes; the patches come from the
    colour histogram inside the corners. Removing one keeps the others as
    measured, without opening the frame again."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nkcolor/tests"))
    from test_test_chart import _synthetic_chart

    image, corners, greys = _synthetic_chart(np.random.default_rng(5))

    class Editor:
        bundle = None
        sources = {"editor": image}

    opened = []
    path = _frame(tmp_path)
    service.set_chart(path, corners, None, open_editor=lambda p: opened.append(p) or Editor())
    chart = service.status([path])[0]
    found = [p for p in chart["patches"] if p["kind"] == "grey"]
    assert len(chart["patches"]) == 24 and len(found) == 6 and service.grey_count([path]) == 6
    assert np.allclose([p["density"] for p in found], greys, atol=0.01)
    keep = [p for p in chart["patches"] if p["id"] != found[0]["id"]]
    service.set_chart(path, chart["corners"], keep, open_editor=lambda p: opened.append(p) or Editor())
    after = service.status([path])[0]
    assert len(opened) == 1 and service.grey_count([path]) == 5
    assert [p["density"] for p in after["patches"]] == [p["density"] for p in keep]



@needs_chrome
def test_the_grey_square_tool_marks_a_patch_grey_or_adds_a_grey_square(page):
    """User direction (2026-11-09): "need manual grey square apparently on
    test chart. it's not picking up some of the patches as grey"."""
    page.evaluate(POPOUT.replace(
        '<button data-tool="corners"></button>',
        '<button data-tool="corners"></button><button data-tool="grey"></button>'))
    page.evaluate("globalThis.chart = {corners: [[0.2, 0.1], [0.8, 0.1], [0.8, 0.9], [0.2, 0.9]],"
                  "transform: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],"
                  "patches: [{id: 'g1', kind: 'grey', rect: [0.1, 0.1, 0.2, 0.2]},"
                  "{id: 'c1', kind: 'color', rect: [0.4, 0.1, 0.5, 0.2]}]}")
    page.evaluate("identifier.open({id: '7'}); identifier.viewport.setSource({width: 400, height: 600});")
    page.evaluate("document.querySelector('[data-tool=grey]').click()")
    state = page.evaluate("({view: identifier.view, tool: identifier.tool, hint: document.getElementById('h').textContent,"
                          "drawing: document.getElementById('v').classList.contains('drawing')})")
    assert state == {"view": "chart", "tool": "grey", "drawing": True,
                     "hint": page.evaluate("NkcolorTestChartIdentifier.COPY.greyHint")}
    # A click near a found colour patch, outside its square, marks it grey
    _click(page, [0.51, 0.15])
    _settle(page)
    first = page.evaluate("saves[saves.length - 1]")
    assert [(p["id"], p["kind"]) for p in first["patches"]] == [("g1", "grey"), ("c1", "grey")]
    # A click on an empty place adds a grey square there
    _click(page, [0.3, 0.6])
    _settle(page)
    second = page.evaluate("saves[saves.length - 1]")
    assert len(second["patches"]) == 3 and second["patches"][2]["kind"] == "grey"
    assert np.allclose(second["patches"][2]["rect"], [0.265, 0.565, 0.335, 0.635], atol=0.01)
    # A click on a grey patch changes nothing; a drag pans and adds nothing
    count = page.evaluate("saves.length")
    _click(page, [0.15, 0.15])
    _drag(page, [0.3, 0.3], [0.5, 0.5])
    _settle(page)
    assert page.evaluate("saves.length") == count
    # Off again, the chart view shows the found count
    page.evaluate("document.querySelector('[data-tool=grey]').click()")
    assert page.evaluate("[identifier.tool, document.getElementById('h').textContent]") == [
        None, page.evaluate("NkcolorTestChartIdentifier.COPY.found(3)")]
    page.evaluate("identifier.close()")
