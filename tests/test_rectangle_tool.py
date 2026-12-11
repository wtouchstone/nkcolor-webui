from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        page.evaluate(
            """
            new Promise((resolve, reject) => {
              if (globalThis.NkcolorRectangleTool) return resolve();
              const script = document.createElement('script');
              script.src = '/static/rectangle-tool.js';
              script.onload = resolve;
              script.onerror = () => reject(new Error('rectangle-tool.js did not load'));
              document.head.append(script);
            })
            """
        )
        yield page


def test_crop_adapter_resizes_every_handle_against_movement_bounds(browser):
    result = browser.evaluate(
        """
        (() => {
          const adapter=NkcolorRectangleTool.createCropRectangleAdapter({
            movementBounds:()=>[.05,.1,.95,.9],
          });
          const state={rect:[.2,.2,.8,.8],rotation:0,autocrop:true,crop_modified:false};
          const points={n:[.5,0],e:[1,.5],s:[.5,1],w:[0,.5],nw:[0,0],ne:[1,0],se:[1,1],sw:[0,1]};
          const answer={};
          for(const [handle,normalized] of Object.entries(points)){
            const drag=adapter.begin({kind:'resize',handle},state,{normalized:[.5,.5],screen:[50,50]},{left:0,top:0,width:100,height:100});
            answer[handle]=adapter.update(drag,{normalized,screen:[normalized[0]*100,normalized[1]*100]},{left:0,top:0,width:100,height:100});
          }
          return answer;
        })()
        """
    )

    expected = {
        "n": [0.2, 0.1, 0.8, 0.8],
        "e": [0.2, 0.2, 0.95, 0.8],
        "s": [0.2, 0.2, 0.8, 0.9],
        "w": [0.05, 0.2, 0.8, 0.8],
        "nw": [0.05, 0.1, 0.8, 0.8],
        "ne": [0.2, 0.1, 0.95, 0.8],
        "se": [0.2, 0.2, 0.95, 0.9],
        "sw": [0.05, 0.2, 0.8, 0.9],
    }
    for handle, rect in expected.items():
        assert result[handle]["rect"] == rect
        assert result[handle]["autocrop"] is False
        assert result[handle]["crop_modified"] is True


def test_crop_move_uses_full_movement_bounds_and_rotation_keeps_crop(browser):
    result = browser.evaluate(
        """
        (() => {
          const rotations=[];
          const adapter=NkcolorRectangleTool.createCropRectangleAdapter({
            movementBounds:()=>[.05,.1,.95,.9],
            constrainRotation:(rotation,rect)=>{rotations.push({rotation,rect:[...rect]});return Math.min(12,rotation)},
          });
          const state={rect:[.2,.2,.6,.6],rotation:0,autocrop:true,crop_modified:false};
          const move=adapter.begin({kind:'move'},state,{normalized:[.4,.4],screen:[40,40]},{left:0,top:0,width:100,height:100});
          const moved=adapter.update(move,{normalized:[0,0],screen:[0,0]},{left:0,top:0,width:100,height:100});
          const rotate=adapter.begin({kind:'rotate'},state,{normalized:[.5,.2],screen:[50,20]},{left:0,top:0,width:100,height:100});
          const rotated=adapter.update(rotate,{normalized:[.8,.5],screen:[80,50]},{left:0,top:0,width:100,height:100});
          return {moved,rotated,rotations};
        })()
        """
    )

    assert result["moved"]["rect"] == pytest.approx([0.05, 0.1, 0.45, 0.5])
    assert {key: value for key, value in result["moved"].items() if key != "rect"} == {
        "rotation": 0,
        "autocrop": False,
        "crop_modified": True,
    }
    assert result["rotated"]["rect"] == [0.2, 0.2, 0.6, 0.6]
    assert result["rotated"]["rotation"] == 12
    assert result["rotated"]["autocrop"] is True
    assert result["rotations"][0]["rect"] == [0.2, 0.2, 0.6, 0.6]


def test_crop_rotation_uses_injected_image_bounds_for_its_center(browser):
    result = browser.evaluate(
        """
        (() => {
          const adapter=NkcolorRectangleTool.createCropRectangleAdapter({
            bounds:()=>({left:120,top:80,width:400,height:200}),
          });
          const state={rect:[.25,.25,.75,.75],rotation:0,autocrop:true,crop_modified:false};
          const drag=adapter.begin(
            {kind:'rotate'},state,{normalized:[.5,.25],screen:[320,130]},
            {left:0,top:0,width:800,height:600},
          );
          return {center:drag.center,startAngle:drag.startAngle};
        })()
        """
    )

    assert result["center"] == [320, 180]
    assert result["startAngle"] == pytest.approx(-1.5707963267948966)


def test_analysis_adapter_moves_and_resizes_every_handle_inside_unit_bounds(browser):
    result = browser.evaluate(
        """
        (() => {
          const adapter=NkcolorRectangleTool.createAnalysisRectangleAdapter({shape:()=>[100,200]});
          const state={rect:[.2,.2,.8,.8]};
          const points={n:[.5,0],e:[1,.5],s:[.5,1],w:[0,.5],nw:[0,0],ne:[1,0],se:[1,1],sw:[0,1]};
          const answer={};
          for(const [handle,normalized] of Object.entries(points)){
            const drag=adapter.begin({kind:'resize',handle},state,{normalized:[.5,.5],screen:[50,50]},{left:0,top:0,width:100,height:100});
            answer[handle]=adapter.update(drag,{normalized,screen:[normalized[0]*100,normalized[1]*100]},{left:0,top:0,width:100,height:100}).rect;
          }
          const move=adapter.begin({kind:'move'},state,{normalized:[.5,.5],screen:[50,50]},{left:0,top:0,width:100,height:100});
          answer.move=adapter.update(move,{normalized:[0,0],screen:[0,0]},{left:0,top:0,width:100,height:100}).rect;
          return answer;
        })()
        """
    )

    expected = {
        "n": [0.2, 0, 0.8, 0.8],
        "e": [0.2, 0.2, 1, 0.8],
        "s": [0.2, 0.2, 0.8, 1],
        "w": [0, 0.2, 0.8, 0.8],
        "nw": [0, 0, 0.8, 0.8],
        "ne": [0.2, 0, 1, 0.8],
        "se": [0.2, 0.2, 1, 1],
        "sw": [0, 0.2, 0.8, 1],
        "move": [0, 0, 0.6, 0.6],
    }
    assert set(result) == set(expected)
    for handle, rect in expected.items():
        assert result[handle] == pytest.approx(rect)


def test_crop_pointer_capture_apply_cancel_and_lost_capture_restore_once(browser):
    result = browser.evaluate(
        """
        (() => {
          const surface=document.createElement('div'),handle=document.createElement('i');
          handle.dataset.cropMove='';surface.append(handle);document.body.append(surface);
          surface.getBoundingClientRect=()=>({left:0,top:0,width:100,height:100});
          const captured=[],released=[];surface.setPointerCapture=id=>captured.push(id);surface.releasePointerCapture=id=>released.push(id);
          let state={rect:[.2,.2,.6,.6],rotation:0,autocrop:true,crop_modified:false};
          const calls={write:0,preview:0,apply:0,cancel:0};
          const tool=new NkcolorRectangleTool.RectangleTool({
            surface,adapter:NkcolorRectangleTool.createCropRectangleAdapter({movementBounds:()=>[0,0,1,1]}),
            read:()=>state,write:value=>{state=value;calls.write++},preview:()=>calls.preview++,
            apply:()=>calls.apply++,cancel:()=>calls.cancel++,
          });
          const fire=(target,type,x,y,id)=>target.dispatchEvent(new PointerEvent(type,{bubbles:true,button:0,clientX:x,clientY:y,pointerId:id}));
          fire(handle,'pointerdown',40,40,7);fire(surface,'pointermove',20,20,7);fire(surface,'pointerup',20,20,7);
          const applied={state,calls:{...calls}};
          fire(handle,'pointerdown',20,20,8);fire(surface,'pointermove',80,80,8);fire(surface,'pointercancel',80,80,8);fire(surface,'lostpointercapture',80,80,8);
          const cancelled={state,calls:{...calls}};
          tool.destroy();surface.remove();return {captured,released,applied,cancelled};
        })()
        """
    )

    assert result["captured"] == [7, 8]
    assert result["released"] == [7, 8]
    assert result["applied"]["calls"]["apply"] == 1
    assert result["applied"]["state"]["autocrop"] is False
    assert result["cancelled"]["state"] == result["applied"]["state"]
    assert result["cancelled"]["calls"]["cancel"] == 1
    assert result["cancelled"]["calls"]["apply"] == 1


def test_analysis_cancel_and_lost_capture_finish_once(browser):
    result = browser.evaluate(
        """
        (() => {
          const surface=document.createElement('div'),handle=document.createElement('i');
          handle.dataset.analysisHandle='se';surface.append(handle);document.body.append(surface);
          surface.getBoundingClientRect=()=>({left:0,top:0,width:100,height:100});surface.setPointerCapture=()=>{};surface.releasePointerCapture=()=>{};
          let state={rect:[.2,.2,.6,.6]};const calls={apply:0,cancel:0};
          const tool=new NkcolorRectangleTool.RectangleTool({surface,adapter:NkcolorRectangleTool.createAnalysisRectangleAdapter(),read:()=>state,write:value=>state=value,preview:()=>{},apply:()=>calls.apply++,cancel:()=>calls.cancel++});
          const fire=(target,type,x,y)=>target.dispatchEvent(new PointerEvent(type,{bubbles:true,button:0,clientX:x,clientY:y,pointerId:4}));
          fire(handle,'pointerdown',60,60);fire(surface,'pointermove',90,90);fire(surface,'pointercancel',90,90);fire(surface,'lostpointercapture',90,90);
          tool.destroy();surface.remove();return {state,calls};
        })()
        """
    )

    assert result == {"state": {"rect": [0.2, 0.2, 0.9, 0.9]}, "calls": {"apply": 1, "cancel": 0}}


def test_100_move_drag_has_fixed_listeners_and_bounded_callbacks(browser):
    result = browser.evaluate(
        """
        (() => {
          const surface=document.createElement('div'),handle=document.createElement('i');handle.dataset.cropMove='';surface.append(handle);document.body.append(surface);
          surface.getBoundingClientRect=()=>({left:0,top:0,width:200,height:100});surface.setPointerCapture=()=>{};surface.releasePointerCapture=()=>{};
          let added=0,removed=0,writes=0,previews=0,applies=0,state={rect:[.2,.2,.4,.4],rotation:0,autocrop:true,crop_modified:false};
          const add=surface.addEventListener.bind(surface),remove=surface.removeEventListener.bind(surface);
          surface.addEventListener=(...args)=>{added++;add(...args)};surface.removeEventListener=(...args)=>{removed++;remove(...args)};
          const states=new Set(),rects=new Set();
          const tool=new NkcolorRectangleTool.RectangleTool({surface,adapter:NkcolorRectangleTool.createCropRectangleAdapter(),read:()=>state,write:value=>{state=value;states.add(value);rects.add(value.rect);writes++},preview:()=>previews++,apply:()=>applies++});
          const fire=(target,type,x,y)=>target.dispatchEvent(new PointerEvent(type,{bubbles:true,button:0,clientX:x,clientY:y,pointerId:3}));
          fire(handle,'pointerdown',40,40);for(let index=0;index<100;index++)fire(surface,'pointermove',41+index,40,3);fire(surface,'pointerup',140,40,3);tool.destroy();surface.remove();
          return {added,removed,writes,previews,applies,stateAllocations:states.size,rectAllocations:rects.size};
        })()
        """
    )

    assert result == {
        "added": 5,
        "removed": 5,
        "writes": 100,
        "previews": 100,
        "applies": 1,
        "stateAllocations": 100,
        "rectAllocations": 100,
    }


def test_a_crop_that_starts_outside_its_bounds_moves_inside_them(browser):
    """Crop fuzzing, 2026-12-06: a start crop wider than the bounds or outside
    them gave a move or resize result past 0..1."""
    result = browser.evaluate(
        """
        (() => {
          const adapter=NkcolorRectangleTool.createCropRectangleAdapter({movementBounds:()=>[.1,.1,.9,.9]});
          const state={rect:[0,0,1,.95],rotation:4,autocrop:false,crop_modified:true};
          const box={left:0,top:0,width:100,height:100};
          const move=adapter.begin({kind:'move'},state,{normalized:[.5,.5],screen:[50,50]},box);
          const resize=adapter.begin({kind:'resize',handle:'e'},state,{normalized:[1,.5],screen:[100,50]},box);
          return {
            move:adapter.update(move,{normalized:[.8,.7],screen:[80,70]},box).rect,
            resize:adapter.update(resize,{normalized:[.6,.5],screen:[60,50]},box).rect,
          };
        })()
        """
    )

    for rect in result.values():
        assert rect[0] >= 0.1 - 1e-9 and rect[1] >= 0.1 - 1e-9
        assert rect[2] <= 0.9 + 1e-9 and rect[3] <= 0.9 + 1e-9
        assert rect[2] > rect[0] and rect[3] > rect[1]
    assert result["resize"] == pytest.approx([0.1, 0.1, 0.6, 0.9])
