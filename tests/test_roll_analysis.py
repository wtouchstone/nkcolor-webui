"""Analyze roll, frame lights and charts, and Auto neutralize (2026-10-29/30).

"Analyze roll" only collects data and detects each frame's light. The user
can override a frame's light from its card. "Auto neutralize" runs only when
clicked and finds the grey scale from the daylight frames, from the saved
data alone.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from browser_harness import CHROME, running_blank_browser
from nkcolor_webui.models import (
    RollAnalysisStatusResponse, RollFrameChartRequest, RollFrameLightRequest,
)
from nkcolor_webui.models.route_registry import ROUTES
from nkcolor_webui.routes.dispatcher import GET_HANDLERS, POST_HANDLERS
from nkcolor_webui.services.roll_analysis_service import FORMAT, STRIDE, RollAnalysisService


REPO = Path(__file__).resolve().parents[2]
STATIC = Path(__file__).resolve().parents[1] / "src/nkcolor_webui/static"
AMSTERDAM = REPO / "images/fuji 400 ecn amsterdam"
needs_chrome = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

RESULT = {
    "green": [0.1, 0.5, 0.9], "red": [0.1, 0.4, 0.6], "blue": [0.1, 0.6, 1.1],
    "share": [0.3, 0.4, 0.3],
    "adjustments": {"red": [0.0, 0.1, 0.3], "green": [0, 0, 0], "blue": [0.0, -0.1, -0.2]},
    "lines": {"red": [0.62, 0.05, 0.02], "blue": [1.25, -0.02, 0.01]},
    "frame_count": 2, "base": [0, 0, 0], "base_frames": [0, 0, 0],
    "bounds": [[-0.1, 3.0], [-0.1, 3.0], [-0.1, 3.0]],
    "curves": {"red": [[0, 0], [0.2, 0.3], [1, 1]], "green": [[0, 0], [1, 1]],
               "blue": [[0, 0], [0.3, 0.25], [1, 0.9]]},
}


def test_routes_are_registered():
    paths = {(boundary.method, boundary.path) for boundary in ROUTES}
    for method, path in (
        ("GET", "/api/precalibration/roll-analysis"),
        ("POST", "/api/precalibration/roll-analysis/collect"),
        ("POST", "/api/precalibration/roll-analysis/neutralize"),
        ("POST", "/api/precalibration/roll-analysis/light"),
        ("POST", "/api/precalibration/roll-analysis/chart"),
        ("GET", "/api/precalibration/roll-analysis/chart-image.jpg"),
    ):
        assert (method, path) in paths
        assert path in (GET_HANDLERS if method == "GET" else POST_HANDLERS)
    assert not any("roll-grey" in path for _method, path in paths)


def test_the_models_check_states_lights_and_results():
    frames = [{"capture_id": "a", "light": "tungsten", "detected": "daylight", "warmth": 0.2,
               "chart": True, "chart_detected": True, "chart_target": {"box": [0.1, 0.1, 0.3, 0.4]}},
              {"capture_id": "b", "light": "daylight", "detected": "daylight", "warmth": -0.1,
               "chart": False, "chart_detected": False, "chart_target": None}]
    value = {"available": True, "state": "idle", "task": "", "image_count": 2, "analyzed": True,
             "frames": frames, "result": RESULT, "message": "Analyzed 2 images: 1 daylight, 1 tungsten.",
             "test_charts": [{"capture_id": "a", "corners": [[0, 0], [1, 0], [1, 1], [0, 1]],
                              "transform": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                              "patches": [{"id": "g", "kind": "grey", "rect": [0, 0, 0.1, 0.1], "density": [1, 1, 1]}]}],
             "chart_greys": 1, "grey_line": {"on": True, "summary": {"lift": 0.12}}, "from_charts": False}
    assert RollAnalysisStatusResponse.from_mapping(value).to_mapping() == value
    for bad in ({"state": "ready"}, {"task": "grey"}, {"result": {**RESULT, "red": "x"}},
                {"frames": [{**frames[0], "light": "flash"}]},
                {"frames": [{**frames[0], "chart": "yes"}]},
                {"frames": [{**frames[0], "chart_target": "box"}]},
                {"test_charts": [{"capture_id": "a", "patches": [{"kind": "cyan"}]}]},
                {"from_charts": "yes"}):
        with pytest.raises((ValueError, TypeError)):
            RollAnalysisStatusResponse.from_mapping({**value, **bad})
    assert RollFrameLightRequest.from_mapping({"capture_id": "a", "light": "daylight"}).light == "daylight"
    with pytest.raises(ValueError):
        RollFrameLightRequest.from_mapping({"capture_id": "a", "light": "flash"})
    assert RollFrameChartRequest.from_mapping({"capture_id": "a", "chart": True}).chart is True
    with pytest.raises(ValueError):
        RollFrameChartRequest.from_mapping({"capture_id": "a", "chart": "true"})


def _frames(tmp_path, count=3):
    paths = []
    for index in range(count):
        path = tmp_path / f"frame{index}.tiff"
        path.write_bytes(b"x" * (index + 1))
        paths.append(path)
    return paths


def _collected(paths, tungsten=(False, False, True), charts=(False, False, False)):
    from nkcolor_webui.services.roll_analysis_service import frame_signature

    frames = [{**frame_signature(path), "reference": [0.1, 0.2, 0.3], "red_shift": 0.0,
               "blue_shift": 0.0, "warmth": 0.2 if warm else -0.1,
               "detected": "tungsten" if warm else "daylight",
               "chart": {"found": chart, "confidence": 1.0 if chart else 0.0, "box": None, "method": "test"}}
              for path, warm, chart in zip(paths, tungsten, charts)]
    samples = [np.full((8, 3), 1000 * (index + 1), np.uint16) for index in range(len(paths))]
    images = [np.full((4, 6, 3), 500 * (index + 1), np.uint16) for index in range(len(paths))]
    return frames, samples, images


def test_the_collection_is_saved_and_the_lights_can_be_overridden(tmp_path):
    cache = tmp_path / "cache"
    paths = _frames(tmp_path)
    service = RollAnalysisService()
    service.bind(cache)
    assert service.status(paths)["message"] == "Not analyzed."
    assert service.status(paths)["analyzed"] is False

    token = service.begin("collect", 3)
    assert service.status(paths)["message"] == "Analysis queued for 3 images."
    assert service.mark_running(token)
    assert service.status(paths)["message"] == "Analyzing 3 images."
    assert service.commit_collection(token, *_collected(paths))
    status = service.status(paths)
    assert status["analyzed"] is True and status["state"] == "idle"
    assert status["message"] == "Analyzed 3 images: 2 daylight, 1 tungsten."
    assert [f["light"] for f in status["frames"]] == ["daylight", "daylight", "tungsten"]
    assert [f["chart"] for f in status["frames"]] == [False, False, False]
    assert json.loads((cache / "roll-analysis.json").read_text())["format"] == FORMAT

    # The user overrides frame 0; the override survives a reload and a new
    # collection, and choosing the detected light again removes it.
    assert service.set_light(paths[0], "tungsten") is True
    again = RollAnalysisService()
    again.bind(cache)
    assert [f["light"] for f in again.status(paths)["frames"]] == ["tungsten", "daylight", "tungsten"]
    assert again.status(paths)["message"] == "Analyzed 3 images: 1 daylight, 2 tungsten."
    token = again.begin("collect", 3)
    again.commit_collection(token, *_collected(paths))
    assert again.status(paths)["frames"][0]["light"] == "tungsten"
    assert again.set_light(paths[0], "daylight") is True
    assert json.loads((cache / "roll-analysis.json").read_text())["overrides"] == {}

    # Only a detected chart can be switched (user direction, 2026-10-30).
    with pytest.raises(ValueError, match="no color chart was detected"):
        again.set_chart(paths[2], True)
    with pytest.raises(ValueError):
        again.set_chart(paths[0], "yes")
    assert again.chart_frames(paths) == []

    # Auto neutralize reads the daylight frames from the saved data only.
    daylight = again.daylight_frames(paths)
    assert [str(path) for path, _reference, _rows in daylight] == [str(paths[0]), str(paths[1])]
    assert daylight[1][2].tolist() == [[2000] * 3] * 8
    assert daylight[0][1].tolist() == [0.1, 0.2, 0.3]


def test_a_changed_roll_needs_a_new_analysis(tmp_path):
    paths = _frames(tmp_path)
    service = RollAnalysisService()
    service.bind(tmp_path / "cache")
    service.commit_collection(service.begin("collect", 3), *_collected(paths))
    service.commit_neutralize(service.begin("neutralize", 2), RESULT)
    assert service.status(paths)["result"] == RESULT

    os.utime(paths[1], ns=(1, 1))
    status = service.status(paths)
    assert status["analyzed"] is False
    assert status["result"] is None
    assert status["message"] == "The roll changed since the analysis. Analyze it again."
    assert [f["path"] for f in status["frames"]] == [str(paths[0]), str(paths[2])]
    with pytest.raises(RuntimeError):
        service.daylight_frames(paths)
    # A new frame on the roll also needs a new analysis.
    extra = tmp_path / "frame9.tiff"
    extra.write_bytes(b"new")
    service.commit_collection(service.begin("collect", 3), *_collected(paths))
    assert service.status(paths + [extra])["analyzed"] is False


def test_a_detected_chart_switches_off_and_an_older_analysis_reads_as_not_analyzed(tmp_path):
    paths = _frames(tmp_path)
    cache = tmp_path / "cache"
    service = RollAnalysisService()
    service.bind(cache)
    service.commit_collection(
        service.begin("collect", 3), *_collected(paths, tungsten=(True, False, False), charts=(True, False, False))
    )
    # A chart frame keeps its light (user direction, 2026-10-30).
    frame = service.status(paths)["frames"][0]
    assert (frame["chart"], frame["chart_detected"], frame["light"]) == (True, True, "tungsten")
    # The targets go to the browser so the user sees what the chart gave.
    assert frame["chart_target"]["method"] == "test"
    assert service.status(paths)["frames"][1]["chart_target"] is None
    assert service.status(paths)["message"] == "Analyzed 3 images: 2 daylight, 1 tungsten."
    charts = service.chart_frames(paths)
    assert [str(path) for path, _image, _detection in charts] == [str(paths[0])]
    assert charts[0][1].shape == (4, 6, 3) and charts[0][1][0, 0].tolist() == [500] * 3
    assert service.set_chart(paths[0], False) is True
    assert service.set_chart(paths[0], False) is False
    frame = service.status(paths)["frames"][0]
    assert (frame["chart"], frame["chart_detected"]) == (False, True)
    assert service.status(paths)["message"] == "Analyzed 3 images: 2 daylight, 1 tungsten."
    assert service.chart_frames(paths) == []
    # The chart override survives a new collection of the same roll.
    service.commit_collection(service.begin("collect", 3), *_collected(paths, charts=(True, False, False)))
    assert service.status(paths)["frames"][0]["chart"] is False

    saved = json.loads((cache / "roll-analysis.json").read_text())
    (cache / "roll-analysis.json").write_text(json.dumps({**saved, "format": "nkcolor-roll-analysis-v1"}))
    older = RollAnalysisService()
    older.bind(cache)
    assert older.status(paths)["message"] == "Not analyzed."


def test_the_chart_picture_covers_the_chart_image_area():
    """Chart-image pixel (x, y) covers the picture block at (x * block, y * block)."""
    from nkcolor import roll_chart
    from nkcolor.nikon import roll_negative

    class Editor:
        def render_post_cms(self, settings, quality):
            assert quality == "display" and settings.cms is False and settings.light == "sunlight"
            image = np.zeros((657, 993, 3), np.uint16)
            image[..., 1] = 257 * 200
            return image, {}

    picture = RollAnalysisService.chart_picture(
        Path("frame.tiff"), open_editor=lambda path: Editor(), precalibration={"light": "sunlight"}
    )
    shape = roll_negative.picture(np.zeros((657, 993, 3))).shape
    block = roll_chart.chart_block(shape)
    assert picture.dtype == np.uint8 and picture[0, 0].tolist() == [0, 200, 0]
    assert picture.shape[:2] == (shape[0] // block * block, shape[1] // block * block)
    assert roll_chart.chart_image(roll_negative.picture(np.zeros((657, 993, 3), np.uint16))).shape[:2] == (
        picture.shape[0] // block, picture.shape[1] // block)


def test_a_roll_with_no_daylight_frames_cannot_be_neutralized(tmp_path):
    paths = _frames(tmp_path)
    service = RollAnalysisService()
    service.bind(tmp_path / "cache")
    service.commit_collection(service.begin("collect", 3), *_collected(paths, (True, True, True)))
    with pytest.raises(ValueError, match="No daylight images"):
        service.daylight_frames(paths)
    with pytest.raises(ValueError):
        service.set_light(paths[0], "flash")


def _open_editor(cache):
    from nkcolor.nikon.edit import NikonEditSession

    return lambda path: NikonEditSession(Path(path), cache_root=cache)


@pytest.mark.skipif(not AMSTERDAM.exists(), reason="the Amsterdam roll is not present")
def test_the_amsterdam_daylight_curves_add_less_blue_to_the_shadows(tmp_path):
    """User report 2026-10-29: outdoor shadows leaned purple-blue. The tungsten
    interiors set the curve and it added blue to the daylight frames. The
    collection finds the tungsten frames, and the curves from the daylight
    frames add much less blue at the shadow and lower mid-tone densities."""
    paths = sorted(AMSTERDAM.glob("*.tiff"))
    open_editor = _open_editor(tmp_path / "editors")
    service = RollAnalysisService()
    service.bind(tmp_path / "cache")
    service.commit_collection(
        service.begin("collect", len(paths)),
        *RollAnalysisService.collect(paths, open_editor=open_editor),
    )
    status = service.status(paths)
    tungsten = sorted(Path(f["path"]).stem[-5:-1] for f in status["frames"] if f["light"] == "tungsten")
    assert tungsten == ["1008", "1009", "1010", "1011", "1012", "1015", "1017", "1020", "1021"]
    with np.load(tmp_path / "cache/roll-analysis.npz") as saved:
        assert max(saved["chart0"].shape[:2]) <= 384 and saved["chart0"].shape[2] == 3
    # No frame of this roll shows a chart.
    assert not any(f["chart_detected"] for f in status["frames"])
    # Pixel samples about 16 MB, chart images about 7 MB.
    assert (tmp_path / "cache/roll-analysis.npz").stat().st_size < 25e6

    bounds = [[-0.015, 1.968]] * 3
    shared = {"light": "tungsten"}
    daylight = RollAnalysisService.neutralize(
        service.daylight_frames(paths), bounds, open_editor=open_editor, precalibration=shared
    )
    for path in paths:
        service.set_light(path, "daylight")
    every = RollAnalysisService.neutralize(
        service.daylight_frames(paths), bounds, open_editor=open_editor, precalibration=shared
    )

    def blue_offset(result):
        green = np.asarray(result["green"])
        take = (green > 0.35) & (green < 0.56)
        return float(np.mean(np.asarray(result["blue"])[take] - green[take]))

    assert daylight["frame_count"] == 11 and every["frame_count"] == 20
    # A smaller blue density on the grey scale means more blue is added.
    assert blue_offset(daylight) - blue_offset(every) > 0.05


@pytest.fixture(scope="module")
def page():
    with running_blank_browser(profile_prefix="nkcolor-roll-analysis-") as browser_page:
        for name in ("glyphs.js", "frame-card.js", "features/roll-analysis.js"):
            browser_page.evaluate(f"(0, eval)({json.dumps((STATIC / name).read_text())})")
        yield browser_page


@needs_chrome
def test_analyze_only_collects_and_auto_neutralize_applies_the_curves_once(page):
    result = page.evaluate(
        "(async()=>{"
        "const make=(tag)=>document.createElement(tag);"
        "const analyze=make('button'),neutralize=make('button'),host=make('span'),status=make('p'),"
        "lines=make('p'),chart=document.createElementNS('http://www.w3.org/2000/svg','svg');"
        "host.append(neutralize);document.body.append(analyze,host,status,chart,lines);"
        "let saved={available:true,state:'idle',task:'',image_count:2,analyzed:false,frames:[],result:null,message:'Not analyzed.'};"
        "const scheduled=[],applied=[],calls=[];let framesChanged=0;"
        "const feature=new NkcolorRollAnalysisFeature.RollAnalysisFeature({"
        "elements:{analyze,neutralize,neutralizeHost:host,status,chart,lines},"
        "services:{requestStatus:async()=>saved,"
        "requestCollect:async()=>{calls.push('collect');return {...saved,state:'queued',task:'collect',message:'Analysis queued for 2 images.'}},"
        "requestNeutralize:async()=>{calls.push('neutralize');return {...saved,state:'queued',task:'neutralize',message:'Finding the grey scale from 1 daylight images.'}},"
        "requestLight:async(id,light)=>{calls.push(`light:${id}:${light}`);"
        "saved={...saved,frames:saved.frames.map(f=>f.capture_id===id?{...f,light}:f)};return saved},"
        "requestChart:async(id,chart)=>{calls.push(`chart:${id}:${chart}`);"
        "saved={...saved,frames:saved.frames.map(f=>f.capture_id===id?{...f,chart}:f)};return saved},"
        "applyCurves:curves=>applied.push(curves),onFramesChanged:()=>framesChanged++,"
        "schedule:callback=>{scheduled.push(callback);return scheduled.length},cancel:()=>{}}});"
        "await feature.refresh();"
        "const before={analyze:analyze.disabled,neutralize:neutralize.disabled,label:neutralize.textContent,host:host.title,light:feature.frameLight('a')};"
        "analyze.click();await new Promise(r=>setTimeout(r,0));"
        "const busy={analyze:analyze.disabled,label:analyze.textContent,neutralize:neutralize.disabled};"
        "saved={...saved,analyzed:true,message:'Analyzed 2 images: 1 daylight, 1 tungsten.',"
        "frames:[{capture_id:'a',light:'daylight',detected:'daylight',warmth:-0.1,chart:false,chart_detected:false},"
        "{capture_id:'b',light:'tungsten',detected:'tungsten',warmth:0.2,chart:true,chart_detected:true}]};"
        "await scheduled.pop()();"
        "const collected={applied:applied.length,neutralize:neutralize.disabled,host:host.title,button:neutralize.title,"
        "status:status.textContent,a:feature.frameLight('a'),b:feature.frameLight('b'),changed:framesChanged};"
        "const chartBefore=feature.frameChart('b'),noChart=feature.frameChart('a');"
        "await feature.toggleFrameLight('b');await feature.toggleFrameChart('b');const refused=await feature.toggleFrameChart('a');"
        "const toggled={b:feature.frameLight('b'),chart:feature.frameChart('b'),chartBefore,noChart,refused,changed:framesChanged};"
        "neutralize.click();await new Promise(r=>setTimeout(r,0));"
        "const neutralizing={label:neutralize.textContent,analyze:analyze.disabled};"
        f"saved={{...saved,result:{json.dumps(RESULT)}}};"
        "await scheduled.pop()();"
        "const done={applied:applied.length,curves:applied[0],lines:chart.querySelectorAll('polyline').length,label:neutralize.textContent};"
        "await feature.refresh();"
        "const reloaded=applied.length;"
        "feature.dispose();[analyze,host,status,chart,lines].forEach(n=>n.remove());"
        "return {before,busy,collected,toggled,neutralizing,done,reloaded,calls};})()"
    )

    copy = page.evaluate("NkcolorRollAnalysisFeature.COPY")
    assert result["before"] == {"analyze": False, "neutralize": True, "label": "Auto neutralize",
                                "host": copy["needsAnalysis"], "light": None}
    assert result["busy"] == {"analyze": True, "label": "Analyzing…", "neutralize": True}
    # Collecting does not change the curves.
    assert result["collected"]["applied"] == 0
    assert result["collected"]["neutralize"] is False
    assert result["collected"]["host"] == result["collected"]["button"] == copy["neutralizeHelp"]
    assert result["collected"]["a"]["glyph"] == "daylight" and result["collected"]["a"]["marked"] is False
    assert result["collected"]["b"]["glyph"] == "tungstenLight"
    assert result["collected"]["changed"] == 1
    assert result["toggled"]["b"]["glyph"] == "daylight" and result["toggled"]["b"]["marked"] is True
    assert result["toggled"]["b"]["title"] == "Marked as daylight. Click to mark as tungsten."
    # No chart icon without a detected chart; a detected one switches off.
    assert result["toggled"]["noChart"] is None and result["toggled"]["refused"] is False
    assert result["toggled"]["chartBefore"] == {"chart": True, "glyph": "colorChart", "marked": False,
                                                "title": "Color chart detected: enabled"}
    assert result["toggled"]["chart"] == {"chart": False, "glyph": "colorChart", "marked": False,
                                          "title": "Color chart detected: disabled"}
    assert result["neutralizing"] == {"label": "Neutralizing…", "analyze": True}
    assert result["done"]["applied"] == 1 and result["done"]["curves"] == RESULT["curves"]
    assert result["done"]["lines"] == 3 and result["done"]["label"] == "Auto neutralize"
    # A result read again with the roll does not change the curves.
    assert result["reloaded"] == 1
    assert result["calls"] == ["collect", "light:b:daylight", "chart:b:false", "neutralize"]


@needs_chrome
def test_the_frame_card_shows_the_light_as_a_toggle(page):
    result = page.evaluate(
        "(()=>{"
        "const actions=[];"
        "const adapter=NkcolorFrameCard.createPrecalModeAdapter({action:(name,item)=>actions.push([name,item.key])});"
        "const light=NkcolorRollAnalysisFeature.lightBadge({light:'tungsten',detected:'tungsten'});"
        "const chart=NkcolorRollAnalysisFeature.chartBadge({chart:true,chartDetected:true});"
        "const card=new NkcolorFrameCard.FrameCard(adapter,{key:'k',caption:'Frame 1',light,chart,interactive:true});"
        "document.body.append(card.element);"
        "const button=card.element.querySelector('[data-frame-action=toggle-light]');"
        "const shown={hidden:button.hidden,glyph:button.dataset.glyph,light:button.dataset.light,title:button.title,"
        "svg:Boolean(button.querySelector('svg')),hasLight:card.element.classList.contains('has-light')};"
        "const chartButton=card.element.querySelector('[data-frame-action=toggle-chart]');"
        "Object.assign(shown,{chartGlyph:chartButton.dataset.glyph,chart:chartButton.dataset.chart,chartTitle:chartButton.title,"
        "order:[...card.element.querySelector('.frame-badges').children].map(b=>b.dataset.frameAction)});"
        "button.click();chartButton.click();"
        "card.update({key:'k',caption:'Frame 1',interactive:true});"
        "const hidden={hidden:button.hidden,chart:chartButton.hidden,badges:card.element.querySelector('.frame-badges').hidden,"
        "hasLight:card.element.classList.contains('has-light')};"
        "card.dispose();return {shown,hidden,actions};})()"
    )

    assert result["shown"] == {"hidden": False, "glyph": "tungstenLight", "light": "tungsten",
                               "title": "Detected tungsten light. Click to mark as daylight.",
                               "svg": True, "hasLight": True, "chartGlyph": "colorChart", "chart": "true",
                               "chartTitle": "Color chart detected: enabled",
                               "order": ["toggle-chart", "toggle-light"]}
    # Each click goes to the list as an action, not to the card's activate.
    assert result["actions"] == [["toggle-light", "k"], ["toggle-chart", "k"]]
    assert result["hidden"] == {"hidden": True, "chart": True, "badges": True, "hasLight": False}


CHARTS = REPO / "images/250d test charts xa"


@pytest.mark.skipif(not CHARTS.exists(), reason="the chart roll is not present")
def test_the_chart_roll_gives_a_grey_scale_and_primaries_on_every_frame(tmp_path):
    """User direction 2026-10-30: find the grey scale and the RGB primaries."""
    paths = sorted(CHARTS.glob("*.tiff"))
    service = RollAnalysisService()
    service.bind(tmp_path / "cache")
    service.commit_collection(
        service.begin("collect", len(paths)),
        *RollAnalysisService.collect(paths, open_editor=_open_editor(tmp_path / "editors")),
    )
    status = service.status(paths)
    assert [f["chart_detected"] for f in status["frames"]] == [True] * 5
    for frame in status["frames"]:
        target = frame["chart_target"]
        greens = [patch["density"][1] for patch in target["grey"]]
        assert len(greens) == 6 and greens == sorted(greens, reverse=True)
        assert set(target["primaries"]) == {"red", "green", "blue"}
        # All five frames are lit by the sun.
        assert frame["light"] == "daylight"


@needs_chrome
def test_the_chart_targets_are_drawn_over_the_chart(page):
    result = page.evaluate(
        "(()=>{"
        "const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');document.body.append(svg);"
        "const patch=(x,y)=>({center:[x,y],density:[1,1,1]});"
        "const target={image_size:[300,200],box:[0.3,0.1,0.5,0.5],axes:[[10,0],[0,10]],sample_radius:0.22,"
        "grey:[0,1,2,3,4,5].map(j=>patch(100,30+10*j)),"
        "primaries:{blue:patch(110,30),green:patch(110,40),red:patch(110,50)}};"
        "const drawn=NkcolorRollAnalysisFeature.drawChartTarget(svg,target,'/chart.jpg?id=a');"
        "const value={drawn,viewBox:svg.getAttribute('viewBox'),href:svg.querySelector('image').getAttribute('href'),"
        "classes:[...svg.querySelectorAll('polygon')].map(p=>p.getAttribute('class')),"
        "red:svg.querySelector('.chart-target-red').getAttribute('points'),"
        "none:NkcolorRollAnalysisFeature.drawChartTarget(svg,null,'x'),left:svg.children.length};"
        "svg.remove();return value;})()"
    )

    assert result["drawn"] is True and result["href"] == "/chart.jpg?id=a"
    assert result["viewBox"] == "84.00 14.00 72.00 92.00"
    assert result["classes"] == ["chart-target chart-target-grey"] * 6 + [
        "chart-target chart-target-red", "chart-target chart-target-green", "chart-target chart-target-blue"]
    # The outline is the sampled square, not the whole patch.
    assert result["red"] == "107.80,47.80 112.20,47.80 112.20,52.20 107.80,52.20"
    assert result["none"] is False and result["left"] == 0


@needs_chrome
def test_the_test_chart_correction_switch_shows_and_switches_the_grey_line(page):
    result = page.evaluate(
        "(async()=>{"
        "const make=(tag)=>document.createElement(tag);"
        "const analyze=make('button'),neutralize=make('button'),host=make('span'),status=make('p'),greyLine=make('button'),"
        "lines=make('p'),chart=document.createElementNS('http://www.w3.org/2000/svg','svg');"
        "host.append(neutralize);document.body.append(analyze,host,greyLine,status,chart,lines);"
        "let saved={available:true,state:'idle',task:'',image_count:2,analyzed:false,frames:[],result:null,message:'',chart_greys:6,grey_line:null};"
        "const calls=[];let changed=0;"
        "const feature=new NkcolorRollAnalysisFeature.RollAnalysisFeature({"
        "elements:{analyze,neutralize,neutralizeHost:host,status,chart,lines,greyLine},"
        "services:{requestStatus:async()=>saved,requestCollect:async()=>saved,requestNeutralize:async()=>saved,"
        "requestLight:async()=>saved,requestChart:async()=>saved,applyCurves:()=>{},"
        "requestGreyLine:async on=>{calls.push(on);saved={...saved,grey_line:{...saved.grey_line,on}};return saved},"
        "onRollConversionChanged:()=>changed++}});"
        "await feature.refresh();"
        "const none={hidden:greyLine.classList.contains('hidden'),on:feature.greyLineOn(),changed,"
        "neutralize:neutralize.disabled,help:host.title};"
        "saved={...saved,grey_line:{on:true,summary:{lift:0.12}}};await feature.refresh();"
        "const shown={hidden:greyLine.classList.contains('hidden'),pressed:greyLine.getAttribute('aria-pressed'),"
        "label:greyLine.textContent,title:greyLine.title,on:feature.greyLineOn(),changed};"
        "greyLine.click();await new Promise(r=>setTimeout(r,0));"
        "const off={pressed:greyLine.getAttribute('aria-pressed'),on:feature.greyLineOn(),changed};"
        "feature.dispose();[analyze,host,greyLine,status,chart,lines].forEach(n=>n.remove());"
        "return {none,shown,off,calls};})()"
    )

    copy = page.evaluate("NkcolorRollAnalysisFeature.COPY")
    # With test charts Auto neutralize still needs the analysis: it supplies the shadows
    assert result["none"] == {"hidden": True, "on": False, "changed": 0,
                              "neutralize": True, "help": copy["needsAnalysis"]}
    assert result["shown"] == {"hidden": False, "pressed": "true", "label": copy["greyLine"],
                               "title": copy["greyLineHelp"], "on": True, "changed": 1}
    assert result["off"] == {"pressed": "false", "on": False, "changed": 2}
    assert result["calls"] == [False]
