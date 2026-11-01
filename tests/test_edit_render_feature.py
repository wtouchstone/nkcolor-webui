"""Real-browser checks for the Edit server-render queue."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "edit-render.js"


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-edit-render-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.makeEditRenderFeature=(options={})=>{
              document.body.replaceChildren();
              const liveCanvas=document.createElement('canvas');
              const imageFrame=document.createElement('div');
              const emptyPreview=document.createElement('div');
              const viewLabel=document.createElement('div');
              const timing=document.createElement('div');
              document.body.append(imageFrame,liveCanvas,emptyPreview,viewLabel,timing);
              const requests=[],events=[],urls=[],aborts=[];
              let available=true,activeId='capture-a',activeRequests=0,maxActiveRequests=0;
              const objectUrls={
                set:(key,blob)=>{const url=`blob:${key}:${blob.name}`;urls.push(['set',key,blob.name]);return url},
                delete:key=>{urls.push(['delete',key]);return true},
              };
              const requestRender=(payload,{signal}={})=>new Promise((resolve,reject)=>{
                activeRequests+=1;maxActiveRequests=Math.max(maxActiveRequests,activeRequests);
                let settled=false;
                const finish=callback=>value=>{if(settled)return;settled=true;activeRequests-=1;callback(value)};
                const request={payload,signal,aborted:false,resolve:finish(resolve),reject:finish(reject)};
                signal?.addEventListener('abort',()=>{request.aborted=true;aborts.push(payload.marker);
                  request.reject(new DOMException('The operation was aborted.','AbortError'))},{once:true});
                requests.push(request);
              });
              const response=({name,quality='draft',crop='[1,2,3,4]',renderMs='12',exposures='1/2/3'})=>({
                headers:{get:key=>({
                  'X-Nkcolor-Crop':crop,
                  'X-Nkcolor-Quality':quality,
                  'X-Nkcolor-Render-Ms':renderMs,
                  'X-Nkcolor-Exposures':exposures,
                })[key]??null},
                blob:()=>Promise.resolve({name,size:100}),
              });
              const feature=new NkcolorEditRenderFeature.EditRenderFeature({
                elements:{body:document.body,liveCanvas,imageFrame,emptyPreview,viewLabel,timing},
                objectUrls,
                services:{
                  isAvailable:()=>available,
                  activeId:()=>activeId,
                  clearRaw:()=>events.push(['clear-raw']),
                  payloadFor:(quality,original)=>({quality,original,marker:`${quality}:${original}`}),
                  serializePayload:payload=>({...payload,serialized:true}),
                  requestRender,
                  setCropGeometry:value=>events.push(['crop',value]),
                  publishDisplay:blob=>events.push(['display',blob.name]),
                  setCropEditing:value=>events.push(['crop-editing',value]),
                  setStatus:value=>events.push(['status',value]),
                  recordPerformance:(label,duration,size)=>events.push(['performance',label,Math.round(duration),size??null]),
                  createImage:()=>{
                    const image=document.createElement('canvas');image.width=640;image.height=480;
                    Object.defineProperties(image,{naturalWidth:{value:640},naturalHeight:{value:480}});
                    image.decode=()=>options.decodeError
                      ?Promise.reject(new Error('Decode failed.')):Promise.resolve();
                    return image;
                  },
                },
              });
              return {feature,liveCanvas,imageFrame,emptyPreview,viewLabel,timing,requests,events,urls,aborts,response,
                setAvailable:value=>{available=value},setActiveId:value=>{activeId=value},
                getMaxActive:()=>maxActiveRequests};
            };
            """
        )
        yield page


def test_burst_keeps_one_active_request_and_the_latest_display_request(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditRenderFeature();
          const accepted=[
            state.feature.queue('draft',false),
            state.feature.queue('draft',true),
            state.feature.queue('display',false),
            state.feature.queue('draft',false),
            state.feature.queue('display',true),
          ];
          const before={count:state.requests.length,pending:state.feature.pending,
            active:state.feature.active,maxActive:state.getMaxActive()};
          state.requests[0].resolve(state.response({name:'draft-a'}));
          await new Promise(resolve=>setTimeout(resolve,0));
          const during={count:state.requests.length,payload:state.requests[1].payload,
            maxActive:state.getMaxActive()};
          state.requests[1].resolve(state.response({name:'display-b',quality:'display'}));
          await state.feature.whenIdle();
          return {accepted,before,during,maxActive:state.getMaxActive(),events:state.events,
            urls:state.urls,live:state.imageFrame.classList.contains('live'),
            canvas:[state.liveCanvas.width,state.liveCanvas.height],
            label:state.viewLabel.textContent,timing:state.timing.textContent,
            empty:state.emptyPreview.style.display};
        })()
        """
    )

    assert result["accepted"] == [True, True, True, False, True]
    assert result["before"] == {
        "count": 1,
        "pending": {"quality": "display", "original": True},
        "active": True,
        "maxActive": 1,
    }
    assert result["during"] == {
        "count": 2,
        "payload": {
            "quality": "display",
            "original": True,
            "marker": "display:true",
            "serialized": True,
        },
        "maxActive": 1,
    }
    assert result["maxActive"] == 1
    assert result["urls"] == []
    assert [event for event in result["events"] if event[0] == "clear-raw"] == [
        ["clear-raw"], ["clear-raw"], ["clear-raw"], ["clear-raw"], ["clear-raw"]
    ]
    assert [event for event in result["events"] if event[0] == "display"] == [
        ["display", "display-b"]
    ]
    assert result["canvas"] == [300, 150]
    assert result["live"] is False
    assert result["empty"] == "none"
    assert result["label"] == "Original Nikon output"
    assert result["timing"] == "display · 12 ms · exposure 1/2/3"


def test_old_capture_response_cannot_publish_pixels_or_geometry(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditRenderFeature();
          state.feature.queue('display',false);
          state.setActiveId('capture-b');
          state.requests[0].resolve(state.response({name:'stale',quality:'display'}));
          await state.feature.whenIdle();
          return {events:state.events,urls:state.urls,active:state.feature.active};
        })()
        """
    )

    assert [event for event in result["events"] if event[0] in {"crop", "display"}] == []
    assert result["urls"] == []
    assert result["active"] is False


def test_capture_change_while_response_body_is_pending_rejects_geometry(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditRenderFeature();
          state.feature.queue('display',false);
          const response=state.response({name:'stale-body',quality:'display'});
          let resolveBlob;
          response.blob=()=>new Promise(resolve=>{resolveBlob=resolve});
          state.requests[0].resolve(response);
          await new Promise(resolve=>setTimeout(resolve,0));
          state.setActiveId('capture-b');
          resolveBlob({name:'stale-body',size:100});
          await state.feature.whenIdle();
          return {events:state.events,urls:state.urls};
        })()
        """
    )

    assert [event for event in result["events"] if event[0] in {"crop", "display"}] == []
    assert result["urls"] == []


def test_cleared_request_error_cannot_replace_the_current_status(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditRenderFeature();
          state.feature.queue('display',false);
          state.feature.clear();
          state.requests[0].reject(new Error('Old render failed.'));
          await state.feature.whenIdle();
          return state.events.filter(item=>item[0]==='status');
        })()
        """
    )

    assert result == [["status", "Rendering image…"]]


def test_failure_does_not_block_a_following_request(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditRenderFeature();
          state.feature.queue('draft',false);
          state.requests[0].reject(new Error('Render failed.'));
          await new Promise(resolve=>setTimeout(resolve,0));
          state.feature.queue('display',false);
          state.requests[1].resolve(state.response({name:'recovered',quality:'display'}));
          await state.feature.whenIdle();
          return {count:state.requests.length,events:state.events,
            active:state.feature.active,busy:document.body.classList.contains('busy')};
        })()
        """
    )

    assert result["count"] == 2
    assert [event for event in result["events"] if event[0] == "status"] == [
        ["status", "Rebuilding Nikon inversion…"],
        ["status", "Render failed."],
        ["status", "Rendering image…"],
        ["status", "Ready."],
    ]
    assert [event for event in result["events"] if event[0] == "display"] == [
        ["display", "recovered"]
    ]
    assert result["active"] is False
    assert result["busy"] is False


def test_newer_render_aborts_the_active_request_and_starts_only_the_latest(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditRenderFeature();
          state.feature.queue('draft',false);
          const firstSignal=state.requests[0].signal;
          const replacement=state.feature.queue('display',true);
          const afterQueue={aborted:firstSignal.aborted,requestAborted:state.requests[0].aborted,
            pending:state.feature.pending,count:state.requests.length};
          await new Promise(resolve=>setTimeout(resolve,0));
          const secondSignal=state.requests[1].signal;
          state.requests[1].resolve(state.response({name:'latest',quality:'display'}));
          await state.feature.whenIdle();
          return{replacement,afterQueue,secondSignal:secondSignal instanceof AbortSignal,
            aborts:state.aborts,events:state.events,requests:state.requests.map(item=>item.payload.marker),
            active:state.feature.active,busy:document.body.classList.contains('busy')};
        })()
        """
    )

    assert result["replacement"] is True
    assert result["afterQueue"] == {
        "aborted": True,
        "requestAborted": True,
        "pending": {"quality": "display", "original": True},
        "count": 1,
    }
    assert result["secondSignal"] is True
    assert result["aborts"] == ["draft:false"]
    assert result["requests"] == ["draft:false", "display:true"]
    assert [event for event in result["events"] if event[0] == "display"] == [
        ["display", "latest"]
    ]
    assert [event for event in result["events"] if event[0] == "status"] == [
        ["status", "Rebuilding Nikon inversion…"],
        ["status", "Rendering image…"],
        ["status", "Ready."],
    ]
    assert result["active"] is False
    assert result["busy"] is False


def test_rejected_draft_does_not_abort_active_work_when_display_is_pending(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditRenderFeature();
          state.feature.queue('draft',false);
          state.feature.queue('display',false);
          const abortedAfterDisplay=state.requests[0].signal.aborted;
          const rejected=state.feature.queue('draft',true);
          await new Promise(resolve=>setTimeout(resolve,0));
          state.requests[1].resolve(state.response({name:'display',quality:'display'}));
          await state.feature.whenIdle();
          return{abortedAfterDisplay,rejected,aborts:state.aborts,
            requests:state.requests.map(item=>item.payload.marker)};
        })()
        """
    )

    assert result == {
        "abortedAfterDisplay": True,
        "rejected": False,
        "aborts": ["draft:false"],
        "requests": ["draft:false", "display:false"],
    }


def test_clear_and_dispose_abort_active_requests_and_resolve_idle(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const cleared=makeEditRenderFeature();
          cleared.feature.queue('display',false);
          const clearSignal=cleared.requests[0].signal;
          cleared.feature.clear();
          await cleared.feature.whenIdle();
          const disposed=makeEditRenderFeature();
          disposed.feature.queue('draft',false);
          const disposeSignal=disposed.requests[0].signal;
          disposed.feature.dispose();disposed.feature.dispose();
          await disposed.feature.whenIdle();
          return{clear:{aborted:clearSignal.aborted,aborts:cleared.aborts,
              active:cleared.feature.active,busy:document.body.classList.contains('busy')},
            dispose:{aborted:disposeSignal.aborted,aborts:disposed.aborts,
              active:disposed.feature.active,disposed:disposed.feature.disposed}};
        })()
        """
    )

    assert result == {
        "clear": {
            "aborted": True,
            "aborts": ["display:false"],
            "active": False,
            "busy": False,
        },
        "dispose": {
            "aborted": True,
            "aborts": ["draft:false"],
            "active": False,
            "disposed": True,
        },
    }


def test_draft_decode_failure_releases_its_temporary_url(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const state=makeEditRenderFeature({decodeError:true});
          state.feature.queue('draft',false);
          state.requests[0].resolve(state.response({name:'broken'}));
          await state.feature.whenIdle();
          return {urls:state.urls,statuses:state.events.filter(item=>item[0]==='status'),
            active:state.feature.active};
        })()
        """
    )

    assert result["urls"] == [
        ["set", "draft-render:1", "broken"],
        ["delete", "draft-render:1"],
    ]
    assert result["statuses"][-1] == ["status", "Decode failed."]
    assert result["active"] is False
