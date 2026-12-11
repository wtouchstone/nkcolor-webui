"""Real-browser checks for the isolated Edit workspace coordinator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
EDIT_MODULE = STATIC / "features" / "edit.js"
MODULE = STATIC / "features" / "edit-workspace.js"


@pytest.fixture(scope="module")
def browser():
    with running_browser(wait_for_app=False) as page:
        page.call("Page.navigate", {"url": "about:blank"})
        page.wait_for("document.readyState === 'complete'")
        page.evaluate(f"(0, eval)({json.dumps(EDIT_MODULE.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.workspaceDeferred=()=>{
              let resolve,reject;
              const promise=new Promise((yes,no)=>{resolve=yes;reject=no});
              return{promise,resolve,reject};
            };
            globalThis.makeEditWorkspace=(overrides={})=>{
              document.body.replaceChildren();
              const editPanel=document.createElement('section');
              const editable=document.createElement('input');
              editPanel.append(editable);document.body.append(editPanel);
              const element=name=>{const value=document.createElement(name);document.body.append(value);return value};
              const elements={window,editPanel,levelOverlay:element('div'),emptyPreview:element('div'),
                viewLabel:element('span'),timing:element('span'),renderStatus:element('span'),
                cms:element('input'),highlightRecovery:element('input')};
              elements.cms.type='checkbox';elements.highlightRecovery.type='checkbox';
              const identity=()=>[[0,0],[1,1]];
              const defaults=()=>({curves:{red:identity(),green:identity(),blue:identity()},
                matrix:[[1,0,0],[0,1,0],[0,0,1]],analysis_rect:null,
                output:{curves:{master:identity()}},cms:true,highlight_recovery:false,
                geometry:{rotation:0}});
              const state=defaults();state.curves.red=[[0,.1],[1,.9]];state.matrix[0][1]=.2;
              state.analysis_rect=[.1,.2,.8,.9];state.output={curves:{master:[[0,.2],[1,.8]]}};
              state.highlight_recovery=true;state.geometry={rotation:2};
              const calls=[];
              let library=overrides.library||[{id:'a',name:'A'},{id:'b',name:'B'}];
              const savedEdits={activeKey:'capture:a',selection:new Set(),batchEnabled:false,
                setActive:item=>{calls.push(['saved.active',item?.id??item]);savedEdits.activeKey=item?.id?`capture:${item.id}`:null},
                saveCurrent:()=>calls.push('saved.current'),read:key=>{calls.push(['saved.read',key]);return{cms:true}},
                restore:(saved,cms,turns)=>calls.push(['saved.restore',saved,cms,turns]),
                commitGeometries:changes=>{calls.push(['saved.geometry',changes]);return overrides.changedKeys||[]},
                geometry:key=>{calls.push(['saved.geometry.read',key]);return{key}}};
              let draft=false;
              const features={
                render:{clear:()=>calls.push('render.clear'),queue:(quality,original)=>{calls.push(['render.queue',quality,original]);return 'queued'}},
                pixels:{clear:()=>calls.push('pixels.clear'),invalidateCrop:()=>calls.push('pixels.crop'),
                  invalidateBase:()=>calls.push('pixels.base'),queueHistograms:()=>calls.push('pixels.histograms')},
                geometry:{saveCurrentDraft:()=>calls.push('geometry.saveDraft'),hasDraft:()=>draft,
                  clearSelection:()=>calls.push('geometry.clear'),select:value=>calls.push(['geometry.select',value]),
                  sync:()=>calls.push('geometry.sync'),setCropGeometry:value=>calls.push(['geometry.crop',value]),
                  displayedGeometry:()=>({rotation:4}),open:()=>{calls.push('geometry.open');return 'opened'},
                  finish:()=>{calls.push('geometry.finish');return 'finished'},
                  quarterTurn:value=>{calls.push(['geometry.turn',value]);return value}},
                preview:{viewSnapshot:()=>Object.freeze({resolution:'fast'}),clear:()=>calls.push('preview.clear'),resetResolution:()=>calls.push('preview.reset'),
                  load:value=>{calls.push(['preview.load',value]);return overrides.previewLoad?.promise||value}},
                viewport:{clear:()=>calls.push('viewport.clear'),relayout:()=>calls.push('viewport.relayout')},
                precalibration:{clearAnalysis:()=>calls.push('precal.clearAnalysis'),
                  clearHistogram:value=>calls.push(['precal.clearHistogram',value]),syncMatrix:()=>calls.push('precal.syncMatrix'),
                  drawAnalysis:()=>calls.push('precal.drawAnalysis'),drawDensity:()=>calls.push('precal.drawDensity'),
                  loadHistogram:(id,version)=>{calls.push(['precal.histogram',id,version]);return overrides.histogram?.promise||true},
                  invalidate:()=>calls.push('precal.invalidate')},
                color:{setCmsAvailability:value=>calls.push(['color.cms',value]),sync:()=>calls.push('color.sync')},
                preferences:{apply:value=>calls.push(['preferences.apply',value])},
                frameLibrary:{selectableCaptures:()=>library,invalidateCapture:id=>calls.push(['frames.capture',id]),
                  revealCapture:id=>{calls.push(['frames.reveal',id]);return true}},
                frameLists:{invalidate:sections=>calls.push(['frames.invalidate',sections]),
                  render:options=>{calls.push(['frames.render',options]);return true}},
              };
              const services={
                selectImage:item=>{calls.push(['select.request',item.id]);return overrides.selection?.promise||
                  Promise.resolve({active_capture_id:item.id,library,cms_supported:true,nikon_available:true})},
                activateEdit:()=>calls.push('activate.edit'),scheduleState:()=>calls.push('state.schedule'),
                pushState:()=>{calls.push('state.push');return overrides.push?.promise||Promise.resolve(true)},
                readPreferences:()=>({editPreviewPixels:2048,experimental:{precalibration:overrides.precalibration!==false}}),defaultEdit:defaults,
                readDensityBounds:()=>[.2,1.8],setProcessing:(...value)=>calls.push(['processing',...value]),
                setStatus:value=>calls.push(['status',value]),
                setCropEditingClass:value=>calls.push(['crop.class',value]),
                isPrecalibrationActive:()=>Boolean(overrides.precalibrationActive),
                isCropOpen:()=>Boolean(overrides.cropOpen),
                renderPrecalibration:()=>{calls.push('precal.render');return true},
                updateActiveThumbnail:()=>calls.push('thumbnail.update'),
                recordTiming:(...value)=>calls.push(['timing',...value]),now:(()=>{let value=10;return()=>value++})(),
              };
              const runtime={readLibrary:()=>library,writeLibrary:value=>{calls.push(['library.write',value]);library=value}};
              const workspace=new NkcolorEditWorkspace.EditWorkspaceCoordinator({
                components:{EditFeature:NkcolorEditFeature.EditFeature,EditLifecycle:NkcolorEditFeature.EditLifecycle},
                state,savedEdits,features,elements,runtime,services,
              });
              return{workspace,state,savedEdits,features,elements,services,runtime,calls,editable,
                get library(){return library},setDraft:value=>{draft=value}};
            };
            """
        )
        yield page


def test_initial_model_and_hydration_keep_the_library_boundary(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeEditWorkspace(),next=[{id:'c'}];
          const initial=made.workspace.model;
          const changed=made.workspace.hydrate({available:true,activeId:'c',libraryItems:next,
            exactNikonAvailable:true,sourceQuarterTurns:3,cropGeometry:{real_crop:[0,0,1,1]},cropEditing:true});
          next.push({id:'mutated'});
          const answer={initial,changed,model:made.workspace.model,library:made.library,
            frozen:Object.isFrozen(made.workspace.model),selectionVersion:made.workspace.selectionVersion};
          made.workspace.dispose();return answer;
        })()
        """
    )

    assert result["initial"] == {
        "available": False,
        "activeId": None,
        "exactNikonAvailable": False,
        "sourceQuarterTurns": 0,
        "cropGeometry": None,
        "cropEditing": False,
        "libraryItems": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
    }
    assert result["changed"] is True
    assert result["model"]["activeId"] == "c"
    assert result["model"]["sourceQuarterTurns"] == 3
    assert result["library"] == [{"id": "c"}]
    assert result["frozen"] is True
    assert result["selectionVersion"] == 0


def test_payload_leaves_out_pre_calibration_while_it_is_off(browser):
    """User direction, 2026-11-09: pre-calibration is an experimental
    preference; off, no render gets its curves, matrix or density axis."""
    result = browser.evaluate(
        """
        (()=>{
          const made=makeEditWorkspace({precalibration:false});made.workspace.hydrate({available:true,activeId:'a'});
          const payload=made.workspace.payload('draft',false);
          made.workspace.dispose();return payload;
        })()
        """
    )

    assert result["curves"]["red"] == [[0, 0], [1, 1]]
    assert result["matrix"] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    assert result["density_bounds"] is None


def test_payload_and_preview_rebuild_flag_preserve_current_order(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeEditWorkspace();made.workspace.hydrate({available:true,activeId:'a'});
          const normal=made.workspace.payload('draft',false),original=made.workspace.payload('display',true);
          made.workspace.markNikonRebuild();
          const first=await made.workspace.loadFullPreview(false,false);
          const second=await made.workspace.loadFullPreview(false,true);
          const answer={normal,original,first,second,calls:made.calls.filter(value=>Array.isArray(value)&&value[0]==='preview.load')};
          made.workspace.dispose();return answer;
        })()
        """
    )

    assert result["normal"]["quality"] == "draft"
    assert result["normal"]["curves"]["red"] == [[0, 0.1], [1, 0.9]]
    assert result["normal"]["density_bounds"] == [0.2, 1.8]
    assert result["normal"]["edit_preview_pixels"] == 2048
    assert result["original"]["curves"]["red"] == [[0, 0], [1, 1]]
    assert result["original"]["matrix"] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    assert result["original"]["analysis_rect"] is None
    assert result["original"]["highlight_recovery"] is False
    assert result["calls"] == [
        ["preview.load", {"original": False, "preserveView": False, "rebuilding": True}],
        ["preview.load", {"original": False, "preserveView": True, "rebuilding": False}],
    ]


def test_payload_sends_dust_removal_off_for_a_scan_without_infrared(browser):
    """User report 2026-12-04: failed "Render current full preview" items with
    "this packed TIFF has no infrared channel". The control showed off for a
    scan with no infrared layer, but the render sent the saved setting."""
    result = browser.evaluate(
        """
        (()=>{
          const made=makeEditWorkspace();made.workspace.hydrate({available:true,activeId:'a'});
          made.workspace.state.infrared_dust='normal';
          const color=made.workspace.features.color;
          const unknown=made.workspace.payload('display',false).infrared_dust;
          Object.defineProperty(color,'infraredAvailable',{value:true,configurable:true});
          const withLayer=made.workspace.payload('display',false).infrared_dust;
          Object.defineProperty(color,'infraredAvailable',{value:false,configurable:true});
          const without=made.workspace.payload('display',false).infrared_dust;
          made.workspace.dispose();return {unknown,withLayer,without};
        })()
        """
    )

    assert result == {"unknown": "normal", "withLayer": "normal", "without": "off"}


def test_rebuild_routes_save_before_precalibration_and_edit_directly(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const precal=makeEditWorkspace({precalibrationActive:true});
          await precal.workspace.requestNikonRebuild();
          const precalCalls=precal.calls.slice();precal.workspace.dispose();
          const edit=makeEditWorkspace();edit.workspace.hydrate({available:true,activeId:'a'});
          await edit.workspace.setActive(true);edit.calls.length=0;
          await edit.workspace.requestNikonRebuild();
          const editCalls=edit.calls.slice();edit.workspace.dispose();
          return{precalCalls,editCalls};
        })()
        """
    )

    assert result["precalCalls"].index("state.push") < result["precalCalls"].index("precal.invalidate")
    assert "precal.invalidate" not in result["editCalls"]
    assert any(call[0:2] == ["preview.load", {"original": False, "preserveView": True, "rebuilding": True}]
               for call in result["editCalls"] if isinstance(call, list))


def test_geometry_acceptance_has_two_explicit_sequences(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeEditWorkspace(),first={real_crop:[.1,.1,.9,.9]},second={real_crop:[.2,.2,.8,.8]};
          made.workspace.acceptPreviewGeometry(first);const preview=made.calls.slice();made.calls.length=0;
          made.workspace.acceptEditedGeometry(second);const edited=made.calls.slice();
          const answer={preview,edited,crop:made.workspace.cropGeometry};made.workspace.dispose();return answer;
        })()
        """
    )

    assert result["preview"] == [["geometry.crop", {"real_crop": [0.1, 0.1, 0.9, 0.9]}], "pixels.crop"]
    assert result["edited"] == [
        "pixels.crop", "viewport.relayout", "pixels.histograms", "thumbnail.update",
        ["frames.render", {"sections": ["edit"]}],
    ]
    assert result["crop"] == {"real_crop": [0.2, 0.2, 0.8, 0.8]}


def test_geometry_commit_preserves_save_and_render_order(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeEditWorkspace({changedKeys:['capture:a','capture:b']});
          made.workspace.hydrate({available:true,activeId:'a'});made.calls.length=0;
          const changed=await made.workspace.commitGeometryChanges({changes:{'capture:a':{rotation:1}}});
          const calls=made.calls.slice();made.workspace.dispose();return{changed,calls};
        })()
        """
    )

    assert result["changed"] is True
    assert result["calls"] == [
        ["saved.geometry", {"capture:a": {"rotation": 1}}],
        "pixels.crop", ["frames.capture", "a"], ["frames.capture", "b"],
        ["frames.invalidate", None], "state.schedule", "state.push",
        ["frames.render", {"force": True}], ["precal.histogram", "a", 0],
        "pixels.base", ["preview.load", {"original": False, "preserveView": True, "rebuilding": True}],
    ]


def test_geometry_commit_returns_before_side_effects_when_unchanged(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeEditWorkspace();made.calls.length=0;
          const changed=await made.workspace.commitGeometryChanges({changes:{}});
          const calls=made.calls.slice();made.workspace.dispose();return{changed,calls};
        })()
        """
    )

    assert result == {"changed": False, "calls": [["saved.geometry", {}]]}


def test_selection_and_keyboard_navigation_use_the_existing_edit_feature(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeEditWorkspace();made.workspace.hydrate({libraryItems:made.library});
          await made.workspace.select(made.library[0],false);made.calls.length=0;
          const right=new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,cancelable:true});
          document.body.dispatchEvent(right);await new Promise(resolve=>setTimeout(resolve,0));
          const afterRight=made.calls.slice();made.calls.length=0;
          const up=new KeyboardEvent('keydown',{key:'ArrowUp',bubbles:true,cancelable:true});
          made.elements.editPanel.dispatchEvent(up);await new Promise(resolve=>setTimeout(resolve,0));
          const afterUp=made.calls.slice();made.calls.length=0;
          const ignored=new KeyboardEvent('keydown',{key:'ArrowLeft',bubbles:true,cancelable:true});
          made.editable.dispatchEvent(ignored);await Promise.resolve();
          const answer={rightPrevented:right.defaultPrevented,upPrevented:up.defaultPrevented,
            ignoredPrevented:ignored.defaultPrevented,afterRight,afterUp,ignored:made.calls.slice()};
          made.workspace.dispose();return answer;
        })()
        """
    )

    assert result["rightPrevented"] is True
    assert ["frames.reveal", "b"] in result["afterRight"]
    assert any(call == ["select.request", "b"] for call in result["afterRight"])
    assert result["upPrevented"] is True
    assert ["frames.reveal", "a"] in result["afterUp"]
    assert any(call == ["select.request", "a"] for call in result["afterUp"])
    assert result["ignoredPrevented"] is False
    assert result["ignored"] == []


def test_dispose_removes_the_key_listener_and_does_not_dispose_leaf_features(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeEditWorkspace();made.workspace.hydrate({available:true,activeId:'a',libraryItems:made.library});
          made.calls.length=0;made.workspace.dispose();made.calls.length=0;
          const event=new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,cancelable:true});
          document.body.dispatchEvent(event);await Promise.resolve();
          return{prevented:event.defaultPrevented,calls:made.calls,
            leafDisposed:Object.values(made.features).some(feature=>feature.disposed===true)};
        })()
        """
    )

    assert result == {"prevented": False, "calls": [], "leafDisposed": False}


def test_module_contains_no_scanner_or_canvas_implementation():
    source = MODULE.read_text()
    for forbidden in (
        "frameAdjustmentLimits", "adjustedFrameRect", "drawFramingThumbnail",
        "scannerFrameRequest", "createPixelMath", "getContext(", "drawImage(",
        "/api/scanner/",
    ):
        assert forbidden not in source
