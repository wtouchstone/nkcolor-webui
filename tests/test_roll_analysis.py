"""Analyze roll, frame lights, and Auto neutralize (2026-10-29/30).

"Analyze roll" only collects data and detects each frame's light. The user
can override a frame's light from its card. "Auto neutralize" runs only when
clicked and finds the grey scale from the daylight frames, from the saved
data alone. The automatic chart detection is removed (user direction,
2026-11-03); its routes, card badge and saved chart images are gone.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from browser_harness import CHROME, running_blank_browser
from nkcolor_webui.models import (
    RollAnalysisStatusResponse, RollFrameLightRequest,
)
from nkcolor_webui.models.route_registry import ROUTES
from nkcolor_webui.routes.dispatcher import GET_HANDLERS, POST_HANDLERS
from nkcolor_webui.services.roll_analysis_service import FORMAT, STRIDE, RollAnalysisService


REPO = Path(__file__).resolve().parents[2]
STATIC = Path(__file__).resolve().parents[1] / "src/nkcolor_webui/static"
AMSTERDAM = REPO / "images/nikon-capture/ls50/fuji 400 ecn amsterdam"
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
    # Which stretch of each curve each input decided (2026-11-18)
    "sources": {"red": [{"source": "roll", "range": [0.05, 0.2]}, {"source": "charts", "range": [0.2, 0.4]}],
                "green": [{"source": "charts", "range": [0.1, 0.3]}],
                "blue": [{"source": "charts", "range": [0.2, 0.45]}]},
}


def test_routes_are_registered():
    paths = {(boundary.method, boundary.path) for boundary in ROUTES}
    for method, path in (
        ("GET", "/api/precalibration/roll-analysis"),
        ("POST", "/api/precalibration/roll-analysis/collect"),
        ("POST", "/api/precalibration/roll-analysis/neutralize"),
        ("POST", "/api/precalibration/roll-analysis/light"),
    ):
        assert (method, path) in paths
        assert path in (GET_HANDLERS if method == "GET" else POST_HANDLERS)
    assert not any("roll-grey" in path for _method, path in paths)
    # The chart detection routes are gone (user direction, 2026-11-03)
    for path in ("/api/precalibration/roll-analysis/chart", "/api/precalibration/roll-analysis/chart-image.jpg"):
        assert path not in {route for _method, route in paths}
        assert path not in GET_HANDLERS and path not in POST_HANDLERS


def test_the_models_check_states_lights_and_results():
    frames = [{"capture_id": "a", "light": "tungsten", "detected": "daylight", "warmth": 0.2},
              {"capture_id": "b", "light": "daylight", "detected": "daylight", "warmth": -0.1}]
    value = {"available": True, "state": "idle", "task": "", "image_count": 2, "analyzed": True,
             "frames": frames, "result": RESULT, "message": "Analyzed 2 images: 1 daylight, 1 tungsten.",
             "test_charts": [{"capture_id": "a", "corners": [[0, 0], [1, 0], [1, 1], [0, 1]],
                              "transform": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                              "patches": [{"id": "g", "kind": "grey", "rect": [0, 0, 0.1, 0.1], "density": [1, 1, 1]}]}],
             "chart_greys": 1, "grey_picks": 2, "from_charts": False}
    assert RollAnalysisStatusResponse.from_mapping(value).to_mapping() == value
    for bad in ({"state": "ready"}, {"task": "grey"}, {"result": {**RESULT, "red": "x"}},
                {"frames": [{**frames[0], "light": "moonlight"}]},
                {"test_charts": [{"capture_id": "a", "patches": [{"kind": "cyan"}]}]},
                {"from_charts": "yes"}):
        with pytest.raises((ValueError, TypeError)):
            RollAnalysisStatusResponse.from_mapping({**value, **bad})
    # Five lights on each frame (user direction, 2026-11-18)
    for light in ("daylight", "tungsten", "flash", "overcast", "exclude"):
        assert RollFrameLightRequest.from_mapping({"capture_id": "a", "light": light}).light == light
        assert RollAnalysisStatusResponse.from_mapping(
            {**value, "frames": [{**frames[0], "light": light}]}).frames[0]["light"] == light
    with pytest.raises(ValueError):
        RollFrameLightRequest.from_mapping({"capture_id": "a", "light": "moonlight"})


def _frames(tmp_path, count=3):
    paths = []
    for index in range(count):
        path = tmp_path / f"frame{index}.tiff"
        path.write_bytes(b"x" * (index + 1))
        paths.append(path)
    return paths


def _collected(paths, tungsten=(False, False, True)):
    from nkcolor_webui.services.roll_analysis_service import frame_signature

    frames = [{**frame_signature(path), "reference": [0.1, 0.2, 0.3], "red_shift": 0.0,
               "blue_shift": 0.0, "warmth": 0.2 if warm else -0.1,
               "detected": "tungsten" if warm else "daylight"}
              for path, warm in zip(paths, tungsten)]
    samples = [np.full((8, 3), 1000 * (index + 1), np.uint16) for index in range(len(paths))]
    return frames, samples


def test_the_collection_is_saved_and_the_lights_can_be_set(tmp_path):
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
    # The detection does not set a light: every frame is daylight until the
    # user marks it (user direction, 2026-11-27)
    assert status["message"] == "Analyzed 3 images: 3 daylight, 0 tungsten."
    assert [f["light"] for f in status["frames"]] == ["daylight", "daylight", "daylight"]
    assert all("chart" not in f for f in status["frames"])
    assert json.loads((cache / "roll-analysis.json").read_text())["format"] == FORMAT

    # The user marks frame 0; the mark survives a reload and a new
    # collection, and daylight again removes it.
    assert service.set_light(paths[0], "tungsten") is True
    again = RollAnalysisService()
    again.bind(cache)
    assert [f["light"] for f in again.status(paths)["frames"]] == ["tungsten", "daylight", "daylight"]
    assert again.status(paths)["message"] == "Analyzed 3 images: 2 daylight, 1 tungsten."
    token = again.begin("collect", 3)
    again.commit_collection(token, *_collected(paths))
    assert again.status(paths)["frames"][0]["light"] == "tungsten"
    assert again.set_light(paths[0], "daylight") is True
    assert json.loads((cache / "frame-lights.json").read_text())["lights"] == {}

    # Flash, overcast and exclude (user direction, 2026-11-18). An excluded
    # frame is counted on its own and kept out of the frame lists.
    assert again.set_light(paths[1], "flash") and again.set_light(paths[2], "exclude")
    assert again.status(paths)["message"] == "Analyzed 3 images: 1 daylight, 0 tungsten, 1 flash, 1 excluded."
    assert again.without_excluded(paths) == [paths[0], paths[1]]
    assert [str(p) for p, _r, _s in again.frames_with_light(paths, ("daylight", "flash"))] == [
        str(paths[0]), str(paths[1])]
    with pytest.raises(ValueError):
        again.set_light(paths[0], "moonlight")
    assert again.set_light(paths[1], "daylight") and again.set_light(paths[2], "tungsten")

    # Auto neutralize reads the daylight frames from the saved data only.
    daylight = again.daylight_frames(paths)
    assert [str(path) for path, _reference, _rows in daylight] == [str(paths[0]), str(paths[1])]
    assert daylight[1][2].tolist() == [[2000] * 3] * 8
    assert daylight[0][1].tolist() == [0.1, 0.2, 0.3]


def test_every_frame_has_a_light_without_an_analysis(tmp_path):
    """User direction, 2026-11-27: "auto-populate daylight into all the
    films without the need for a roll analysis"."""
    cache = tmp_path / "cache"
    paths = _frames(tmp_path)
    service = RollAnalysisService()
    service.bind(cache)
    assert [service.frame_light(path) for path in paths] == ["daylight"] * 3
    frames = service.status(paths)["frames"]
    assert [f["path"] for f in frames] == [str(p) for p in paths]
    assert {f["light"] for f in frames} == {"daylight"} and {f["detected"] for f in frames} == {"daylight"}
    assert service.set_light(paths[1], "tungsten") is True
    assert service.set_light(paths[1], "tungsten") is False
    assert not (cache / "roll-analysis.json").exists()
    again = RollAnalysisService()
    again.bind(cache)
    assert [again.frame_light(path) for path in paths] == ["daylight", "tungsten", "daylight"]
    assert again.status(paths)["message"] == "Not analyzed."


def test_a_roll_saved_with_lights_in_its_analysis_keeps_them(tmp_path):
    """A roll saved before 2026-11-27 kept each light in the analysis: the
    detected light or the user's mark. Each frame keeps that light."""
    cache = tmp_path / "cache"
    paths = _frames(tmp_path)
    frames, samples = _collected(paths)
    cache.mkdir()
    (cache / "roll-analysis.json").write_text(json.dumps({
        "format": FORMAT, "stride": 4, "frames": frames, "neutralize": None, "slope_factors": None,
        "overrides": {str(paths[0]): "overcast", str(paths[1]): "daylight"},
    }))
    service = RollAnalysisService()
    service.bind(cache)
    assert [service.frame_light(path) for path in paths] == ["overcast", "daylight", "tungsten"]
    assert json.loads((cache / "frame-lights.json").read_text())["lights"] == {
        str(paths[0]): "overcast", str(paths[2]): "tungsten"}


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
    # Every frame of the roll has its light, analyzed or not (2026-11-27)
    assert [f["path"] for f in status["frames"]] == [str(p) for p in paths]
    with pytest.raises(RuntimeError):
        service.daylight_frames(paths)
    # A new frame on the roll also needs a new analysis.
    extra = tmp_path / "frame9.tiff"
    extra.write_bytes(b"new")
    service.commit_collection(service.begin("collect", 3), *_collected(paths))
    assert service.status(paths + [extra])["analyzed"] is False


def test_a_v3_analysis_still_reads_and_an_older_one_reads_as_not_analyzed(tmp_path):
    """v3 frames carry a chart detection; it is ignored (user direction,
    2026-11-03: the automatic chart detection is removed)."""
    paths = _frames(tmp_path)
    cache = tmp_path / "cache"
    service = RollAnalysisService()
    service.bind(cache)
    service.commit_collection(service.begin("collect", 3), *_collected(paths))
    saved = json.loads((cache / "roll-analysis.json").read_text())
    with np.load(cache / "roll-analysis.npz") as arrays:
        assert sorted(arrays.files) == ["frame0", "frame1", "frame2"]
    v3 = {**saved, "format": "nkcolor-roll-analysis-v3", "chart_overrides": {str(paths[0]): False},
          "frames": [{**frame, "chart": {"found": True, "box": [0, 0, 1, 1]}} for frame in saved["frames"]]}
    (cache / "roll-analysis.json").write_text(json.dumps(v3))
    older = RollAnalysisService()
    older.bind(cache)
    status = older.status(paths)
    assert status["analyzed"] is True
    assert status["message"] == "Analyzed 3 images: 2 daylight, 1 tungsten."
    assert all("chart" not in frame for frame in status["frames"])
    (cache / "roll-analysis.json").write_text(json.dumps({**saved, "format": "nkcolor-roll-analysis-v1"}))
    oldest = RollAnalysisService()
    oldest.bind(cache)
    assert oldest.status(paths)["message"] == "Not analyzed."


def test_a_roll_with_no_daylight_frames_cannot_be_neutralized(tmp_path):
    paths = _frames(tmp_path)
    service = RollAnalysisService()
    service.bind(tmp_path / "cache")
    service.commit_collection(service.begin("collect", 3), *_collected(paths, (True, True, True)))
    # The detection does not set the lights (2026-11-27): the user marks them
    for path in paths:
        service.set_light(path, "tungsten")
    with pytest.raises(ValueError, match="No daylight images"):
        service.daylight_frames(paths)
    with pytest.raises(ValueError):
        service.set_light(paths[0], "moonlight")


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
    # Collection no longer runs automatic light detection; every frame defaults
    # to daylight, and this test marks the known tungsten frames by hand.
    saved = json.loads((tmp_path / "cache/roll-analysis.json").read_text())
    assert {f["detected"] for f in saved["frames"]} == {"daylight"}
    tungsten_ids = {"1008", "1009", "1010", "1011", "1012", "1015", "1017", "1020", "1021"}
    for frame in saved["frames"]:
        light = "tungsten" if Path(frame["path"]).stem[-5:-1] in tungsten_ids else "daylight"
        service.set_light(Path(frame["path"]), light)
    # Pixel samples only, about 16 MB
    assert (tmp_path / "cache/roll-analysis.npz").stat().st_size < 18e6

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
    # 2026-11-07: the curves aim a grey at Nikon's grey line, not equal densities
    from nkcolor import roll_grey
    from nkcolor.nikon import assets as nikon_assets, builder, grey_line

    scale = roll_grey.GreyScale(
        green=tuple(daylight["green"]), red=tuple(daylight["red"]), blue=tuple(daylight["blue"]),
        share=tuple(daylight["share"]), frame_count=11, base=(0, 0, 0), base_frames=(0, 0, 0),
    )
    low, high = np.asarray(bounds)[:, 0], np.asarray(bounds)[:, 1]
    master, templates = builder.load_characteristic_resource(nikon_assets.ASSETS / "md3-resource-0x100CE578.bin")
    expected = roll_grey.neutralizing_curves(
        scale, low, high,
        target=lambda g: grey_line.line_above_base(master, templates, daylight["line_base"], g),
        clip=False,
    )
    # Saved in density, with outputs past the measured top kept (2026-11-23)
    from nkcolor import density_curves as dc
    saved = dc.density_curves(expected, np.asarray(bounds))
    for name in ("red", "green", "blue"):
        assert np.allclose(daylight["density_curves"][name], saved[name], atol=1e-6)
    assert daylight["bounds"] == dc.room_for_curves(np.asarray(bounds), saved).tolist()
    assert daylight["curves"] != roll_grey.neutralizing_curves(scale, low, high)
    # A smaller blue density on the grey scale means more blue is added.
    assert blue_offset(daylight) - blue_offset(every) > 0.05


@pytest.fixture(scope="module")
def page():
    with running_blank_browser(profile_prefix="nkcolor-roll-analysis-") as browser_page:
        for name in ("glyphs.js", "frame-card.js", "features/roll-analysis.js"):
            browser_page.evaluate(f"(0, eval)({json.dumps((STATIC / name).read_text())})")
        yield browser_page


SETUP = "\nconst make=(tag)=>document.createElement(tag);\nconst box=(checked)=>{const b=make('input');b.type='checkbox';b.checked=checked;return b};\nconst inputs={daylight:{box:box(true),label:make('span'),host:make('label')},tungsten:{box:box(false),label:make('span'),host:make('label')},flash:{box:box(true),label:make('span'),host:make('label')},overcast:{box:box(true),label:make('span'),host:make('label')},charts:{box:box(true),label:make('span'),host:make('label')}};\nconst neutralize=make('button'),host=make('span'),status=make('p'),lines=make('p'),identify=make('button'),greyLine=make('button'),chart=document.createElementNS('http://www.w3.org/2000/svg','svg');\nhost.append(neutralize);document.body.append(host,status,chart,lines);\nconst store=new Map();const storage={getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,v)};\nconst look=()=>({button:neutralize.textContent,disabled:neutralize.disabled,help:host.title,\n  labels:Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.label.textContent])),\n  usable:Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,!v.box.disabled])),\n  checked:Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.box.checked])),\n  why:Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.host.title]))});\n"


@needs_chrome
def test_the_inputs_pick_what_neutralize_uses_and_the_button_says_when_it_analyzes(page):
    """User direction (2026-11-03): one place for Auto neutralize, with check
    boxes for its inputs; with a checked roll input and no analysis the
    button reads "Analyze roll and neutralize"."""
    result = page.evaluate(
        "(async()=>{" + SETUP +
        "let saved={available:true,state:'idle',task:'',image_count:2,analyzed:false,frames:[],result:null,message:'Not analyzed.',chart_greys:0};"
        "const scheduled=[],applied=[],calls=[],sources=[];let framesChanged=0;"
        "const feature=new NkcolorRollAnalysisFeature.RollAnalysisFeature({"
        "elements:{neutralize,neutralizeHost:host,status,chart,lines,inputs},"
        "services:{requestStatus:async()=>saved,storage,"
        "requestNeutralize:async(inputs)=>{calls.push(JSON.stringify(inputs));return {...saved,state:'queued',task:saved.analyzed?'neutralize':'collect'}},"
        "requestLight:async(id,light)=>{calls.push(`light:${id}:${light}`);"
        "saved={...saved,frames:saved.frames.map(f=>f.capture_id===id?{...f,light}:f)};return saved},"
        "applyCurves:curves=>applied.push(curves),onFramesChanged:()=>framesChanged++,onSourcesChanged:s=>sources.push(s),"
        "schedule:callback=>{scheduled.push(callback);return scheduled.length},cancel:()=>{}}});"
        "await feature.refresh();const fresh=look();"
        "for(const name of ['daylight','flash','overcast']){inputs[name].box.checked=false;inputs[name].box.dispatchEvent(new Event('change'))}const nothing=look();"
        "const kept=store.get(NkcolorRollAnalysisFeature.INPUT_STORAGE_KEY);"
        "saved={...saved,chart_greys:6};await feature.refresh();const chartsOnly=look();"
        "inputs.daylight.box.checked=true;inputs.daylight.box.dispatchEvent(new Event('change'));const both=look();"
        "neutralize.click();await new Promise(r=>setTimeout(r,0));const analyzing=look();"
        "saved={...saved,analyzed:true,message:'Analyzed 2 images: 1 daylight, 1 tungsten.',"
        "frames:[{capture_id:'a',light:'daylight',detected:'daylight',warmth:-0.1},"
        "{capture_id:'b',light:'tungsten',detected:'tungsten',warmth:0.2}],"
        f"result:{json.dumps(RESULT)}}};"
        "await scheduled.pop()();const done={...look(),applied:applied.length,curves:applied[0],"
        "sources:sources.slice(),a:feature.frameLight('a'),b:feature.frameLight('b'),changed:framesChanged};"
        "await feature.toggleFrameLight('b');const toggled={b:feature.frameLight('b'),labels:look().labels};"
        "await feature.refresh();const reloaded=applied.length,resent=sources.length;"
        "feature.dispose();[host,status,chart,lines].forEach(n=>n.remove());"
        "return {fresh,nothing,kept,chartsOnly,both,analyzing,done,toggled,reloaded,resent,calls};})()"
    )

    copy = page.evaluate("({...NkcolorRollAnalysisFeature.COPY, counted: null, noFrames: null})")
    # No analysis, no charts: the daylight frames need the analysis first
    assert result["fresh"]["button"] == copy["analyzeAndNeutralize"] and result["fresh"]["disabled"] is False
    assert result["fresh"]["labels"] == {"daylight": "Daylight frames", "tungsten": "Tungsten frames",
                                         "flash": "Flash frames", "overcast": "Overcast frames",
                                         "charts": "Test chart greys"}
    assert result["fresh"]["usable"]["charts"] is False and result["fresh"]["why"]["charts"] == copy["chartNeedsGreys"]
    # Nothing usable checked: the button waits and says why
    assert result["nothing"]["disabled"] is True and result["nothing"]["help"] == copy["chooseInput"]
    assert json.loads(result["kept"]) == {"daylight": False, "tungsten": False, "flash": False, "overcast": False,
                                          "charts": True}
    # Charts alone need no analysis
    assert result["chartsOnly"]["button"] == copy["neutralize"] and result["chartsOnly"]["disabled"] is False
    assert result["chartsOnly"]["labels"]["charts"] == "Test chart greys (6)"
    assert result["both"]["button"] == copy["analyzeAndNeutralize"]
    assert result["analyzing"]["button"] == copy["analyzing"] and result["analyzing"]["disabled"] is True
    assert result["calls"][0] == json.dumps({"daylight": True, "tungsten": False, "flash": False, "overcast": False,
                                             "charts": True}).replace(" ", "")
    # Done: the curves apply once; the counts show
    assert result["done"]["applied"] == 1 and result["done"]["curves"] == RESULT["curves"]
    assert result["done"]["button"] == copy["neutralize"]
    # The curve sources go to the density curve once per change: none, then the result's
    assert result["done"]["sources"] == [None, RESULT["sources"]]
    assert result["resent"] == 2
    assert result["done"]["labels"] == {"daylight": "Daylight frames (1)", "tungsten": "Tungsten frames (1)",
                                        "flash": "Flash frames (0)", "overcast": "Overcast frames (0)",
                                        "charts": "Test chart greys (6)"}
    # A light with no frames on the roll cannot be checked
    assert result["done"]["usable"]["flash"] is False and result["done"]["usable"]["overcast"] is False
    # ...and shows unchecked (user direction, 2026-11-18)
    assert result["done"]["checked"]["overcast"] is False
    assert result["done"]["a"]["glyph"] == "daylight" and result["done"]["b"]["glyph"] == "tungstenLight"
    # A click moves to the next light: tungsten to flash (user direction, 2026-11-18)
    assert result["toggled"]["b"]["marked"] is True and result["toggled"]["b"]["glyph"] == "flash"
    assert result["toggled"]["labels"]["flash"] == "Flash frames (1)"
    # A result read again with the roll does not change the curves
    assert result["reloaded"] == 1
    assert result["calls"][1] == "light:b:flash"


@needs_chrome
def test_the_frame_card_shows_the_light_as_a_toggle(page):
    result = page.evaluate(
        "(()=>{"
        "const actions=[];"
        "const adapter=NkcolorFrameCard.createPrecalModeAdapter({action:(name,item)=>actions.push([name,item.key])});"
        "const light=NkcolorRollAnalysisFeature.lightBadge({light:'tungsten',detected:'tungsten'});"
        "const card=new NkcolorFrameCard.FrameCard(adapter,{key:'k',caption:'Frame 1',light,interactive:true});"
        "document.body.append(card.element);"
        "const button=card.element.querySelector('[data-frame-action=toggle-light]');"
        "const shown={hidden:button.hidden,glyph:button.dataset.glyph,light:button.dataset.light,title:button.title,"
        "svg:Boolean(button.querySelector('svg')),hasLight:card.element.classList.contains('has-light')};"
        "Object.assign(shown,{order:[...card.element.querySelector('.frame-badges').children].map(b=>b.dataset.frameAction)});"
        "button.click();"
        "card.update({key:'k',caption:'Frame 1',interactive:true});"
        "const hidden={hidden:button.hidden,badges:card.element.querySelector('.frame-badges').hidden,"
        "hasLight:card.element.classList.contains('has-light')};"
        "card.dispose();return {shown,hidden,actions};})()"
    )

    assert result["shown"] == {"hidden": False, "glyph": "tungstenLight", "light": "tungsten",
                               "title": "Tungsten",
                               "svg": True, "hasLight": True, "order": [None, "toggle-light"]}
    # The click goes to the list as an action, not to the card's activate.
    assert result["actions"] == [["toggle-light", "k"]]
    assert result["hidden"] == {"hidden": True, "badges": True, "hasLight": False}


@needs_chrome
def test_the_card_cycles_five_lights_and_flags_a_test_chart(page):
    """User direction (2026-11-18): daylight, tungsten, flash, overcast and
    exclude on each card; a frame with test chart marks shows a flag."""
    result = page.evaluate(
        "(()=>{"
        "const F=NkcolorRollAnalysisFeature;"
        "const cycle=F.LIGHTS.map(light=>({light,glyph:F.lightBadge({light,detected:'daylight'}).glyph,"
        "title:F.lightBadge({light,detected:'daylight'}).title}));"
        "const adapter=NkcolorFrameCard.createPrecalModeAdapter({action:()=>{}});"
        "const read=card=>{const flag=card.element.querySelector('.frame-chart'),"
        "button=card.element.querySelector('[data-frame-action=toggle-light]');"
        "return {flag:!flag.hidden,flagGlyph:flag.dataset.glyph||'',flagTitle:flag.title,light:!button.hidden,"
        "badges:!card.element.querySelector('.frame-badges').hidden}};"
        "const card=new NkcolorFrameCard.FrameCard(adapter,{key:'k',caption:'Frame 1',"
        "light:F.lightBadge({light:'flash',detected:'daylight'},true),interactive:true});"
        "document.body.append(card.element);const both=read(card);"
        "card.update({key:'k',caption:'Frame 1',light:F.lightBadge(null,true),interactive:true});const chartOnly=read(card);"
        "card.update({key:'k',caption:'Frame 1',light:F.lightBadge({light:'exclude',detected:'daylight'}),interactive:true});"
        "const lightOnly=read(card);card.dispose();"
        "return {cycle,both,chartOnly,lightOnly,none:F.lightBadge(null,false)};})()"
    )
    assert [item["light"] for item in result["cycle"]] == ["daylight", "tungsten", "flash", "overcast", "exclude"]
    assert [item["glyph"] for item in result["cycle"]] == [
        "daylight", "tungstenLight", "flash", "overcast", "removeCircle"]
    # The hover text is the light's name only (user direction, 2026-11-18)
    assert [item["title"] for item in result["cycle"]] == [
        "Daylight", "Tungsten", "Flash", "Overcast", "Excluded from Neutralize"]
    flag = {"flag": True, "flagGlyph": "testChart", "flagTitle": "Test chart"}
    assert result["both"] == {**flag, "light": True, "badges": True}
    assert result["chartOnly"] == {**flag, "light": False, "badges": True}
    assert result["lightOnly"]["flag"] is False and result["lightOnly"]["light"] is True
    assert result["none"] is None


@needs_chrome
def test_the_separate_test_chart_correction_is_gone(page):
    """User direction (2026-11-18): one curve; the test chart correction
    switch and its "Density to add" chart are removed."""
    copy = page.evaluate("NkcolorRollAnalysisFeature.COPY")
    assert "greyLine" not in copy and "greyLineHelp" not in copy
    exported = page.evaluate("Object.keys(NkcolorRollAnalysisFeature)")
    assert "drawChart" not in exported and "lineText" not in exported
    html = (STATIC / "index.html").read_text()
    for gone in ("rollGreyLineToggle", "rollGreyChart", "rollGreyLines", "Test chart correction"):
        assert gone not in html
    assert '<g id="densitySources"' in html


@needs_chrome
def test_the_end_of_an_analysis_run_refreshes_the_roll_film_base(page):
    """2026-11-04: an analysis run measures the roll film base first, so its
    end can change every Nikon render."""
    result = page.evaluate(
        "(async()=>{" + SETUP +
        "let saved={available:true,state:'running',task:'collect',image_count:2,analyzed:false,frames:[],result:null,message:'',chart_greys:0};"
        "let changed=0;const polls=[];"
        "const feature=new NkcolorRollAnalysisFeature.RollAnalysisFeature({"
        "elements:{neutralize,neutralizeHost:host,status,chart,lines,inputs},"
        "services:{requestStatus:async()=>saved,requestNeutralize:async()=>saved,storage,"
        "requestLight:async()=>saved,applyCurves:()=>{},schedule:callback=>{polls.push(callback);return polls.length},cancel:()=>{},"
        "onRollConversionChanged:()=>changed++}});"
        "await feature.refresh();const running=changed;"
        "saved={...saved,state:'idle',task:'',analyzed:true};await polls[polls.length-1]();const ended=changed;"
        "await feature.refresh();const idle=changed;"
        "feature.dispose();[host,status,chart,lines].forEach(n=>n.remove());"
        "return {running,ended,idle};})()"
    )

    assert result == {"running": 0, "ended": 1, "idle": 1}


@needs_chrome
def test_a_light_click_reports_only_its_frame(page):
    """Defect, 2026-11-21 (North Cascades roll): a light click ran the whole
    roll change, so the page cleared every browser scan and redrew every
    card (15 sources and 31 frame setups for one click)."""
    result = page.evaluate(
        "(async()=>{" + SETUP +
        "let saved={available:true,state:'idle',task:'',image_count:2,analyzed:true,message:'',chart_greys:0,"
        "frames:[{capture_id:'a',light:'daylight',detected:'daylight',warmth:0},{capture_id:'b',light:'daylight',detected:'daylight',warmth:0}],"
        f"result:{json.dumps(RESULT)}}};"
        "let roll=0;const frames=[];"
        "const feature=new NkcolorRollAnalysisFeature.RollAnalysisFeature({"
        "elements:{neutralize,neutralizeHost:host,status,chart,lines,inputs},"
        "services:{requestStatus:async()=>saved,requestNeutralize:async()=>saved,storage,"
        "requestLight:async(id,light)=>{saved={...saved,frames:saved.frames.map(f=>f.capture_id===id?{...f,light}:f)};return saved},"
        "applyCurves:()=>{},schedule:()=>0,cancel:()=>{},"
        "onRollConversionChanged:()=>roll++,onFrameConversionChanged:id=>frames.push(id)}});"
        "await feature.refresh();await feature.toggleFrameLight('b');"
        "feature.dispose();[host,status,chart,lines].forEach(n=>n.remove());"
        "return {roll,frames};})()"
    )
    assert result == {"roll": 0, "frames": ["b"]}


def test_the_analysis_keeps_the_measured_slope_factors(tmp_path):
    """User direction, 2026-11-12: the ECN-2 correction uses slopes measured
    on the roll. The analysis saves them; a roll without them reads None."""
    cache = tmp_path / "cache"
    paths = _frames(tmp_path)
    service = RollAnalysisService()
    service.bind(cache)
    assert service.slope_factors() is None
    service.commit_collection(service.begin("collect", 3), *_collected(paths), slope_factors=(0.988, 1.0, 1.219))
    assert service.slope_factors() == (0.988, 1.0, 1.219)
    assert service.status(paths)["slope_factors"] == [0.988, 1.0, 1.219]
    again = RollAnalysisService()
    again.bind(cache)
    assert again.slope_factors() == (0.988, 1.0, 1.219)
    # A new analysis that measures nothing goes back to the constant factors
    again.commit_collection(again.begin("collect", 3), *_collected(paths))
    assert again.slope_factors() is None


def test_a_frame_light_rebuilds_that_frame_only(tmp_path, monkeypatch):
    """Server log, 2026-11-18: each light change took 70 to 91 s on the
    Windows server. It discarded the pixels and thumbnails of every frame on
    the roll and prepared the open frame before it answered. A frame's light
    changes only that frame's conversion."""
    import threading
    from types import SimpleNamespace
    from nkcolor_webui.app import State

    lights = {}
    queued, events = [], []
    analysis = SimpleNamespace(
        frame_light=lambda path: lights.get(str(path)),
        slope_factors=lambda: None,
        set_light=lambda path, light: lights.update({str(path): light}) or True,
    )
    negative = SimpleNamespace(
        conversion=lambda light, slopes: None if light is None else SimpleNamespace(fingerprint=lambda: light),
        touch=lambda: events.append("touch"),
    )

    class LaterQueue:
        def submit(self, label, _priority, run, **options):
            queued.append((label, options["key"], run))

    state = object.__new__(State)
    state.__dict__.update(
        roll_analysis_service=analysis, roll_negative_service=negative, work_queue=LaterQueue(),
        editor_service=SimpleNamespace(remove_context=lambda capture_id: events.append(("remove", capture_id))),
        thumbnail_service=SimpleNamespace(
            invalidate_capture=lambda capture_id: events.append(("thumbnail", capture_id)),
            clear=lambda: events.append("clear all thumbnails"),
        ),
    )
    state.capture_lock = threading.RLock()
    state.project_generation = 1
    state.active_capture_id = "b"
    state.captures = {
        key: {"name": f"{key}.tiff", "path": str(tmp_path / f"{key}.tiff"), "prepared": True,
              "cache_ready": True, "density_bounds": [[0, 1]] * 3, "thumbnail_version": 3}
        for key in ("a", "b")
    }
    monkeypatch.setattr(state, "require_precalibration", lambda: None, raising=False)
    monkeypatch.setattr(state, "roll_analysis_status", lambda: {}, raising=False)
    monkeypatch.setattr(state, "_rebuild_derived_pixels", lambda generation: pytest.fail("the roll was rebuilt"), raising=False)
    monkeypatch.setattr(state, "_prepare_capture_context", lambda *a, **k: pytest.fail("prepared in the request"), raising=False)
    prepared = []
    monkeypatch.setattr(state, "_prepare_capture_safely", lambda capture_id, generation: prepared.append(capture_id), raising=False)
    monkeypatch.setattr(state, "_publish_project_density_ready", lambda generation: events.append("publish"), raising=False)

    state.set_roll_frame_light("a", "tungsten")

    assert state.captures["a"]["prepared"] is False and state.captures["a"]["thumbnail_version"] == 4
    # The frame keeps its old density range while it waits, so the roll's
    # shared range stays known and the other thumbnails stay in the browser
    # (2026-11-21)
    assert state.captures["a"]["density_bounds"] == [[0, 1]] * 3
    assert state.captures["b"]["prepared"] is True and state.captures["b"]["thumbnail_version"] == 3
    assert ("remove", "a") in events and ("thumbnail", "a") in events
    assert "clear all thumbnails" not in events and ("remove", "b") not in events
    assert [label for label, _key, _run in queued] == ["Prepare a.tiff"]
    queued[0][2](None)
    assert prepared == ["a"] and events[-1] == "publish"


@needs_chrome
def test_picked_greys_are_an_input_with_a_dropper_and_a_clear_button(page):
    """User direction (2026-11-23): "treat grey points as an input to
    neutralization. let's move it up into the top area near test charts"."""
    result = page.evaluate(
        "(async()=>{" + SETUP +
        "inputs.greys={box:box(true),label:make('span'),host:make('label')};"
        "const dropper=make('button'),clear=make('button');"
        "let saved={available:true,state:'idle',task:'',image_count:2,analyzed:true,frames:[],result:null,message:'',chart_greys:0,grey_picks:0};"
        "const calls=[],picking=[];"
        "const feature=new NkcolorRollAnalysisFeature.RollAnalysisFeature({"
        "elements:{neutralize,neutralizeHost:host,status,identify,dropper,clearGreys:clear,inputs},"
        "services:{requestStatus:async()=>saved,storage,"
        "requestNeutralize:async(inputs)=>{calls.push(inputs);return saved},"
        "requestLight:async()=>saved,applyCurves:()=>{},"
        "requestGreyPick:async pick=>{calls.push(pick);saved={...saved,grey_picks:saved.grey_picks+1};return saved},"
        "requestClearGreys:async()=>{calls.push('clear');saved={...saved,grey_picks:0};return saved},"
        "onPickingChanged:value=>picking.push(value),onIdentifyChanged:()=>{},"
        "schedule:()=>0,cancel:()=>{}}});"
        "await feature.refresh();const none={...look(),clearDisabled:clear.disabled,dropperText:dropper.textContent};"
        "dropper.click();const on={pressed:dropper.getAttribute('aria-pressed'),picking:picking.slice()};"
        "identify.click();const swapped={dropper:dropper.getAttribute('aria-pressed'),picking:picking.slice()};"
        "feature.setPicking(true);"
        "await feature.addGreyPick('frame-1',[0.25,0.5]);await feature.addGreyPick('frame-2',[0.5,0.5]);"
        "const two={...look(),clearDisabled:clear.disabled};"
        "neutralize.click();await new Promise(r=>setTimeout(r,0));"
        "clear.click();await new Promise(r=>setTimeout(r,0));const cleared=look();"
        "feature.dispose();[host,status].forEach(n=>n.remove());"
        "return {none,on,swapped,two,cleared,calls};})()"
    )
    assert result["none"]["labels"]["greys"] == "Picked greys"
    assert result["none"]["usable"]["greys"] is False and result["none"]["clearDisabled"] is True
    assert result["none"]["dropperText"] == "Grey dropper"
    assert result["on"] == {"pressed": "true", "picking": [True]}
    # The dropper and "Identify test charts" are never on together
    assert result["swapped"] == {"dropper": "false", "picking": [True, False]}
    assert result["two"]["labels"]["greys"] == "Picked greys (2)"
    assert result["two"]["usable"]["greys"] is True and result["two"]["checked"]["greys"] is True
    assert result["two"]["clearDisabled"] is False
    assert result["calls"][0] == {"capture_id": "frame-1", "point": [0.25, 0.5]}
    assert result["calls"][2]["greys"] is True
    assert result["calls"][3] == "clear"
    assert result["cleared"]["labels"]["greys"] == "Picked greys"
