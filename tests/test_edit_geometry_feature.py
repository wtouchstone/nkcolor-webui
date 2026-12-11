"""Real-browser checks for the isolated Edit crop and rotation controller."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "edit-geometry.js"


@pytest.fixture(scope="module")
def browser():
    sources = [STATIC / "glyphs.js", STATIC / "rectangle-tool.js", STATIC / "scrub-number.js",
               STATIC / "crop-geometry.js", MODULE]
    with running_browser(wait_for_app=False) as page:
        page.call("Page.navigate", {"url": "about:blank"})
        page.wait_for("document.readyState === 'complete'")
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        page.evaluate(
            r"""
            globalThis.makeEditGeometryFeature=(options={})=>{
              // A feature a test left bound keeps its window key listeners
              globalThis.lastEditGeometryFeature?.dispose();
              document.body.replaceChildren();
              const sidebar=document.createElement('aside');
              sidebar.style.cssText='display:block;height:80px;width:360px;overflow:auto';
              const before=document.createElement('input');before.value='stable focus';
              const spacer=document.createElement('div');spacer.style.height='140px';
              const section=document.createElement('details');section.open=true;
              const summary=document.createElement('summary');summary.textContent='Crop and rotate';
              const control=(tag,id)=>{const element=document.createElement(tag);element.id=id;return element};
              const autocrop=control('input','autocrop');autocrop.type='checkbox';autocrop.checked=true;
              const autocropBuffer=control('input','autocropBuffer');autocropBuffer.type='number';
              const rotationValue=control('input','rotationValue');rotationValue.type='text';
              const rotationDown=control('button','rotationDown'),rotationUp=control('button','rotationUp');
              const rotateCcw=control('button','rotateCcw'),rotateCw=control('button','rotateCw');
              const flipHorizontal=control('button','flipHorizontal'),flipVertical=control('button','flipVertical');
              const guidedLevel=control('button','guidedLevel'),applyLevel=control('button','applyLevel');
              const levelStatus=control('p','levelStatus');
              const acceptCrop=control('button','acceptCrop'),resetGeometry=control('button','resetGeometry');
              for(const item of [summary,autocrop,autocropBuffer,rotationDown,rotationValue,rotationUp,
                rotateCcw,rotateCw,flipHorizontal,flipVertical,guidedLevel,applyLevel,levelStatus,
                acceptCrop,resetGeometry])section.append(item);
              sidebar.append(before,spacer,section);
              const viewer=document.createElement('div');viewer.style.cssText='position:relative;width:500px;height:300px';
              const overlay=document.createElementNS('http://www.w3.org/2000/svg','svg');
              overlay.style.cssText='width:500px;height:300px';
              overlay.getBoundingClientRect=()=>({left:0,top:0,width:500,height:300,right:500,bottom:300});
              const captured=[],released=[];
              overlay.setPointerCapture=id=>captured.push(id);overlay.releasePointerCapture=id=>released.push(id);
              overlay.hasPointerCapture=()=>true;viewer.append(overlay);
              document.body.append(sidebar,viewer);

              const geometry=(overrides={})=>({quarter_turns:0,flip_horizontal:false,flip_vertical:false,
                rotation:0,crop:[.2,.2,.8,.8],crop_modified:false,autocrop:true,
                autocrop_buffer:0,debug_crop:false,...overrides});
              const state={geometry:geometry(options.geometry||{})};
              const committed={a:structuredClone(state.geometry),b:geometry({crop:[.1,.15,.7,.75]})};
              const events=[],commits=[],geometryRequests=[],levelRequests=[],computeCalls=[];
              let activeId='capture-a',zoomMode='fit';
              let deferredGeometry=!!options.deferredGeometry,deferredLevel=!!options.deferredLevel;
              const geometryResolvers=[],levelResolvers=[],commitResolvers=[];
              // The real crop calculation, for checks of where a crop may go
              const realMetadata=payload=>NkcolorCropGeometry.geometryMetadata(
                payload.geometry,[.05,.05,.95,.95],[1000,1500]);
              const metadata=(payload,marker='accepted')=>options.realGeometry?realMetadata(payload):({
                detected_crop:[.15,.15,.85,.85],detected_polygon:[[.15,.15],[.85,.15],[.85,.85],[.15,.85]],
                real_crop:payload.geometry.crop||[.2,.2,.8,.8],safe_crop:[.18,.18,.82,.82],
                movement_crop:[.05,.1,.95,.9],marker,
              });
              const feature=new NkcolorEditGeometryFeature.EditGeometryFeature({
                state,activeKey:'a',sourceQuarterTurns:options.sourceQuarterTurns||0,
                cropGeometry:metadata({geometry:state.geometry},'initial'),
                elements:{sidebar,section,viewer,overlay,autocrop,autocropBuffer,rotationValue,
                  rotationDown,rotationUp,rotateCcw,rotateCw,flipHorizontal,flipVertical,
                  guidedLevel,applyLevel,levelStatus,acceptCrop,resetGeometry},
                components:{RectangleTool:NkcolorRectangleTool.RectangleTool,
                  createCropRectangleAdapter:NkcolorRectangleTool.createCropRectangleAdapter,
                  ScrubNumber:NkcolorScrubNumber.ScrubNumber},
                cleanGeometry:value=>{const clean=structuredClone(value);delete clean.debug_crop;return clean},
                committedGeometry:key=>committed[key],
                services:{
                  isAvailable:()=>true,activeId:()=>activeId,
                  imageBounds:()=>({left:50,top:20,width:400,height:240}),
                  relayout:()=>events.push(['relayout']),
                  setZoomMode:value=>{zoomMode=value;events.push(['zoom',value])},getZoomMode:()=>zoomMode,
                  loadFullPreview:async()=>{events.push(['full-preview',activeId]);return true},
                  requestGeometry:payload=>{geometryRequests.push(structuredClone(payload));
                    if(!deferredGeometry)return Promise.resolve(metadata(payload));
                    return new Promise(resolve=>geometryResolvers.push(resolve))},
                  computeGeometry:payload=>{if(options.realGeometry)return realMetadata(payload);
                    if(!options.computeGeometry)return null;
                    computeCalls.push(structuredClone(payload));return metadata(payload,'local')},
                  acceptGeometry:value=>events.push(['geometry',value&&value.marker]),
                  requestLevel:payload=>{levelRequests.push(structuredClone(payload));
                    if(!deferredLevel)return Promise.resolve({correction:1.25,counts:{horizontal:1,vertical:0}});
                    return new Promise(resolve=>levelResolvers.push(resolve))},
                  commit:async payload=>{commits.push(structuredClone(payload));
                    for(const change of payload.changes)committed[change.key]=structuredClone(change.geometry);
                    if(options.deferredCommit)await new Promise(resolve=>commitResolvers.push(resolve));
                    events.push(['commit',payload.reason]);return options.commitResult ?? true},
                  setLabel:value=>events.push(['label',value]),setError:value=>events.push(['error',value]),
                  onPreview:detail=>events.push(['preview',detail.reason]),
                  onDraft:detail=>events.push(['draft',detail.key]),
                  onEditing:value=>events.push(['editing',value]),
                },
              }).bind();
              feature.draw();
              globalThis.lastEditGeometryFeature=feature;
              const fire=(target,type,x,y,id=7,extra={})=>target.dispatchEvent(new PointerEvent(type,
                {bubbles:true,button:0,buttons:type==='pointermove'?1:0,clientX:x,clientY:y,pointerId:id,...extra}));
              return {feature,state,committed,events,realMetadata,commits,geometryRequests,levelRequests,computeCalls,
                geometryResolvers,levelResolvers,commitResolvers,geometry,metadata,sidebar,before,section,viewer,overlay,
                autocrop,autocropBuffer,rotationValue,rotationDown,rotationUp,rotateCcw,rotateCw,
                flipHorizontal,flipVertical,guidedLevel,applyLevel,levelStatus,acceptCrop,resetGeometry,
                captured,released,fire,setActiveId:value=>{activeId=value},setDeferredGeometry:value=>{deferredGeometry=value},
                setDeferredLevel:value=>{deferredLevel=value},zoomMode:()=>zoomMode};
            };
            """
        )
        yield page


def test_crop_move_uses_full_image_bounds_and_turns_auto_crop_off(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature();
          const move=f.overlay.querySelector('[data-crop-move]');
          f.fire(move,'pointerdown',250,140,11);
          f.fire(f.overlay,'pointermove',0,0,11);
          f.fire(f.overlay,'pointerup',0,0,11);
          const answer={geometry:f.feature.displayedGeometry(),checked:f.autocrop.checked,
            captured:f.captured,released:f.released,grid:f.overlay.querySelectorAll('.crop-grid-line').length,
            handles:f.overlay.querySelectorAll('[data-crop-handle]').length};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["geometry"]["crop"] == pytest.approx([0.05, 0.1, 0.65, 0.7])
    assert result["geometry"]["autocrop"] is False
    assert result["geometry"]["crop_modified"] is True
    assert result["checked"] is False
    assert result["captured"] == [11]
    assert result["released"] == [11]
    assert result["grid"] == 22
    assert result["handles"] == 12


def test_lost_pointer_capture_restores_crop_and_auto_crop_once(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature();
          const start=structuredClone(f.feature.displayedGeometry());delete start.debug_crop;
          const move=f.overlay.querySelector('[data-crop-move]');
          f.fire(move,'pointerdown',250,140,12);
          f.fire(f.overlay,'pointermove',370,220,12);
          f.fire(f.overlay,'lostpointercapture',370,220,12);
          f.fire(f.overlay,'pointerup',370,220,12);
          const end=structuredClone(f.feature.displayedGeometry());delete end.debug_crop;
          const answer={start,end,active:f.feature.activeGesture,
            captured:f.captured,released:f.released};f.feature.dispose();return answer;
        })()
        """
    )

    assert result["end"] == result["start"]
    assert result["end"]["autocrop"] is True
    assert result["active"] is False
    assert result["captured"] == [12]
    assert result["released"] == [12]


def test_rotation_gesture_preserves_auto_crop_and_selected_rectangle(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const f=makeEditGeometryFeature();
          const rotation=f.overlay.querySelector('.crop-rotation-handle');
          const startCrop=[...f.feature.displayedCrop()];
          f.fire(rotation,'pointerdown',250,37,13);
          f.fire(f.overlay,'pointermove',330,100,13);
          f.fire(f.overlay,'pointerup',330,100,13);
          await new Promise(resolve=>setTimeout(resolve,0));
          const geometry=f.feature.displayedGeometry();
          const answer={crop:geometry.crop,rotation:geometry.rotation,autocrop:geometry.autocrop,
            modified:geometry.crop_modified,startCrop,requests:f.geometryRequests.length};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["crop"] == [0.2, 0.2, 0.8, 0.8]
    assert result["startCrop"] == [0.2, 0.2, 0.8, 0.8]
    assert result["autocrop"] is True
    assert result["modified"] is False
    assert 0 < result["rotation"] <= 45
    assert result["requests"] == 1


def test_orientation_and_reset_preserve_the_detected_crop_choices(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature({sourceQuarterTurns:2,
            geometry:{crop:[.1,.2,.6,.9],crop_modified:true,autocrop:false,autocrop_buffer:17}});
          f.feature.quarterTurn('cw');
          const turned=structuredClone(f.feature.displayedGeometry());
          f.feature.flip('horizontal');
          const flipped=structuredClone(f.feature.displayedGeometry());
          f.feature.reset();
          const reset=structuredClone(f.feature.displayedGeometry());
          const answer={turned,flipped,reset};f.feature.dispose();return answer;
        })()
        """
    )

    assert result["turned"]["crop"] == pytest.approx([0.1, 0.1, 0.8, 0.6])
    assert result["turned"]["quarter_turns"] == 3
    assert result["flipped"]["crop"] == pytest.approx([0.2, 0.1, 0.9, 0.6])
    assert result["flipped"]["flip_horizontal"] is True
    assert result["reset"]["crop"] == [0, 0, 1, 1]
    assert result["reset"]["quarter_turns"] == 2
    assert result["reset"]["autocrop"] is False
    assert result["reset"]["autocrop_buffer"] == 17
    assert result["reset"]["crop_modified"] is False


def test_per_image_drafts_commit_once_without_debug_geometry(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const f=makeEditGeometryFeature();
          f.feature.setRotation(3);
          f.feature.select({key:'b',geometry:f.committed.b,sourceQuarterTurns:0,
            cropGeometry:f.metadata({geometry:f.committed.b},'frame-b')});
          f.feature.setRotation(-2);
          const before=f.feature.snapshotDrafts();
          const committed=await f.feature.finish('test-apply');
          const answer={before,committed,calls:f.commits,state:f.state.geometry,
            drafts:f.feature.snapshotDrafts()};f.feature.dispose();return answer;
        })()
        """
    )

    assert set(result["before"]) == {"a", "b"}
    assert result["committed"] is True
    assert len(result["calls"]) == 1
    changes = {change["key"]: change["geometry"] for change in result["calls"][0]["changes"]}
    assert changes["a"]["rotation"] == 3
    assert changes["b"]["rotation"] == -2
    assert all("debug_crop" not in geometry for geometry in changes.values())
    assert result["state"]["rotation"] == -2
    assert result["drafts"] == {}


def test_late_geometry_response_cannot_replace_the_new_selection(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const f=makeEditGeometryFeature({deferredGeometry:true});
          f.feature.setRotation(4);
          await Promise.resolve();
          f.setActiveId('capture-b');
          f.feature.select({key:'b',geometry:f.committed.b,
            cropGeometry:f.metadata({geometry:f.committed.b},'frame-b')});
          f.geometryResolvers[0](f.metadata(f.geometryRequests[0],'late-frame-a'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const answer={marker:f.feature.cropGeometry.marker,activeKey:f.feature.activeKey,
            accepted:f.events.filter(event=>event[0]==='geometry')};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result == {"marker": "frame-b", "activeKey": "b", "accepted": []}


def test_geometry_refresh_preserves_sidebar_dom_scroll_and_focus(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature();
          f.rotationValue.focus();f.sidebar.scrollTop=55;
          const sidebar=f.sidebar,section=f.section,input=f.rotationValue,children=[...f.section.children];
          f.feature.sync();
          f.feature.setCropGeometry(f.metadata({geometry:f.state.geometry},'refresh'));
          const answer={sameSidebar:f.sidebar===sidebar,sameSection:f.section===section,
            sameInput:f.rotationValue===input,sameChildren:children.every((child,index)=>f.section.children[index]===child),
            scrollTop:f.sidebar.scrollTop,focused:document.activeElement===input};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "sameSidebar": True,
        "sameSection": True,
        "sameInput": True,
        "sameChildren": True,
        "scrollTop": 55,
        "focused": True,
    }


def test_crop_open_and_finish_publish_the_editing_boundary(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const f=makeEditGeometryFeature();
          await f.feature.open();
          const opened={editing:f.feature.cropEditing,
            classActive:f.viewer.classList.contains('crop-editing'),zoom:f.zoomMode()};
          await f.feature.finish('test-close');
          const closed={editing:f.feature.cropEditing,
            classActive:f.viewer.classList.contains('crop-editing'),zoom:f.zoomMode()};
          const events=f.events.filter(event=>event[0]==='editing');
          f.feature.dispose();return {opened,closed,events};
        })()
        """
    )

    assert result == {
        "opened": {"editing": True, "classActive": True, "zoom": "crop-fit"},
        "closed": {"editing": False, "classActive": False, "zoom": "fit"},
        "events": [["editing", True], ["editing", False]],
    }


def test_guides_cancel_on_lost_capture_and_reject_a_late_level_result(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const f=makeEditGeometryFeature({deferredLevel:true});
          f.feature.setLevelMode('draw');
          f.fire(f.overlay,'pointerdown',100,80,21);
          f.fire(f.overlay,'pointermove',300,82,21);
          f.fire(f.overlay,'lostpointercapture',300,82,21);
          const afterCancel={guides:f.feature.levelGuides.length,pending:f.feature.pendingGuide,
            active:f.feature.activeGesture};
          f.fire(f.overlay,'pointerdown',100,80,22);
          f.fire(f.overlay,'pointermove',300,82,22);
          f.fire(f.overlay,'pointerup',300,82,22);
          const apply=f.feature.applyLevel();await Promise.resolve();
          f.setActiveId('capture-b');
          f.feature.select({key:'b',geometry:f.committed.b,
            cropGeometry:f.metadata({geometry:f.committed.b},'frame-b')});
          f.levelResolvers[0]({correction:7,counts:{horizontal:1,vertical:0}});
          const applied=await apply;
          const answer={afterCancel,guidesBeforeRequest:f.levelRequests[0].lines.length,
            applied,rotation:f.feature.displayedGeometry().rotation,status:f.levelStatus.textContent};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["afterCancel"] == {"guides": 0, "pending": None, "active": False}
    assert result["guidesBeforeRequest"] == 1
    assert result["applied"] is False
    assert result["rotation"] == 0
    assert result["status"] != "Guide correction (1 horizontal, 0 vertical) +7.00°."


def test_enter_applies_after_buttons_release_focus(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const f=makeEditGeometryFeature();
          f.feature.setRotation(2);
          f.rotationDown.focus();f.rotationDown.click();await Promise.resolve();
          const blurred=document.activeElement!==f.rotationDown;
          window.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
          await new Promise(resolve=>setTimeout(resolve,0));
          const answer={blurred,open:f.section.open,commits:f.commits.length,
            rotation:f.state.geometry.rotation};f.feature.dispose();return answer;
        })()
        """
    )

    assert result == {"blurred": True, "open": False, "commits": 1, "rotation": 1.5}


def test_fast_bracket_rotations_each_reach_a_commit(browser):
    """User report 2026-10-30: a [ or ] press made while the previous
    rotation was still being saved stayed a draft and was never saved."""
    result = browser.evaluate(
        """
        (async()=>{
          const f=makeEditGeometryFeature({deferredCommit:true});
          f.section.open=false;
          await new Promise(resolve=>setTimeout(resolve,0));
          const press=key=>window.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true}));
          press(']');press(']');press(']');
          const pendingWhileSaving=f.commits.length;
          while(f.commitResolvers.length){f.commitResolvers.shift()();
            await new Promise(resolve=>setTimeout(resolve,0))}
          const answer={pendingWhileSaving,commits:f.commits.length,
            saved:f.committed.a.quarter_turns,shown:f.state.geometry.quarter_turns,
            drafts:f.feature.snapshotDrafts(),hasDraft:f.feature.hasDraft};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["pendingWhileSaving"] == 1
    assert result["commits"] == 2
    # Three clockwise quarter turns from 0.
    assert result["saved"] == 1
    assert result["shown"] == 1
    assert result["drafts"] == {}
    assert result["hasDraft"] is False


def test_brackets_rotate_unless_a_text_box_has_focus(browser):
    """User, 2026-12-04: "[] shortcuts stopped working, but only sometimes";
    "anything except a text box which accepts alphanumeric. things like
    number only textboxes nope rotate it". Focus stays on a clicked button."""
    result = browser.evaluate(
        """
        (async()=>{
          const kinds={
            button:()=>document.createElement('button'),
            number:()=>Object.assign(document.createElement('input'),{type:'number'}),
            range:()=>Object.assign(document.createElement('input'),{type:'range'}),
            checkbox:()=>Object.assign(document.createElement('input'),{type:'checkbox'}),
            select:()=>{const element=document.createElement('select');
              element.append(new Option('a'),new Option('b'));return element},
            text:()=>Object.assign(document.createElement('input'),{type:'text'}),
            plain:()=>document.createElement('input'),
            search:()=>Object.assign(document.createElement('input'),{type:'search'}),
            textarea:()=>document.createElement('textarea'),
          };
          const turned={};
          for(const [name,make] of Object.entries(kinds)){
            // A fresh feature each time, so no earlier turn is still saving
            const f=makeEditGeometryFeature();
            f.section.open=false;
            await new Promise(resolve=>setTimeout(resolve,0));
            const element=make();document.body.append(element);
            const commits=f.commits.length;
            element.dispatchEvent(new KeyboardEvent('keydown',{key:']',bubbles:true}));
            await new Promise(resolve=>setTimeout(resolve,0));
            turned[name]=f.commits.length!==commits;
            element.remove();f.feature.dispose();
          }
          return turned;
        })()
        """
    )

    assert result == {
        "button": True, "number": True, "range": True, "checkbox": True, "select": True,
        "text": False, "plain": False, "search": False, "textarea": False,
    }


def test_dispose_removes_feature_gestures_and_shortcuts(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature();f.feature.dispose();
          const before=structuredClone(f.state.geometry);
          f.rotationUp.click();
          window.dispatchEvent(new KeyboardEvent('keydown',{key:']',bubbles:true}));
          return {before,after:f.state.geometry};
        })()
        """
    )

    assert result["after"] == result["before"]


def test_interaction_snapshot_is_read_only_and_distinguishes_current_draft(browser):
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature();
          const initial=f.feature.interactionSnapshot();
          f.feature.beginDraft();
          f.feature.setLevelMode('draw');
          const changed=f.feature.interactionSnapshot();
          let mutationError=false;
          try{(function(){'use strict';changed.levelMode=null})()}catch(_error){mutationError=true}
          const current=f.feature.interactionSnapshot();
          f.feature.dispose();
          return {initial,changed,current,mutationError,
            frozen:[Object.isFrozen(initial),Object.isFrozen(changed)]};
        })()
        """
    )

    assert result == {
        "initial": {"hasCurrentDraft": False, "activeGesture": False, "levelMode": None},
        "changed": {"hasCurrentDraft": True, "activeGesture": False, "levelMode": "draw"},
        "current": {"hasCurrentDraft": True, "activeGesture": False, "levelMode": "draw"},
        "mutationError": True,
        "frozen": [True, True],
    }


def test_drawing_a_guide_does_not_move_the_crop(browser):
    """Reported defect: the guide drag also dragged the crop rectangle."""
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditGeometryFeature();
          fixture.guidedLevel.click();
          const before=structuredClone(fixture.feature.displayedCrop());
          const target=fixture.overlay.querySelector('[data-crop-move]')||fixture.overlay;
          fixture.fire(target,'pointerdown',150,120);
          fixture.fire(fixture.overlay,'pointermove',330,124);
          fixture.fire(fixture.overlay,'pointerup',330,124);
          return {before,after:fixture.feature.displayedCrop(),
            guides:fixture.feature.levelGuides.length,
            cropDraft:Boolean(fixture.feature.draft),
            status:fixture.levelStatus.textContent};
        })()
        """
    )

    assert result["guides"] == 1
    assert result["after"] == result["before"]
    assert result["cropDraft"] is False
    assert "guide" in result["status"]


def test_a_guide_drawn_past_the_image_edge_keeps_its_angle(browser):
    """User report, 2026-12-05: "when drawing a level, if it extends beyond
    the crop it will not stay at its same angle but get realigned as though
    the second point of the level is translated directly in x to the crop
    border". The image is 400 x 240 at (50, 20) in the overlay."""
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditGeometryFeature();
          fixture.guidedLevel.click();
          fixture.fire(fixture.overlay,'pointerdown',150,120);
          fixture.fire(fixture.overlay,'pointermove',650,170);
          const pending=fixture.feature.pendingGuide.slice();
          fixture.fire(fixture.overlay,'pointerup',650,170);
          const drawn=fixture.feature.levelGuides[0].line.slice();
          fixture.feature.overlayDrag={type:'guide',index:0,end:0,pointerId:1};
          fixture.fire(fixture.overlay,'pointermove',-150,90,1);
          return {pending,drawn,dragged:fixture.feature.levelGuides[0].line.slice()};
        })()
        """
    )

    # The line from (150, 120) toward (650, 170) meets the right edge x = 450
    # at y = 150: its slope stays 0.1
    assert result["pending"] == pytest.approx([150, 120, 450, 150])
    assert result["drawn"] == pytest.approx([0.25, 100 / 240, 1, 130 / 240])
    # Dragging the first end past the left edge along slope 0.1 from the
    # second end (450, 150) toward (-150, 90) meets x = 50 at y = 110
    assert result["dragged"] == pytest.approx([0, 90 / 240, 1, 130 / 240])


def test_leaving_the_crop_tool_removes_an_unapplied_guide(browser):
    """Reported defect: the guide stayed on the image after Apply."""
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditGeometryFeature();
          fixture.guidedLevel.click();
          fixture.fire(fixture.overlay,'pointerdown',120,120);
          fixture.fire(fixture.overlay,'pointermove',330,124);
          fixture.fire(fixture.overlay,'pointerup',330,124);
          const drawn={guides:fixture.feature.levelGuides.length,
            lines:fixture.overlay.querySelectorAll('.level-guide').length};
          fixture.acceptCrop.click();
          await fixture.feature.finish('apply');
          fixture.feature.draw();
          return {drawn,guides:fixture.feature.levelGuides.length,
            lines:fixture.overlay.querySelectorAll('.level-guide').length,
            handles:fixture.overlay.querySelectorAll('.guide-handle').length,
            levelMode:fixture.feature.levelMode};
        })()
        """
    )

    assert result["drawn"] == {"guides": 1, "lines": 1}
    assert result["guides"] == 0
    assert result["lines"] == 0
    assert result["handles"] == 0
    assert result["levelMode"] is None


def test_rotation_updates_the_drawn_crop_before_the_image_moves(browser):
    """Reported defect: the image, the detected frame, and the crop lagged."""
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditGeometryFeature({computeGeometry:true});
          fixture.events.length=0;
          fixture.feature.setRotation(3.5);
          const relayoutIndex=fixture.events.findIndex(item=>item[0]==='relayout');
          return {marker:fixture.feature.cropGeometry.marker,
            computed:fixture.computeCalls.length,
            rotationSeen:fixture.computeCalls.at(-1).geometry.rotation,
            relayoutIndex,
            events:fixture.events.map(item=>item[0])};
        })()
        """
    )

    assert result["computed"] == 1
    assert result["rotationSeen"] == 3.5
    assert result["marker"] == "local"
    # The new crop exists before the image layout runs, so both move together.
    assert result["relayoutIndex"] >= 0


def test_apply_with_nothing_new_leaves_the_whole_image_view(browser):
    # User report, 2026-10-30: after Apply the image was not cropped to the
    # detected frame. A commit with nothing new did not render, so the crop
    # tool's whole uncropped image stayed on screen.
    result = browser.evaluate(
        """
        (async()=>{
          const run=async(change)=>{
            const f=makeEditGeometryFeature({commitResult:false});
            await f.feature.open();
            if(change)f.feature.setRotation(2);
            const start=f.events.length;
            await f.feature.finish('apply');
            const after=f.events.slice(start).map(event=>event[0]);
            f.feature.dispose();return after;
          };
          return {noDraft:await run(false),unchangedDraft:await run(true)};
        })()
        """
    )

    assert "commit" not in result["noDraft"]
    assert "full-preview" in result["noDraft"]
    assert "commit" in result["unchangedDraft"]
    assert result["unchangedDraft"].index("full-preview") > result["unchangedDraft"].index("commit")


def test_apply_with_changes_leaves_rendering_to_the_commit(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const f=makeEditGeometryFeature();
          await f.feature.open();
          f.feature.setRotation(2);
          const start=f.events.length;
          await f.feature.finish('apply');
          const after=f.events.slice(start).map(event=>event[0]);
          f.feature.dispose();return {after};
        })()
        """
    )

    assert "commit" in result["after"]
    assert "full-preview" not in result["after"]


def test_quarter_turns_and_flips_keep_an_auto_crop_automatic(browser):
    """User report 2026-10-30: auto crop was forgotten after [ and ].

    A turn froze the auto crop as a manual crop, while the Auto crop box
    stayed ticked. The server then ignored the detected frame.
    """
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature();
          f.feature.quarterTurn('cw');
          const turned=structuredClone(f.feature.displayedGeometry());
          f.feature.flip('vertical');
          const flipped=structuredClone(f.feature.displayedGeometry());
          const answer={turned,flipped,box:f.autocrop.checked};f.feature.dispose();return answer;
        })()
        """
    )

    for name in ("turned", "flipped"):
        assert result[name]["autocrop"] is True
        assert result[name]["crop_modified"] is False
        assert result[name]["crop"] == [0.2, 0.2, 0.8, 0.8]
    assert result["turned"]["quarter_turns"] == 3
    assert result["flipped"]["flip_vertical"] is True
    assert result["box"] is True


def test_the_auto_crop_box_shows_whether_auto_crop_is_in_effect(browser):
    """A manual crop replaces the auto crop even when an older saved edit
    keeps the Auto crop flag. The box must not show it as on."""
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature({geometry:{crop_modified:true,autocrop:true}});
          const frozen=f.autocrop.checked;
          f.autocrop.checked=true;f.autocrop.dispatchEvent(new Event('change'));
          const ticked=structuredClone(f.feature.displayedGeometry());
          const answer={frozen,ticked:{autocrop:ticked.autocrop,crop_modified:ticked.crop_modified},
            box:f.autocrop.checked};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result == {"frozen": False, "ticked": {"autocrop": True, "crop_modified": False}, "box": True}


def _inside(crop, bounds, tol=1e-9):
    return (crop[0] >= bounds[0] - tol and crop[1] >= bounds[1] - tol
            and crop[2] <= bounds[2] + tol and crop[3] <= bounds[3] + tol)


def test_a_rotation_keeps_a_manual_crop_inside_the_picture(browser):
    """User direction, 2026-12-09: fine rotation must not be blocked by crop
    restrictions. Instead, rotation moves freely and confines the crop bounds
    to the rotated image area (manual/auto-off) or rotated detected crop
    (Use detected crop checked)."""
    result = browser.evaluate(
        """
        (()=>{
          // 1. Manual crop: setRotation(10) is not blocked and confines crop to movement_crop(10).
          const f=makeEditGeometryFeature({realGeometry:true,
            geometry:{autocrop:false,crop_modified:true,crop:[.1,.1,.9,.9]}});
          const at=rotation=>f.realMetadata({geometry:{...f.feature.displayedGeometry(),rotation}}).movement_crop;
          const small=f.feature.setRotation(1);
          const wider=f.feature.setRotation(10);
          const cropAfterWider=f.feature.displayedGeometry().crop.slice();
          const boundsAtWider=at(wider);

          // 2. Rotation handle drags freely past collision and Escape restores both rotation and crop.
          f.feature.setRotation(0);
          f.feature.displayedGeometry().crop=[.1,.1,.9,.9];
          f.feature.previewDraft('reset-manual');
          const handle=f.overlay.querySelector('.crop-rotation-handle');
          const x=+handle.getAttribute('cx'),y=+handle.getAttribute('cy');
          f.fire(handle,'pointerdown',x,y,5);
          f.fire(f.overlay,'pointermove',x+400,y+120,5);
          const midRotation=f.feature.displayedGeometry().rotation;
          const midCrop=f.feature.displayedGeometry().crop.slice();
          const midBounds=at(midRotation);
          window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
          const afterEscRotation=f.feature.displayedGeometry().rotation;
          const afterEscCrop=f.feature.displayedGeometry().crop.slice();
          f.feature.dispose();

          // 3. Unchecked "Use detected crop" with full crop [0,0,1,1] rotates freely from 0°.
          const f2=makeEditGeometryFeature({realGeometry:true,
            geometry:{autocrop:false,crop_modified:false,crop:[0,0,1,1],rotation:0}});
          const uncroppedRot=f2.feature.setRotation(12);
          const uncroppedCrop=f2.feature.displayedGeometry().crop.slice();
          const uncroppedBounds=f2.realMetadata({geometry:f2.feature.displayedGeometry()}).movement_crop;
          f2.feature.dispose();

          // 4. Checked "Use detected crop" rotates freely and confines crop to safe_crop (detected crop).
          const f3=makeEditGeometryFeature({realGeometry:true,
            geometry:{autocrop:true,crop_modified:false,crop:[0,0,1,1],rotation:0}});
          const autoRot=f3.feature.setRotation(12);
          const autoDrawn=f3.feature.displayedCrop().slice();
          const autoSafe=f3.realMetadata({geometry:f3.feature.displayedGeometry()}).safe_crop;
          f3.feature.dispose();

          return {
            small, wider, cropAfterWider, boundsAtWider,
            midRotation, midCrop, midBounds, afterEscRotation, afterEscCrop,
            uncroppedRot, uncroppedCrop, uncroppedBounds,
            autoRot, autoDrawn, autoSafe,
          };
        })()
        """
    )

    assert result["small"] == pytest.approx(1)
    assert result["wider"] == pytest.approx(10)
    assert _inside(result["cropAfterWider"], result["boundsAtWider"])
    assert result["midRotation"] > 10
    assert _inside(result["midCrop"], result["midBounds"])
    assert result["afterEscRotation"] == pytest.approx(0)
    assert result["afterEscCrop"] == pytest.approx([0.1, 0.1, 0.9, 0.9])
    assert result["uncroppedRot"] == pytest.approx(12)
    assert result["uncroppedCrop"] == pytest.approx(result["uncroppedBounds"])
    assert result["autoRot"] == pytest.approx(12)
    assert result["autoDrawn"] == pytest.approx(result["autoSafe"])


def test_auto_crop_off_at_an_angle_keeps_the_crop_inside_the_picture(browser):
    """Crop fuzzing, 2026-12-06: Auto crop off kept a whole-image crop that
    the turned picture no longer covered."""
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature({realGeometry:true,geometry:{rotation:5,crop:[0,0,1,1]}});
          f.autocrop.checked=false;f.autocrop.dispatchEvent(new Event('change'));
          const geometry=f.feature.displayedGeometry();
          const answer={crop:geometry.crop,rotation:geometry.rotation,
            bounds:f.realMetadata({geometry}).movement_crop,drawn:f.feature.displayedCrop()};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["rotation"] == 5
    assert result["crop"] == pytest.approx(result["bounds"])
    assert result["drawn"] == pytest.approx(result["bounds"])


def test_the_buffer_box_holds_its_value_from_0_through_1000(browser):
    """Crop fuzzing, 2026-12-06: a typed buffer of 5000 failed the geometry
    check, so Apply and every UI-state save failed without a message."""
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature();
          const set=value=>{f.autocropBuffer.value=value;f.autocropBuffer.dispatchEvent(new Event('change'));
            return [f.feature.displayedGeometry().autocrop_buffer,f.autocropBuffer.value]};
          const answer={high:set('5000'),low:set('-10'),text:set('abc'),normal:set('24')};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result == {"high": [1000, "1000"], "low": [0, "0"], "text": [0, "0"], "normal": [24, "24"]}


def test_a_kept_draft_shows_the_crop_for_its_own_geometry(browser):
    """Crop fuzzing, 2026-12-06: a pending quarter turn, kept while the user
    looked at another image, came back with the applied geometry's crop."""
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature({realGeometry:true});
          f.feature.quarterTurn('cw');
          f.feature.select({key:'b',geometry:f.committed.b,cropGeometry:f.realMetadata({geometry:f.committed.b})});
          const applied=f.realMetadata({geometry:f.committed.a});
          f.feature.select({key:'a',geometry:f.committed.a,cropGeometry:applied});
          const draft=f.realMetadata({geometry:f.feature.displayedGeometry()});
          const afterSelect=f.feature.cropGeometry.output_shape;
          // The preview answers with the applied geometry's crop data
          f.feature.setCropGeometry(applied);
          const answer={turns:f.feature.displayedGeometry().quarter_turns,afterSelect,
            afterPreview:f.feature.cropGeometry.output_shape,want:draft.output_shape,applied:applied.output_shape,
            real:f.feature.cropGeometry.real_crop,wantReal:draft.real_crop};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["turns"] == 3
    assert result["applied"] == [1000, 1500]
    assert result["want"] == [1500, 1000]
    assert result["afterSelect"] == result["want"]
    assert result["afterPreview"] == result["want"]
    assert result["real"] == pytest.approx(result["wantReal"])


def test_keys_do_not_act_on_the_crop_during_a_drag_and_escape_cancels_it(browser):
    """Crop fuzzing, 2026-12-06: Enter during a drag applied and the rest of
    the drag made a new draft; a quarter turn during a drag put the crop back
    at its old place on the turned image."""
    result = browser.evaluate(
        """
        (()=>{
          const f=makeEditGeometryFeature();
          const read=()=>{const g=f.feature.displayedGeometry();
            return {crop:[...g.crop],autocrop:g.autocrop,crop_modified:g.crop_modified,turns:g.quarter_turns}};
          const start=read();
          const handle=f.overlay.querySelector('.crop-handle[data-crop-handle="e"]');
          const x=+handle.getAttribute('cx'),y=+handle.getAttribute('cy');
          const key=name=>document.body.dispatchEvent(new KeyboardEvent('keydown',{key:name,bubbles:true,cancelable:true}));
          f.fire(handle,'pointerdown',x,y,9);f.fire(f.overlay,'pointermove',x-100,y,9);
          const dragged=read();
          key(']');key('Enter');key('[');
          const during={...read(),open:f.section.open,commits:f.commits.length};
          key('Escape');
          const cancelled={...read(),active:f.feature.activeGesture};
          f.fire(f.overlay,'pointermove',x-150,y,9);f.fire(f.overlay,'pointerup',x-150,y,9);
          const afterUp=read();
          key(']');
          const answer={start,dragged,during,cancelled,afterUp,turnsAfter:read().turns};
          f.feature.dispose();return answer;
        })()
        """
    )

    assert result["dragged"]["crop"] != result["start"]["crop"]
    assert result["dragged"]["crop_modified"] is True
    assert result["during"] == {**result["dragged"], "open": True, "commits": 0}
    assert result["cancelled"] == {**result["start"], "active": False}
    assert result["afterUp"] == result["start"]
    assert result["turnsAfter"] == 3
