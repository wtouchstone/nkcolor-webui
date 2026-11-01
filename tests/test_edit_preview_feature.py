"""Real-browser checks for the Edit preview and viewport lifecycle."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
VIEWPORT = STATIC / "image-viewport.js"
MODULE = STATIC / "features" / "edit-preview.js"


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-edit-preview-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(VIEWPORT.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.makeEditPreviewFeature=()=>{
              document.body.replaceChildren();
              const viewer=document.createElement('div');
              viewer.style.cssText='position:relative;width:800px;height:600px;overflow:auto';
              const stage=document.createElement('div'),frame=document.createElement('div');
              const image=document.createElement('img'),live=document.createElement('canvas');
              stage.style.position='relative';frame.style.position='absolute';
              image.style.position='absolute';live.style.position='absolute';
              frame.append(image,live);stage.append(frame);viewer.append(stage);
              const fullDetail=document.createElement('button'),rawNegative=document.createElement('button');
              document.body.append(viewer,fullDetail,rawNegative);
              image.decode=()=>Promise.resolve();
              const viewport=new NkcolorImageViewport.ImageViewport({viewer,stage,frame,image,layers:[live]});
              viewport.setSource({width:1200,height:800,mode:'display'});viewport.setZoom(1);
              viewer.scrollLeft=610;viewer.scrollTop=390;
              const previewRequests=[],rawRequests=[],events=[],reports=[],urls=[];
              let available=true,activeId='capture-a',urlNumber=0;
              const objectUrls={
                set:(key,blob)=>{const url=`blob:${key}:${++urlNumber}:${blob.name}`;urls.push(['set',key,blob.name]);return url},
                delete:key=>{urls.push(['delete',key]);return true},
              };
              const feature=new NkcolorEditPreviewFeature.EditPreviewFeature({
                elements:{image,fullDetail,rawNegative},viewport,objectUrls,
                services:{
                  isAvailable:()=>available,activeId:()=>activeId,
                  loadPreview:options=>new Promise((resolve,reject)=>previewRequests.push({options,resolve,reject})),
                  loadRaw:options=>new Promise((resolve,reject)=>rawRequests.push({options,resolve,reject})),
                  sourceFor:({result})=>result.source,
                  acceptGeometry:value=>events.push(['geometry',value]),
                  invalidateBase:()=>events.push(['invalidate-base']),
                  updateThumbnail:()=>events.push(['thumbnail']),
                  renderFrames:()=>events.push(['frames']),
                  queueHistogram:()=>events.push(['histogram']),
                  setBusy:value=>events.push(['busy',value]),
                  setProcessing:(value,message)=>events.push(['processing',value,message]),
                  setStatus:value=>events.push(['status',value]),
                  setLabel:value=>events.push(['label',value]),
                  setTiming:value=>events.push(['timing',value]),
                  setLive:value=>events.push(['live',value]),
                  scheduleState:()=>events.push(['save-state']),
                  operationId:()=> 'browser-7',
                  report:(name,detail)=>reports.push([name,detail]),
                },
              });
              return {feature,viewport,viewer,image,live,fullDetail,rawNegative,
                previewRequests,rawRequests,events,reports,urls,
                setAvailable:value=>{available=value},setActiveId:value=>{activeId=value}};
            };
            """
        )
        yield page


def test_full_detail_toggle_updates_controls_and_requests_the_selected_quality(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditPreviewFeature();state.feature.bind();
          const operation=state.feature.toggleDetail();
          const pending={resolution:state.feature.resolution,text:state.fullDetail.textContent,
            active:state.fullDetail.classList.contains('active'),options:{
              ...state.previewRequests[0].options,
              signal:{aborted:state.previewRequests[0].options.signal.aborted},
            },
            events:[...state.events]};
          state.previewRequests[0].resolve({blob:{name:'full'},geometry:{crop:'full'},
            source:{width:1200,height:800,mode:'display'},renderMs:'42',serverTiming:'decode;dur=3'});
          const loaded=await operation;
          const complete={loaded,status:state.events.filter(item=>item[0]==='status').at(-1),
            label:state.events.filter(item=>item[0]==='label').at(-1),
            timing:state.events.filter(item=>item[0]==='timing').at(-1)};
          state.feature.dispose();return {pending,complete};
        })()
        """
    )

    assert result["pending"] == {
        "resolution": "full",
        "text": "Fast preview",
        "active": True,
        "options": {
            "original": False,
            "resolution": "full",
            "signal": {"aborted": False},
        },
        "events": [
            ["invalidate-base"],
            ["busy", True],
            ["processing", True, "Processing image…"],
            ["status", "Rendering full detail…"],
            ["save-state"],
        ],
    }
    assert result["complete"] == {
        "loaded": True,
        "status": ["status", "Ready."],
        "label": ["label", "Edited Nikon output"],
        "timing": ["timing", "full detail · 42 ms · decode;dur=3"],
    }


def test_stale_preview_cannot_replace_newer_pixels_and_view_is_preserved(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditPreviewFeature();
          const before={frame:state.viewport.snapshot().frame,center:state.viewport.normalizedCenter()};
          const first=state.feature.load({preserveView:true});
          const second=state.feature.load({preserveView:true});
          const firstAborted=state.previewRequests[0].options.signal.aborted;
          state.previewRequests[1].resolve({blob:{name:'new'},geometry:{id:'new'},
            source:{width:2400,height:1600,mode:'display'},renderMs:'20',serverTiming:''});
          const secondResult=await second;
          state.previewRequests[0].resolve({blob:{name:'old'},geometry:{id:'old'},
            source:{width:600,height:400,mode:'display'},renderMs:'90',serverTiming:''});
          const firstResult=await first;
          const after=state.viewport.snapshot();
          return {firstAborted,firstResult,secondResult,urls:state.urls,
            geometry:state.events.filter(item=>item[0]==='geometry'),src:state.image.src,
            before,after,center:state.viewport.normalizedCenter()};
        })()
        """
    )

    assert result["firstAborted"] is True
    assert result["firstResult"] is False
    assert result["secondResult"] is True
    assert result["urls"] == [["delete", "raw-negative"], ["delete", "raw-negative"], ["set", "editor-current", "new"]]
    assert result["geometry"] == [["geometry", {"id": "new"}]]
    assert result["src"].endswith("blob:editor-current:1:new")
    assert result["after"]["frame"]["width"] == pytest.approx(result["before"]["frame"]["width"])
    assert result["after"]["frame"]["height"] == pytest.approx(result["before"]["frame"]["height"])
    assert result["after"]["zoomScale"] == pytest.approx(0.5)
    assert result["center"] == pytest.approx(result["before"]["center"])


def test_preview_accepts_geometry_and_runs_all_post_render_callbacks(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditPreviewFeature();
          const operation=state.feature.load({original:true,preserveView:false,rebuilding:true});
          state.previewRequests[0].resolve({blob:{name:'original'},geometry:{real_crop:[0,0,1,1]},
            source:{width:900,height:600,mode:'display'},renderMs:'17',serverTiming:''});
          const loaded=await operation;
          return {loaded,sourceMode:state.feature.sourceMode,events:state.events,
            center:state.viewport.normalizedCenter(),urls:state.urls};
        })()
        """
    )

    assert result["loaded"] is True
    assert result["sourceMode"] == "raw"
    assert result["urls"] == [["delete", "raw-negative"], ["set", "editor-current", "original"]]
    assert result["center"] == pytest.approx({"x": 0.5, "y": 0.5}, abs=0.001)
    assert result["events"] == [
        ["busy", True],
        ["processing", True, "Rebuilding Nikon tables…"],
        ["status", "Rebuilding Nikon tables…"],
        ["geometry", {"real_crop": [0, 0, 1, 1]}],
        ["live", False],
        ["thumbnail"],
        ["frames"],
        ["label", "Original Nikon output"],
        ["timing", "editor preview · 17 ms"],
        ["status", "Ready."],
        ["histogram"],
        ["busy", False],
        ["processing", False, ""],
    ]


def test_preview_reports_load_and_decode_boundaries(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditPreviewFeature();
          const operation=state.feature.load();
          state.previewRequests[0].resolve({blob:{name:'scan',size:1234},geometry:{},
            source:{width:900,height:600,mode:'display'},renderMs:'8',serverTiming:''});
          await operation;
          return state.reports;
        })()
        """
    )

    assert [entry[1]["stage"] for entry in result] == [
        "start",
        "source-ready",
        "decode-start",
        "decode-done",
        "ready",
    ]
    assert all(entry[1]["operation_id"] == "browser-7" for entry in result)


def test_browser_preview_uses_the_live_canvas_without_encoding_an_image(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditPreviewFeature();
          const operation=state.feature.load({preserveView:false});
          state.previewRequests[0].resolve({client:true,width:1800,height:1200,
            geometry:{real_crop:[.1,.2,.9,.8]},source:{width:1800,height:1200,mode:'source'}});
          const loaded=await operation;
          return{loaded,sourceMode:state.feature.sourceMode,currentUrl:state.feature.currentUrl,
            source:state.viewport.source,events:state.events,urls:state.urls};
        })()
        """
    )

    assert result["loaded"] is True
    assert result["sourceMode"] == "client"
    assert result["currentUrl"] is None
    assert result["source"] == {
        "width": 1800,
        "height": 1200,
        "mode": "source",
        "geometry": {
            "quarter_turns": 0,
            "flip_horizontal": False,
            "flip_vertical": False,
            "rotation": 0,
        },
        "crop": [0, 0, 1, 1],
        "detail": 1,
    }
    assert result["urls"] == [["delete", "raw-negative"], ["delete", "editor-current"]]
    assert result["events"] == [
        ["busy", True],
        ["processing", True, "Processing image…"],
        ["status", "Rendering editor preview…"],
        ["geometry", {"real_crop": [0.1, 0.2, 0.9, 0.8]}],
        ["live", True],
        ["thumbnail"],
        ["frames"],
        ["label", "Edited Nikon output"],
        ["timing", "browser preview"],
        ["status", "Ready."],
        ["histogram"],
        ["busy", False],
        ["processing", False, ""],
    ]


def test_raw_negative_requires_the_current_capture_and_toggles_back(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditPreviewFeature();state.feature.bind();
          const stale=state.feature.toggleRaw();
          state.rawRequests[0].resolve({blob:{name:'stale'},captureId:'other',
            source:{width:1000,height:700,mode:'source'}});
          const staleResult=await stale;
          const raw=state.feature.toggleRaw();
          state.rawRequests[1].resolve({blob:{name:'raw'},captureId:'capture-a',
            source:{width:1000,height:700,mode:'source'}});
          const rawResult=await raw;
          const shown={active:state.feature.rawActive,pressed:state.rawNegative.getAttribute('aria-pressed'),
            disabled:state.rawNegative.disabled,label:state.events.filter(item=>item[0]==='label').at(-1),src:state.image.src};
          const restored=state.feature.toggleRaw();
          const rawWasDeleted=state.urls.at(-1);
          state.previewRequests[0].resolve({blob:{name:'edited'},geometry:{},
            source:{width:1200,height:800,mode:'display'},renderMs:'5',serverTiming:''});
          const restoredResult=await restored;
          return {staleResult,rawResult,shown,rawWasDeleted,restoredResult,
            active:state.feature.rawActive,previewRequests:state.previewRequests.length};
        })()
        """
    )

    assert result == {
        "staleResult": False,
        "rawResult": True,
        "shown": {
            "active": True,
            "pressed": "true",
            "disabled": False,
            "label": ["label", "Raw negative scan"],
            "src": "blob:raw-negative:1:raw",
        },
        "rawWasDeleted": ["delete", "raw-negative"],
        "restoredResult": True,
        "active": False,
        "previewRequests": 1,
    }


def test_publish_rendered_replaces_the_owned_image_and_preserves_public_state(browser):
    result = browser.evaluate(
        """
        (()=>{
          const state=makeEditPreviewFeature();
          state.feature.sourceMode='raw';
          const first=state.feature.publishRendered({name:'first'});
          const second=state.feature.publishRendered({name:'second'});
          return {first,second,currentUrl:state.feature.currentUrl,
            sourceMode:state.feature.sourceMode,src:state.image.src,urls:state.urls};
        })()
        """
    )

    assert result == {
        "first": "blob:editor-current:1:first",
        "second": "blob:editor-current:2:second",
        "currentUrl": "blob:editor-current:2:second",
        "sourceMode": "rendered",
        "src": "blob:editor-current:2:second",
        "urls": [
            ["set", "editor-current", "first"],
            ["set", "editor-current", "second"],
        ],
    }


def test_publish_rendered_cleanup_releases_the_owned_url_and_rejects_disposed_work(browser):
    result = browser.evaluate(
        """
        (()=>{
          const cleared=makeEditPreviewFeature();
          cleared.feature.publishRendered({name:'clear-me'});
          const clearResult=cleared.feature.clear();
          const afterClear={clearResult,currentUrl:cleared.feature.currentUrl,
            sourceMode:cleared.feature.sourceMode,src:cleared.image.getAttribute('src'),
            urls:cleared.urls};
          const disposed=makeEditPreviewFeature();
          disposed.feature.publishRendered({name:'dispose-me'});
          disposed.feature.dispose();
          const late=disposed.feature.publishRendered({name:'late'});
          return {afterClear,late,currentUrl:disposed.feature.currentUrl,
            src:disposed.image.getAttribute('src'),urls:disposed.urls};
        })()
        """
    )

    assert result == {
        "afterClear": {
            "clearResult": True,
            "currentUrl": None,
            "sourceMode": "rendered",
            "src": None,
            "urls": [
                ["set", "editor-current", "clear-me"],
                ["delete", "raw-negative"],
                ["delete", "editor-current"],
            ],
        },
        "late": False,
        "currentUrl": None,
        "src": None,
        "urls": [
            ["set", "editor-current", "dispose-me"],
            ["delete", "raw-negative"],
            ["delete", "editor-current"],
        ],
    }


def test_view_snapshot_is_read_only_and_tracks_public_preview_state(browser):
    result = browser.evaluate(
        """
        (()=>{
          const state=makeEditPreviewFeature();
          const initial=state.feature.viewSnapshot();
          state.feature.resolution='full';
          state.feature.rawActive=true;
          state.feature.sourceMode='raw';
          const changed=state.feature.viewSnapshot();
          let mutationError=false;
          try{(function(){'use strict';changed.sourceMode='rendered'})()}catch(_error){mutationError=true}
          return {initial,changed,mutationError,
            frozen:[Object.isFrozen(initial),Object.isFrozen(changed)],
            current:state.feature.viewSnapshot()};
        })()
        """
    )

    assert result == {
        "initial": {"resolution": "fast", "sourceMode": "rendered", "rawActive": False},
        "changed": {"resolution": "full", "sourceMode": "raw", "rawActive": True},
        "mutationError": True,
        "frozen": [True, True],
        "current": {"resolution": "full", "sourceMode": "raw", "rawActive": True},
    }


def test_error_clear_and_dispose_cancel_work_and_release_owned_urls(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditPreviewFeature();state.feature.bind();
          const failed=state.feature.load();state.previewRequests[0].reject(new Error('Render failed.'));
          const failedResult=await failed;
          const pending=state.feature.load();const signal=state.previewRequests[1].options.signal;
          state.feature.clear();
          state.previewRequests[1].resolve({blob:{name:'late'},geometry:{},
            source:{width:1,height:1,mode:'display'},renderMs:'1',serverTiming:''});
          const pendingResult=await pending;
          state.feature.dispose();state.feature.dispose();
          const afterDispose=await state.feature.load();
          return {failedResult,pendingResult,afterDispose,aborted:signal.aborted,
            disposed:state.feature.disposed,src:state.image.getAttribute('src'),urls:state.urls,
            statuses:state.events.filter(item=>item[0]==='status'),busy:state.events.filter(item=>item[0]==='busy')};
        })()
        """
    )

    assert result == {
        "failedResult": False,
        "pendingResult": False,
        "afterDispose": False,
        "aborted": True,
        "disposed": True,
        "src": None,
        "urls": [
            ["delete", "raw-negative"],
            ["delete", "raw-negative"],
            ["delete", "raw-negative"],
            ["delete", "editor-current"],
            ["delete", "raw-negative"],
            ["delete", "editor-current"],
        ],
        "statuses": [
            ["status", "Rendering editor preview…"],
            ["status", "Render failed."],
            ["status", "Rendering editor preview…"],
        ],
        "busy": [
            ["busy", True],
            ["busy", False],
            ["busy", True],
            ["busy", False],
            ["busy", False],
        ],
    }
