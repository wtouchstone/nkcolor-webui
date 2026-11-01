"""Real-browser checks for scoped frame-list rendering."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "frame-list-coordinator.js"


@pytest.fixture(scope="module")
def browser():
    with running_browser(wait_for_app=False) as page:
        page.call("Page.navigate", {"url": "about:blank"})
        page.wait_for("document.readyState === 'complete'")
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.makeFrameListCoordinator=()=>{
              const nodes={
                scan:document.createElement('input'),
                edit:document.createElement('div'),
                precalibration:document.createElement('div'),
              };
              nodes.scan.value='typed offset';
              document.body.replaceChildren(nodes.scan,nodes.edit,nodes.precalibration);
              const calls=[];
              const features={
                scan:{render(options){calls.push({section:'scan',force:options.force});nodes.scan.dataset.renders=String(1+(Number(nodes.scan.dataset.renders)||0));return true}},
                library:{update(model,options){calls.push({section:'edit',model,force:options.force});nodes.edit.dataset.renders=String(1+(Number(nodes.edit.dataset.renders)||0));return true}},
                precalibration:{update(model){calls.push({section:'precalibration',model});nodes.precalibration.dataset.renders=String(1+(Number(nodes.precalibration.dataset.renders)||0));return true}},
              };
              const model={
                scanFrames:[{index:0,frame:1,rect:[10,0,110,50],thumbnailBounds:[0,0,200,50],thumbnailFrame:[5,55,100],autoOffset:0,offset:0,quarterTurns:1,queued:true,hasThumbnail:true,state:'queued',version:1,thumbnailVersion:1}],
                libraryItems:[{id:'capture-a',name:'Frame A',cache_ready:true,thumbnail_version:1}],
                activeCaptureId:'capture-a',editorAvailable:true,exactNikonAvailable:true,
                analysisRect:[.1,.2,.8,.9],selectionActive:false,histogramCaptureId:'capture-a',
                selection:new Set(['capture:capture-a']),batchEdits:false,
                thumbnailEdits:{curves:{red:[[0,0],[1,1]]},matrix:[[1,0,0],[0,1,0],[0,0,1]],frame_edits:{}},
              };
              const reports=[],timings=[];
              let before=0,clock=10;
              const coordinator=new NkcolorFrameListCoordinator.FrameListCoordinator({
                features,
                readModel:()=>model,
                beforeRender:()=>{before++},
                recordRender:value=>reports.push(value),
                recordPerformance:(name,elapsed)=>timings.push([name,elapsed]),
                now:()=>clock++,
              });
              return {coordinator,features,model,calls,nodes,reports,timings,get before(){return before}};
            };
            """
        )
        yield page


def test_first_render_fans_out_in_order_and_preserves_model_identity(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeFrameListCoordinator(),{coordinator,model,calls}=made;
          const rendered=coordinator.render();
          const answer={rendered,sections:calls.map(call=>call.section),before:made.before,
            editIdentity:calls[1].model.scanFrames===model.scanFrames&&calls[1].model.libraryItems===model.libraryItems&&calls[1].model.selection===model.selection,
            precalIdentity:calls[2].model.scanFrames===model.scanFrames&&calls[2].model.libraryItems===model.libraryItems&&calls[2].model.analysisRect===model.analysisRect,
            editForce:calls[1].force,reports:made.reports,timings:made.timings};
          coordinator.dispose();return answer;
        })()
        """
    )

    assert result == {
        "rendered": {"scan": True, "edit": True, "precalibration": True},
        "sections": ["scan", "edit", "precalibration"],
        "before": 1,
        "editIdentity": True,
        "precalIdentity": True,
        "editForce": False,
        "reports": [
            {
                "force": False,
                "sections": ["scan", "edit", "precalibration"],
                "frame_count": 1,
                "queued_count": 1,
                "library_count": 1,
            }
        ],
        "timings": [["frame list render", 1]],
    }


def test_equal_model_is_coalesced_without_touching_dom(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeFrameListCoordinator(),{coordinator,calls,nodes}=made;
          coordinator.render();
          const originals={scan:nodes.scan,edit:nodes.edit,precalibration:nodes.precalibration};
          nodes.scan.focus();
          const rendered=coordinator.render();
          const answer={rendered,calls:calls.length,before:made.before,
            same:Object.keys(nodes).every(key=>nodes[key]===originals[key]),
            focused:document.activeElement===nodes.scan,value:nodes.scan.value,
            reports:made.reports.length,timings:made.timings.length};
          coordinator.dispose();return answer;
        })()
        """
    )

    assert result == {
        "rendered": {"scan": False, "edit": False, "precalibration": False},
        "calls": 3,
        "before": 2,
        "same": True,
        "focused": True,
        "value": "typed offset",
        "reports": 1,
        "timings": 1,
    }


@pytest.mark.parametrize(
    "change,expected",
    [
        ("model.activeCaptureId='capture-b'", ["edit", "precalibration"]),
        ("model.selection=new Set(['capture:capture-b'])", ["edit"]),
        ("model.batchEdits=true", ["edit"]),
        ("model.exactNikonAvailable=false", ["precalibration"]),
        ("model.analysisRect=[.2,.2,.7,.8]", ["precalibration"]),
        ("model.selectionActive=true", ["precalibration"]),
        ("model.histogramCaptureId='capture-b'", ["precalibration"]),
    ],
)
def test_section_specific_model_changes_redraw_only_consumers(browser, change, expected):
    result = browser.evaluate(
        f"""
        (()=>{{
          const made=makeFrameListCoordinator(),{{coordinator,model,calls,nodes}}=made;
          coordinator.render();calls.length=0;nodes.scan.focus();
          {change};
          const rendered=coordinator.render();
          const answer={{rendered,sections:calls.map(call=>call.section),
            scanFocused:document.activeElement===nodes.scan,scanValue:nodes.scan.value}};
          coordinator.dispose();return answer;
        }})()
        """
    )

    assert [name for name, changed in result["rendered"].items() if changed] == expected
    assert result["sections"] == expected
    assert result["scanFocused"] is True
    assert result["scanValue"] == "typed offset"


@pytest.mark.parametrize(
    "change",
    [
        "model.scanFrames[0].queued=false",
        "model.libraryItems[0].thumbnail_version=2",
        "model.thumbnailEdits.matrix[0][1]=.1",
    ],
)
def test_shared_frame_changes_redraw_all_consumers(browser, change):
    result = browser.evaluate(
        f"""
        (()=>{{
          const made=makeFrameListCoordinator(),{{coordinator,model,calls}}=made;
          coordinator.render();calls.length=0;{change};
          const rendered=coordinator.render();
          const answer={{rendered,sections:calls.map(call=>call.section)}};
          coordinator.dispose();return answer;
        }})()
        """
    )

    assert result == {
        "rendered": {"scan": True, "edit": True, "precalibration": True},
        "sections": ["scan", "edit", "precalibration"],
    }


def test_scoped_render_does_not_consume_omitted_signatures(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeFrameListCoordinator(),{coordinator,model,calls}=made;
          coordinator.render();calls.length=0;
          model.scanFrames[0].queued=false;
          const editOnly=coordinator.render({sections:['edit']});
          const afterEdit=calls.map(call=>call.section);calls.length=0;
          const remaining=coordinator.render();
          const answer={editOnly,afterEdit,remaining,afterRemaining:calls.map(call=>call.section)};
          coordinator.dispose();return answer;
        })()
        """
    )

    assert result == {
        "editOnly": {"scan": False, "edit": True, "precalibration": False},
        "afterEdit": ["edit"],
        "remaining": {"scan": True, "edit": False, "precalibration": True},
        "afterRemaining": ["scan", "precalibration"],
    }


def test_scoped_invalidation_force_and_dom_stability(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeFrameListCoordinator(),{coordinator,calls,nodes}=made;
          coordinator.render();calls.length=0;nodes.scan.focus();
          coordinator.invalidate('edit');
          const editOnly=coordinator.render();
          const first=calls.map(call=>[call.section,call.force]);calls.length=0;
          const forced=coordinator.render({force:true,sections:['precalibration','scan']});
          const second=calls.map(call=>[call.section,call.force]);
          const answer={editOnly,first,forced,second,focused:document.activeElement===nodes.scan,
            value:nodes.scan.value,connected:Object.values(nodes).every(node=>node.isConnected)};
          coordinator.dispose();return answer;
        })()
        """
    )

    assert result == {
        "editOnly": {"scan": False, "edit": True, "precalibration": False},
        "first": [["edit", False]],
        "forced": {"scan": True, "edit": False, "precalibration": True},
        "second": [["scan", True], ["precalibration", None]],
        "focused": True,
        "value": "typed offset",
        "connected": True,
    }


def test_all_invalidation_unknown_section_and_dispose(browser):
    result = browser.evaluate(
        """
        (()=>{
          const made=makeFrameListCoordinator(),{coordinator,calls}=made;
          coordinator.render();calls.length=0;
          coordinator.invalidate();const all=coordinator.render();
          let error='';try{coordinator.invalidate('frames')}catch(caught){error=caught.message}
          coordinator.dispose();coordinator.dispose();calls.length=0;
          const after=coordinator.render({force:true});
          return{all,error,disposed:coordinator.disposed,after,calls:calls.length,
            invalidated:coordinator.invalidate('edit')};
        })()
        """
    )

    assert result == {
        "all": {"scan": True, "edit": True, "precalibration": True},
        "error": "Unknown FrameListCoordinator section: frames",
        "disposed": True,
        "after": {"scan": False, "edit": False, "precalibration": False},
        "calls": 0,
        "invalidated": False,
    }


def test_a_new_scan_number_renders_the_lists_without_a_forced_reload(browser):
    """Reported defect: renumbering reloaded every frame thumbnail."""
    result = browser.evaluate(
        """
        (()=>{
          const made=makeFrameListCoordinator(),{coordinator,model,calls}=made;
          coordinator.render();
          calls.length=0;
          const unchanged=coordinator.render();
          model.scanFrames[0].scanIndex=7;
          const renumbered=coordinator.render();
          const answer={unchanged,renumbered,
            sections:calls.map(call=>call.section),
            forced:calls.map(call=>call.force)};
          coordinator.dispose();return answer;
        })()
        """
    )

    assert result["unchanged"] == {"scan": False, "edit": False, "precalibration": False}
    assert result["renumbered"] == {"scan": True, "edit": True, "precalibration": True}
    assert result["sections"] == ["scan", "edit", "precalibration"]
    assert result["forced"] == [False, False, None]
