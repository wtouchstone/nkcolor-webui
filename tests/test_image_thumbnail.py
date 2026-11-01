from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest


MODULE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "image-thumbnail.js"
)
NODE = shutil.which("node")


SETUP = """
class FakeImage {
  constructor(){this.src='';this.alt='';this.decoding='';this.style={};this.removed=[]}
  removeAttribute(name){this.removed.push(name);if(name==='src')this.src=''}
}
class Visibility {
  constructor(){this.records=[]}
  observe(element,callback){const record={element,callback,stopped:false};this.records.push(record);return()=>{record.stopped=true}}
  show(index){const record=this.records[index];if(!record.stopped)record.callback()}
}
class Loading {
  constructor(){this.requests=[]}
  load(url){let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});const request={url,resolve,reject,cancelled:false};this.requests.push(request);return{promise,cancel:()=>{request.cancelled=true}}}
}
class ObjectUrls {
  constructor(){this.values=new Map();this.created=[];this.deleted=[]}
  set(key,blob){const url=`blob:${key}:${this.created.length+1}`;this.created.push({key,blob,url});this.values.set(key,url);return url}
  delete(key){this.deleted.push(key);return this.values.delete(key)}
}
const visibility=new Visibility(),loading=new Loading(),objectUrls=new ObjectUrls(),elements=[];
const createImage=()=>{const image=new FakeImage();elements.push(image);return image};
const flush=()=>new Promise(resolve=>setTimeout(resolve,0));
"""


def run_thumbnail(expression):
    script = f"""
const fs=require('fs'),vm=require('vm');
const context={{globalThis:{{}},Promise,Error,TypeError,Map,Set,Array,Object}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(MODULE))},'utf8'),context);
const {{ImageThumbnail,ThumbnailBlobLoader}}=context.globalThis.NkcolorImageThumbnail;
{SETUP}
(async()=>{{
  try{{
    const value=await ({expression});
    process.stdout.write(JSON.stringify({{ok:true,value}}));
  }}catch(error){{
    process.stdout.write(JSON.stringify({{ok:false,name:error.name,message:error.message}}));
  }}
}})();
"""
    completed = subprocess.run(
        [NODE, "-e", script], check=True, capture_output=True, text=True
    )
    return json.loads(completed.stdout)


pytestmark = pytest.mark.skipif(NODE is None, reason="Node is required")


def test_thumbnail_is_lazy_and_keeps_aspect_fit_image_behavior():
    result = run_thumbnail(
        """(async()=>{
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a',alt:'Frame 1'});
          thumbnail.setSources({scan:'/scan.jpg'});
          const before=loading.requests.length;
          visibility.show(0);
          loading.requests[0].resolve({name:'scan'});await flush();
          return {before,after:loading.requests.length,src:thumbnail.element.src,alt:thumbnail.element.alt,decoding:thumbnail.element.decoding,style:thumbnail.element.style};
        })()"""
    )

    assert result["value"] == {
        "before": 0,
        "after": 1,
        "src": "blob:image-thumbnail:frame-a:1",
        "alt": "Frame 1",
        "decoding": "async",
        "style": {
            "display": "block",
            "width": "100%",
            "height": "100%",
            "objectFit": "contain",
        },
    }


def test_source_replacement_cancels_the_old_load_and_starts_the_new_source():
    result = run_thumbnail(
        """(async()=>{
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a'});
          thumbnail.setSources({preview:'/preview.jpg'});visibility.show(0);
          thumbnail.setSources({scan:'/scan.jpg',preview:'/preview.jpg'});visibility.show(1);
          loading.requests[1].resolve({name:'scan'});await flush();
          return {urls:loading.requests.map(item=>item.url),cancelled:loading.requests.map(item=>item.cancelled),src:thumbnail.element.src,source:thumbnail.source};
        })()"""
    )

    assert result["value"] == {
        "urls": ["/preview.jpg", "/scan.jpg"],
        "cancelled": [True, False],
        "src": "blob:image-thumbnail:frame-a:1",
        "source": "/scan.jpg",
    }


def test_stale_completion_cannot_replace_the_current_thumbnail():
    result = run_thumbnail(
        """(async()=>{
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a'});
          thumbnail.setSources({preview:'/old.jpg'});visibility.show(0);
          thumbnail.setSources({scan:'/new.jpg'});visibility.show(1);
          loading.requests[1].resolve({name:'new'});await flush();
          loading.requests[0].resolve({name:'old'});await flush();
          return {src:thumbnail.element.src,created:objectUrls.created.map(item=>item.blob.name),source:thumbnail.source};
        })()"""
    )

    assert result["value"] == {
        "src": "blob:image-thumbnail:frame-a:1",
        "created": ["new"],
        "source": "/new.jpg",
    }


def test_load_failure_uses_preview_then_framing_fallback_order():
    result = run_thumbnail(
        """(async()=>{
          const errors=[];
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a',onError:error=>errors.push(error.message)});
          thumbnail.setSources({scan:'/scan.jpg',preview:'/preview.jpg',framing:'/framing.jpg'});visibility.show(0);
          loading.requests[0].reject(new Error('scan failed'));await flush();
          loading.requests[1].reject(new Error('preview failed'));await flush();
          loading.requests[2].resolve({name:'framing'});await flush();
          return {urls:loading.requests.map(item=>item.url),src:thumbnail.element.src,source:thumbnail.source,errors};
        })()"""
    )

    assert result["value"] == {
        "urls": ["/scan.jpg", "/preview.jpg", "/framing.jpg"],
        "src": "blob:image-thumbnail:frame-a:1",
        "source": "/framing.jpg",
        "errors": [],
    }


def test_final_load_failure_reports_error_without_replacing_visible_image():
    result = run_thumbnail(
        """(async()=>{
          const errors=[];
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a',onError:error=>errors.push(error.message)});
          thumbnail.element.src='data:image/jpeg;base64,old';
          thumbnail.setSources({scan:'/scan.jpg'});visibility.show(0);
          loading.requests[0].reject(new Error('not found'));await flush();
          return {src:thumbnail.element.src,error:thumbnail.error&&thumbnail.error.message,errors};
        })()"""
    )

    assert result["value"] == {
        "src": "data:image/jpeg;base64,old",
        "error": "not found",
        "errors": ["not found"],
    }


def test_failed_source_can_retry_without_a_source_change():
    result = run_thumbnail(
        """(async()=>{
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a'});
          thumbnail.setSources({scan:'/scan.jpg'});visibility.show(0);
          loading.requests[0].reject(new Error('temporary'));await flush();
          thumbnail.setSources({scan:'/scan.jpg'});visibility.show(1);
          loading.requests[1].resolve({name:'retry'});await flush();
          return {loads:loading.requests.length,src:thumbnail.element.src,error:thumbnail.error,source:thumbnail.source};
        })()"""
    )

    assert result["value"] == {
        "loads": 2,
        "src": "blob:image-thumbnail:frame-a:1",
        "error": None,
        "source": "/scan.jpg",
    }


def test_disconnect_stops_visibility_cancels_loading_and_releases_resource():
    result = run_thumbnail(
        """(async()=>{
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a'});
          thumbnail.setSources({scan:'/first.jpg'});visibility.show(0);
          loading.requests[0].resolve({name:'first'});await flush();
          thumbnail.setSources({scan:'/second.jpg'});visibility.show(1);
          thumbnail.disconnect();
          loading.requests[1].resolve({name:'second'});await flush();
          return {connected:thumbnail.connected,src:thumbnail.element.src,cancelled:loading.requests[1].cancelled,visibilityStopped:visibility.records[1].stopped,created:objectUrls.created.map(item=>item.blob.name),deleted:objectUrls.deleted};
        })()"""
    )

    assert result["value"] == {
        "connected": False,
        "src": "",
        "cancelled": True,
        "visibilityStopped": True,
        "created": ["first"],
        "deleted": ["image-thumbnail:frame-a"],
    }


def test_dispose_is_idempotent_and_prevents_future_loading():
    result = run_thumbnail(
        """(async()=>{
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a'});
          thumbnail.setSources({scan:'/scan.jpg'});visibility.show(0);
          loading.requests[0].resolve({name:'scan'});await flush();
          thumbnail.dispose();thumbnail.dispose();thumbnail.connect();thumbnail.setSources({scan:'/later.jpg'});
          return {disposed:thumbnail.disposed,connected:thumbnail.connected,loads:loading.requests.length,deleted:objectUrls.deleted,src:thumbnail.element.src};
        })()"""
    )

    assert result["value"] == {
        "disposed": True,
        "connected": False,
        "loads": 1,
        "deleted": ["image-thumbnail:frame-a"],
        "src": "",
    }


def test_same_direct_source_does_not_reload_or_create_an_object_url():
    result = run_thumbnail(
        """(() => {
          const thumbnail=new ImageThumbnail({visibility,loading,objectUrls,createImage,key:'frame-a'});
          thumbnail.setSources({scan:'data:image/jpeg;base64,test'});
          thumbnail.setSources({scan:'data:image/jpeg;base64,test'});
          return {src:thumbnail.element.src,loads:loading.requests.length,created:objectUrls.created.length,visibility:visibility.records.length};
        })()"""
    )

    assert result["value"] == {
        "src": "data:image/jpeg;base64,test",
        "loads": 0,
        "created": 0,
        "visibility": 0,
    }


def test_38_image_refresh_reuses_elements_and_sources_without_new_loads():
    result = run_thumbnail(
        """(async()=>{
          const thumbnails=Array.from({length:38},(_,index)=>new ImageThumbnail({visibility,loading,objectUrls,createImage,key:`frame-${index}`}));
          thumbnails.forEach((thumbnail,index)=>thumbnail.setSources({scan:`/frame-${index}.jpg`}));
          visibility.records.forEach((_,index)=>visibility.show(index));
          loading.requests.forEach((request,index)=>request.resolve({index}));await flush();
          const first={elements:elements.length,loads:loading.requests.length,urls:objectUrls.created.length};
          thumbnails.forEach((thumbnail,index)=>thumbnail.setSources({scan:`/frame-${index}.jpg`}));await flush();
          const second={elements:elements.length,loads:loading.requests.length,urls:objectUrls.created.length};
          thumbnails.forEach(thumbnail=>thumbnail.dispose());
          return {first,second,released:objectUrls.deleted.length};
        })()"""
    )

    assert result["value"] == {
        "first": {"elements": 38, "loads": 38, "urls": 38},
        "second": {"elements": 38, "loads": 38, "urls": 38},
        "released": 38,
    }


def test_blob_loader_shares_one_request_and_cancels_each_subscriber_separately():
    result = run_thumbnail(
        """(async()=>{
          const controllers=[];
          const requests=[];
          const loader=new ThumbnailBlobLoader({
            concurrency:2,
            createAbortController:()=>{const signal={aborted:false};const controller={signal,abort:()=>{signal.aborted=true}};controllers.push(controller);return controller},
            loadBlob:(url,{signal})=>new Promise((resolve,reject)=>requests.push({url,signal,resolve,reject})),
          });
          const first=loader.load('/same.jpg'),second=loader.load('/same.jpg');
          const firstResult=first.promise.catch(error=>error.name);
          await flush();
          first.cancel();
          const afterFirstCancel={requests:requests.length,aborted:controllers[0].signal.aborted};
          requests[0].resolve({size:12,name:'shared'});
          const values=await Promise.all([firstResult,second.promise.then(blob=>blob.name)]);
          return {afterFirstCancel,values,cachedEntries:loader.cachedEntries,cachedBytes:loader.cachedBytes};
        })()"""
    )

    assert result["value"] == {
        "afterFirstCancel": {"requests": 1, "aborted": False},
        "values": ["AbortError", "shared"],
        "cachedEntries": 1,
        "cachedBytes": 12,
    }


def test_blob_loader_enforces_its_concurrency_limit():
    result = run_thumbnail(
        """(async()=>{
          const requests=[];
          const loader=new ThumbnailBlobLoader({
            concurrency:2,
            createAbortController:()=>({signal:{aborted:false},abort(){this.signal.aborted=true}}),
            loadBlob:url=>new Promise(resolve=>requests.push({url,resolve})),
          });
          const loads=['a','b','c','d'].map(name=>loader.load(`/${name}.jpg`).promise);
          await flush();
          const first={urls:requests.map(item=>item.url),active:loader.active,queued:loader.queued};
          requests[0].resolve({size:1,name:'a'});await flush();
          const second={urls:requests.map(item=>item.url),active:loader.active,queued:loader.queued};
          requests[1].resolve({size:1,name:'b'});requests[2].resolve({size:1,name:'c'});await flush();
          requests[3].resolve({size:1,name:'d'});
          const names=(await Promise.all(loads)).map(blob=>blob.name);
          return {first,second,names,active:loader.active,queued:loader.queued};
        })()"""
    )

    assert result["value"] == {
        "first": {"urls": ["/a.jpg", "/b.jpg"], "active": 2, "queued": 2},
        "second": {"urls": ["/a.jpg", "/b.jpg", "/c.jpg"], "active": 2, "queued": 1},
        "names": ["a", "b", "c", "d"],
        "active": 0,
        "queued": 0,
    }


def test_blob_loader_stops_unused_active_and_queued_work():
    result = run_thumbnail(
        """(async()=>{
          const controllers=[],requests=[];
          const loader=new ThumbnailBlobLoader({
            concurrency:1,
            createAbortController:()=>{const signal={aborted:false};const controller={signal,abort:()=>{signal.aborted=true}};controllers.push(controller);return controller},
            loadBlob:url=>new Promise(resolve=>requests.push({url,resolve})),
          });
          const active=loader.load('/active.jpg'),queued=loader.load('/queued.jpg');
          const results=Promise.all([active.promise.catch(error=>error.name),queued.promise.catch(error=>error.name)]);
          await flush();
          queued.cancel();active.cancel();await flush();
          return {results:await results,urls:requests.map(item=>item.url),aborted:controllers.map(item=>item.signal.aborted),queued:loader.queued,cached:loader.cachedEntries};
        })()"""
    )

    assert result["value"] == {
        "results": ["AbortError", "AbortError"],
        "urls": ["/active.jpg"],
        "aborted": [True],
        "queued": 0,
        "cached": 0,
    }


def test_blob_loader_reuses_cached_blobs_and_retries_failures():
    result = run_thumbnail(
        """(async()=>{
          const requests=[];
          const loader=new ThumbnailBlobLoader({
            createAbortController:()=>({signal:{},abort(){}}),
            loadBlob:url=>new Promise((resolve,reject)=>requests.push({url,resolve,reject})),
          });
          const first=loader.load('/frame.jpg');await flush();requests[0].resolve({size:9,name:'first'});await first.promise;
          const cached=await loader.load('/frame.jpg').promise;
          loader.delete('/frame.jpg');
          const failed=loader.load('/frame.jpg');const failure=failed.promise.catch(error=>error.message);await flush();requests[1].reject(new Error('temporary'));await failure;
          const retry=loader.load('/frame.jpg');await flush();requests[2].resolve({size:7,name:'retry'});
          return {requests:requests.length,cached:cached.name,failure:await failure,retry:(await retry.promise).name,cachedBytes:loader.cachedBytes};
        })()"""
    )

    assert result["value"] == {
        "requests": 3,
        "cached": "first",
        "failure": "temporary",
        "retry": "retry",
        "cachedBytes": 7,
    }


def test_blob_loader_uses_least_recently_used_cache_limits():
    result = run_thumbnail(
        """(async()=>{
          const counts={};
          const loader=new ThumbnailBlobLoader({
            concurrency:3,maxEntries:2,maxBytes:5,
            createAbortController:()=>({signal:{},abort(){}}),
            loadBlob:async url=>{counts[url]=(counts[url]||0)+1;return{size:2,name:url}},
          });
          await loader.load('/a').promise;await loader.load('/b').promise;
          await loader.load('/a').promise;
          await loader.load('/c').promise;
          await loader.load('/a').promise;
          await loader.load('/b').promise;
          loader.setLimits({maxBytes:2});
          return {counts,cachedEntries:loader.cachedEntries,cachedBytes:loader.cachedBytes};
        })()"""
    )

    assert result["value"] == {
        "counts": {"/a": 1, "/b": 2, "/c": 1},
        "cachedEntries": 1,
        "cachedBytes": 2,
    }


def test_blob_loader_clear_and_close_abort_work_and_release_cache():
    result = run_thumbnail(
        """(async()=>{
          const controllers=[],requests=[];
          const loader=new ThumbnailBlobLoader({
            concurrency:1,
            createAbortController:()=>{const signal={aborted:false};const controller={signal,abort:()=>{signal.aborted=true}};controllers.push(controller);return controller},
            loadBlob:url=>new Promise(resolve=>requests.push({url,resolve})),
          });
          const first=loader.load('/first'),second=loader.load('/second');
          const results=Promise.all([first.promise.catch(error=>error.message),second.promise.catch(error=>error.message)]);
          await flush();loader.clear('project changed');await flush();
          loader.close();loader.close();
          const closed=await loader.load('/later').promise.catch(error=>error.message);
          return {results:await results,closed,aborted:controllers[0].signal.aborted,requests:requests.map(item=>item.url),entries:loader.cachedEntries,bytes:loader.cachedBytes,isClosed:loader.closed};
        })()"""
    )

    assert result["value"] == {
        "results": ["project changed", "project changed"],
        "closed": "thumbnail blob loader is closed",
        "aborted": True,
        "requests": ["/first"],
        "entries": 0,
        "bytes": 0,
        "isClosed": True,
    }


def test_two_image_thumbnails_share_a_blob_request_but_own_their_display_urls():
    result = run_thumbnail(
        """(async()=>{
          const requests=[],controllers=[];
          const sharedLoading=new ThumbnailBlobLoader({
            createAbortController:()=>{const signal={aborted:false};const controller={signal,abort:()=>{signal.aborted=true}};controllers.push(controller);return controller},
            loadBlob:url=>new Promise(resolve=>requests.push({url,resolve})),
          });
          const first=new ImageThumbnail({visibility,loading:sharedLoading,objectUrls,createImage,key:'edit'});
          const second=new ImageThumbnail({visibility,loading:sharedLoading,objectUrls,createImage,key:'precal'});
          first.setSources({scan:'/same.jpg'});second.setSources({scan:'/same.jpg'});
          visibility.show(0);visibility.show(1);await flush();
          first.disconnect();
          requests[0].resolve({size:21,name:'shared'});await flush();
          return {requests:requests.length,aborted:controllers[0].signal.aborted,first:first.element.src,second:second.element.src,created:objectUrls.created.map(item=>item.key),deleted:objectUrls.deleted,cached:sharedLoading.cachedEntries};
        })()"""
    )

    assert result["value"] == {
        "requests": 1,
        "aborted": False,
        "first": "",
        "second": "blob:image-thumbnail:precal:1",
        "created": ["image-thumbnail:precal"],
        "deleted": [],
        "cached": 1,
    }


def test_blob_loader_rejects_invalid_results_and_can_retry():
    result = run_thumbnail(
        """(async()=>{
          let attempts=0;
          const loader=new ThumbnailBlobLoader({
            createAbortController:()=>({signal:{},abort(){}}),
            loadBlob:async()=>++attempts===1?{}:{size:3,name:'valid'},
          });
          const invalid=await loader.load('/frame').promise.catch(error=>error.message);
          const valid=await loader.load('/frame').promise;
          return {invalid,valid:valid.name,attempts,cached:loader.cachedEntries};
        })()"""
    )

    assert result["value"] == {
        "invalid": "thumbnail loader must return a blob with a valid size",
        "valid": "valid",
        "attempts": 2,
        "cached": 1,
    }


def test_blob_loader_handles_38_images_once_with_bounded_parallel_work():
    result = run_thumbnail(
        """(async()=>{
          let calls=0,active=0,peak=0;
          const loader=new ThumbnailBlobLoader({
            concurrency:6,maxEntries:38,maxBytes:38,
            createAbortController:()=>({signal:{},abort(){}}),
            loadBlob:async url=>{calls++;active++;peak=Math.max(peak,active);await flush();active--;return{size:1,name:url}},
          });
          const sources=Array.from({length:38},(_,index)=>`/frame-${index}.jpg`);
          const first=await Promise.all(sources.map(source=>loader.load(source).promise));
          const firstCalls=calls;
          const second=await Promise.all(sources.map(source=>loader.load(source).promise));
          return {first:first.length,second:second.length,firstCalls,calls,peak,cachedEntries:loader.cachedEntries,cachedBytes:loader.cachedBytes};
        })()"""
    )

    assert result["value"] == {
        "first": 38,
        "second": 38,
        "firstCalls": 38,
        "calls": 38,
        "peak": 6,
        "cachedEntries": 38,
        "cachedBytes": 38,
    }
