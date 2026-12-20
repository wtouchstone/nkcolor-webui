"""Real-browser checks for the isolated scan workspace coordinator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


MODULE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "scan-workspace.js"
)

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        yield page


def test_discovery_uses_the_positioning_adapter_once_and_rejects_duplicates(browser):
    result = browser.evaluate(
        """
        (()=>{
          const events=[];
          const runtime={scanFrames:[{frame:'old'}],libraryItems:[],activeCaptureId:null,
            currentProjectPath:''};
          let frameEdits={'pending-frame:1':{draft:true},'capture:kept':{saved:true}};
          const elements={scanFolder:document.createElement('input'),
            scannerStatus:document.createElement('span'),scanWorkspaceStatus:document.createElement('span'),
            renderStatus:document.createElement('span')};
          const coordinator=new NkcolorScanWorkspace.ScanWorkspaceCoordinator({
            runtime:{read:()=>runtime,write:patch=>{events.push(['write',JSON.parse(JSON.stringify(patch))]);
              Object.assign(runtime,patch)}},elements,
            positioning:{createDiscoveredFrames:(value,version)=>{events.push(['position-discovery',value.id,version]);
                return[{opaque:value.frames[0],version}]},updatePreviewJob:()=>{},resolveScanJobFrame:()=>{},
              applyScanCapture:()=>{},captureLibraryItem:()=>{},resolveScannedCapture:()=>null,
              clearScanCapture:()=>{}},
            edits:{serializeFrameEdits:()=>{events.push('serialize-edits');return JSON.parse(JSON.stringify(frameEdits))},
              replaceAll:value=>{frameEdits=value;events.push(['replace-edits',JSON.parse(JSON.stringify(value))])},
              keyFor:()=>''},requests:{deleteCapture:async()=>({})},
            services:{now:()=>1234,setProject:()=>{},publishProject:()=>{},
              setMediaLoaded:value=>events.push(['media',value]),
              clearFramingStrip:()=>events.push('clear-strip'),
              loadFramingStrip:value=>events.push(['load-strip',value]),
              renderFrames:force=>events.push(['render',force]),renderActivity:()=>{},
              scheduleState:()=>events.push('schedule'),clearEditor:()=>{},selectReplacement:()=>{},
              scheduleMicrotask:callback=>callback()},
          });
          const discovery={id:'discovery-1',frames:['opaque-frame'],thumbnail:true};
          const first=coordinator.applyDiscovery(discovery),firstEvents=[...events];events.length=0;
          const second=coordinator.applyDiscovery(discovery);
          return{first,second,events,firstEvents,runtime,frameEdits,
            messages:[elements.scannerStatus.textContent,elements.scanWorkspaceStatus.textContent],
            applied:coordinator.appliedDiscoveryId};
        })()
        """
    )

    assert result == {
        "first": True,
        "second": False,
        "events": [],
        "firstEvents": [
            "serialize-edits",
            "clear-strip",
            ["replace-edits", {"capture:kept": {"saved": True}}],
            ["position-discovery", "discovery-1", 1234],
            ["write", {"scanFrames": [{"opaque": "opaque-frame", "version": 1234}]}],
            ["media", True],
            ["load-strip", 1234],
            ["render", True],
            "schedule",
        ],
        "runtime": {
            "scanFrames": [{"opaque": "opaque-frame", "version": 1234}],
            "libraryItems": [],
            "activeCaptureId": None,
            "currentProjectPath": "",
        },
        "frameEdits": {"capture:kept": {"saved": True}},
        "messages": ["Found 1 frame.", "Found 1 frame."],
        "applied": "discovery-1",
    }


def test_job_preserves_item_identity_and_orders_capture_side_effects(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const events=[],microtasks=[];
          const first={frame:1,preview_capture_id:'preview-a'},second={frame:2};
          const runtime={scanFrames:[first,second],libraryItems:[{id:'preview-a'}],
            activeCaptureId:'preview-a',currentProjectPath:''};
          const elements={scanFolder:document.createElement('input'),scannerStatus:document.createElement('span'),
            scanWorkspaceStatus:document.createElement('span'),renderStatus:document.createElement('span')};
          const positioning={
            createDiscoveredFrames:()=>[],
            updatePreviewJob:(item,update)=>{events.push(['preview-update',item.frame,update.state]);
              item.state=`preview:${update.state}`},
            resolveScanJobFrame:(frames,update)=>{events.push(['resolve-frame',update.frame]);
              let item=frames.find(value=>value.frame===update.frame);
              if(!item){item={frame:update.frame,created:true};frames.push(item)}return item},
            applyScanCapture:(item,update)=>{events.push(['attach-capture',item.frame,update.capture_id]);
              item.scan_capture_id=update.capture_id},
            captureLibraryItem:(item,update)=>{events.push(['capture-item',item.frame]);
              return{id:update.capture_id,opaqueRotation:'adapter'}},
            resolveScannedCapture:()=>null,clearScanCapture:()=>{},
          };
          const coordinator=new NkcolorScanWorkspace.ScanWorkspaceCoordinator({
            runtime:{read:()=>runtime,write:patch=>{events.push(['write',JSON.parse(JSON.stringify(patch))]);
              Object.assign(runtime,patch)}},elements,positioning,
            edits:{serializeFrameEdits:()=>({}),replaceAll:()=>{},keyFor:item=>`frame:${item.frame}`},
            requests:{deleteCapture:async()=>({})},
            services:{now:()=>1,setProject:(path,library)=>events.push(['project',path,library.length]),
              publishProject:()=>{},setMediaLoaded:()=>{},clearFramingStrip:()=>{},loadFramingStrip:()=>{},
              renderFrames:force=>events.push(['render',force]),
              renderActivity:job=>events.push(['activity',job.state]),scheduleState:()=>{},
              clearEditor:()=>{},selectReplacement:(item,show)=>events.push(['select',item.id,show]),
              scheduleMicrotask:callback=>{events.push('schedule-microtask');microtasks.push(callback)}},
          });
          const job={project:'/roll',state:'scanning',items:[
            {frame:2,kind:'preview',state:'processing'},
            {frame:1,kind:'scan',state:'complete',capture_id:'scan-a'},
            {frame:3,kind:'scan',state:'queued'},
          ]};
          coordinator.applyJob(job);const beforeMicrotask=[...events];
          for(const callback of microtasks)callback();
          events.length=0;
          coordinator.applyJob({state:'complete',transient:true,items:[
            {frame:4,kind:'scan',state:'complete'},
            {frame:2,kind:'preview',state:'queued'},
          ]});
          return{beforeMicrotask,transient:events,sameFirst:runtime.scanFrames[0]===first,
            sameSecond:runtime.scanFrames[1]===second,runtime,folder:elements.scanFolder.value};
        })()
        """
    )

    # 2026-10-28: a job's folder never becomes the open folder.
    assert result["beforeMicrotask"] == [
        ["preview-update", 2, "processing"],
        ["resolve-frame", 1],
        # 2026-11-01: the server gives a new scan its frame's edit, turned as
        # the frame is when the scan lands; the page copies nothing.
        ["attach-capture", 1, "scan-a"],
        ["capture-item", 1],
        "schedule-microtask",
        ["resolve-frame", 3],
        ["activity", "scanning"],
        ["render", None],
    ]
    assert result["transient"] == [
        ["preview-update", 2, "queued"],
        ["activity", "complete"],
        ["render", None],
    ]
    assert result["sameFirst"] is True
    assert result["sameSecond"] is True
    assert result["runtime"] == {
        "scanFrames": [
            {
                "frame": 1,
                "preview_capture_id": "preview-a",
                "state": "complete",
                "scan_capture_id": "scan-a",
                "activeReplacementStarted": True,
            },
            {"frame": 2, "state": "preview:queued"},
            {
                "frame": 3,
                "created": True,
                "state": "queued",
            },
        ],
        "libraryItems": [
            {"id": "preview-a"},
            {"id": "scan-a", "opaqueRotation": "adapter"},
        ],
        "activeCaptureId": "preview-a",
        "currentProjectPath": "",
    }
    # The job's folder does not reach the open folder or the scan folder field.
    assert result["folder"] == ""


def test_terminal_scan_job_does_not_recreate_frames_after_strip_is_cleared(browser):
    result = browser.evaluate(
        """
        (()=>{
          const events=[];
          const runtime={scanFrames:[],libraryItems:[{id:'scan-a'}],activeCaptureId:null,
            currentProjectPath:'/roll'};
          const elements={scanFolder:document.createElement('input'),
            scannerStatus:document.createElement('span'),scanWorkspaceStatus:document.createElement('span'),
            renderStatus:document.createElement('span')};
          const coordinator=new NkcolorScanWorkspace.ScanWorkspaceCoordinator({
            runtime:{read:()=>runtime,write:patch=>Object.assign(runtime,patch)},elements,
            positioning:{createDiscoveredFrames:()=>[],updatePreviewJob:()=>{},
              resolveScanJobFrame:(frames,update)=>{events.push(['resolve',update.frame]);
                const item={frame:update.frame};frames.push(item);return item},
              applyScanCapture:()=>events.push('attach'),captureLibraryItem:()=>({}),
              resolveScannedCapture:()=>null,clearScanCapture:()=>{}},
            edits:{serializeFrameEdits:()=>({}),replaceAll:()=>{},keyFor:()=>''},
            requests:{deleteCapture:async()=>({})},
            services:{now:()=>1,setProject:()=>{},publishProject:()=>{},setMediaLoaded:()=>{},
              clearFramingStrip:()=>{},loadFramingStrip:()=>{},
              renderFrames:()=>events.push('render'),renderActivity:()=>events.push('activity'),
              scheduleState:()=>{},clearEditor:()=>{},selectReplacement:()=>{},
              scheduleMicrotask:callback=>callback()},
          });
          coordinator.applyJob({kind:'scan',state:'complete',items:[
            {kind:'scan',frame:1,state:'complete',capture_id:'scan-a'},
          ]});
          coordinator.applyJob({kind:'scan',state:'queued',items:[
            {kind:'scan',frame:1,state:'complete',capture_id:'scan-a'},
            {kind:'thumbnail',frame:'strip',state:'queued'},
          ]});
          return{events,frames:runtime.scanFrames,library:runtime.libraryItems};
        })()
        """
    )

    assert result == {
        "events": ["activity", "render", "activity", "render"],
        "frames": [],
        "library": [{"id": "scan-a"}],
    }


def test_delete_submitted_and_clear_actions_preserve_order(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const events=[];
          const frames=[{frame:1,queued:true,scan_capture_id:'scan-a'},{frame:2,queued:true}];
          const runtime={scanFrames:frames,libraryItems:[{id:'scan-a'},{id:'kept'}],
            activeCaptureId:'scan-a',currentProjectPath:'/roll'};
          const elements={scanFolder:document.createElement('input'),scannerStatus:document.createElement('span'),
            scanWorkspaceStatus:document.createElement('span'),renderStatus:document.createElement('span')};
          let fail=false;
          const coordinator=new NkcolorScanWorkspace.ScanWorkspaceCoordinator({
            runtime:{read:()=>runtime,write:patch=>{events.push(['write',JSON.parse(JSON.stringify(patch))]);
              Object.assign(runtime,patch)}},elements,
            positioning:{createDiscoveredFrames:()=>[],updatePreviewJob:()=>{},resolveScanJobFrame:()=>{},
              applyScanCapture:()=>{},captureLibraryItem:()=>{},
              resolveScannedCapture:item=>item.frame===1?runtime.libraryItems[0]:null,
              clearScanCapture:(frame,id)=>{events.push(['clear-capture',frame.frame,id]);
                if(frame.scan_capture_id===id)delete frame.scan_capture_id}},
            edits:{serializeFrameEdits:()=>({}),replaceAll:()=>{},keyFor:()=>''},
            requests:{deleteCapture:async item=>{events.push(['delete-request',item.id]);
                if(fail)throw new Error('delete failed');return{library:[{id:'kept'}],recoverable_from:'Trash'}}},
            services:{now:()=>1,setProject:()=>{},publishProject:()=>events.push('publish-project'),
              setMediaLoaded:()=>{},clearFramingStrip:()=>{},loadFramingStrip:()=>{},
              renderFrames:force=>events.push(['render',force]),renderActivity:()=>{},
              scheduleState:()=>events.push('schedule'),clearEditor:()=>events.push('clear-editor'),
              selectReplacement:()=>{},scheduleMicrotask:callback=>callback()},
          });
          const deleted=await coordinator.deleteScan({frame:1});
          const deleteEvents=[...events],message=elements.renderStatus.textContent;events.length=0;
          coordinator.markSubmitted([2]);const submitted=[...events];events.length=0;
          coordinator.clearFrames();const cleared=[...events];events.length=0;fail=true;
          const failed=await coordinator.deleteScan({id:'kept',preview:false});
          return{deleted,failed,deleteEvents,message,submitted,cleared,error:elements.renderStatus.textContent,
            frames,runtime};
        })()
        """
    )

    assert result["deleted"] is True
    assert result["failed"] is False
    assert result["deleteEvents"] == [
        ["delete-request", "scan-a"],
        ["write", {"libraryItems": [{"id": "kept"}]}],
        "publish-project",
        ["clear-capture", 1, "scan-a"],
        ["clear-capture", 2, "scan-a"],
        "clear-editor",
        ["render", True],
        "schedule",
    ]
    assert result["message"] == "Moved to Trash"
    assert result["submitted"] == [["render", True]]
    assert result["cleared"] == [
        ["write", {"scanFrames": []}],
        ["render", True],
    ]
    assert result["error"] == "delete failed"
    assert result["frames"] == [{"frame": 1, "queued": True}, {"frame": 2, "queued": False}]
    assert result["runtime"]["scanFrames"] == []


def test_discovery_reapplies_after_clear_and_defers_blocked_save(browser):
    result = browser.evaluate(
        """
        (() => {
          let applying = true;
          let saves = 0;
          const microtasks = [];
          const runtime = {scanFrames: [], libraryItems: [], activeCaptureId: null, currentProjectPath: '/roll'};
          const elements = {
            scanFolder: document.createElement('input'),
            scannerStatus: document.createElement('span'),
            scanWorkspaceStatus: document.createElement('span'),
            renderStatus: document.createElement('span'),
          };
          const coordinator = new NkcolorScanWorkspace.ScanWorkspaceCoordinator({
            runtime: {read: () => runtime, write: patch => Object.assign(runtime, patch)},
            elements,
            positioning: {
              createDiscoveredFrames: (res, version) => res.frames.map(f => ({frame: f.frame, version})),
              updatePreviewJob: () => {},
              resolveScanJobFrame: () => null,
              applyScanCapture: () => {},
              captureLibraryItem: () => ({}),
              resolveScannedCapture: () => null,
              clearScanCapture: () => {},
            },
            edits: {serializeFrameEdits: () => ({}), replaceAll: () => {}, keyFor: () => ''},
            requests: {deleteCapture: async () => ({})},
            services: {
              now: () => 42,
              publishProject: () => {},
              setMediaLoaded: () => {},
              clearFramingStrip: () => {},
              loadFramingStrip: () => {},
              renderFrames: () => {},
              renderActivity: () => {},
              scheduleState: () => { if (applying) return false; saves++; return true; },
              clearEditor: () => {},
              selectReplacement: () => {},
              scheduleMicrotask: cb => microtasks.push(cb),
            },
          });
          const disc = {id: 'strip-1', thumbnail: true, frames: [{frame: 1}, {frame: 2}]};
          const first = coordinator.applyDiscovery(disc);
          applying = false;
          while (microtasks.length) microtasks.shift()();
          const dup = coordinator.applyDiscovery(disc);
          runtime.scanFrames = [];
          const reapplied = coordinator.applyDiscovery(disc);
          return {first, dup, reapplied, saves, count: runtime.scanFrames.length};
        })()
        """
    )

    assert result == {
        "first": True,
        "dup": False,
        "reapplied": True,
        "saves": 2,
        "count": 2,
    }


def test_module_has_no_scanner_positioning_or_thumbnail_math():
    source = MODULE.read_text()

    for forbidden in [
        "frameQuarterTurns",
        "frameAdjustmentLimits",
        "clampFrameAdjustment",
        "adjustedFrameRect",
        "thumbnailBounds",
        "thumbnail_frames",
        "default_offsets",
        "quarter_turns",
        "scan_offset",
        "frame_offset",
        "drawImage",
        "getContext",
    ]:
        assert forbidden not in source
