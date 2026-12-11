"""Real-browser checks for the isolated Edit feature controller."""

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
    / "edit.js"
)


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-edit-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.makeEditLifecycle=()=>{
              document.body.replaceChildren();
              const element=name=>{const value=document.createElement(name);document.body.append(value);return value};
              const elements={levelOverlay:element('div'),emptyPreview:element('div'),
                viewLabel:element('span'),timing:element('span'),renderStatus:element('span'),
                cms:element('input'),highlightRecovery:element('input')};
              elements.cms.type='checkbox';elements.highlightRecovery.type='checkbox';
              const state={cms:true,highlight_recovery:true,geometry:{quarter_turns:0}};
              const runtime={editorAvailable:true,activeCaptureId:'old',libraryItems:[{id:'old'}],
                exactNikonAvailable:true,sourceQuarterTurns:0,cropGeometry:{crop:true},
                cropEditing:true,activeThumbnailUrl:'data:old'};
              const calls=[];
              const write=patch=>{calls.push(['runtime',JSON.parse(JSON.stringify(patch))]);Object.assign(runtime,patch)};
              const savedEdits={activeKey:'capture:old',setActive:value=>{calls.push(['saved-active',value?.id??value]);
                  savedEdits.activeKey=value?.id?`capture:${value.id}`:value||null},
                saveCurrent:()=>calls.push('save-current'),read:key=>{calls.push(['read-edit',key]);return{cms:false}},
                restore:(saved,cms,turns)=>{calls.push(['restore-edit',saved,cms,turns]);state.cms=saved?.cms??cms;
                  state.geometry={quarter_turns:turns};return state}};
              let draft=true;
              const features={
                render:{clear:()=>calls.push('render-clear')},
                pixels:{clear:()=>calls.push('pixels-clear'),invalidateCrop:()=>calls.push('crop-invalid'),
                  invalidateBase:()=>calls.push('base-invalid')},
                geometry:{saveCurrentDraft:()=>calls.push('save-draft'),hasDraft:()=>{calls.push('has-draft');return draft},
                  clearSelection:()=>calls.push('geometry-clear'),select:value=>calls.push(['geometry-select',value]),
                  sync:()=>calls.push('geometry-sync')},
                preview:{clear:()=>calls.push('preview-clear'),resetResolution:()=>calls.push('resolution-reset')},
                viewport:{clear:()=>calls.push('viewport-clear')},
                precalibration:{clearAnalysis:()=>calls.push('analysis-clear'),
                  clearHistogram:value=>calls.push(['histogram-clear',value]),syncMatrix:()=>calls.push('matrix-sync'),
                  drawAnalysis:()=>calls.push('analysis-draw'),drawDensity:()=>calls.push('density-draw')},
                color:{setCmsAvailability:value=>{calls.push(['cms-available',value]);if(!value)state.cms=false},
                  sync:()=>calls.push('color-sync')},
                preferences:{apply:value=>calls.push(['preferences-apply',value])},
              };
              const lifecycle=new NkcolorEditFeature.EditLifecycle({state,elements,savedEdits,
                runtime:{readLibrary:()=>runtime.libraryItems,write},features,
                scheduleState:()=>calls.push('schedule-state'),
                setProcessing:(show,message)=>calls.push(['processing',show,message]),
                readPreferences:()=>({memoryLimitMb:512})});
              return {lifecycle,state,runtime,calls,elements,setDraft:value=>{draft=value}};
            };
            """
        )
        yield page


def test_tab_activity_defers_a_rebuild_until_edit_becomes_active(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const calls=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:async()=>({}),beginSelection:()=>{},leaveCurrent:()=>{},
            acceptSelection:()=>{},renderCurrent:context=>{calls.push(['render',context.reason]);return Promise.resolve()},
            renderFrames:()=>calls.push(['frames']),onActiveChange:value=>calls.push(['active',value]),
          }});
          controller.update({available:true,activeId:'a',libraryItems:[{id:'a'}]});
          controller.requestRebuild();
          const inactive={active:controller.active,pending:controller.pendingRebuild,calls:[...calls]};
          await controller.setActive(true);
          const active={active:controller.active,pending:controller.pendingRebuild,calls:[...calls]};
          await controller.setActive(true);
          controller.setActive(false);
          return {inactive,active,finalCalls:calls,model:controller.model};
        })()
        """
    )

    assert result == {
        "inactive": {"active": False, "pending": True, "calls": []},
        "active": {
            "active": True,
            "pending": False,
            "calls": [["active", True], ["frames"], ["render", "pending-rebuild"]],
        },
        "finalCalls": [
            ["active", True],
            ["frames"],
            ["render", "pending-rebuild"],
            ["active", False],
        ],
        "model": {
            "available": True,
            "activeId": "a",
            "libraryItems": [{"id": "a"}],
        },
    }


def test_selection_queue_skips_replaced_and_stale_requests(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const requests=[],accepted=[],begun=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:item=>new Promise((resolve,reject)=>requests.push({item,resolve,reject})),
            beginSelection:context=>begun.push([context.item.id,context.message]),
            leaveCurrent:()=>{},acceptSelection:context=>accepted.push(context.item.id),
            renderCurrent:()=>{},renderFrames:()=>{},
          }});
          const first=controller.select({id:'a',preview:false},false);
          const replaced=controller.select({id:'b',preview:false},false);
          const latest=controller.select({id:'c',preview:false},false);
          const replacedResult=await replaced;
          requests[0].resolve({active_capture_id:'a',library:[{id:'a'}]});
          await new Promise(resolve=>setTimeout(resolve,0));
          const afterFirst={requests:requests.map(request=>request.item.id),accepted:[...accepted]};
          requests[1].resolve({active_capture_id:'c',library:[{id:'c'}],nikon_available:true,cms_supported:true});
          return {replacedResult,first:await first,latest:await latest,afterFirst,
            requests:requests.map(request=>request.item.id),accepted,begun,model:controller.model};
        })()
        """
    )

    assert result == {
        "replacedResult": False,
        "first": False,
        "latest": True,
        "afterFirst": {"requests": ["a", "c"], "accepted": []},
        "requests": ["a", "c"],
        "accepted": ["c"],
        "begun": [
            ["a", "Opening scan…"],
            ["b", "Opening scan…"],
            ["c", "Opening scan…"],
        ],
        "model": {
            "available": True,
            "activeId": "c",
            "libraryItems": [{"id": "c"}],
        },
    }


def test_selection_snapshot_is_read_only_and_tracks_queue_state(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let resolveSelection;
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:()=>new Promise(resolve=>{resolveSelection=resolve}),
            beginSelection:()=>{},leaveCurrent:()=>{},acceptSelection:()=>{},
            renderCurrent:()=>{},renderFrames:()=>{},
          }});
          const initial=controller.selectionSnapshot();
          const operation=controller.select({id:'a'},false);
          await Promise.resolve();
          const pending=controller.selectionSnapshot();
          let mutationError=false;
          try{(function(){'use strict';pending.version=99})()}catch(_error){mutationError=true}
          resolveSelection({active_capture_id:'a',library:[{id:'a'}]});
          await operation;
          const complete=controller.selectionSnapshot();
          return {initial,pending,complete,mutationError,
            frozen:[Object.isFrozen(initial),Object.isFrozen(pending),Object.isFrozen(complete)],
            controllerVersion:controller.selectionVersion};
        })()
        """
    )

    assert result == {
        "initial": {"version": 0, "active": False, "pending": False, "targetId": None},
        "pending": {"version": 1, "active": True, "pending": False, "targetId": "a"},
        "complete": {"version": 1, "active": False, "pending": False, "targetId": None},
        "mutationError": True,
        "frozen": [True, True, True],
        "controllerVersion": 1,
    }


def test_selection_reports_one_correlated_open_sequence(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const reports=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:async(item,context)=>({active_capture_id:item.id,library:[item],context}),
            beginSelection:()=>{},leaveCurrent:()=>{},acceptSelection:()=>{},
            renderCurrent:()=>true,renderFrames:()=>{},
            createOperationId:version=>`browser-${version}`,
            report:(name,detail)=>reports.push([name,detail]),
          }});
          const opened=await controller.select({id:'frame-a'},true);
          return {opened,reports};
        })()
        """
    )

    assert result["opened"] is True
    assert [entry[1]["stage"] for entry in result["reports"]] == [
        "queued",
        "select-request",
        "select-response",
        "ready",
    ]
    assert all(entry[1]["operation_id"] == "browser-1" for entry in result["reports"])


def test_selection_reports_a_preview_that_returns_without_pixels(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const reports=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:async item=>({active_capture_id:item.id,library:[item]}),
            beginSelection:()=>{},leaveCurrent:()=>{},acceptSelection:()=>{},
            renderCurrent:()=>false,renderFrames:()=>{},
            createOperationId:()=> 'browser-failed',
            report:(_name,detail)=>reports.push(detail),
          }});
          return {opened:await controller.select({id:'frame-a'}),reports};
        })()
        """
    )

    assert result["opened"] is False
    assert result["reports"][-1]["stage"] == "preview-failed"
    assert result["reports"][-1]["operation_id"] == "browser-failed"


def test_return_to_cleared_current_image_loads_it_again(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const requests=[],accepted=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:item=>new Promise(resolve=>requests.push({item,resolve})),
            beginSelection:()=>{},leaveCurrent:()=>{},
            acceptSelection:context=>accepted.push(context.item.id),renderCurrent:()=>{},
          }});
          controller.update({available:true,activeId:'a',libraryItems:[{id:'a'},{id:'b'}]});
          const away=controller.select({id:'b'},false);
          const back=controller.select({id:'a'},false);
          requests[0].resolve({active_capture_id:'b',library:[{id:'a'},{id:'b'}]});
          await new Promise(resolve=>setTimeout(resolve,0));
          const afterAway=requests.map(request=>request.item.id);
          requests[1].resolve({active_capture_id:'a',library:[{id:'a'},{id:'b'}]});
          return {away:await away,back:await back,afterAway,
            requests:requests.map(request=>request.item.id),accepted,model:controller.model};
        })()
        """
    )

    assert result == {
        "away": False,
        "back": True,
        "afterAway": ["b", "a"],
        "requests": ["b", "a"],
        "accepted": ["a"],
        "model": {
            "available": True,
            "activeId": "a",
            "libraryItems": [{"id": "a"}, {"id": "b"}],
        },
    }


def test_selection_runs_edit_lifecycle_and_render_callbacks_in_order(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const events=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:async item=>{events.push(['select',item.id]);return{
              active_capture_id:item.id,
              library:[{id:item.id,frame_rotation:5,infrared_available:true},{id:'other'}],
              nikon_available:true,cms_supported:false,
            }},
            activateEdit:()=>events.push(['activate-edit']),
            beginSelection:context=>events.push(['begin',context.item.id,context.message]),
            leaveCurrent:context=>events.push(['leave',context.activeId]),
            acceptSelection:context=>events.push(['accept',context.activeItem.id,context.quarterTurns,context.cmsSupported,context.nikonAvailable,context.infraredAvailable]),
            loadHistogram:context=>events.push(['histogram',context.activeId,context.version]),
            syncControls:context=>events.push(['controls',context.activeId]),
            renderFrames:()=>events.push(['frames']),scheduleState:()=>events.push(['save-state']),
            renderCurrent:context=>events.push(['render',context.reason,context.activeId]),
            setProcessing:(show,message)=>events.push(['processing',show,message]),
            setStatus:message=>events.push(['status',message]),
            recordTiming:name=>events.push(['timing',name]),
          }});
          controller.update({available:true,activeId:'old',libraryItems:[{id:'old'}]});
          const opened=await controller.select({id:'preview',preview:true},true);
          await new Promise(resolve=>setTimeout(resolve,0));
          return {opened,events,model:controller.model};
        })()
        """
    )

    assert result["opened"] is True
    assert result["model"] == {
        "available": True,
        "activeId": "preview",
        "libraryItems": [
            {"id": "preview", "frame_rotation": 5, "infrared_available": True},
            {"id": "other"},
        ],
    }
    assert result["events"] == [
        ["begin", "preview", "Opening preview…"],
        ["activate-edit"],
        ["processing", True, "Processing preview…"],
        ["status", "Opening preview…"],
        ["leave", "old"],
        ["select", "preview"],
        ["accept", "preview", 1, False, True, True],
        ["histogram", "preview", 1],
        ["controls", "preview"],
        ["frames"],
        ["save-state"],
        ["render", "selection", "preview"],
        ["timing", "open image total"],
    ]


def test_background_precalibration_selection_does_not_render_the_editor(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const events=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:async item=>({active_capture_id:item.id,library:[item]}),
            beginSelection:()=>{},leaveCurrent:()=>{},acceptSelection:()=>{},
            loadHistogram:()=>events.push('histogram'),syncControls:()=>events.push('controls'),
            loadAnalysis:()=>events.push('analysis'),renderFrames:()=>events.push('frames'),
            scheduleState:()=>events.push('save-state'),renderCurrent:()=>events.push('editor'),
            renderPrecalibration:()=>events.push('precal'),
            isPrecalibrationActive:()=>true,
            setProcessing:(show)=>events.push(show?'busy':'idle'),
          }});
          const opened=await controller.select({id:'a',preview:false},false);
          return {opened,events};
        })()
        """
    )

    assert result == {
        "opened": True,
        "events": [
            "busy",
            "histogram",
            "controls",
            "analysis",
            "frames",
            "save-state",
            "idle",
            "precal",
        ],
    }


def test_crop_render_error_clear_and_dispose_keep_state_consistent(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const events=[],requests=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:item=>new Promise((resolve,reject)=>requests.push({item,resolve,reject})),
            beginSelection:()=>{},leaveCurrent:()=>{},acceptSelection:()=>{},
            renderCurrent:()=>events.push('editor'),openCropEditor:()=>events.push('crop'),
            isCropOpen:()=>true,renderFrames:()=>events.push('frames'),
            clearEditor:()=>events.push('clear'),setStatus:value=>events.push(['status',value]),
            setProcessing:value=>events.push(value?'busy':'idle'),
          }});
          const failed=controller.select({id:'bad'},false);requests[0].reject(new Error('Could not open image.'));
          const failedResult=await failed;
          const stale=controller.select({id:'slow'},false);
          controller.clear();
          requests[1].resolve({active_capture_id:'slow',library:[{id:'slow'}]});
          const staleResult=await stale;
          controller.dispose();controller.dispose();
          const afterDispose=await controller.select({id:'later'},false);
          return {failedResult,staleResult,afterDispose,events,model:controller.model,
            disposed:controller.disposed,requests:requests.map(request=>request.item.id)};
        })()
        """
    )

    assert result == {
        "failedResult": False,
        "staleResult": False,
        "afterDispose": False,
        "events": [
            "busy",
            ["status", "Opening scan…"],
            ["status", "Could not open image."],
            "idle",
            "busy",
            ["status", "Opening scan…"],
            "clear",
            "frames",
            "clear",
        ],
        "model": {"available": False, "activeId": None, "libraryItems": []},
        "disposed": True,
        "requests": ["bad", "slow"],
    }


def test_edit_lifecycle_clear_display_and_reset_have_distinct_effects(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditLifecycle();
          fixture.lifecycle.clearDisplay('Opening preview…');
          const display={calls:[...fixture.calls],runtime:{...fixture.runtime},
            text:[fixture.elements.emptyPreview.textContent,fixture.elements.emptyPreview.style.display,
              fixture.elements.viewLabel.textContent,fixture.elements.timing.textContent]};
          fixture.calls.length=0;fixture.lifecycle.reset();
          return {display,reset:{calls:fixture.calls,runtime:fixture.runtime,
            active:fixture.lifecycle.savedActiveKey,
            text:[fixture.elements.emptyPreview.textContent,fixture.elements.emptyPreview.style.display,
              fixture.elements.viewLabel.textContent,fixture.elements.timing.textContent,
              fixture.elements.renderStatus.textContent]}};
        })()
        """
    )

    assert result["display"]["runtime"] == {
        "editorAvailable": True,
        "activeCaptureId": "old",
        "libraryItems": [{"id": "old"}],
        "exactNikonAvailable": True,
        "sourceQuarterTurns": 0,
        "cropGeometry": None,
        "cropEditing": True,
        "activeThumbnailUrl": None,
    }
    assert result["display"]["calls"] == [
        "render-clear",
        ["runtime", {"cropGeometry": None, "activeThumbnailUrl": None}],
        "pixels-clear",
        "geometry-clear",
        "preview-clear",
        ["processing", True, "Opening preview…"],
    ]
    assert result["display"]["text"] == ["Opening preview…", "flex", "Opening preview…", ""]
    assert result["reset"]["runtime"] == {
        "editorAvailable": False,
        "activeCaptureId": None,
        "libraryItems": [{"id": "old"}],
        "exactNikonAvailable": False,
        "sourceQuarterTurns": 0,
        "cropGeometry": None,
        "cropEditing": False,
        "activeThumbnailUrl": None,
    }
    assert result["reset"]["active"] is None
    assert result["reset"]["calls"] == [
        ["runtime", {"editorAvailable": False, "activeCaptureId": None}],
        ["saved-active", None],
        ["runtime", {"exactNikonAvailable": False, "cropGeometry": None, "activeThumbnailUrl": None}],
        "render-clear",
        ["runtime", {"cropEditing": False}],
        "pixels-clear",
        "geometry-clear",
        "preview-clear",
        "viewport-clear",
        "analysis-clear",
        ["histogram-clear", {"clearBounds": True}],
        ["processing", False, ""],
        "color-sync",
    ]
    assert result["reset"]["text"] == [
        "Open a capture or fetch a scanner preview.", "flex", "No image", "", "No capture is open."
    ]


def test_edit_lifecycle_begin_and_leave_preserve_draft_order(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditLifecycle();
          fixture.lifecycle.beginSelection({message:'Opening scan…'});
          const withDraft=[...fixture.calls];
          fixture.calls.length=0;fixture.setDraft(false);
          fixture.lifecycle.beginSelection({message:'Opening preview…'});
          const withoutDraft=[...fixture.calls];
          fixture.calls.length=0;fixture.lifecycle.leaveCurrent();
          return {withDraft,withoutDraft,leave:fixture.calls};
        })()
        """
    )

    display_tail = [
        "render-clear",
        ["runtime", {"cropGeometry": None, "activeThumbnailUrl": None}],
        "pixels-clear",
        "geometry-clear",
        "preview-clear",
    ]
    assert result["withDraft"] == [
        "save-draft", "has-draft", "schedule-state",
        ["runtime", {"editorAvailable": False}],
        ["histogram-clear", None],
        *display_tail,
        ["processing", True, "Opening scan…"],
    ]
    assert result["withoutDraft"] == [
        "save-draft", "has-draft",
        ["runtime", {"editorAvailable": False}],
        ["histogram-clear", None],
        *display_tail,
        ["processing", True, "Opening preview…"],
    ]
    assert result["leave"] == ["save-current", "analysis-clear"]


def test_edit_lifecycle_accept_and_sync_preserve_state_identity_and_order(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditLifecycle(),original=fixture.state;
          const context={result:{active_capture_id:'new',library:[{id:'new'}]},activeItem:{id:'new'},
            quarterTurns:3,cmsSupported:false,nikonAvailable:true};
          fixture.lifecycle.acceptSelection(context);
          const accepted=[...fixture.calls];fixture.calls.length=0;
          fixture.lifecycle.syncControls();
          return {accepted,synced:fixture.calls,same:fixture.state===original,state:fixture.state,
            runtime:fixture.runtime,controls:{cms:fixture.elements.cms.checked,
              highlight:fixture.elements.highlightRecovery.checked}};
        })()
        """
    )

    assert [item[0] if isinstance(item, list) else item for item in result["accepted"]] == [
        "runtime", "saved-active", "runtime", "read-edit", "restore-edit", "runtime",
        "crop-invalid", "geometry-select", "resolution-reset", "cms-available",
        "base-invalid", "runtime",
    ]
    assert result["synced"] == [
        "geometry-sync", "matrix-sync", "analysis-draw", "density-draw", "color-sync",
        ["preferences-apply", {"memoryLimitMb": 512}],
    ]
    assert result["same"] is True
    assert result["state"]["cms"] is False
    assert result["runtime"] == {
        "editorAvailable": True,
        "activeCaptureId": "new",
        "libraryItems": [{"id": "new"}],
        "exactNikonAvailable": True,
        "sourceQuarterTurns": 3,
        "cropGeometry": None,
        "cropEditing": True,
        "activeThumbnailUrl": None,
    }
    assert result["controls"] == {"cms": False, "highlight": True}


def test_fast_arrow_moves_count_from_the_image_being_opened(browser):
    """User report 2026-10-30: edits dropped on changing images.

    A second arrow press while the first image still opened counted from
    the old image. Fast presses landed on the wrong image.
    """
    result = browser.evaluate(
        """
        (async()=>{
          const requests=[];
          const controller=new NkcolorEditFeature.EditFeature({services:{
            selectImage:item=>new Promise(resolve=>requests.push({item,resolve})),
            beginSelection:()=>{},leaveCurrent:()=>{},acceptSelection:()=>{},
            renderCurrent:()=>{},renderFrames:()=>{},
          }});
          const items=['a','b','c','d'].map(id=>({id,preview:false}));
          controller.update({available:true,activeId:'b',libraryItems:items},{render:false});
          controller.moveSelection(items,1,false);
          await new Promise(resolve=>setTimeout(resolve,0));
          controller.moveSelection(items,1,false);
          const target=controller.selectionSnapshot().pending;
          requests[0].resolve({active_capture_id:'c',library:items});
          await new Promise(resolve=>setTimeout(resolve,0));
          while(requests.length>1&&!requests[1].done){requests[1].done=true;
            requests[1].resolve({active_capture_id:requests[1].item.id,library:items});
            await new Promise(resolve=>setTimeout(resolve,0))}
          return {requested:requests.map(request=>request.item.id),target,active:controller.activeId};
        })()
        """
    )

    assert result == {"requested": ["c", "d"], "target": True, "active": "d"}


def test_selecting_in_precalibration_then_entering_edit_renders_and_reveals_sidebar(browser):
    """Selecting a frame in Pre-calibration and switching to Edit must render
    it in the previewer and scroll the Edit sidebar to that frame."""
    result = browser.evaluate(
        """
        (async()=>{
          let precalActive = true;
          const renders = [], reveals = [], precalRenders = [];
          const controller = new NkcolorEditFeature.EditFeature({services:{
            selectImage: async item => ({
              active_capture_id: item.id,
              library: [{id: 'a'}, {id: 'b'}, {id: 'c'}],
              nikon_available: true,
              cms_supported: true,
            }),
            beginSelection: () => {},
            leaveCurrent: () => {},
            acceptSelection: () => {},
            renderCurrent: ctx => { renders.push([ctx.reason, ctx.activeId]); return true; },
            renderFrames: () => {},
            renderPrecalibration: ctx => { precalRenders.push(ctx.activeId); },
            isPrecalibrationActive: () => precalActive,
            revealSelection: item => { reveals.push(item.id); },
          }});
          // User clicks frame 'c' while in Pre-calibration tab.
          await controller.select({id: 'c'}, false);
          const beforeEdit = {renders: [...renders], reveals: [...reveals], precalRenders: [...precalRenders]};
          // User switches to Edit tab.
          precalActive = false;
          await controller.setActive(true);
          return {beforeEdit, afterEdit: {renders, reveals}};
        })()
        """
    )

    assert result == {
        "beforeEdit": {"renders": [], "reveals": [], "precalRenders": ["c"]},
        "afterEdit": {"renders": [["pending-rebuild", "c"]], "reveals": ["c"]},
    }

