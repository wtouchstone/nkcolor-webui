"""Real-browser checks for the isolated Edit viewport controller."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "edit-viewport.js"


@pytest.fixture(scope="module")
def browser():
    sources = [STATIC / "image-viewport.js", MODULE]
    with running_browser(wait_for_app=False) as page:
        page.wait_for("document.readyState === 'complete'")
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        page.evaluate(
            r"""
            globalThis.makeEditViewportFeature=(options={})=>{
              document.body.replaceChildren();
              document.body.style.margin='0';
              const viewer=document.createElement('div');
              viewer.style.cssText='position:relative;width:800px;height:600px;overflow:hidden';
              viewer.getBoundingClientRect=()=>({left:10,top:20,width:800,height:600,right:810,bottom:620});
              const stage=document.createElement('div');stage.style.position='relative';
              const frame=document.createElement('div');frame.style.position='absolute';
              const preview=document.createElement('div');preview.style.position='absolute';
              const live=document.createElement('div');live.style.position='absolute';
              Object.defineProperties(preview,{
                naturalWidth:{get:()=>options.width||1000},
                naturalHeight:{get:()=>options.height||600},
              });
              frame.append(preview,live);stage.append(frame);viewer.append(stage);
              const zoomValue=document.createElement('output');
              const zoomOut=document.createElement('button');zoomOut.id='zoomOut';
              const zoomIn=document.createElement('button');zoomIn.id='zoomIn';
              const zoomButtons=['fit','1','2','4'].map(value=>{
                const button=document.createElement('button');button.dataset.zoom=value;button.textContent=value;
                return button;
              });
              const backgroundButtons=['white','middle','dark','black'].map(value=>{
                const button=document.createElement('button');button.dataset.background=value;button.textContent=value;
                return button;
              });
              const showOriginal=document.createElement('button');showOriginal.textContent='Hold for original';
              document.body.append(viewer,zoomValue,zoomOut,zoomIn,...zoomButtons,...backgroundButtons,showOriginal);

              const model={
                geometry:{quarter_turns:1,flip_horizontal:true,flip_vertical:false,rotation:0},
                cropGeometry:{real_crop:[.1,.2,.9,.8]},sourceMode:'raw',cropEditing:false,
                blocked:false,available:true,image:'capture:a',
              };
              const events={scheduled:0,guides:0,original:0,settled:0};
              const feature=new NkcolorEditViewportFeature.EditViewportFeature({
                elements:{viewer,stage,frame,preview,liveLayer:live,zoomValue,zoomOut,zoomIn,
                  zoomButtons,backgroundButtons,showOriginal},
                components:{ImageViewport:NkcolorImageViewport.ImageViewport},
                services:{
                  displayedGeometry:()=>model.geometry,
                  cropGeometry:()=>model.cropGeometry,
                  sourceMode:()=>model.sourceMode,
                  cropEditing:()=>model.cropEditing,
                  gestureBlocked:()=>model.blocked,
                  isAvailable:()=>model.available,
                  scheduleState:()=>{events.scheduled++},
                  redrawGuides:()=>{events.guides++},
                  showOriginal:()=>{events.original++},
                  restoreSettled:()=>{events.settled++},
                  imageIdentity:()=>model.image,
                },
              });
              const gesture=(type,values={})=>{
                const event=new Event(type,{bubbles:true,cancelable:true});
                for(const [key,value] of Object.entries(values))Object.defineProperty(event,key,{value});
                viewer.dispatchEvent(event);return event;
              };
              const pointer=(target,type,values={})=>target.dispatchEvent(new PointerEvent(type,{
                bubbles:true,cancelable:true,pointerId:7,button:0,buttons:type==='pointerup'?0:1,
                clientX:200,clientY:150,...values,
              }));
              return {feature,model,events,viewer,stage,frame,preview,live,zoomValue,zoomOut,zoomIn,
                zoomButtons,backgroundButtons,showOriginal,gesture,pointer};
            };
            """
        )
        yield page


def test_source_layout_and_crop_mode_keep_image_viewport_math(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature();
          const source=f.feature.layout();
          f.model.cropEditing=true;f.feature.setZoomMode('crop-fit');
          const crop=f.feature.layout();
          const answer={source,crop,image:[f.preview.style.width,f.preview.style.height,
            f.preview.style.transform],layer:f.live.style.cssText===f.preview.style.cssText,
            zoom:f.zoomValue.textContent};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["source"]["frame"] == pytest.approx(
        {"left": 400, "top": 300, "width": 480, "height": 600}
    )
    assert result["crop"]["zoomMode"] == "crop-fit"
    assert result["crop"]["displayScale"] == pytest.approx(0.48)
    assert result["crop"]["frame"] == pytest.approx(
        {"left": 400, "top": 300, "width": 288, "height": 480}
    )
    assert result["image"] == ["480px", "288px", "rotate(0deg) scale(-1, 1) rotate(-90deg)"]
    assert result["layer"] is True
    assert result["zoom"] == "80% Fit · 48%"


def test_client_source_uses_live_canvas_shape_for_layout_and_hover(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature();
          f.live.width=1800;f.live.height=1200;f.model.sourceMode='client';
          const first=f.feature.layout();
          const point=f.feature.hoveredPoint({clientX:410,clientY:320});
          f.viewer.style.width='600px';f.viewer.style.height='400px';
          const second=f.feature.relayout();
          const answer={first,point,second,source:f.feature.source};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["source"] == {
        "width": 1800,
        "height": 1200,
        "mode": "source",
        "geometry": {
            "quarter_turns": 1,
            "flip_horizontal": True,
            "flip_vertical": False,
            "rotation": 0,
        },
        "crop": [0.1, 0.2, 0.9, 0.8],
        "detail": 1,
    }
    assert result["point"] is not None
    assert result["second"]["frame"]["width"] > 0


def test_relayout_keeps_center_and_uses_one_layout(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature({width:1600,height:1000});
          f.model.sourceMode='rendered';f.feature.layout();f.feature.setZoom(1);
          f.viewer.scrollLeft=730;f.viewer.scrollTop=510;
          const before=f.feature.hoveredPoint({clientX:410,clientY:320});
          const layouts=f.feature.layoutCount;
          f.viewer.style.width='620px';f.viewer.style.height='420px';
          const snapshot=f.feature.relayout();
          const after=f.feature.hoveredPoint({clientX:320,clientY:230});
          const answer={before,after,snapshot,layouts:f.feature.layoutCount-layouts};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["after"] == pytest.approx(result["before"])
    assert result["snapshot"]["frame"]["left"] == 310
    assert result["snapshot"]["frame"]["top"] == 210
    assert result["layouts"] == 1


def test_every_zoom_control_is_exact_and_runs_one_layout(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature({width:1200,height:800});
          f.model.sourceMode='rendered';f.feature.layout();
          const values=[];
          for(const button of f.zoomButtons){
            const before=f.feature.layoutCount;button.click();
            values.push([button.dataset.zoom,f.feature.displayScale,f.feature.zoomMode,
              f.feature.layoutCount-before,button.classList.contains('active'),f.zoomValue.textContent]);
          }
          let before=f.feature.layoutCount;f.zoomOut.click();
          const out=[f.feature.displayScale,f.feature.layoutCount-before];
          before=f.feature.layoutCount;f.zoomIn.click();
          const inside=[f.feature.displayScale,f.feature.layoutCount-before];
          const disabled=f.zoomButtons.map(button=>button.disabled);
          const answer={values,out,inside,disabled};f.feature.dispose();return answer;
        })()
        """
    )

    assert result["values"] == [
        ["fit", pytest.approx(2 / 3), "fit", 1, True, "Fit · 67%"],
        ["1", 1, "custom", 1, True, "100%"],
        ["2", 2, "custom", 1, True, "200%"],
        ["4", 4, "custom", 1, True, "400%"],
    ]
    assert result["out"] == pytest.approx([3.2, 1])
    assert result["inside"] == pytest.approx([4, 1])
    assert result["disabled"] == [False, False, False, False]


def test_background_buttons_persist_and_restore_the_same_names(browser):
    result = browser.evaluate(
        """
        (()=>{
          localStorage.removeItem('nkcolor-viewer-background');
          const first=makeEditViewportFeature();
          first.backgroundButtons[1].click();
          const saved=localStorage.getItem('nkcolor-viewer-background');
          const firstState=[first.feature.background,first.viewer.style.getPropertyValue('--viewer-bg'),
            first.backgroundButtons[1].classList.contains('active')];
          first.feature.dispose();
          const second=makeEditViewportFeature();
          const restored=[second.feature.background,second.viewer.style.getPropertyValue('--viewer-bg'),
            second.backgroundButtons[1].classList.contains('active')];
          second.feature.dispose();return{saved,firstState,restored};
        })()
        """
    )

    assert result == {
        "saved": "middle",
        "firstState": ["middle", "#808080", True],
        "restored": ["middle", "#808080", True],
    }


def test_pinch_uses_pointer_anchor_and_prevents_browser_zoom(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature({width:1600,height:1000});
          f.model.sourceMode='rendered';f.feature.layout();f.feature.setZoom(1);
          f.viewer.scrollLeft=500;f.viewer.scrollTop=300;
          const pointer={clientX:310,clientY:220};
          const before=f.feature.hoveredPoint(pointer);
          const start=f.gesture('gesturestart',{scale:1,clientX:310,clientY:220});
          const layouts=f.feature.layoutCount;
          const change=f.gesture('gesturechange',{scale:1.75,clientX:310,clientY:220});
          const end=f.gesture('gestureend',{scale:1.75,clientX:310,clientY:220});
          const after=f.feature.hoveredPoint(pointer);
          const answer={before,after,scale:f.feature.displayScale,layouts:f.feature.layoutCount-layouts,
            prevented:[start.defaultPrevented,change.defaultPrevented,end.defaultPrevented]};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["after"] == pytest.approx(result["before"])
    assert result["scale"] == pytest.approx(1.75)
    assert result["layouts"] == 1
    assert result["prevented"] == [True, True, True]


def test_blocked_pan_delegates_to_the_existing_viewport_guard(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature({width:1600,height:1000});
          f.model.sourceMode='rendered';f.feature.layout();f.feature.setZoom(1);
          f.viewer.scrollLeft=500;f.viewer.scrollTop=300;f.model.blocked=true;
          f.pointer(f.viewer,'pointerdown',{clientX:200,clientY:150});
          f.pointer(f.viewer,'pointermove',{clientX:150,clientY:100});
          const blocked=[f.viewer.scrollLeft,f.viewer.scrollTop,f.viewer.classList.contains('panning')];
          f.model.blocked=false;
          f.pointer(f.viewer,'pointerdown',{pointerId:8,clientX:200,clientY:150});
          f.pointer(f.viewer,'pointermove',{pointerId:8,clientX:150,clientY:100});
          f.pointer(f.viewer,'pointerup',{pointerId:8,clientX:150,clientY:100});
          const allowed=[f.viewer.scrollLeft,f.viewer.scrollTop,f.viewer.classList.contains('panning')];
          f.feature.dispose();return{blocked,allowed};
        })()
        """
    )

    assert result["blocked"] == [500, 300, False]
    assert result["allowed"] == [550, 350, False]


def test_hover_mapping_includes_scroll_and_rejects_outside_points(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature({width:1600,height:1000});
          f.model.sourceMode='rendered';f.feature.layout();f.feature.setZoom(1);
          f.viewer.scrollLeft=500;f.viewer.scrollTop=300;
          const inside=f.feature.hoveredPoint({clientX:310,clientY:420});
          const outside=f.feature.hoveredPoint({clientX:-100,clientY:420});
          f.model.available=false;
          const unavailable=f.feature.hoveredPoint({clientX:310,clientY:420});
          f.feature.dispose();return{inside,outside,unavailable};
        })()
        """
    )

    assert result["inside"] == pytest.approx([0.25, 0.4])
    assert result["outside"] is None
    assert result["unavailable"] is None


def test_original_hold_releases_once_for_pointerup_or_pointerleave(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature();
          f.pointer(f.showOriginal,'pointerdown');
          f.pointer(f.showOriginal,'pointerdown',{pointerId:8});
          f.pointer(f.showOriginal,'pointerleave',{pointerId:8,buttons:1});
          f.pointer(f.showOriginal,'pointerup',{pointerId:8});
          const leave=[f.events.original,f.events.settled];
          f.pointer(f.showOriginal,'pointerdown',{pointerId:9});
          f.pointer(f.showOriginal,'pointerup',{pointerId:9});
          const up=[f.events.original,f.events.settled];
          f.model.available=false;f.pointer(f.showOriginal,'pointerdown',{pointerId:10});
          const unavailable=[f.events.original,f.events.settled];
          f.feature.dispose();return{leave,up,unavailable};
        })()
        """
    )

    assert result == {"leave": [1, 1], "up": [2, 2], "unavailable": [2, 2]}


def test_clear_and_dispose_remove_state_and_every_owned_listener(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature({width:1600,height:1000});
          f.model.sourceMode='rendered';f.feature.layout();f.feature.setZoom(2);
          const beforeClear=f.feature.layoutCount;const cleared=f.feature.clear();
          const clearState={cleared,mode:f.feature.zoomMode,scale:f.feature.displayScale,
            frame:f.feature.frameState,source:f.feature.hasSource,
            styles:[f.stage.style.width,f.frame.style.width,f.preview.style.width]};
          f.feature.layout();
          f.feature.bind();f.feature.bind();
          const bindLayouts=f.feature.layoutCount;
          const bindOriginal=[f.events.original,f.events.settled];
          f.zoomButtons[2].click();
          f.pointer(f.showOriginal,'pointerdown');f.pointer(f.showOriginal,'pointerup');
          const idempotent={layouts:f.feature.layoutCount-bindLayouts,
            original:f.events.original-bindOriginal[0],settled:f.events.settled-bindOriginal[1]};
          const beforeDispose={layouts:f.feature.layoutCount,events:{...f.events}};
          f.feature.dispose();
          f.zoomButtons[2].click();f.backgroundButtons[0].click();
          f.gesture('gesturechange',{scale:2,clientX:200,clientY:150});
          f.pointer(f.showOriginal,'pointerdown');f.pointer(f.showOriginal,'pointerup');
          f.pointer(f.viewer,'pointerdown');f.pointer(f.viewer,'pointermove',{clientX:100,clientY:80});
          return{beforeClear,clearState,idempotent,beforeDispose,after:{layouts:f.feature.layoutCount,
            events:f.events,disposed:f.feature.disposed,panning:f.viewer.classList.contains('panning')}};
        })()
        """
    )

    assert result["clearState"] == {
        "cleared": True,
        "mode": "fit",
        "scale": 1,
        "frame": {"left": 0, "top": 0, "width": 1, "height": 1},
        "source": False,
        "styles": ["", "", ""],
    }
    assert result["idempotent"] == {"layouts": 1, "original": 1, "settled": 1}
    assert result["after"]["layouts"] == result["beforeDispose"]["layouts"]
    assert result["after"]["events"] == result["beforeDispose"]["events"]
    assert result["after"]["disposed"] is True
    assert result["after"]["panning"] is False


def test_no_render_of_the_same_image_moves_the_view(browser):
    """Reported defect: toggling highlight recovery reset the zoom and position.

    The view belongs to the image. A re-render of the same image, even one that
    asks for a fresh view, keeps zoom and position; only a different image is
    centred.
    """
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditViewportFeature();
          f.feature.layout();
          f.feature.setZoom(2, 700, 500);
          f.viewer.scrollLeft+=37;f.viewer.scrollTop+=21;
          const view=()=>({frame:f.feature.snapshot().frame,x:f.viewer.scrollLeft,y:f.viewer.scrollTop});
          const before=view();
          const source=f.feature._currentSource();
          f.feature.setSource(source,{preserveView:false});
          const afterRerender=view();
          f.feature.layout();
          const afterLayout=view();
          f.model.image='capture:b';
          f.feature.setSource(source,{preserveView:true});
          const other=view();
          f.feature.dispose();
          return {before,afterRerender,afterLayout,other};
        })()
        """
    )

    for key in ("afterRerender", "afterLayout"):
        assert result[key]["frame"] == pytest.approx(result["before"]["frame"])
        assert (result[key]["x"], result[key]["y"]) == (result["before"]["x"], result["before"]["y"])
    assert (result["other"]["x"], result["other"]["y"]) != (result["before"]["x"], result["before"]["y"])


def test_nothing_but_the_user_crop_and_zoom_moves_the_view(browser):
    """User rule, 2026-11-03: nothing moves the viewport except the user, crop and zoom.

    Root cause of the repeated report: the view lived only in the viewer's
    scroll offsets, in screen pixels of whatever picture was shown, and a new
    picture of the same image re-read those offsets on its own size; opening
    the same image again also reset the zoom to the opening mode.
    """
    result = browser.evaluate(
        """
        (()=>{
          const size={width:1000,height:600};
          const f=makeEditViewportFeature(size);
          f.feature.setOpenZoomMode('fit-buffer');
          f.feature.layout();
          const opened=f.feature.zoomMode;
          f.feature.setZoom(2, 600, 400);
          f.viewer.scrollLeft+=53;f.viewer.scrollTop-=31;
          const view=()=>({width:f.feature.snapshot().frame.width,
            center:f.feature.normalizedCenter(),mode:f.feature.zoomMode});
          const before=view();
          size.width=250;size.height=150;
          f.feature.layout();
          const smallerPicture=view();
          size.width=1000;size.height=600;
          f.feature.layout();
          const fullPicture=view();
          f.feature.setOpenZoomMode('fit');
          f.feature.layout();
          const openedAgain=view();
          f.model.image='capture:b';
          f.feature.layout();
          const otherImage=view();
          f.feature.dispose();
          return {opened,before,smallerPicture,fullPicture,openedAgain,otherImage};
        })()
        """
    )

    assert result["opened"] == "fit-buffer"
    assert result["before"]["mode"] == "custom"
    for key in ("smallerPicture", "fullPicture", "openedAgain"):
        assert result[key]["mode"] == "custom", key
        assert result[key]["width"] == pytest.approx(result["before"]["width"]), key
        assert result[key]["center"]["x"] == pytest.approx(result["before"]["center"]["x"], abs=0.002), key
        assert result[key]["center"]["y"] == pytest.approx(result["before"]["center"]["y"], abs=0.002), key
    assert result["otherImage"]["mode"] == "fit"
    assert result["otherImage"]["center"] == pytest.approx({"x": 0.5, "y": 0.5}, abs=0.01)
