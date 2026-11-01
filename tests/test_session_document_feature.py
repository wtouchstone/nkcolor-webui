"""Real-browser checks for shared session document assembly."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULES = [
    STATIC / "features" / "saved-edit-state.js",
    STATIC / "features" / "session-document.js",
]


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        source = "\n".join(path.read_text() for path in MODULES)
        page.evaluate(f"(0, eval)({json.dumps(source)})")
        yield page


def test_snapshot_is_deep_and_omits_local_queue_state(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const calls=[];
          const edit={curves:{red:[[0,0],[1,1]]},matrix:[[1,0,0],[0,1,0],[0,0,1]],
            output:{brightness:.2},geometry:{crop:[0,0,1,1]}};
          const frameEdits={'capture:a':{output:{brightness:.1}}};
          const drafts={'capture:a':{crop:[.1,.2,.8,.9]}};
          const scanner={film:'negative'};
          const frames=[{frame:1,offset:2,queued:true},{frame:2,offset:3,queued:false}];
          const preferences={memoryLimitMb:512};
          const section=new NkcolorSessionDocument.SessionDocumentSection({
            schema:9,
            savedEdits:{state:edit,saveCurrent:()=>calls.push('save'),snapshot:()=>{calls.push('edit');return edit},
              serializeFrameEdits:()=>{calls.push('frame-edits');return frameEdits},
              replaceAll:()=>{},restoreDocument:()=>false},
            geometry:{snapshotDrafts:()=>{calls.push('drafts');return drafts},restoreDrafts:()=>{},
              activeContext:()=>null,select:()=>{}},
            scanner:{snapshot:()=>{calls.push('scanner');return scanner},normalize:value=>value,
              applyControls:()=>{},mergeFrames:value=>value,setFrames:()=>{}},
            frames:{read:()=>{calls.push('frames');return frames},render:()=>{}},
            preferences:{read:()=>{calls.push('preferences');return preferences},normalize:value=>value,
              write:()=>{},apply:()=>{}},
            precalibration:{clearDensityHistory:()=>{}},
            editor:{syncControls:()=>{},layout:()=>{},drawGuides:()=>{},available:()=>false,
              settle:()=>{}},
          });
          const snapshot=section.snapshot();
          snapshot.edit.output.brightness=.9;
          snapshot.frame_edits['capture:a'].output.brightness=.8;
          snapshot.geometry_drafts['capture:a'].crop[0]=.7;
          snapshot.scanner.film='mono';snapshot.scan_frames[0].offset=99;
          snapshot.preferences.memoryLimitMb=1;
          const stable=section.snapshot();
          const encoded=JSON.stringify(stable);
          const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(encoded));
          return {calls,stable,source:{edit,frameEdits,drafts,scanner,frames,preferences},
            digest:[...new Uint8Array(digest)].map(value=>value.toString(16).padStart(2,'0')).join('')};
        })()
        """
    )

    expected = {
        "schema": 9,
        "edit": {
            "curves": {"red": [[0, 0], [1, 1]]},
            "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "output": {"brightness": 0.2},
            "geometry": {"crop": [0, 0, 1, 1]},
        },
        "pre_calibration": {
            "curves": {"red": [[0, 0], [1, 1]]},
            "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        },
        "frame_edits": {"capture:a": {"output": {"brightness": 0.1}}},
        "geometry_drafts": {"capture:a": {"crop": [0.1, 0.2, 0.8, 0.9]}},
        "scanner": {"film": "negative"},
        "scan_frames": [{"frame": 1, "offset": 2}, {"frame": 2, "offset": 3}],
        "preferences": {"memoryLimitMb": 512},
    }
    assert result["stable"] == expected
    assert result["source"]["frames"][0]["queued"] is True
    assert result["calls"] == [
        "save", "edit", "frame-edits", "drafts", "scanner", "frames", "preferences",
        "save", "edit", "frame-edits", "drafts", "scanner", "frames", "preferences",
    ]
    assert result["digest"] == "8370e272f1f60138be136d8e970860fbb692e28c0c8982379ae27c016085aec6"


def test_apply_preserves_order_schema_density_rule_and_settled_render(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const calls=[],state={curves:{red:[[0,0],[1,1]]},value:0};
          const savedEdits={state,activeKey:'capture:a',
            saveCurrent:()=>{},snapshot:()=>state,serializeFrameEdits:()=>({}),
            replaceAll:value=>{calls.push(['replace',value]);},
            restoreDocument:value=>{calls.push(['restore-edit',value]);state.value=value.value;
              state.curves=JSON.parse(JSON.stringify(value.curves));return true},
          };
          let frames=[{frame:1,queued:true}],preferences={memoryLimitMb:128};
          const section=new NkcolorSessionDocument.SessionDocumentSection({
            schema:9,savedEdits,
            geometry:{snapshotDrafts:()=>({}),restoreDrafts:value=>calls.push(['restore-drafts',value]),
              activeContext:()=>{calls.push(['active-context']);return{key:'capture:a',geometry:{crop:[0,0,1,1]},sourceQuarterTurns:2,cropGeometry:{real_crop:[0,0,1,1]}}},
              select:value=>calls.push(['select',value])},
            scanner:{snapshot:()=>({}),normalize:(value,schema)=>{calls.push(['normalize',value,schema]);return{...value,normalized:true}},
              applyControls:value=>calls.push(['scanner-controls',value]),
              mergeFrames:value=>{calls.push(['merge-frames',value]);return value.map(item=>({...item,queued:true}))},
              setFrames:value=>{calls.push(['set-frames',value]);frames=value}},
            frames:{read:()=>frames,render:()=>calls.push(['render-frames'])},
            preferences:{read:()=>preferences,normalize:value=>{calls.push(['normalize-preferences',value]);return{...value,normalized:true}},
              write:value=>{calls.push(['write-preferences',value]);preferences=value},
              apply:value=>calls.push(['apply-preferences',value])},
            precalibration:{clearDensityHistory:()=>calls.push(['clear-density'])},
            editor:{syncControls:()=>calls.push(['sync-controls']),layout:()=>calls.push(['layout']),
              drawGuides:()=>calls.push(['guides']),available:()=>true,
              settle:()=>calls.push(['settle'])},
            publish:job=>calls.push(['publish',job]),
          });
          const saved={schema:6,frame_edits:{'capture:a':{cms:false}},
            geometry_drafts:{'capture:a':{crop:[.1,.1,.9,.9]}},
            preferences:{memoryLimitMb:256},edit:{value:4,curves:{red:[[0,0],[.5,.4],[1,1]]}},
            scanner:{film:'negative'},scan_frames:[{frame:2,offset:7}]};
          const applied=await section.apply(saved,{job:{state:'idle'}});
          saved.edit.curves.red[1][1]=.9;saved.scan_frames[0].offset=99;
          saved.geometry_drafts['capture:a'].crop[0]=.8;
          saved.preferences.memoryLimitMb=1;saved.scanner.film='mono';
          return {applied,calls,frames,preferences,state,pending:section.pendingScanner};
        })()
        """
    )

    assert result["applied"] is True
    assert [item[0] if isinstance(item, list) else item for item in result["calls"]] == [
        "replace", "normalize-preferences", "write-preferences", "apply-preferences",
        "restore-edit", "clear-density", "restore-drafts", "active-context", "select",
        "normalize", "merge-frames", "set-frames", "scanner-controls", "sync-controls",
        "layout", "guides", "render-frames", "publish", "settle",
    ]
    normalize = next(item for item in result["calls"] if item[0] == "normalize")
    assert normalize[1:] == [{"film": "negative"}, 6]
    restored_drafts = next(item for item in result["calls"] if item[0] == "restore-drafts")
    assert restored_drafts[1] == {"capture:a": {"crop": [0.1, 0.1, 0.9, 0.9]}}
    assert result["frames"] == [{"frame": 2, "offset": 7, "queued": True}]
    assert result["preferences"] == {"memoryLimitMb": 256, "normalized": True}
    assert result["state"]["curves"]["red"][1][1] == 0.4
    assert result["pending"] is None


def test_apply_skips_density_and_settle_when_values_do_not_require_them(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const calls=[],state={value:1,curves:{red:[[0,0],[1,1]]}};
          let available=false,densityChanged=true;
          const section=new NkcolorSessionDocument.SessionDocumentSection({
            schema:1,savedEdits:{state,activeKey:null,replaceAll:()=>{},
              restoreDocument:value=>{state.value=value.value;return densityChanged},
              saveCurrent:()=>{},snapshot:()=>state,
              serializeFrameEdits:()=>({})},
            geometry:{snapshotDrafts:()=>({}),restoreDrafts:()=>{},activeContext:()=>null,select:()=>{}},
            scanner:{snapshot:()=>({}),normalize:value=>value,applyControls:()=>{},
              mergeFrames:value=>value,setFrames:()=>{}},
            frames:{read:()=>[],render:()=>calls.push('frames')},
            preferences:{read:()=>({}),normalize:value=>value,write:()=>{},apply:()=>{}},
            precalibration:{clearDensityHistory:()=>calls.push('density')},
            editor:{syncControls:()=>{},layout:()=>{},drawGuides:()=>{},available:()=>available,
              settle:()=>calls.push('settle')},
          });
          const changedUnavailable=await section.apply({edit:{value:2}},{job:null});
          available=true;densityChanged=false;
          const unchangedAvailable=await section.apply({edit:{value:2}},{job:null});
          return {changedUnavailable,unchangedAvailable,calls,pending:section.pendingScanner};
        })()
        """
    )

    assert result == {
        "changedUnavailable": True,
        "unchangedAvailable": False,
        "calls": ["density", "frames", "frames"],
        "pending": None,
    }


def test_pending_scanner_is_cleared_when_control_application_fails(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state={value:0,curves:{red:[[0,0],[1,1]]}};
          const section=new NkcolorSessionDocument.SessionDocumentSection({
            schema:1,savedEdits:{state,activeKey:null,replaceAll:()=>{},restoreDocument:()=>false,
              saveCurrent:()=>{},snapshot:()=>state,serializeFrameEdits:()=>({})},
            geometry:{snapshotDrafts:()=>({}),restoreDrafts:()=>{},activeContext:()=>null,select:()=>{}},
            scanner:{snapshot:()=>({}),normalize:value=>({...value,normalized:true}),
              applyControls:()=>{throw new Error('control failed')},mergeFrames:value=>value,setFrames:()=>{}},
            frames:{read:()=>[],render:()=>{}},
            preferences:{read:()=>({}),normalize:value=>value,write:()=>{},apply:()=>{}},
            precalibration:{clearDensityHistory:()=>{}},
            editor:{syncControls:()=>{},layout:()=>{},drawGuides:()=>{},available:()=>true,
              settle:()=>{}},
          });
          try{await section.apply({scanner:{film:'mono'}},{job:null})}
          catch(error){return{message:error.message,pending:section.pendingScanner}}
          return null;
        })()
        """
    )

    assert result == {"message": "control failed", "pending": None}


def test_apply_keeps_the_saved_edit_state_object_identity(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const identity=()=>[[0,0],[1,1]];
          const defaults=()=>({curves:{red:identity(),green:identity(),blue:identity()},
            matrix:[[1,0,0],[0,1,0],[0,0,1]],analysis_rect:null,
            output:{brightness:0,lch:{hue:[[0,.5],[1,.5]]}},grading_set:{},cms:true,
            highlight_recovery:false,geometry:{quarter_turns:0,crop:[0,0,1,1],debug_crop:false}});
          const state=defaults(),original=state;
          const savedEdits=new NkcolorSavedEditState.SavedEditState({state,defaults,
            cleanGeometry:value=>value});
          const section=new NkcolorSessionDocument.SessionDocumentSection({
            schema:1,savedEdits,
            geometry:{snapshotDrafts:()=>({}),restoreDrafts:()=>{},activeContext:()=>null,select:()=>{}},
            scanner:{snapshot:()=>({}),normalize:value=>value,applyControls:()=>{},
              mergeFrames:value=>value,setFrames:()=>{}},
            frames:{read:()=>[],render:()=>{}},
            preferences:{read:()=>({}),normalize:value=>value,write:()=>{},apply:()=>{}},
            precalibration:{clearDensityHistory:()=>{}},
            editor:{syncControls:()=>{},layout:()=>{},drawGuides:()=>{},available:()=>true,
              settle:()=>{}},
          });
          await section.apply({edit:{output:{brightness:.6}}},{job:null});
          return {same:state===original,brightness:state.output.brightness};
        })()
        """
    )

    assert result == {"same": True, "brightness": 0.6}


def test_apply_starts_the_render_without_waiting_for_it(browser):
    """User report 2026-10-30: edits dropped on changing images.

    The page ignores saves while it applies shared state. A render takes
    seconds, so apply must not wait for it.
    """
    result = browser.evaluate(
        """
        (async()=>{
          const state={curves:{red:[[0,0],[1,1]]},value:0};let settled=0;
          const section=new NkcolorSessionDocument.SessionDocumentSection({
            schema:9,
            savedEdits:{state,activeKey:null,saveCurrent:()=>{},snapshot:()=>state,serializeFrameEdits:()=>({}),
              replaceAll:()=>{},restoreDocument:value=>{state.value=value.value;return false}},
            geometry:{snapshotDrafts:()=>({}),restoreDrafts:()=>{},activeContext:()=>null,select:()=>{}},
            scanner:{snapshot:()=>({}),normalize:value=>value,applyControls:()=>{},mergeFrames:value=>value,setFrames:()=>{}},
            frames:{read:()=>[],render:()=>{}},
            preferences:{read:()=>({}),normalize:value=>value,write:()=>{},apply:()=>{}},
            precalibration:{clearDensityHistory:()=>{}},
            editor:{syncControls:()=>{},layout:()=>{},drawGuides:()=>{},available:()=>true,
              settle:()=>{settled++;return new Promise(()=>{})}},
          });
          const outcome=await Promise.race([
            section.apply({edit:{value:3}},{}).then(changed=>({changed})),
            new Promise(resolve=>setTimeout(()=>resolve('waiting'),300)),
          ]);
          return {outcome,settled};
        })()
        """
    )

    assert result == {"outcome": {"changed": True}, "settled": 1}
