"""Real-browser checks for the isolated Pre-calibration feature controller."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

MODULE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "precalibration.js"
)
FRAME_CARD = MODULE.parents[1] / "frame-card.js"
BROWSER_STATE = MODULE.parents[1] / "browser-state.js"
RECTANGLE_TOOL = MODULE.parents[1] / "rectangle-tool.js"
CURVE_EDITOR = MODULE.parents[1] / "curve-editor.js"
HISTOGRAM_VIEW = MODULE.parents[1] / "histogram-view.js"
RANGE_CONTROL = MODULE.parents[1] / "range-control.js"


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-precalibration-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps((MODULE.parents[1] / 'glyphs.js').read_text())})")
        page.evaluate(
            f"(0, eval)({json.dumps((MODULE.parents[1] / 'nikon-evidence.js').read_text())})"
        )
        page.evaluate(
            f"(0, eval)({json.dumps((MODULE.parents[1] / 'frame-status.js').read_text())})"
        )
        page.evaluate(f"(0, eval)({json.dumps(BROWSER_STATE.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(FRAME_CARD.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(RECTANGLE_TOOL.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(CURVE_EDITOR.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(HISTOGRAM_VIEW.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(RANGE_CONTROL.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.makePrecalibrationFeature=(options={})=>{
              const services={captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
                clientEdit:()=>({}),clientEligible:()=>false,thumbnailSource:item=>`server:${item.id}`,
                renderClientThumbnail:()=>Promise.reject(new Error('client rendering is disabled')),
                ...(options.services||{})};
              const components={FrameCard:NkcolorFrameCard.FrameCard,
                KeyedList:NkcolorBrowserState.KeyedList,
                createPrecalModeAdapter:NkcolorFrameCard.createPrecalModeAdapter,
                ...(options.components||{})};
              return new NkcolorPrecalibrationFeature.PrecalibrationFeature({
                ...options,components,services,
              });
            };
            globalThis.makeDensityFeatureFixture=(options={})=>{
              const panel=document.createElement('aside'),controls=document.createElement('section');
              const grid=document.createElement('div'),status=document.createElement('span');
              const toggle=document.createElement('input');toggle.type='checkbox';
              const home=document.createElement('div'),editor=document.createElement('div');
              const channel=document.createElement('select');
              for(const name of ['red','green','blue']){
                const option=document.createElement('option');option.value=name;option.textContent=name;
                channel.append(option);
              }
              const popout=document.createElement('button');popout.textContent='Pop out';
              const plot=document.createElementNS('http://www.w3.org/2000/svg','svg');
              plot.setAttribute('viewBox','0 0 300 220');
              plot.getBoundingClientRect=()=>({left:0,top:0,width:300,height:220});
              plot.setPointerCapture=()=>{};plot.releasePointerCapture=()=>{};
              plot.hasPointerCapture=()=>true;
              const histogram=document.createElementNS('http://www.w3.org/2000/svg','path');
              const line=document.createElementNS('http://www.w3.org/2000/svg','path');
              const probe=document.createElementNS('http://www.w3.org/2000/svg','g');
              const handles=document.createElementNS('http://www.w3.org/2000/svg','g');
              plot.append(histogram,line,probe,handles);
              const add=document.createElement('button'),undo=document.createElement('button');
              const reset=document.createElement('button');
              editor.append(channel,popout,plot,add,undo,reset);home.append(editor);
              panel.append(controls,grid,status,toggle,home);document.body.append(panel);
              const state={curves:{red:[[0,0],[1,1]],green:[[0,.1],[1,.9]],blue:[[0,0],[1,1]]},
                histograms:{red:[0,.5,1],green:[1,.5,0],blue:[0,1,0],bounds:[-.25,2.5]},
                probe:[.5,.25,.75],bounds:null};
              const calls={writes:[],custom:0,rebuild:0,status:[],svg:0,resize:0,disconnect:0};
              class TestResizeObserver{
                constructor(callback){this.callback=callback;options.resizeObserver=this}
                observe(target){this.target=target}
                disconnect(){calls.disconnect++}
              }
              const svg=(name,attributes={})=>{calls.svg++;const node=document.createElementNS(
                'http://www.w3.org/2000/svg',name);for(const [key,value] of Object.entries(attributes))
                node.setAttribute(key,value);return node};
              const services={captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
                readDensityCurve:name=>state.curves[name],
                writeDensityCurve:(name,points)=>{state.curves[name]=points;calls.writes.push([name,JSON.stringify(points)])},
                readDensityHistograms:()=>state.histograms,readDensityProbe:()=>state.probe,
                writeDensityBounds:value=>{state.bounds=value},markDensityCustom:()=>{calls.custom++},
                rebuild:()=>{calls.rebuild++},setStatus:value=>calls.status.push(value),
                createSvgNode:svg,openPopup:options.openPopup,...(options.services||{})};
              const controller=makePrecalibrationFeature({
                elements:{panel,controls,grid,status,clientToggle:toggle,densityPlot:plot,
                  densityCurveLine:line,densityHistogram:histogram,densityHandles:handles,
                  densityProbe:probe,densityChannel:channel,densityAdd:add,densityUndo:undo,
                  densityReset:reset,densityEditor:editor,densityHome:home,densityPopout:popout},
                components:{CurveEditor:NkcolorCurveEditor.CurveEditor,
                  evaluateCurve:NkcolorCurveEditor.evaluateCurve,
                  curveFunctionsEqual:NkcolorCurveEditor.curveFunctionsEqual,
                  HistogramView:NkcolorHistogramView.HistogramView,
                  histogramValueAt:NkcolorHistogramView.histogramValueAt,
                  ResizeObserver:options.ResizeObserver||TestResizeObserver},
                services,
              });
              return{controller,state,calls,elements:{panel,home,editor,channel,popout,plot,
                histogram,line,probe,handles,add,undo,reset,grid}};
            };
            globalThis.makeMatrixPresetFeatureFixture=(options={})=>{
              const panel=document.createElement('aside'),controls=document.createElement('section');
              const grid=document.createElement('div'),status=document.createElement('span');
              const toggle=document.createElement('input');toggle.type='checkbox';
              const matrixHost=document.createElement('div'),presetSelect=document.createElement('select');
              const presetStock=document.createElement('input'),presetDevelopment=document.createElement('input');
              const presetSave=document.createElement('button');
              panel.append(controls,grid,status,toggle,presetSelect,presetStock,presetDevelopment,
                presetSave,matrixHost);document.body.append(panel);
              const state={matrix:[[1,0,0],[0,1,0],[0,0,1]],curves:{red:[[0,0],[1,1]],
                green:[[0,0],[1,1]],blue:[[0,0],[1,1]]}};
              const calls={writes:[],curveWrites:[],custom:0,clear:0,draw:0,rebuild:0,schedule:0,
                batch:0,exact:0,drag:[],status:[],list:0,save:[],serialized:[]};
              const presets=options.presets||[
                {id:'blank',stock:'Any stock',development:'No pre-calibration',
                  curves:{red:[[0,0],[1,1]],green:[[0,0],[1,1]],blue:[[0,0],[1,1]]},
                  matrix:[[1,0,0],[0,1,0],[0,0,1]]},
                {id:'film',stock:'Vision3 250D',development:'ECN-2',
                  curves:{red:[[0,.1],[1,.9]],green:[[0,.2],[1,.8]],blue:[[0,.3],[1,.7]]},
                  matrix:[[1.1,.1,.2],[.3,1.2,.4],[.5,.6,1.3]]},
              ];
              const services={captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
                readMatrix:()=>state.matrix,
                writeMatrix:value=>{state.matrix=value;calls.writes.push(JSON.stringify(value))},
                readDensityCurve:name=>state.curves[name],
                writeDensityCurve:(name,value)=>{state.curves[name]=value;calls.curveWrites.push(name)},
                markDensityCustom:()=>{calls.custom++},clearDensityHistory:()=>{calls.clear++},
                drawDensity:()=>{calls.draw++},rebuild:()=>{calls.rebuild++},
                scheduleSharedState:()=>{calls.schedule++},commitBatchEdits:()=>{calls.batch++},
                updateExactMode:()=>{calls.exact++},onMatrixDrag:value=>calls.drag.push(value),
                requestPresetList:async()=>{calls.list++;if(options.listError)throw new Error(options.listError);
                  return{presets:calls.save.length?[...presets,{id:'saved',stock:'Portra 400',development:'C-41',
                    curves:state.curves,matrix:state.matrix}]:presets}},
                serializePreset:value=>{calls.serialized.push(JSON.parse(JSON.stringify(value)));return{wire:value}},
                requestPresetSave:async payload=>{calls.save.push(payload);if(options.saveError)throw new Error(options.saveError);
                  return{id:'saved',stock:'Portra 400',development:'C-41'}},
                setStatus:value=>calls.status.push(value),
              };
              const controller=makePrecalibrationFeature({
                elements:{panel,controls,grid,status,clientToggle:toggle,matrixHost,presetSelect,
                  presetStock,presetDevelopment,presetSave},
                components:{RangeControl:NkcolorRangeControl.RangeControl},services,
              });
              return{controller,state,calls,presets,elements:{panel,matrixHost,presetSelect,presetStock,
                presetDevelopment,presetSave}};
            };
            """
        )
        yield page


def test_shared_card_components_are_required(browser):
    result = browser.evaluate(
        """
        (()=>{
          const base={FrameCard:NkcolorFrameCard.FrameCard,
            KeyedList:NkcolorBrowserState.KeyedList,
            createPrecalModeAdapter:NkcolorFrameCard.createPrecalModeAdapter};
          return Object.keys(base).map(missing=>{
            const panel=document.createElement('aside'),controls=document.createElement('section');
            const grid=document.createElement('div'),status=document.createElement('span');
            const clientToggle=document.createElement('input');
            const components={...base};delete components[missing];
            try{
              new NkcolorPrecalibrationFeature.PrecalibrationFeature({
                elements:{panel,controls,grid,status,clientToggle},components,
                services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
                  clientEdit:()=>({}),clientEligible:()=>false,thumbnailSource:()=>'',
                  renderClientThumbnail:async()=>''},
              });
              return '';
            }catch(error){return error.message}
          });
        })()
        """
    )

    assert result == [
        "PrecalibrationFeature needs a FrameCard service.",
        "PrecalibrationFeature needs a KeyedList service.",
        "PrecalibrationFeature needs a createPrecalModeAdapter service.",
    ]


def test_mounts_the_shared_controls_once_and_waits_until_active(browser):
    result = browser.evaluate(
        """
        (() => {
          const panel=document.createElement('aside'), oldHome=document.createElement('div');
          const controls=document.createElement('section'),grid=document.createElement('div');
          const status=document.createElement('span'),toggle=document.createElement('input');
          toggle.type='checkbox';oldHome.append(controls);document.body.append(oldHome,panel);
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{}},
            initialClientEnabled:true,
          });
          const identity=panel.firstElementChild===controls;
          controller.update({scanFrames:[],libraryItems:[]});
          const inactiveRenders=grid.childElementCount;
          controller.setActive(true);controller.setActive(true);
          const answer={identity,oldChildren:oldHome.childElementCount,toggle:toggle.checked,
            inactiveRenders,renders:grid.childElementCount,active:panel.classList.contains('active')};
          controller.dispose();oldHome.remove();panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "identity": True,
        "oldChildren": 0,
        "toggle": True,
        "inactiveRenders": 0,
        "renders": 1,
        "active": True,
    }


def test_roll_cards_follow_scan_order_then_add_unmatched_project_images(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';document.body.append(panel);
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{
              captureForFrame:(frame,model)=>model.libraryItems.find(item=>item.id===frame.captureId),
              clientEdit:item=>({capture:item.id}),
              clientEligible:(item,_edit,enabled)=>enabled&&!!item.clientEligible,
              thumbnailSource:item=>`server:${item.id}`,
              renderClientThumbnail:async item=>`client:${item.id}`,
              selectItem:()=>{},loadHistogram:()=>{},
            },initialClientEnabled:true,
          });
          controller.update({
            scanFrames:[{frame:1,captureId:'a'},{frame:2,captureId:'b'}],
            libraryItems:[
              {id:'c',process:'ready',cache_ready:true,clientEligible:true},
              {id:'b',process:'ready',cache_ready:true,clientEligible:false},
              {id:'a',process:'ready',cache_ready:true,clientEligible:true},
              {id:'pending',process:'pending',cache_ready:false},
              {id:'bad',process:'unreadable',cache_ready:false},
            ],
          });
          controller.setActive(true);
          await new Promise(resolve=>setTimeout(resolve,0));
          const views=controller.refresh().map(view=>({key:view.key,itemId:view.captureId,
            logicalFrame:view.frame??null,clientEdit:Boolean(view.clientEdit)}));
          const answer={views,status:status.textContent};
          controller.dispose();panel.remove();return answer;
        })()
        """
    )

    assert result["views"] == [
        {"key": "frame:1", "itemId": "a", "logicalFrame": 1, "clientEdit": True},
        {"key": "frame:2", "itemId": "b", "logicalFrame": 2, "clientEdit": False},
        {"key": "capture:c", "itemId": "c", "logicalFrame": None, "clientEdit": True},
        {
            "key": "capture:pending",
            "itemId": "pending",
            "logicalFrame": None,
            "clientEdit": False,
        },
        {"key": "capture:bad", "itemId": "bad", "logicalFrame": None, "clientEdit": False},
    ]
    assert result["status"] == "3 of 5 images ready · this device · 1 server fallback"


def test_one_frame_redraws_without_the_others(browser):
    """Defect, 2026-11-21: a light click redrew every card of the roll; the
    light changes only that frame's conversion."""
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';document.body.append(panel);
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{
              captureForFrame:(frame,model)=>model.libraryItems.find(item=>item.id===frame.captureId),
              clientEdit:item=>({capture:item.id}),
              clientEligible:()=>true,
              thumbnailSource:item=>`server:${item.id}`,
              renderClientThumbnail:async item=>`client:${item.id}`,
              selectItem:()=>{},loadHistogram:()=>{},
            },initialClientEnabled:true,
          });
          controller.update({scanFrames:[],libraryItems:[
            {id:'a',process:'ready',cache_ready:true},{id:'b',process:'ready',cache_ready:true}]});
          controller.setActive(true);
          await new Promise(resolve=>setTimeout(resolve,0));
          const sources=()=>Object.fromEntries(controller.refresh().map(view=>[view.captureId,view.image.source]));
          const before=sources();
          controller.invalidateCapture('b');
          const after=sources();
          controller.dispose();panel.remove();
          return {aSame:before.a===after.a,bChanged:before.b!==after.b};
        })()
        """
    )
    assert result == {"aSame": True, "bChanged": True}


def test_a_curve_change_draws_the_cards_again(browser):
    """Defect, 2026-11-25 (500T London roll): "precal thumbnails not matching
    edit tab thumbnails". A card's key held no part of its edit, so a curve
    change left the card on its first render while the Edit thumbnail
    followed the edit."""
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';document.body.append(panel);
          let curve=[[0,0],[1,1]],rebuilds=0;
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{
              captureForFrame:(frame,model)=>model.libraryItems.find(item=>item.id===frame.captureId),
              clientEdit:item=>({capture:item.id,curve}),
              clientEligible:()=>true,
              thumbnailSource:item=>`server:${item.id}`,
              renderClientThumbnail:async item=>`client:${item.id}`,
              selectItem:()=>{},loadHistogram:()=>{},
              rebuild:()=>{rebuilds+=1},
            },initialClientEnabled:true,
          });
          controller.update({scanFrames:[],libraryItems:[
            {id:'a',process:'ready',cache_ready:true},{id:'b',process:'ready',cache_ready:true}]});
          controller.setActive(true);
          await new Promise(resolve=>setTimeout(resolve,0));
          const sources=()=>Object.fromEntries(controller.refresh().map(view=>[view.captureId,view.image.source]));
          const before=sources(),same=sources();
          curve=[[0,0],[.5,.6],[1,1]];
          controller._rebuild();
          const after=sources();
          controller.dispose();panel.remove();
          return {stable:before.a===same.a&&before.b===same.b,
            aChanged:before.a!==after.a,bChanged:before.b!==after.b,rebuilds};
        })()
        """
    )
    assert result == {"stable": True, "aChanged": True, "bChanged": True, "rebuilds": 1}


def test_client_toggle_persists_clears_sources_and_refreshes_cards(browser):
    result = browser.evaluate(
        """
        (()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';document.body.append(panel);
          const saved=[],contexts=[];let cleared=0,invalidated=0,renders=0,controller;
          controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{
              captureForFrame:()=>null,
              clientEdit:item=>({capture:item.id}),
              clientEligible:(_item,_edit,enabled)=>{contexts.push([enabled,controller.generation]);return enabled},
              thumbnailSource:item=>{renders++;return `server:${item.id}`},
              renderClientThumbnail:async item=>`client:${item.id}`,
              selectItem:()=>{},loadHistogram:()=>{},
              persistClientEnabled:value=>saved.push(value),
              clearClientSources:()=>{cleared++},invalidate:()=>{invalidated++},
            },initialClientEnabled:false,
          });
          controller.update({scanFrames:[],libraryItems:[{id:'a',process:'ready',cache_ready:true}]});
          controller.setActive(true);renders=0;contexts.length=0;
          toggle.checked=true;toggle.dispatchEvent(new Event('change',{bubbles:true}));
          const enabled={enabled:controller.clientEnabled,generation:controller.generation,status:status.textContent};
          toggle.checked=false;toggle.dispatchEvent(new Event('change',{bubbles:true}));
          const disabled={enabled:controller.clientEnabled,generation:controller.generation,status:status.textContent};
          const answer={saved,cleared,invalidated,renders,contexts,enabled,disabled};
          controller.dispose();toggle.checked=true;toggle.dispatchEvent(new Event('change',{bubbles:true}));
          answer.afterDispose={saved:[...saved],renders};panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "saved": [True, False],
        "cleared": 1,
        "invalidated": 2,
        "renders": 2,
        "contexts": [[True, 1], [False, 2]],
        "enabled": {
            "enabled": True,
            "generation": 1,
            "status": "1 of 1 images ready · this device",
        },
        "disabled": {
            "enabled": False,
            "generation": 2,
            "status": "1 of 1 images ready · server previews",
        },
        "afterDispose": {"saved": [True, False], "renders": 2},
    }


def test_selected_image_owns_the_histogram_source_and_loads_once(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';document.body.append(panel);
          const histogramLoads=[];let resolveHistogram;
          const histogramPromise=new Promise(resolve=>{resolveHistogram=resolve});
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{
              captureForFrame:()=>null,selectItem:()=>{},
              hasHistogram:(id,model)=>model.histogramCaptureId===id,
              loadHistogram:id=>{histogramLoads.push(id);return histogramPromise},
            },
          });
          controller.update({scanFrames:[],libraryItems:[{id:'a',process:'ready',cache_ready:true}],
            editorAvailable:true,activeCaptureId:'a',histogramCaptureId:null});
          controller.setActive(true);controller.refresh();controller.update(controller.model);
          await new Promise(resolve=>setTimeout(resolve,0));
          const pending=[...histogramLoads];
          resolveHistogram();await histogramPromise;await new Promise(resolve=>setTimeout(resolve,0));
          controller.update({...controller.model,histogramCaptureId:'a'});
          await new Promise(resolve=>setTimeout(resolve,0));
          const answer={pending,afterReady:[...histogramLoads]};
          controller.dispose();panel.remove();return answer;
        })()
        """
    )

    assert result == {"pending": ["a"], "afterReady": ["a"]}


def test_new_selection_cancels_the_old_histogram_request(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';document.body.append(panel);
          const loads=[],cancelled=[];
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{
              captureForFrame:()=>null,selectItem:()=>{},hasHistogram:()=>false,
              loadHistogram:id=>{loads.push(id);return{promise:new Promise(()=>{}),cancel:()=>cancelled.push(id)}},
            },
          });
          const items=[{id:'a',process:'ready',cache_ready:true},{id:'b',process:'ready',cache_ready:true}];
          controller.update({scanFrames:[],libraryItems:items,editorAvailable:true,activeCaptureId:'a'});
          controller.setActive(true);await new Promise(resolve=>setTimeout(resolve,0));
          controller.update({...controller.model,activeCaptureId:'b'});
          await new Promise(resolve=>setTimeout(resolve,0));
          const answer={loads:[...loads],beforeDispose:[...cancelled]};
          controller.dispose();answer.afterDispose=[...cancelled];panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "loads": ["a", "b"],
        "beforeDispose": ["a"],
        "afterDispose": ["a", "b"],
    }


def test_first_ready_image_is_selected_once_across_a_tab_switch(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';document.body.append(panel);
          const selected=[];let resolveSelection;
          const selectionPromise=new Promise(resolve=>{resolveSelection=resolve});
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{
              captureForFrame:()=>null,
              selectItem:(item,showEditor)=>{selected.push([item.id,showEditor]);return selectionPromise},
              loadHistogram:()=>{},
            },
          });
          controller.update({scanFrames:[],libraryItems:[
            {id:'pending',process:'pending',cache_ready:false},
            {id:'ready',process:'ready',cache_ready:true},
            {id:'later',process:'ready',cache_ready:true},
          ],editorAvailable:false,activeCaptureId:null,selectionActive:false});
          controller.setActive(true);controller.refresh();
          await new Promise(resolve=>setTimeout(resolve,0));
          controller.setActive(false);controller.setActive(true);controller.refresh();
          await new Promise(resolve=>setTimeout(resolve,0));
          const during=[...selected];
          controller.setActive(false);resolveSelection();await selectionPromise;
          await new Promise(resolve=>setTimeout(resolve,0));
          const answer={during,after:[...selected],pending:controller.sourcePending,active:controller.active};
          controller.dispose();panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "during": [["ready", False]],
        "after": [["ready", False]],
        "pending": False,
        "active": False,
    }


def test_refresh_keeps_keyed_cards_focus_and_scroll_position(browser):
    result = browser.evaluate(
        """
        (()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          Object.assign(grid.style,{height:'40px',overflow:'auto'});document.body.append(panel);panel.append(grid);
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{}},
          });
          const items=Array.from({length:8},(_,index)=>({id:`id-${index}`,name:`Frame ${index}`,process:'ready',cache_ready:true}));
          controller.update({scanFrames:[],libraryItems:items});controller.setActive(true);
          const first=controller.card('capture:id-4').element;first.focus();grid.scrollTop=75;
          controller.update({scanFrames:[],libraryItems:items.map(item=>({...item,name:`${item.name} updated`}))});
          const answer={same:first===controller.card('capture:id-4').element,
            focused:document.activeElement===first,scrollTop:grid.scrollTop,
            text:first.querySelector('[data-frame-role="caption"]').textContent,
            count:grid.children.length};
          controller.dispose();panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "same": True,
        "focused": True,
        "scrollTop": 75,
        "text": "Frame 4 updated",
        "count": 8,
    }


def test_empty_roll_uses_the_precalibration_empty_state(browser):
    result = browser.evaluate(
        """
        (()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';document.body.append(panel);panel.append(grid);
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{}},
          });
          controller.update({scanFrames:[],libraryItems:[]});controller.setActive(true);
          const empty=grid.firstElementChild;
          const answer={className:empty.className,listKey:empty.dataset.listKey,
            renderKey:empty.dataset.renderKey,text:empty.textContent,status:status.textContent};
          controller.dispose();panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "className": "precalibration-empty",
        "listKey": "empty",
        "renderKey": "empty",
        "text": "Open a folder or scan frames to compare the roll.",
        "status": "No images are ready.",
    }


def test_owned_cards_keep_identity_scroll_selection_and_choose_client_or_server(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          Object.assign(grid.style,{height:'40px',overflow:'auto'});
          panel.append(controls,grid,status,toggle);document.body.append(panel);
          const serverLoads=[],releases=[],selected=[],clientLoads=[];
          const items=Array.from({length:7},(_,index)=>({
            id:`capture-${index}`,name:`Image ${index}`,process:'ready',cache_ready:true,
            nikon_available:index===3,
          }));
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            components:{
              FrameCard:NkcolorFrameCard.FrameCard,
              KeyedList:NkcolorBrowserState.KeyedList,
              createPrecalModeAdapter:NkcolorFrameCard.createPrecalModeAdapter,
            },
            thumbnails:{
              load:(image,source)=>{serverLoads.push(source);image.dataset.serverSource=source},
              release:image=>releases.push(image.dataset.serverSource||''),
              whenVisible:(_image,action)=>{action();return()=>{}},
            },
            services:{
              captureForFrame:(frame,model)=>model.libraryItems.find(item=>item.id===frame.captureId),
              clientEdit:item=>({capture:item.id}),
              clientEligible:(item,_edit,enabled)=>enabled&&item.nikon_available,
              thumbnailSource:item=>`server:${item.id}`,
              renderClientThumbnail:async item=>{clientLoads.push(item.id);return `client:${item.id}`},
              selectItem:(item,showEditor)=>selected.push([item.id,showEditor]),
              loadHistogram:()=>{},
            },
            initialClientEnabled:true,
          });
          controller.update({
            scanFrames:[{index:9,frame:4,captureId:'capture-3',preview_capture_id:'capture-3'}],
            libraryItems:items,activeCaptureId:'capture-3',editorAvailable:true,
            histogramCaptureId:'capture-3',
          });
          controller.setActive(true);
          await new Promise(resolve=>setTimeout(resolve,0));
          const card=controller.card('frame:9'),image=card.element.querySelector('img');
          card.element.focus();grid.scrollTop=73;
          items[3].name='Updated';
          controller.update({...controller.model,libraryItems:items});
          card.element.click();
          const answer={
            same:card===controller.card('frame:9'),
            sameNode:card.element===controller.card('frame:9').element,
            focused:document.activeElement===card.element,
            scrollTop:grid.scrollTop,
            active:card.element.classList.contains('active'),
            clientSource:image.dataset.clientPrecalSource,
            clientLoads:[...clientLoads],
            serverLoads:[...serverLoads],
            selected,
            size:controller.size,
          };
          controller.dispose();panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "same": True,
        "sameNode": True,
        "focused": True,
        "scrollTop": 73,
        "active": True,
        "clientSource": "client:capture-3",
        "clientLoads": ["capture-3"],
        "serverLoads": [
            "server:capture-0",
            "server:capture-1",
            "server:capture-2",
            "server:capture-4",
            "server:capture-5",
            "server:capture-6",
        ],
        "selected": [["capture-3", False]],
        "size": 7,
    }


def test_owned_card_rejects_a_late_client_image_after_capture_replacement(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          panel.append(controls,grid,status,toggle);document.body.append(panel);
          const pending=new Map(),aborted=[];
          const makeItem=id=>({id,name:id,process:'ready',cache_ready:true,nikon_available:true});
          let items=[makeItem('preview')];
          const frames=[{index:2,frame:3,captureId:'preview',preview_capture_id:'preview'}];
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            components:{
              FrameCard:NkcolorFrameCard.FrameCard,
              KeyedList:NkcolorBrowserState.KeyedList,
              createPrecalModeAdapter:NkcolorFrameCard.createPrecalModeAdapter,
            },
            thumbnails:{load:(image,source)=>{image.dataset.serverSource=source},release:()=>{},
              whenVisible:(_image,action)=>{action();return()=>{}}},
            services:{
              captureForFrame:(frame,model)=>model.libraryItems.find(item=>item.id===frame.captureId),
              clientEdit:item=>({capture:item.id}),clientEligible:()=>true,
              thumbnailSource:item=>`server:${item.id}`,
              renderClientThumbnail:(item,_edit,_generation,{signal})=>new Promise(resolve=>{
                pending.set(item.id,resolve);signal?.addEventListener('abort',()=>aborted.push(item.id));
              }),
              selectItem:()=>{},loadHistogram:()=>{},
            },initialClientEnabled:true,
          });
          controller.update({scanFrames:frames,libraryItems:items});controller.setActive(true);
          const card=controller.card('frame:2'),node=card.element,image=node.querySelector('img');
          items=[makeItem('scan')];frames[0]={...frames[0],captureId:'scan',scan_capture_id:'scan'};
          controller.update({scanFrames:frames,libraryItems:items});
          pending.get('scan')('client:scan');await new Promise(resolve=>setTimeout(resolve,0));
          pending.get('preview')('client:preview');await new Promise(resolve=>setTimeout(resolve,0));
          const answer={sameNode:node===controller.card('frame:2').element,
            captureId:node.dataset.captureId,source:image.dataset.clientPrecalSource,
            aborted:[...aborted]};
          controller.dispose();panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "sameNode": True,
        "captureId": "scan",
        "source": "client:scan",
        "aborted": ["preview"],
    }


def test_owned_object_url_store_releases_client_card_urls(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const stores=[];
          class TrackingStore{
            constructor(){this.values=new Map();this.events=[];stores.push(this)}
            get size(){return this.values.size}
            set(key,value){const url=`blob:${key}:${value.label}`;const previous=this.values.get(key);
              this.values.set(key,url);this.events.push(['set',key,url]);
              if(previous)this.events.push(['revoke',previous]);return url}
            delete(key){const url=this.values.get(key);if(!url)return false;this.values.delete(key);
              this.events.push(['delete',key,url]);return true}
            clear(){for(const [key,url] of this.values)this.events.push(['delete',key,url]);
              this.values.clear();this.events.push(['clear']);}
          }
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          panel.append(controls,grid,status,toggle);document.body.append(panel);
          const serverLoads=[];
          const item={id:'capture-a',name:'Frame A',process:'ready',cache_ready:true,nikon_available:true};
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            components:{FrameCard:NkcolorFrameCard.FrameCard,KeyedList:NkcolorBrowserState.KeyedList,
              createPrecalModeAdapter:NkcolorFrameCard.createPrecalModeAdapter,ObjectUrlStore:TrackingStore},
            thumbnails:{load:(_image,source)=>serverLoads.push(source),release:()=>{},
              whenVisible:(_image,action)=>{action();return()=>{}}},
            services:{captureForFrame:()=>null,clientEdit:()=>({}),
              clientEligible:(_item,_edit,enabled)=>enabled,
              thumbnailSource:()=>`server:${item.id}`,
              renderClientThumbnail:async()=>({label:'client-a'}),selectItem:()=>{},loadHistogram:()=>{}},
            initialClientEnabled:true,
          });
          controller.update({scanFrames:[],libraryItems:[item]});controller.setActive(true);
          await new Promise(resolve=>setTimeout(resolve,0));
          const image=controller.card('capture:capture-a').element.querySelector('img'),store=stores[0];
          const loaded={source:image.dataset.clientPrecalSource,size:store.size,events:[...store.events]};
          controller.setClientProcessing(false);await new Promise(resolve=>setTimeout(resolve,0));
          const disabled={size:store.size,events:[...store.events],serverLoads:[...serverLoads]};
          controller.dispose();
          const disposed={size:store.size,events:[...store.events]};panel.remove();
          return{loaded,disabled,disposed,stores:stores.length};
        })()
        """
    )

    assert result == {
        "loaded": {
            "source": "blob:precal-card:1:client-a",
            "size": 1,
            "events": [["set", "precal-card:1", "blob:precal-card:1:client-a"]],
        },
        "disabled": {
            "size": 0,
            "events": [
                ["set", "precal-card:1", "blob:precal-card:1:client-a"],
                ["delete", "precal-card:1", "blob:precal-card:1:client-a"],
            ],
            "serverLoads": ["server:capture-a"],
        },
        "disposed": {
            "size": 0,
            "events": [
                ["set", "precal-card:1", "blob:precal-card:1:client-a"],
                ["delete", "precal-card:1", "blob:precal-card:1:client-a"],
                ["clear"],
            ],
        },
        "stores": 1,
    }


def test_analysis_image_load_draws_saved_rectangle_in_source_pixels(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          const unavailable=document.createElement('div'),viewer=document.createElement('div');
          const image=document.createElement('img'),overlay=document.createElement('div');
          const rectangle=document.createElement('div'),readout=document.createElement('span');
          const reset=document.createElement('button');
          rectangle.dataset.analysisHandle='move';overlay.append(rectangle);viewer.append(image,overlay);
          panel.append(controls,grid,status,toggle,unavailable,viewer,readout,reset);document.body.append(panel);
          let saved=[.2,.25,.7,.8];const created=[],released=[];
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle,analysisUnavailable:unavailable,
              analysisViewer:viewer,analysisImage:image,analysisOverlay:overlay,
              analysisRectangle:rectangle,analysisReadout:readout,analysisReset:reset},
            components:{RectangleTool:NkcolorRectangleTool.RectangleTool,
              createAnalysisRectangleAdapter:NkcolorRectangleTool.createAnalysisRectangleAdapter},
            services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
              readAnalysisRect:()=>saved,
              writeAnalysisRect:value=>{saved=value},
              requestAnalysis:async id=>({captureId:id,shape:[100,200],rect:[.1,.1,.9,.9],blob:{id}}),
              createAnalysisUrl:blob=>{const url=`blob:${blob.id}`;created.push(url);return url},
              releaseAnalysisUrl:url=>released.push(url),
            },
          });
          controller.update({activeCaptureId:'capture-a',editorAvailable:true,
            libraryItems:[{id:'capture-a',nikon_available:true}],analysisRect:saved});
          const rectangleNode=rectangle,imageNode=image;
          const loaded=await controller.loadAnalysis();
          const cached=await controller.loadAnalysis();
          const answer={loaded,cached,sameRectangle:rectangle===rectangleNode,sameImage:image===imageNode,
            source:image.getAttribute('src'),visible:!viewer.classList.contains('hidden'),
            unavailable:unavailable.classList.contains('hidden'),style:{left:rectangle.style.left,
              top:rectangle.style.top,width:rectangle.style.width,height:rectangle.style.height},
            readout:readout.textContent,resetDisabled:reset.disabled,created:[...created],released:[...released]};
          controller.dispose();panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "loaded": True,
        "cached": True,
        "sameRectangle": True,
        "sameImage": True,
        "source": "blob:capture-a",
        "visible": True,
        "unavailable": True,
        "style": {"left": "20%", "top": "25%", "width": "50%", "height": "55%"},
        "readout": "100 × 55 px · 40, 25",
        "resetDisabled": False,
        "created": ["blob:capture-a"],
        "released": [],
    }


def test_owned_object_url_store_replaces_and_clears_analysis_image(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const stores=[];
          class TrackingStore{
            constructor(){this.values=new Map();this.events=[];stores.push(this)}
            get size(){return this.values.size}
            set(key,value){const url=`blob:${key}:${value.label}`;const previous=this.values.get(key);
              this.values.set(key,url);this.events.push(['set',key,url]);
              if(previous)this.events.push(['revoke',previous]);return url}
            delete(key){const url=this.values.get(key);if(!url)return false;this.values.delete(key);
              this.events.push(['delete',key,url]);return true}
            clear(){for(const [key,url] of this.values)this.events.push(['delete',key,url]);
              this.values.clear();this.events.push(['clear']);}
          }
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          const unavailable=document.createElement('div'),viewer=document.createElement('div');
          const image=document.createElement('img'),overlay=document.createElement('div');
          const rectangle=document.createElement('div'),readout=document.createElement('span');
          const reset=document.createElement('button');rectangle.dataset.analysisHandle='move';
          overlay.append(rectangle);viewer.append(image,overlay);
          panel.append(controls,grid,status,toggle,unavailable,viewer,readout,reset);document.body.append(panel);
          let request=0;
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle,analysisUnavailable:unavailable,
              analysisViewer:viewer,analysisImage:image,analysisOverlay:overlay,
              analysisRectangle:rectangle,analysisReadout:readout,analysisReset:reset},
            components:{RectangleTool:NkcolorRectangleTool.RectangleTool,
              createAnalysisRectangleAdapter:NkcolorRectangleTool.createAnalysisRectangleAdapter,
              ObjectUrlStore:TrackingStore},
            services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
              readAnalysisRect:()=>null,writeAnalysisRect:()=>{},
              requestAnalysis:async id=>({captureId:id,shape:[10,10],rect:[0,0,1,1],
                blob:{label:`analysis-${++request}`}})},
          });
          controller.update({activeCaptureId:'capture-a',editorAvailable:true,
            libraryItems:[{id:'capture-a',nikon_available:true}]});
          await controller.loadAnalysis();await controller.loadAnalysis(true);
          const store=stores[0],replaced={source:image.getAttribute('src'),size:store.size,
            events:[...store.events]};
          controller.clearAnalysis();
          const cleared={source:image.getAttribute('src'),size:store.size,events:[...store.events]};
          controller.dispose();
          const disposed={size:store.size,events:[...store.events]};panel.remove();
          return{replaced,cleared,disposed,stores:stores.length};
        })()
        """
    )

    assert result == {
        "replaced": {
            "source": "blob:analysis-image:analysis-2",
            "size": 1,
            "events": [
                ["set", "analysis-image", "blob:analysis-image:analysis-1"],
                ["set", "analysis-image", "blob:analysis-image:analysis-2"],
                ["revoke", "blob:analysis-image:analysis-1"],
            ],
        },
        "cleared": {
            "source": None,
            "size": 0,
            "events": [
                ["set", "analysis-image", "blob:analysis-image:analysis-1"],
                ["set", "analysis-image", "blob:analysis-image:analysis-2"],
                ["revoke", "blob:analysis-image:analysis-1"],
                ["delete", "analysis-image", "blob:analysis-image:analysis-2"],
            ],
        },
        "disposed": {
            "size": 0,
            "events": [
                ["set", "analysis-image", "blob:analysis-image:analysis-1"],
                ["set", "analysis-image", "blob:analysis-image:analysis-2"],
                ["revoke", "blob:analysis-image:analysis-1"],
                ["delete", "analysis-image", "blob:analysis-image:analysis-2"],
                ["clear"],
            ],
        },
        "stores": 1,
    }


def test_analysis_drag_previews_each_move_and_completes_once_then_reset_matches(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          const unavailable=document.createElement('div'),viewer=document.createElement('div');
          const image=document.createElement('img'),overlay=document.createElement('div');
          const rectangle=document.createElement('div'),handle=document.createElement('span');
          const readout=document.createElement('span'),reset=document.createElement('button');
          rectangle.dataset.analysisHandle='move';handle.dataset.analysisHandle='se';rectangle.append(handle);
          overlay.append(rectangle);viewer.append(image,overlay);
          panel.append(controls,grid,status,toggle,unavailable,viewer,readout,reset);document.body.append(panel);
          overlay.getBoundingClientRect=()=>({left:0,top:0,width:100,height:100});
          overlay.setPointerCapture=()=>{};overlay.releasePointerCapture=()=>{};
          let saved=null;const writes=[],events=[],calls={save:0,schedule:0,exact:0,rebuild:0};
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle,analysisUnavailable:unavailable,
              analysisViewer:viewer,analysisImage:image,analysisOverlay:overlay,
              analysisRectangle:rectangle,analysisReadout:readout,analysisReset:reset},
            components:{RectangleTool:NkcolorRectangleTool.RectangleTool,
              createAnalysisRectangleAdapter:NkcolorRectangleTool.createAnalysisRectangleAdapter},
            services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
              readAnalysisRect:()=>saved,
              writeAnalysisRect:value=>{saved=value;writes.push(value&&[...value])},
              requestAnalysis:async id=>({captureId:id,shape:[100,100],rect:[.1,.2,.5,.6],blob:id}),
              createAnalysisUrl:value=>`blob:${value}`,releaseAnalysisUrl:()=>{},
              saveAnalysisRect:()=>{calls.save++},scheduleSharedState:()=>{calls.schedule++},
              updateExactMode:()=>{calls.exact++},rebuild:()=>{calls.rebuild++},
              onAnalysisEditing:value=>events.push(value),
            },
          });
          controller.update({activeCaptureId:'capture-a',editorAvailable:true,
            libraryItems:[{id:'capture-a',nikon_available:true}]});
          await controller.loadAnalysis();
          let draws=0;const drawAnalysis=controller.drawAnalysis.bind(controller);
          controller.drawAnalysis=()=>{draws++;return drawAnalysis()};
          const fire=(target,type,x,y)=>target.dispatchEvent(new PointerEvent(type,{bubbles:true,
            button:0,clientX:x,clientY:y,pointerId:7}));
          fire(handle,'pointerdown',50,60);fire(overlay,'pointermove',60,70);
          const live={style:[rectangle.style.width,rectangle.style.height],calls:{...calls},
            writes:writes.length,draws};
          fire(overlay,'pointermove',70,80);fire(overlay,'pointerup',70,80);
          const completed={saved:[...saved],calls:{...calls},writes:writes.length,draws,events:[...events]};
          reset.click();
          const resetResult={saved,calls:{...calls},events:[...events],readout:readout.textContent,
            style:[rectangle.style.left,rectangle.style.top,rectangle.style.width,rectangle.style.height],
            disabled:reset.disabled,draws};
          controller.dispose();panel.remove();return{live,completed,resetResult};
        })()
        """
    )

    assert result["live"] == {
        "style": ["50%", "50%"],
        "calls": {"save": 0, "schedule": 0, "exact": 1, "rebuild": 0},
        "writes": 1,
        "draws": 1,
    }
    assert result["completed"] == {
        "saved": [0.1, 0.2, 0.7, 0.8],
        "calls": {"save": 1, "schedule": 1, "exact": 3, "rebuild": 1},
        "writes": 2,
        "draws": 2,
        "events": [True, False],
    }
    assert result["resetResult"] == {
        "saved": None,
        "calls": {"save": 2, "schedule": 2, "exact": 5, "rebuild": 2},
        "events": [True, False],
        "readout": "40 × 40 px · 10, 20",
        "style": ["10%", "20%", "40%", "40%"],
        "disabled": True,
        "draws": 3,
    }


def test_analysis_requests_abort_reject_stale_capture_and_dispose_all_resources(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          const unavailable=document.createElement('div'),viewer=document.createElement('div');
          const image=document.createElement('img'),overlay=document.createElement('div');
          const rectangle=document.createElement('div'),readout=document.createElement('span');
          const reset=document.createElement('button');rectangle.dataset.analysisHandle='move';
          overlay.append(rectangle);viewer.append(image,overlay);
          panel.append(controls,grid,status,toggle,unavailable,viewer,readout,reset);document.body.append(panel);
          const pending=new Map(),aborted=[],released=[],editing=[];
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle,analysisUnavailable:unavailable,
              analysisViewer:viewer,analysisImage:image,analysisOverlay:overlay,
              analysisRectangle:rectangle,analysisReadout:readout,analysisReset:reset},
            components:{RectangleTool:NkcolorRectangleTool.RectangleTool,
              createAnalysisRectangleAdapter:NkcolorRectangleTool.createAnalysisRectangleAdapter},
            services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
              readAnalysisRect:()=>null,writeAnalysisRect:()=>{},
              requestAnalysis:(id,{signal})=>new Promise(resolve=>{
                pending.set(id,resolve);signal?.addEventListener('abort',()=>aborted.push(id));
              }),createAnalysisUrl:value=>`blob:${value}`,releaseAnalysisUrl:url=>released.push(url),
              onAnalysisEditing:value=>editing.push(value),
            },
          });
          controller.update({activeCaptureId:'old',editorAvailable:true,
            libraryItems:[{id:'old',nikon_available:true},{id:'new',nikon_available:true}]});
          const oldLoad=controller.loadAnalysis();
          controller.update({activeCaptureId:'new',editorAvailable:true,
            libraryItems:[{id:'old',nikon_available:true},{id:'new',nikon_available:true}]});
          const newLoad=controller.loadAnalysis();
          pending.get('old')({captureId:'old',shape:[10,10],rect:[0,0,1,1],blob:'old'});
          await oldLoad;
          pending.get('new')({captureId:'new',shape:[20,30],rect:[.1,.1,.9,.9],blob:'new'});
          await newLoad;
          const beforeDispose={source:image.getAttribute('src'),capture:controller.analysisCaptureId,
            aborted:[...aborted],released:[...released]};
          controller.loadAnalysis(true);controller.dispose();
          await new Promise(resolve=>setTimeout(resolve,0));
          const afterDispose={aborted:[...aborted],released:[...released],source:image.getAttribute('src'),
            hidden:viewer.classList.contains('hidden'),editing:[...editing],resetHandler:reset.onclick===null};
          panel.remove();return{beforeDispose,afterDispose};
        })()
        """
    )

    assert result["beforeDispose"] == {
        "source": "blob:new",
        "capture": "new",
        "aborted": ["old"],
        "released": [],
    }
    assert result["afterDispose"] == {
        "aborted": ["old", "new"],
        "released": ["blob:new"],
        "source": None,
        "hidden": True,
        "editing": [False, False],
        "resetHandler": True,
    }


def test_density_draw_keeps_exact_curve_histogram_handles_probe_and_resize(browser):
    result = browser.evaluate(
        """
        (()=>{
          const options={},made=makeDensityFeatureFixture(options);
          const {controller,state,calls,elements}=made;
          controller.drawDensity();
          const red={
            path:elements.line.getAttribute('d'),stroke:elements.line.style.stroke,
            histogram:elements.histogram.getAttribute('d'),histogramFill:elements.histogram.style.fill,
            handles:[...elements.handles.children].map(node=>({tag:node.localName,cx:node.getAttribute('cx'),
              cy:node.getAttribute('cy'),r:node.getAttribute('r'),className:node.getAttribute('class'),
              index:node.dataset.curveIndex??null})),
            probe:elements.probe.innerHTML,bounds:state.bounds,
          };
          let redraws=0;const draw=controller.drawDensity.bind(controller);
          controller.drawDensity=()=>{redraws++;return draw()};
          options.resizeObserver.callback();
          elements.channel.value='green';elements.channel.dispatchEvent(new Event('change',{bubbles:true}));
          const green={stroke:elements.line.style.stroke,histogram:elements.histogram.getAttribute('d'),
            probe:elements.probe.innerHTML,redraws,svgCreates:calls.svg,
            handleCount:elements.handles.children.length};
          controller.dispose();elements.panel.remove();return{red,green};
        })()
        """
    )

    assert result["red"]["path"].startswith("M18 202L19.675 200.85")
    assert result["red"]["path"].endswith("L286 18")
    assert result["red"]["stroke"] == "rgb(237, 102, 102)"
    assert result["red"]["histogram"] == (
        "M 18 202 L 18 202 L 152 119.2 L 286 36.400000000000006 L 286 202 Z"
    )
    assert result["red"]["histogramFill"] == "rgba(237, 102, 102, 0.22)"
    assert result["red"]["handles"] == [
        {"tag": "circle", "cx": "18", "cy": "202", "r": "9", "className": "handle curve-handle-hit", "index": "0"},
        {"tag": "circle", "cx": "18", "cy": "202", "r": "3", "className": "curve-handle-dot", "index": None},
        {"tag": "circle", "cx": "286", "cy": "18", "r": "9", "className": "handle curve-handle-hit", "index": "1"},
        {"tag": "circle", "cx": "286", "cy": "18", "r": "3", "className": "curve-handle-dot", "index": None},
    ]
    # The hovered pixel sits on the curve, with a line across the plot (2026-11-23)
    assert '<line x1="152" y1="18" x2="152" y2="202"' in result["red"]["probe"]
    assert 'cx="152"' in result["red"]["probe"]
    assert 'cy="110"' in result["red"]["probe"]
    assert "Hovered pixel: 50% of the density range" in result["red"]["probe"]
    assert result["red"]["bounds"] == [-0.25, 2.5]
    assert result["green"]["stroke"] == "rgb(103, 211, 145)"
    assert result["green"]["histogram"] == (
        "M 18 202 L 18 36.400000000000006 L 152 119.2 L 286 202 L 286 202 Z"
    )
    assert 'cx="85"' in result["green"]["probe"]
    assert 'cy="146.79999999999998"' in result["green"]["probe"]
    assert "Hovered pixel: 25% of the density range" in result["green"]["probe"]
    assert result["green"]["redraws"] == 2
    assert result["green"]["svgCreates"] == 12
    assert result["green"]["handleCount"] == 4


def test_owned_histogram_retries_rejects_stale_results_and_cleans_up(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let capture='a',version=1,timerId=0,maxTimers=0;
          const requests=[],timers=new Map(),cancelled=[];
          const made=makeDensityFeatureFixture({services:{
            loadHistogram:undefined,readDensityHistograms:undefined,
            readDensityProbe:undefined,writeDensityBounds:undefined,
            requestHistogram:id=>new Promise(resolve=>requests.push({id,resolve})),
            currentCaptureId:()=>capture,currentSelectionVersion:()=>version,
            scheduleRetry:(callback,delay)=>{const id=++timerId;timers.set(id,{callback,delay});
              maxTimers=Math.max(maxTimers,timers.size);return id},
            cancelRetry:id=>{cancelled.push(id);timers.delete(id)},
          }});
          const {controller,elements}=made;
          const runRetry=()=>{const [id,timer]=timers.entries().next().value;timers.delete(id);
            timer.callback();return timer.delay};

          const first=controller.loadHistogram('a',1);
          const cleared={histograms:controller.histograms,path:elements.histogram.getAttribute('d')};
          requests[0].resolve({capture_id:'a',pending:true});await first;
          const retry={count:timers.size,delay:[...timers.values()][0].delay};
          const retryDelay=runRetry();await Promise.resolve();
          requests[1].resolve({capture_id:'a',pending:false,
            red:[0,.5,1],green:[1,.5,0],blue:[0,1,0],bounds:[-.25,2.5]});
          await Promise.resolve();await Promise.resolve();
          controller.setDensityProbe([.5,.25,.75]);
          const accepted={bounds:controller.densityBounds,
            histogram:elements.histogram.getAttribute('d'),probe:elements.probe.innerHTML};

          capture='b';version=2;const staleCapture=controller.loadHistogram('b',2);
          capture='c';requests[2].resolve({capture_id:'b',red:[1],green:[1],blue:[1],bounds:[1,2]});
          await staleCapture;
          const afterStaleCapture={histograms:controller.histograms,bounds:controller.densityBounds};

          const staleVersion=controller.loadHistogram('c',2);version=3;
          requests[3].resolve({capture_id:'c',red:[1],green:[1],blue:[1],bounds:[2,3]});
          await staleVersion;
          const afterStaleVersion={histograms:controller.histograms,bounds:controller.densityBounds};

          const latest=controller.loadHistogram('c',3);
          requests[4].resolve({capture_id:'c',red:[0,1],green:[1,0],blue:[0,1],bounds:[.1,.9]});
          await latest;
          const latestBounds=controller.densityBounds;
          controller.clearHistogram();
          const clearedAgain={histograms:controller.histograms,bounds:controller.densityBounds,
            path:elements.histogram.getAttribute('d')};

          capture='d';version=4;const disposal=controller.loadHistogram('d',4);
          requests[5].resolve({capture_id:'d',pending:true});await disposal;
          const timerBeforeDispose=timers.size;controller.dispose();
          return {requestIds:requests.map(item=>item.id),cleared,retry,retryDelay,maxTimers,
            accepted,afterStaleCapture,afterStaleVersion,latestBounds,clearedAgain,
            timerBeforeDispose,timersAfterDispose:timers.size,cancelled};
        })()
        """
    )

    assert result["requestIds"] == ["a", "a", "b", "c", "c", "d"]
    assert result["cleared"] == {"histograms": None, "path": ""}
    assert result["retry"] == {"count": 1, "delay": 500}
    assert result["retryDelay"] == 500
    assert result["maxTimers"] == 1
    assert result["accepted"]["bounds"] == [-0.25, 2.5]
    assert result["accepted"]["histogram"] == (
        "M 18 202 L 18 202 L 152 119.2 L 286 36.400000000000006 L 286 202 Z"
    )
    assert "Hovered pixel: 50% of the density range" in result["accepted"]["probe"]
    assert result["afterStaleCapture"] == {"histograms": None, "bounds": [-0.25, 2.5]}
    assert result["afterStaleVersion"] == {"histograms": None, "bounds": [-0.25, 2.5]}
    assert result["latestBounds"] == [0.1, 0.9]
    assert result["clearedAgain"] == {"histograms": None, "bounds": [0.1, 0.9], "path": ""}
    assert result["timerBeforeDispose"] == 1
    assert result["timersAfterDispose"] == 0
    assert result["cancelled"]


def test_failed_histogram_load_retries_same_key_without_clearing_a_newer_chain(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let capture='a',version=1;
          const requests=[];
          const made=makeDensityFeatureFixture({services:{
            loadHistogram:undefined,readDensityHistograms:undefined,
            readDensityProbe:undefined,writeDensityBounds:undefined,
            requestHistogram:id=>new Promise((resolve,reject)=>requests.push({id,resolve,reject})),
            currentCaptureId:()=>capture,currentSelectionVersion:()=>version,
          }});
          const {controller}=made;
          const first=controller.loadHistogram('a',1);
          requests[0].reject(new Error('first failed'));
          const errors=[];try{await first}catch(error){errors.push(error.message)}

          const retry=controller.loadHistogram('a',1);
          const countAfterRetry=requests.length;
          controller.clearHistogram();
          const newer=controller.loadHistogram('a',1);
          requests[1].reject(new Error('stale failed'));
          try{await retry}catch(error){errors.push(error.message)}
          const same=controller.loadHistogram('a',1);
          const countAfterStaleFailure=requests.length;
          requests[2].resolve({capture_id:'a',red:[0,1],green:[1,0],blue:[0,1],bounds:[.2,.8]});
          await Promise.all([newer,same]);
          const answer={errors,countAfterRetry,countAfterStaleFailure,
            bounds:controller.densityBounds,capture:controller.histograms?.capture_id};
          controller.dispose();return answer;
        })()
        """
    )

    assert result == {
        "errors": ["first failed", "stale failed"],
        "countAfterRetry": 2,
        "countAfterStaleFailure": 3,
        "bounds": [0.2, 0.8],
        "capture": "a",
    }


def test_density_straight_point_is_an_exact_no_op_without_a_rebuild(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeDensityFeatureFixture(),{controller,state,calls,elements}=made;
          controller.drawDensity();
          const before=Array.from({length:4097},(_,index)=>NkcolorCurveEditor.evaluateCurve(
            state.curves.red,index/4096));
          elements.add.click();
          const after=Array.from({length:4097},(_,index)=>NkcolorCurveEditor.evaluateCurve(
            state.curves.red,index/4096));
          const answer={points:state.curves.red,exact:before.every((value,index)=>Object.is(value,after[index])),
            equivalent:NkcolorCurveEditor.curveFunctionsEqual([[0,0],[1,1]],state.curves.red),
            custom:calls.custom,rebuild:calls.rebuild,undoDisabled:elements.undo.disabled};
          controller.dispose();elements.panel.remove();return answer;
        })()
        """
    )

    assert result == {
        "points": [[0, 0], [0.5, 0.5], [1, 1]],
        "exact": True,
        "equivalent": True,
        "custom": 1,
        "rebuild": 0,
        "undoDisabled": False,
    }


def test_density_edit_delete_undo_reset_and_channel_histories_are_separate(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeDensityFeatureFixture(),{controller,state,calls,elements}=made;
          controller.drawDensity();
          const point=(x,y,target=elements.plot)=>new PointerEvent('pointerdown',{bubbles:true,
            button:0,pointerId:3,clientX:18+x*268,clientY:18+(1-y)*184});
          elements.plot.dispatchEvent(point(.5,.8));
          elements.plot.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,button:0,pointerId:3,
            clientX:152,clientY:54.8}));
          const afterAdd={points:JSON.parse(JSON.stringify(state.curves.red)),rebuild:calls.rebuild};
          const added=elements.handles.querySelector('[data-curve-index="1"]');
          added.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:4,
            clientX:152,clientY:54.8}));
          elements.plot.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,button:0,pointerId:4,
            clientX:18+.6*268,clientY:18+.3*184}));
          const duringDrag=calls.rebuild;
          elements.plot.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,button:0,pointerId:4,
            clientX:18+.6*268,clientY:18+.3*184}));
          const afterDrag={points:JSON.parse(JSON.stringify(state.curves.red)),rebuild:calls.rebuild};
          elements.handles.querySelector('[data-curve-index="1"]').dispatchEvent(
            new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
          const afterDelete={points:JSON.parse(JSON.stringify(state.curves.red)),rebuild:calls.rebuild};
          elements.undo.click();
          const afterUndo={points:JSON.parse(JSON.stringify(state.curves.red)),rebuild:calls.rebuild};
          elements.channel.value='green';elements.channel.dispatchEvent(new Event('change',{bubbles:true}));
          const greenUndoDisabled=elements.undo.disabled;
          elements.channel.value='red';elements.channel.dispatchEvent(new Event('change',{bubbles:true}));
          elements.reset.click();
          const afterReset={points:state.curves.red,rebuild:calls.rebuild,undoDisabled:elements.undo.disabled,
            writes:calls.writes.map(value=>value[0]),custom:calls.custom};
          for(let index=0;index<105;index++)controller._rememberDensity('blue',[[0,index],[1,index]]);
          const cappedHistory=controller._densityHistory.blue.length;
          controller.dispose();elements.panel.remove();return{afterAdd,duringDrag,afterDrag,afterDelete,afterUndo,
            greenUndoDisabled,afterReset,cappedHistory};
        })()
        """
    )

    assert result["afterAdd"] == {"points": [[0, 0], [0.5, 0.8], [1, 1]], "rebuild": 1}
    assert result["duringDrag"] == 1
    assert result["afterDrag"] == {
        "points": [[0, 0], [0.6, 0.7000000000000001], [1, 1]],
        "rebuild": 2,
    }
    assert result["afterDelete"] == {"points": [[0, 0], [1, 1]], "rebuild": 3}
    assert result["afterUndo"] == {
        "points": [[0, 0], [0.6, 0.7000000000000001], [1, 1]],
        "rebuild": 4,
    }
    assert result["greenUndoDisabled"] is True
    assert result["afterReset"] == {
        "points": [[0, 0], [1, 1]],
        "rebuild": 5,
        "undoDisabled": False,
        "writes": ["red", "red", "red", "red", "red"],
        "custom": 5,
    }
    assert result["cappedHistory"] == 100


def test_density_point_follows_the_pointer_when_the_curve_is_read_as_a_copy(browser):
    """User report, 2026-11-23: the pre-calibration curve point did not
    follow the mouse; it moved only after the images rendered. The app reads
    the density curves as a copy (density_curves, 2026-11-18), so the drag
    must draw its own points. Nothing is saved or rebuilt mid-drag, and a
    shared state from the server waits until the drag ends."""
    result = browser.evaluate(
        """
        (()=>{
          const guard=[];
          const made=makeDensityFeatureFixture({services:{
            readDensityCurve:name=>JSON.parse(JSON.stringify(state.curves[name])),
            onDensityDrag:value=>guard.push(value)}});
          const {controller,calls,elements}=made;
          var state=made.state;
          controller.drawDensity();
          const at=(x,y)=>({clientX:18+x*268,clientY:18+(1-y)*184});
          const dot=()=>{const node=elements.handles.querySelector('.curve-handle-dot:nth-of-type(4)')
            ||elements.handles.querySelectorAll('.curve-handle-dot')[1];
            return [+(+node.getAttribute('cx')).toFixed(3),+(+node.getAttribute('cy')).toFixed(3)]};
          elements.plot.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:7,...at(.5,.5)}));
          const afterPress={dot:dot(),writes:calls.writes.length,rebuild:calls.rebuild};
          elements.plot.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,button:0,pointerId:7,...at(.5,.8)}));
          const afterMove={dot:dot(),line:elements.line.getAttribute('d'),writes:calls.writes.length,
            rebuild:calls.rebuild,guard:[...guard]};
          // Another redraw mid-drag (a histogram or probe) keeps the dragged point
          controller.setDensityProbe([.4,.4,.4]);
          const afterRedraw=dot();
          elements.plot.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,button:0,pointerId:7,...at(.5,.8)}));
          const afterRelease={dot:dot(),points:state.curves.red,writes:calls.writes.length,
            rebuild:calls.rebuild,guard:[...guard]};
          controller.dispose();elements.panel.remove();
          return{afterPress,afterMove,afterRedraw,afterRelease};
        })()
        """
    )
    pressed, moved = result["afterPress"], result["afterMove"]
    assert pressed["writes"] == 0 and pressed["rebuild"] == 0
    assert moved["dot"][0] == pressed["dot"][0]
    assert moved["dot"][1] < pressed["dot"][1] - 40
    assert moved["writes"] == 0 and moved["rebuild"] == 0
    assert moved["guard"] == [True]
    assert result["afterRedraw"] == moved["dot"]
    released = result["afterRelease"]
    assert released["dot"] == moved["dot"]
    assert released["points"] == [[0, 0], [0.5, 0.8], [1, 1]]
    assert released["writes"] == 1 and released["rebuild"] == 1
    assert released["guard"] == [True, False]


def test_grey_dropper_and_card_hover_read_the_card_point(browser):
    """Hovering a card puts its pixel on the curve; with the dropper on, a
    click saves the spot as a picked grey and changes no curve (user
    direction, 2026-11-23: picked greys are a Neutralize input)."""
    result = browser.evaluate(
        """
        (async()=>{
          const requests=[];const picks=[];const holder={};
          const made=makeDensityFeatureFixture({services:{
            readDensityProbe:()=>holder.controller?.densityProbe??null,
            pickGrey:(captureId,point)=>picks.push([captureId,point]),
            requestPrecalPoint:async payload=>{
              requests.push(payload);
              return{capture_id:payload.capture_id,density:[.5,.5,.45]};
          }}});
          const {controller,state,calls,elements}=made;holder.controller=controller;
          controller._densityBounds=[[0,2],[0,2],[0,2]];
          controller._cardPoint=()=>({captureId:'frame-1',point:[.25,.5]});
          controller.drawDensity();
          elements.grid.dispatchEvent(new PointerEvent('pointermove',{bubbles:true}));
          await new Promise(resolve=>setTimeout(resolve,250));
          const hover={requests:JSON.parse(JSON.stringify(requests)),probe:elements.probe.innerHTML};
          const on=controller.setGreyDropper(true);
          const crosshair=elements.grid.classList.contains('grey-dropper');
          controller._adapter.action('activate',{sourceItem:{id:'frame-1'},captureItem:{id:'frame-1'}},null,{});
          const after={red:state.curves.red,rebuild:calls.rebuild,picks:JSON.parse(JSON.stringify(picks))};
          controller.setGreyDropper(false);
          elements.grid.dispatchEvent(new PointerEvent('pointerleave'));
          const cleared=elements.probe.innerHTML;
          controller.dispose();elements.panel.remove();
          return{hover,on,crosshair,after,cleared};
        })()
        """
    )
    assert result["hover"]["requests"] == [
        {"capture_id": "frame-1", "point": [0.25, 0.5], "density_bounds": [[0, 2], [0, 2], [0, 2]]}
    ]
    assert '<line x1="152"' in result["hover"]["probe"]
    assert "density 1.00 above film base; the curve sends it to 1.00" in result["hover"]["probe"]
    assert "1.00 → 1.00" in result["hover"]["probe"]
    assert result["on"] is True and result["crosshair"] is True
    assert result["after"] == {"red": [[0, 0], [1, 1]], "rebuild": 0, "picks": [["frame-1", [0.25, 0.5]]]}
    assert result["cleared"] == ""


def test_card_point_maps_the_pointer_onto_the_fitted_picture(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeDensityFeatureFixture();
          const {controller,elements}=made;
          const card=document.createElement('article');card.dataset.listKey='k';
          const image=document.createElement('img');card.append(image);elements.grid.append(card);
          const canvas=document.createElement('canvas');canvas.width=200;canvas.height=100;
          image.src=canvas.toDataURL();await new Promise(resolve=>{image.onload=resolve});
          // A 300 x 200 box holds the 2:1 picture 300 x 150, 25 px from the top
          image.getBoundingClientRect=()=>({left:10,top:20,width:300,height:200});
          controller._controllers.set('k',{item:{captureId:'frame-9'}});
          const at=(x,y)=>controller._cardPoint({target:image,clientX:x,clientY:y});
          const out={centre:at(160,120),corner:at(10,45),outside:at(160,30)};
          controller._controllers.delete('k');controller.dispose();elements.panel.remove();
          return out;
        })()
        """
    )
    assert result["centre"] == {"captureId": "frame-9", "point": [0.5, 0.5]}
    assert result["corner"] == {"captureId": "frame-9", "point": [0, 0]}
    assert result["outside"] is None


def test_supplied_curves_replace_the_density_curves_as_one_undoable_edit(browser):
    """2026-10-29: Auto neutralize supplies the pre-calibration curve points."""
    result = browser.evaluate(
        """
        (()=>{
          const made=makeDensityFeatureFixture(),{controller,state,calls,elements}=made;
          controller.drawDensity();
          const curves={red:[[0,0],[.2,.3],[1,1]],green:[[0,0],[1,1]],blue:[[0,0],[.4,.35],[1,.9]]};
          const changed=controller.applyDensityCurves(curves);
          const after={red:state.curves.red,blue:state.curves.blue,green:state.curves.green,
            rebuild:calls.rebuild,custom:calls.custom,writes:calls.writes.map(value=>value[0])};
          const again=controller.applyDensityCurves(curves);
          elements.channel.value='blue';elements.channel.dispatchEvent(new Event('change',{bubbles:true}));
          elements.undo.click();
          const undone=state.curves.blue;
          controller.dispose();elements.panel.remove();
          return {changed,after,again,undone,rebuildAfterAgain:calls.rebuild};
        })()
        """
    )

    assert result["changed"] is True
    assert result["after"]["red"] == [[0, 0], [0.2, 0.3], [1, 1]]
    assert result["after"]["blue"] == [[0, 0], [0.4, 0.35], [1, 0.9]]
    assert result["after"]["green"] == [[0, 0], [1, 1]]
    # One rebuild for the whole set. The fixture's green starts bent, so the
    # straight green curve replaces it too.
    assert result["after"]["rebuild"] == 1
    assert result["after"]["writes"] == ["red", "green", "blue"]
    assert result["again"] is False
    assert result["undone"] == [[0, 0], [1, 1]]


def test_density_popout_returns_editor_and_dispose_closes_window_and_observer(browser):
    result = browser.evaluate(
        """
        (()=>{
          const popups=[];
          const openPopup=()=>{
            const listeners={},popup={document:document.implementation.createHTMLDocument(''),closed:false,
              focusCount:0,focus(){this.focusCount++},addEventListener(name,callback){listeners[name]=callback},
              close(){if(this.closed)return;this.closed=true;listeners.beforeunload?.()}};
            popups.push(popup);return popup;
          };
          const options={openPopup},made=makeDensityFeatureFixture(options);
          const {controller,calls,elements}=made;
          elements.popout.click();
          const opened={parent:elements.editor.parentElement?.className,label:elements.popout.textContent,
            title:elements.popout.title,watch:controller.densityPopupWatch>0,focus:popups[0].focusCount};
          elements.popout.click();
          const returned={home:elements.editor.parentElement===elements.home,label:elements.popout.textContent,
            watch:controller.densityPopupWatch,closed:popups[0].closed};
          elements.popout.click();controller.dispose();
          const disposed={home:elements.editor.parentElement===elements.home,closed:popups[1].closed,
            watch:controller.densityPopupWatch,disconnect:calls.disconnect,
            handlers:[elements.add.onclick,elements.undo.onclick,elements.reset.onclick,
              elements.channel.onchange,elements.popout.onclick].every(value=>value===null)};
          elements.panel.remove();return{opened,returned,disposed};
        })()
        """
    )

    assert result == {
        "opened": {
            "parent": "density-curve-popup-body",
            "label": "Return",
            "title": "Return the density editor to the main window",
            "watch": True,
            "focus": 1,
        },
        "returned": {"home": True, "label": "Pop out", "watch": 0, "closed": True},
        "disposed": {
            "home": True,
            "closed": True,
            "watch": 0,
            "disconnect": 1,
            "handlers": True,
        },
    }


def test_matrix_builds_all_rows_and_sync_has_no_edit_side_effects(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeMatrixPresetFeatureFixture(),{controller,state,calls,elements}=made;
          // 2026-10-09: each matrix control is the shared single-line slider row.
          const initial=[...elements.matrixHost.querySelectorAll('.slider-row')].map(row=>{
            const input=row.querySelector('input[type="range"]'),output=row.querySelector('.slider-value');
            return{label:row.querySelector('.slider-label').textContent,input:input.id,output:output.id,min:input.min,
              max:input.max,step:input.step,value:input.value,shown:output.value};
          });
          state.matrix=[[.7,-.1,-.2],[-.3,1.15,-.4],[-.5,.5,1.3]];
          controller.syncMatrix();controller.syncMatrix();
          const synced=[...elements.matrixHost.querySelectorAll('input[type="range"]')].map(input=>input.value);
          const shown=[...elements.matrixHost.querySelectorAll('.slider-value')].map(output=>output.value);
          const answer={initial,synced,shown,rows:elements.matrixHost.children.length,
            effects:{writes:calls.writes.length,exact:calls.exact,rebuild:calls.rebuild,
              custom:calls.custom,drag:[...calls.drag]}};
          controller.dispose();elements.panel.remove();return answer;
        })()
        """
    )

    assert [row["label"] for row in result["initial"]] == [
        "Red contrast",
        "Green contrast",
        "Blue contrast",
        "Green into red",
        "Blue into red",
        "Red into green",
        "Blue into green",
        "Red into blue",
        "Green into blue",
    ]
    assert [(row["input"], row["output"]) for row in result["initial"]] == [
        ("matrix00", "matrixValue00"),
        ("matrix11", "matrixValue11"),
        ("matrix22", "matrixValue22"),
        ("matrix01", "matrixValue01"),
        ("matrix02", "matrixValue02"),
        ("matrix10", "matrixValue10"),
        ("matrix12", "matrixValue12"),
        ("matrix20", "matrixValue20"),
        ("matrix21", "matrixValue21"),
    ]
    assert [(row["min"], row["max"], row["step"]) for row in result["initial"]] == [
        ("0.7", "1.3", ".002"),
        ("0.7", "1.3", ".002"),
        ("0.7", "1.3", ".002"),
        ("-0.5", "0.5", ".002"),
        ("-0.5", "0.5", ".002"),
        ("-0.5", "0.5", ".002"),
        ("-0.5", "0.5", ".002"),
        ("-0.5", "0.5", ".002"),
        ("-0.5", "0.5", ".002"),
    ]
    assert [row["value"] for row in result["initial"]] == ["1", "1", "1", "0", "0", "0", "0", "0", "0"]
    assert [row["shown"] for row in result["initial"]] == [
        "1.000", "1.000", "1.000", "0.000", "0.000", "0.000", "0.000", "0.000", "0.000"
    ]
    assert result["synced"] == ["0.7", "1.15", "1.3", "-0.1", "-0.2", "-0.3", "-0.4", "-0.5", "0.5"]
    assert result["shown"] == ["0.700", "1.150", "1.300", "-0.100", "-0.200", "-0.300", "-0.400", "-0.500", "0.500"]
    assert result["rows"] == 9
    assert result["effects"] == {"writes": 0, "exact": 0, "rebuild": 0, "custom": 0, "drag": []}


def test_matrix_changed_and_unchanged_gestures_rebuild_once_and_clear_guard(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeMatrixPresetFeatureFixture(),{controller,state,calls,elements}=made;
          const input=elements.matrixHost.querySelector('#matrix01');
          input.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:4}));
          input.value='.25';input.dispatchEvent(new Event('input',{bubbles:true}));
          const during={matrix:JSON.parse(JSON.stringify(state.matrix)),shown:input.nextElementSibling.value,
            calls:{custom:calls.custom,rebuild:calls.rebuild,exact:calls.exact,drag:[...calls.drag]}};
          input.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,button:0,pointerId:4}));
          input.dispatchEvent(new Event('change',{bubbles:true}));
          const changed={custom:calls.custom,rebuild:calls.rebuild,exact:calls.exact,drag:[...calls.drag]};
          input.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:5}));
          input.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,button:0,pointerId:5}));
          const unchanged={custom:calls.custom,rebuild:calls.rebuild,exact:calls.exact,drag:[...calls.drag]};
          input.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:6}));
          controller.dispose();
          const disposed={drag:[...calls.drag],rows:elements.matrixHost.children.length};
          elements.panel.remove();return{during,changed,unchanged,disposed};
        })()
        """
    )

    assert result["during"] == {
        "matrix": [[1, 0.25, 0], [0, 1, 0], [0, 0, 1]],
        "shown": "0.250",
        "calls": {"custom": 0, "rebuild": 0, "exact": 1, "drag": [True]},
    }
    assert result["changed"] == {
        "custom": 1,
        "rebuild": 1,
        "exact": 1,
        "drag": [True, False],
    }
    assert result["unchanged"] == {
        "custom": 1,
        "rebuild": 1,
        "exact": 1,
        "drag": [True, False, True, False],
    }
    assert result["disposed"] == {
        "drag": [True, False, True, False, True, False],
        "rows": 0,
    }


def test_matrix_value_is_editable_and_double_click_resets_the_slider(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeMatrixPresetFeatureFixture(),{controller,state,calls,elements}=made;
          const slider=elements.matrixHost.querySelector('#matrix01');
          const value=elements.matrixHost.querySelector('#matrixValue01');
          value.value='.25';value.dispatchEvent(new Event('change',{bubbles:true}));
          const typed={matrix:state.matrix[0][1],slider:slider.value,value:value.value,
            custom:calls.custom,rebuild:calls.rebuild};
          slider.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
          const reset={matrix:state.matrix[0][1],slider:slider.value,value:value.value,
            custom:calls.custom,rebuild:calls.rebuild};
          controller.dispose();elements.panel.remove();return{typed,reset};
        })()
        """
    )

    assert result == {
        "typed": {"matrix": 0.25, "slider": "0.25", "value": "0.250", "custom": 1, "rebuild": 1},
        "reset": {"matrix": 0, "slider": "0", "value": "0.000", "custom": 2, "rebuild": 2},
    }


def test_preset_list_application_and_save_preserve_payloads_and_one_rebuild(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeMatrixPresetFeatureFixture(),{controller,state,calls,elements}=made;
          await controller.loadPresets('film');
          const loaded={options:[...elements.presetSelect.options].map(option=>[option.value,option.textContent]),
            selected:elements.presetSelect.value,list:calls.list};
          elements.presetSelect.dispatchEvent(new Event('change',{bubbles:true}));
          const applied={curves:JSON.parse(JSON.stringify(state.curves)),matrix:state.matrix,
            stock:elements.presetStock.value,development:elements.presetDevelopment.value,
            calls:{clear:calls.clear,draw:calls.draw,batch:calls.batch,schedule:calls.schedule,
              rebuild:calls.rebuild,custom:calls.custom},rows:elements.matrixHost.children.length,
            matrixValues:[...elements.matrixHost.querySelectorAll('input[type="range"]')].map(input=>input.value)};
          elements.presetStock.value='Portra 400';elements.presetDevelopment.value='C-41';
          await elements.presetSave.onclick();
          const saved={payload:calls.serialized[0],wire:calls.save[0],list:calls.list,
            selected:elements.presetSelect.value,status:calls.status.at(-1)};
          controller.dispose();elements.panel.remove();return{loaded,applied,saved};
        })()
        """
    )

    assert result["loaded"] == {
        "options": [
            ["custom", "Custom"],
            ["blank", "Any stock / No pre-calibration"],
            ["film", "Vision3 250D / ECN-2"],
        ],
        "selected": "film",
        "list": 1,
    }
    assert result["applied"] == {
        "curves": {
            "red": [[0, 0.1], [1, 0.9]],
            "green": [[0, 0.2], [1, 0.8]],
            "blue": [[0, 0.3], [1, 0.7]],
        },
        "matrix": [[1.1, 0.1, 0.2], [0.3, 1.2, 0.4], [0.5, 0.6, 1.3]],
        "stock": "Vision3 250D",
        "development": "ECN-2",
        "calls": {"clear": 1, "draw": 1, "batch": 1, "schedule": 1, "rebuild": 1, "custom": 0},
        "rows": 9,
        "matrixValues": ["1.1", "1.2", "1.3", "0.1", "0.2", "0.3", "0.4", "0.5", "0.5"],
    }
    assert result["saved"] == {
        "payload": {
            "stock": "Portra 400",
            "development": "C-41",
            "curves": {
                "red": [[0, 0.1], [1, 0.9]],
                "green": [[0, 0.2], [1, 0.8]],
                "blue": [[0, 0.3], [1, 0.7]],
            },
            "matrix": [[1.1, 0.1, 0.2], [0.3, 1.2, 0.4], [0.5, 0.6, 1.3]],
            "shadow_rolloff": False,
        },
        "wire": {"wire": {
            "stock": "Portra 400",
            "development": "C-41",
            "curves": {
                "red": [[0, 0.1], [1, 0.9]],
                "green": [[0, 0.2], [1, 0.8]],
                "blue": [[0, 0.3], [1, 0.7]],
            },
            "matrix": [[1.1, 0.1, 0.2], [0.3, 1.2, 0.4], [0.5, 0.6, 1.3]],
            "shadow_rolloff": False,
        }},
        "list": 2,
        "selected": "saved",
        "status": "Saved Portra 400 / C-41.",
    }


def test_blank_preset_display_failures_and_dispose_cleanup(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const options={saveError:'save failed'},made=makeMatrixPresetFeatureFixture(options);
          const {controller,calls,elements}=made;
          await controller.loadPresets('blank');
          elements.presetSelect.dispatchEvent(new Event('change',{bubbles:true}));
          const blank={stock:elements.presetStock.value,development:elements.presetDevelopment.value,
            rebuild:calls.rebuild};
          await elements.presetSave.onclick();
          const failed=calls.status.at(-1);
          const input=elements.matrixHost.querySelector('input[type="range"]');controller.dispose();
          input.value='.9';input.dispatchEvent(new Event('input'));input.dispatchEvent(new Event('change'));
          const disposed={handlers:[elements.presetSelect.onchange,elements.presetSave.onclick].every(
            value=>value===null),rows:elements.matrixHost.children.length,writes:calls.writes.length,
            drag:calls.drag};
          elements.panel.remove();return{blank,failed,disposed};
        })()
        """
    )

    assert result == {
        "blank": {"stock": "", "development": "", "rebuild": 1},
        "failed": "save failed",
        "disposed": {"handlers": True, "rows": 0, "writes": 1, "drag": [False]},
    }


def test_selecting_another_complete_scan_keeps_the_analysis_rectangle(browser):
    """Reported defect: switching images said the capture data was missing."""
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          const unavailable=document.createElement('div'),viewer=document.createElement('div');
          const image=document.createElement('img'),overlay=document.createElement('div');
          const rectangle=document.createElement('div'),readout=document.createElement('span');
          const reset=document.createElement('button');
          rectangle.dataset.analysisHandle='move';overlay.append(rectangle);viewer.append(image,overlay);
          panel.append(controls,grid,status,toggle,unavailable,viewer,readout,reset);
          document.body.append(panel);
          const requested=[];
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle,analysisUnavailable:unavailable,
              analysisViewer:viewer,analysisImage:image,analysisOverlay:overlay,
              analysisRectangle:rectangle,analysisReadout:readout,analysisReset:reset},
            components:{RectangleTool:NkcolorRectangleTool.RectangleTool,
              createAnalysisRectangleAdapter:NkcolorRectangleTool.createAnalysisRectangleAdapter},
            services:{captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
              readAnalysisRect:()=>[.2,.25,.7,.8],writeAnalysisRect:()=>{},
              requestAnalysis:async id=>{requested.push(id);
                return {captureId:id,shape:[100,200],rect:[.1,.1,.9,.9],blob:{id}}},
              createAnalysisUrl:blob=>`blob:${blob.id}`,releaseAnalysisUrl:()=>{},
            },
          });
          const items=[
            {id:'first',nikon_available:true},
            {id:'second',nikon_available:true},
            {id:'emulated',nikon_available:false},
          ];
          const steps={};
          controller.update({activeCaptureId:'first',editorAvailable:true,libraryItems:items});
          steps.first=await controller.loadAnalysis();
          // The Edit tab never opened the second image, so no global flag
          // describes it. The image record must answer for itself.
          controller.update({activeCaptureId:'second',editorAvailable:true,libraryItems:items});
          steps.second=await controller.loadAnalysis();
          steps.secondMessage=unavailable.textContent;
          controller.update({activeCaptureId:'emulated',editorAvailable:true,libraryItems:items});
          steps.emulated=await controller.loadAnalysis();
          steps.emulatedMessage=unavailable.textContent;
          steps.requested=[...requested];
          controller.dispose();panel.remove();return steps;
        })()
        """
    )

    assert result["first"] is True
    assert result["second"] is True
    assert result["requested"] == ["first", "second"]
    assert result["emulated"] is False
    assert result["emulatedMessage"] == "Open a scan with complete Nikon capture data."


@pytest.mark.parametrize("preview_delay", [0, 40])
def test_a_late_gpu_thumbnail_never_replaces_the_exact_one(browser, preview_delay):
    """User, 2026-11-03: render requests carry time stamps, so a GPU image
    that comes in late never replaces the exact image; an exact image from
    the same or a later request always takes priority."""
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';panel.append(grid);document.body.append(panel);
          const shown=[],calls=[];
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle},
            components:{FrameCard:NkcolorFrameCard.FrameCard,KeyedList:NkcolorBrowserState.KeyedList,
              createPrecalModeAdapter:NkcolorFrameCard.createPrecalModeAdapter},
            thumbnails:{load:()=>{},release:()=>{},whenVisible:(_image,action)=>{action();return()=>{}}},
            services:{
              captureForFrame:(frame,model)=>model.libraryItems.find(item=>item.id===frame.captureId),
              clientEdit:item=>({capture:item.id}),clientEligible:()=>true,thumbnailSource:item=>`server:${item.id}`,
              renderClientThumbnail:(item,_edit,_generation,options)=>new Promise(resolve=>{calls.push(item.id);
                setTimeout(()=>options.onPreview('client:gpu'),__DELAY__);
                setTimeout(()=>resolve('client:exact'),20);
              }),
              selectItem:()=>{},loadHistogram:()=>{},
            },
            initialClientEnabled:true,
          });
          controller.update({scanFrames:[{index:1,frame:1,captureId:'a'}],
            libraryItems:[{id:'a',process:'ready',cache_ready:true,nikon_available:true}]});
          controller.setActive(true);
          const image=controller.card('frame:1').element.querySelector('img');
          const observer=new MutationObserver(()=>shown.push(image.dataset.clientPrecalSource||''));
          observer.observe(image,{attributes:true,attributeFilter:['src']});
          await new Promise(resolve=>setTimeout(resolve,150));
          observer.disconnect();
          const answer={shown,calls,connected:image.isConnected};controller.dispose();panel.remove();return answer;
        })()
        """.replace("__DELAY__", str(preview_delay))
    )

    assert result["shown"][-1] == "client:exact", result
    if preview_delay == 0:
        assert "client:gpu" in result["shown"], result


def test_precalibration_presets_save_all_settings_and_override_existing_curves(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const panel=document.createElement('aside'),controls=document.createElement('section');
          const grid=document.createElement('div'),status=document.createElement('span');
          const toggle=document.createElement('input');toggle.type='checkbox';
          const presetSelect=document.createElement('select');
          panel.append(controls,grid,status,toggle,presetSelect);
          document.body.append(panel);
          const state={
            curves:{red:[[0,0],[.5,.6],[1,1]],green:[[0,0],[1,1]],blue:[[0,0],[1,1]]},
            density_curves:{red:[[0,0],[.7,.85],[1.6,1.6]],green:[[0,0],[1.6,1.6]],blue:[[0,0],[1.6,1.6]]},
            matrix:[[1,.1,0],[0,1,0],[0,0,1]],
            shadow_rolloff:true,
            film:{type:'ecn2',ecn2_development:false,balance:'tungsten'},
          };
          const savedPayloads=[];
          const filmWrites=[];
          let presetList=[
            {
              id:'neutral',stock:'Any stock',development:'No pre-calibration',built_in:true,
              curves:{},matrix:[[1,0,0],[0,1,0],[0,0,1]],shadow_rolloff:false,
              film:{type:'c41',ecn2_development:false,balance:'daylight'},
            },
          ];
          const controller=makePrecalibrationFeature({
            elements:{panel,controls,grid,status,clientToggle:toggle,presetSelect},
            services:{
              captureForFrame:()=>null,selectItem:()=>{},loadHistogram:()=>{},
              readDensityCurve:ch=>state.curves[ch],
              writeDensityCurve:(ch,pts)=>{state.curves[ch]=pts},
              readDensityCurves:()=>state.density_curves,
              writeDensityCurves:(dc,fallback)=>{
                if(!dc){state.density_curves=null;return}
                state.density_curves=dc;
                if(fallback)state.curves={...state.curves,...fallback};
              },
              readMatrix:()=>state.matrix,
              writeMatrix:m=>{state.matrix=m},
              readShadowRolloff:()=>state.shadow_rolloff,
              writeShadowRolloff:v=>{state.shadow_rolloff=Boolean(v)},
              readFilm:()=>state.film,
              writeFilm:f=>{filmWrites.push(f);state.film={...f}},
              requestPresetList:async()=>({presets:presetList}),
              serializePreset:value=>value,
              requestPresetSave:async payload=>{
                savedPayloads.push(JSON.parse(JSON.stringify(payload)));
                const item={...payload,id:'vision3-500t-ecn-2',built_in:false};
                presetList=[...presetList,item];
                return item;
              },
              drawDensity:()=>{},commitBatchEdits:()=>{},scheduleSharedState:()=>{},rebuild:()=>{},
            },
          });
          await controller.loadPresets();
          const saved=await controller.saveNamedPreset('Vision3 500T','ECN-2');

          // Mutate the roll to completely different existing curves, matrix, shadow_rolloff, and film.
          state.curves={red:[[0,0],[.5,.2],[1,1]],green:[[0,0],[1,1]],blue:[[0,0],[1,1]]};
          state.density_curves={red:[[0,0],[.4,.1],[1.4,1.4]],green:[[0,0],[1.4,1.4]],blue:[[0,0],[1.4,1.4]]};
          state.matrix=[[1,-.2,0],[0,1,0],[0,0,1]];
          state.shadow_rolloff=false;
          state.film={type:'c41',ecn2_development:true,balance:'daylight'};
          const matchedBefore=controller.syncPresetSelection();

          // Apply the saved preset: it must override every setting including density_curves and film.
          controller.applyPreset('vision3-500t-ecn-2');
          const afterSaved=JSON.parse(JSON.stringify(state));
          const matchedAfterSaved=controller.syncPresetSelection();

          // Apply neutral: it must clear existing density_curves and reset film, matrix, shadow_rolloff.
          controller.applyPreset('neutral');
          const afterNeutral=JSON.parse(JSON.stringify(state));
          const matchedAfterNeutral=controller.syncPresetSelection();

          controller.dispose();panel.remove();
          return {
            savedId:saved.id,
            payload:savedPayloads[0],
            matchedBefore,
            afterSaved,
            matchedAfterSaved,
            afterNeutral,
            matchedAfterNeutral,
            filmWrites,
          };
        })()
        """
    )

    assert result["savedId"] == "vision3-500t-ecn-2"
    assert result["payload"]["film"] == {"type": "ecn2", "ecn2_development": False, "balance": "tungsten"}
    assert result["payload"]["density_curves"]["red"] == [[0, 0], [0.7, 0.85], [1.6, 1.6]]
    assert result["payload"]["shadow_rolloff"] is True
    assert result["matchedBefore"] == "custom"
    assert result["afterSaved"]["density_curves"]["red"] == [[0, 0], [0.7, 0.85], [1.6, 1.6]]
    assert result["afterSaved"]["matrix"][0][1] == 0.1
    assert result["afterSaved"]["shadow_rolloff"] is True
    assert result["afterSaved"]["film"] == {"type": "ecn2", "ecn2_development": False, "balance": "tungsten"}
    assert result["matchedAfterSaved"] == "vision3-500t-ecn-2"
    assert result["afterNeutral"]["density_curves"] is None
    assert result["afterNeutral"]["curves"]["red"] == [[0, 0], [1, 1]]
    assert result["afterNeutral"]["matrix"] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    assert result["afterNeutral"]["shadow_rolloff"] is False
    assert result["afterNeutral"]["film"] == {"type": "c41", "ecn2_development": False, "balance": "daylight"}
    assert result["matchedAfterNeutral"] == "neutral"

