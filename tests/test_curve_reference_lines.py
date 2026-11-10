"""Real-browser checks for the reference lines of every curves panel.

User request, 2026-11-10: the shared curve tool draws a thin grey line from
the bottom left to the top right, and a thin dashed grey line through the
black and white points. Every curves panel uses the same tool. The black and
white points of these panels are the first and last curve points.
"""

from __future__ import annotations

import json

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

PANELS = {
    "tone": {
        "tab": "edit",
        "section": "toneCurveSection",
        "plot": "toneCurvePlot",
        "line": "toneCurveLine",
        "handles": "toneHandles",
        "mode": "rgb-tone",
        "points": "state.output.curves.master",
        "setup": "document.getElementById('toneCurveChannel').value='master'",
        "draw": "editColorFeature.drawToneCurve()",
    },
    "lch": {
        "tab": "edit",
        "section": "lchSection",
        "plot": "lchCurvePlot",
        "line": "lchCurveLine",
        "handles": "lchCurveHandles",
        "mode": "lch",
        "points": "state.output.lch.lightness",
        "setup": "editColorFeature.setLchChannel('lightness')",
        "draw": "editColorFeature.drawLchCurve()",
    },
    "density": {
        "tab": "precalibration",
        "section": None,
        "plot": "curvePlot",
        "line": "curveLine",
        "handles": "handles",
        "mode": "density",
        "points": "state.curves.red",
        "setup": (
            "workspaceState.setPreferences({...workspaceState.getPreferences(),"
            "experimental:{precalibration:true}});applyPrecalibrationPreference();"
            "document.getElementById('curveChannel').value='red'"
        ),
        "draw": "precalibrationFeature.drawDensity()",
    },
}

BLACK = (0.2, 0.3)
WHITE = (0.8, 0.7)


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        page.call("Emulation.setDeviceMetricsOverride", {
            "width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False,
        })
        yield page


def _prepare(page, panel):
    """Shows the panel, resets its curve, and returns the plot's page box."""

    spec = PANELS[panel]
    section = f"document.getElementById({json.dumps(spec['section'])}).open=true;" if spec["section"] else ""
    return page.evaluate(
        f"""
        (async()=>{{
          {spec['setup']};
          document.querySelector('.tab[data-tab="{spec['tab']}"]').click();
          {section}
          const points={spec['points']};
          points.splice(0,points.length,[0,0],[1,1]);
          {spec['draw']};
          const plot=document.getElementById({json.dumps(spec['plot'])});
          plot.scrollIntoView({{block:'center'}});
          await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
          const box=plot.getBoundingClientRect();
          return {{left:box.left,top:box.top,width:box.width,height:box.height,
            mode:NkcolorCurveEditor.CURVE_EDITOR_MODES[{json.dumps(spec['mode'])}]}};
        }})()
        """
    )


def _page_point(box, x, y):
    mode = box["mode"]
    return (
        box["left"] + (mode["originX"] + x * mode["contentWidth"]) / mode["viewWidth"] * box["width"],
        box["top"] + (mode["originY"] + (1 - y) * mode["contentHeight"]) / mode["viewHeight"] * box["height"],
    )


def _mouse(page, kind, point, buttons):
    page.call("Input.dispatchMouseEvent", {
        "type": kind, "x": point[0], "y": point[1], "button": "left",
        "buttons": buttons, "clickCount": 1,
    })


def _drag(page, box, start, end):
    _mouse(page, "mousePressed", _page_point(box, *start), 1)
    _mouse(page, "mouseMoved", _page_point(box, (start[0] + end[0]) / 2, (start[1] + end[1]) / 2), 1)
    _mouse(page, "mouseMoved", _page_point(box, *end), 1)
    _mouse(page, "mouseReleased", _page_point(box, *end), 0)


def _lines(page, panel):
    spec = PANELS[panel]
    return page.evaluate(
        f"""
        (()=>{{
          const plot=document.getElementById({json.dumps(spec['plot'])});
          const mode=NkcolorCurveEditor.CURVE_EDITOR_MODES[{json.dumps(spec['mode'])}];
          const group=plot.querySelector(':scope > [data-curve-references]');
          if(!group)return null;
          const children=[...plot.children];
          const read=line=>{{
            if(!line)return null;
            const style=getComputedStyle(line);
            const x=value=>(value-mode.originX)/mode.contentWidth;
            const y=value=>1-(value-mode.originY)/mode.contentHeight;
            return {{
              start:[x(+line.getAttribute('x1')),y(+line.getAttribute('y1'))],
              end:[x(+line.getAttribute('x2')),y(+line.getAttribute('y2'))],
              stroke:style.stroke,width:style.strokeWidth,dash:style.strokeDasharray,
              pointer:style.pointerEvents,
            }};
          }};
          return {{
            count:group.children.length,
            belowCurve:children.indexOf(group)<children.indexOf(document.getElementById({json.dumps(spec['line'])})),
            belowHandles:children.indexOf(group)<children.indexOf(document.getElementById({json.dumps(spec['handles'])})),
            diagonal:read(group.querySelector('.curve-reference-diagonal')),
            blackWhite:read(group.querySelector('.curve-reference-black-white')),
            points:{spec['points']}.map(point=>point.slice()),
          }};
        }})()
        """
    )


def _hit(page, box, x, y):
    point = _page_point(box, x, y)
    return page.evaluate(
        f"document.elementFromPoint({point[0]},{point[1]})?.classList.contains('curve-reference')"
    )


def _close(first, second, tolerance=1e-6):
    return all(abs(a - b) < tolerance for a, b in zip(first, second))


# Page coordinates can round to whole pixels, so a dragged point lands
# within a fraction of a pixel of its target.
PIXEL = 0.01


@pytest.mark.parametrize("panel", list(PANELS))
def test_each_curves_panel_draws_both_reference_lines_under_the_curve(browser, panel):
    box = _prepare(browser, panel)
    assert box["width"] > 0 and box["height"] > 0

    lines = _lines(browser, panel)

    assert lines["count"] == 2
    assert lines["belowCurve"] is True
    assert lines["belowHandles"] is True
    diagonal, black_white = lines["diagonal"], lines["blackWhite"]
    assert _close(diagonal["start"], (0, 0)) and _close(diagonal["end"], (1, 1))
    assert diagonal["dash"] == "none"
    assert black_white["dash"] not in ("none", "")
    for line in (diagonal, black_white):
        assert line["stroke"] == "rgb(135, 135, 135)"
        assert line["width"] == "1px"
        assert line["pointer"] == "none"


@pytest.mark.parametrize("panel", list(PANELS))
def test_dashed_line_follows_dragged_black_and_white_points(browser, panel):
    box = _prepare(browser, panel)

    _drag(browser, box, (0, 0), BLACK)
    _drag(browser, box, (1, 1), WHITE)
    lines = _lines(browser, panel)

    black, white = lines["points"][0], lines["points"][-1]
    assert _close(black, BLACK, PIXEL)
    assert _close(white, WHITE, PIXEL)
    # The line through points near (0.2, 0.3) and (0.8, 0.7) meets the plot
    # edges at x = 0 and x = 1.
    slope = (white[1] - black[1]) / (white[0] - black[0])
    assert _close(lines["blackWhite"]["start"], (0, black[1] - black[0] * slope))
    assert _close(lines["blackWhite"]["end"], (1, white[1] + (1 - white[0]) * slope))
    assert _close(lines["diagonal"]["start"], (0, 0)) and _close(lines["diagonal"]["end"], (1, 1))


@pytest.mark.parametrize("panel", list(PANELS))
def test_reference_lines_pass_the_pointer_to_the_curve_tool(browser, panel):
    box = _prepare(browser, panel)
    _drag(browser, box, (0, 0), BLACK)
    _drag(browser, box, (1, 1), WHITE)

    # Away from the curve, each line lets the pointer through to the plot.
    on_diagonal = _hit(browser, box, 0.1, 0.1)
    on_dashed = _hit(browser, box, 0.05, 0.3 - 0.15 * 2 / 3)
    # A press on the diagonal inside the curve's range still adds a point.
    _mouse(browser, "mousePressed", _page_point(box, 0.4, 0.4), 1)
    _mouse(browser, "mouseReleased", _page_point(box, 0.4, 0.4), 0)
    lines = _lines(browser, panel)

    assert on_diagonal is False
    assert on_dashed is False
    assert len(lines["points"]) == 3
    assert _close(lines["points"][1], (0.4, 0.4), PIXEL)


def test_hue_ring_has_no_reference_lines(browser):
    _prepare(browser, "lch")

    result = browser.evaluate(
        """
        (()=>{
          editColorFeature.setLchChannel('hue');
          const group=document.querySelector('#lchCurvePlot > [data-curve-references]');
          const hue=group.children.length;
          editColorFeature.setLchChannel('lightness');
          return {hue,lightness:group.children.length};
        })()
        """
    )

    assert result == {"hue": 0, "lightness": 2}
