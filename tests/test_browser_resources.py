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
    / "browser-resources.js"
)
NODE = shutil.which("node")


def run_javascript(expression, setup=""):
    script = f"""
const fs=require('fs'),vm=require('vm');
const context={{globalThis:{{}},Promise,Error,TypeError,Map,Set,Array,Object}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(MODULE))},'utf8'),context);
const {{ObjectUrlStore,WorkerPool}}=context.globalThis.NkcolorBrowserResources;
{setup}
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


URL_SETUP = """
const created=[],revoked=[];let next=0;
const urlApi={
  createObjectURL(value){created.push(value);return `blob:test-${++next}`},
  revokeObjectURL(value){revoked.push(value)},
};
"""


WORKER_SETUP = """
class FakeWorker{
  constructor(name){this.name=name;this.sent=[];this.terminated=false;this.throwMessage='';this.onmessage=null;this.onerror=null;this.onmessageerror=null}
  postMessage(data,transfer){if(this.throwMessage){const message=this.throwMessage;this.throwMessage='';throw new Error(message)}this.sent.push({data,transfer})}
  reply(value){this.onmessage?.({data:value})}
  fail(message='worker failed'){this.onerror?.({message,preventDefault(){}})}
  terminate(){this.terminated=true}
}
class FakeSignal{
  constructor(){this.aborted=false;this.reason=undefined;this.listeners=new Set()}
  addEventListener(name,listener){if(name==='abort')this.listeners.add(listener)}
  removeEventListener(name,listener){if(name==='abort')this.listeners.delete(listener)}
  abort(reason){if(this.aborted)return;this.aborted=true;this.reason=reason;for(const listener of [...this.listeners])listener()}
}
const workers=[];
const createWorker=()=>{const worker=new FakeWorker(`worker-${workers.length+1}`);workers.push(worker);return worker};
"""


def test_object_url_store_creates_replaces_and_releases_one_key():
    result = run_javascript(
        """(() => {
          const store=new ObjectUrlStore(urlApi);
          const first=store.set('preview',{name:'first'});
          const second=store.set('preview',{name:'second'});
          const beforeDelete={first,second,current:store.get('preview'),size:store.size,keys:store.keys()};
          const removed=store.delete('preview');
          return {...beforeDelete,removed,missing:store.get('preview')??null,finalSize:store.size,created:created.length,revoked};
        })()""",
        URL_SETUP,
    )

    assert result == {
        "ok": True,
        "value": {
            "first": "blob:test-1",
            "second": "blob:test-2",
            "current": "blob:test-2",
            "size": 1,
            "keys": ["preview"],
            "removed": True,
            "missing": None,
            "finalSize": 0,
            "created": 2,
            "revoked": ["blob:test-1", "blob:test-2"],
        },
    }


def test_object_url_store_clear_releases_every_owned_url_once():
    result = run_javascript(
        """(() => {
          const store=new ObjectUrlStore(urlApi);
          store.set('current',{name:'current'});store.set('base',{name:'base'});
          store.clear();store.clear();
          return {size:store.size,keys:store.keys(),revoked};
        })()""",
        URL_SETUP,
    )

    assert result == {
        "ok": True,
        "value": {
            "size": 0,
            "keys": [],
            "revoked": ["blob:test-1", "blob:test-2"],
        },
    }


def test_object_url_store_keeps_old_url_when_creation_fails():
    result = run_javascript(
        """(() => {
          const store=new ObjectUrlStore({
            createObjectURL(value){if(value.fail)throw new Error('cannot create');return urlApi.createObjectURL(value)},
            revokeObjectURL:value=>urlApi.revokeObjectURL(value),
          });
          store.set('preview',{name:'good'});
          try{store.set('preview',{fail:true})}catch(error){return {message:error.message,current:store.get('preview'),size:store.size,revoked}}
        })()""",
        URL_SETUP,
    )

    assert result["value"] == {
        "message": "cannot create",
        "current": "blob:test-1",
        "size": 1,
        "revoked": [],
    }


def test_object_url_store_rejects_empty_keys_before_creation():
    result = run_javascript("new ObjectUrlStore(urlApi).set('',{})", URL_SETUP)

    assert result["ok"] is False
    assert result["name"] == "TypeError"
    assert result["message"] == "object URL key must be a non-empty string"


def test_worker_pool_limits_parallel_work_and_runs_fifo_queue():
    result = run_javascript(
        """(async()=>{
          const pool=new WorkerPool({size:2,createWorker});
          const a={name:'a'},b={name:'b'},c={name:'c'},transfer={name:'table'};
          const promises=[pool.run(a,{transfer:[transfer]}),pool.run(b),pool.run(c)];
          const firstPosts=workers.map(worker=>worker.sent.map(item=>item.data.name));
          const transferred=workers[0].sent[0].transfer[0]===transfer;
          workers[0].reply({job:workers[0].sent[0].data.job,value:'A'});
          const afterFirst=workers.map(worker=>worker.sent.map(item=>item.data.name));
          workers[1].reply({job:workers[1].sent[0].data.job,value:'B'});
          workers[0].reply({job:workers[0].sent[1].data.job,value:'C'});
          const values=(await Promise.all(promises)).map(item=>item.value);
          const value={firstPosts,afterFirst,values,active:pool.active,queued:pool.queued,inputMutated:'job' in a,transferred};
          pool.close();value.terminated=workers.map(worker=>worker.terminated);return value;
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {
        "firstPosts": [["a"], ["b"]],
        "afterFirst": [["a", "c"], ["b"]],
        "values": ["A", "B", "C"],
        "active": 0,
        "queued": 0,
        "inputMutated": False,
        "transferred": True,
        "terminated": [True, True],
    }


def test_worker_pool_constructor_cleans_up_after_factory_failure():
    result = run_javascript(
        """(() => {
          let calls=0,message='';
          try{
            new WorkerPool({size:2,createWorker:()=>{
              calls+=1;if(calls===2)throw new Error('worker unavailable');
              return createWorker();
            }});
          }catch(error){message=error.message}
          return {calls,message,workers:workers.length,terminated:workers.map(worker=>worker.terminated)};
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {
        "calls": 2,
        "message": "worker unavailable",
        "workers": 1,
        "terminated": [True],
    }


def test_worker_pool_cancels_queued_work_without_posting_it():
    result = run_javascript(
        """(async()=>{
          const pool=new WorkerPool({size:1,createWorker}),signal=new FakeSignal();
          const first=pool.run({name:'first'});
          const second=pool.run({name:'second'},{signal}).catch(error=>({name:error.name,message:error.message}));
          signal.abort('not needed');
          workers[0].reply({job:workers[0].sent[0].data.job,value:'done'});
          const value={first:(await first).value,second:await second,posts:workers[0].sent.map(item=>item.data.name),active:pool.active,queued:pool.queued,listeners:signal.listeners.size};
          pool.close();return value;
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {
        "first": "done",
        "second": {"name": "AbortError", "message": "not needed"},
        "posts": ["first"],
        "active": 0,
        "queued": 0,
        "listeners": 0,
    }


def test_worker_pool_cancels_active_work_and_replaces_worker():
    result = run_javascript(
        """(async()=>{
          const pool=new WorkerPool({size:1,createWorker}),signal=new FakeSignal();
          const first=pool.run({name:'first'},{signal}).catch(error=>error.name);
          const second=pool.run({name:'second'});
          const old=workers[0];signal.abort();
          workers[1].reply({job:workers[1].sent[0].data.job,value:'second done'});
          const value={first:await first,second:(await second).value,oldTerminated:old.terminated,workers:workers.length,posts:workers.map(worker=>worker.sent.map(item=>item.data.name))};
          pool.close();return value;
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {
        "first": "AbortError",
        "second": "second done",
        "oldTerminated": True,
        "workers": 2,
        "posts": [["first"], ["second"]],
    }


def test_worker_pool_handles_job_error_and_reuses_worker():
    result = run_javascript(
        """(async()=>{
          const pool=new WorkerPool({size:1,createWorker});
          const first=pool.run({name:'first'}).catch(error=>error.message);
          const second=pool.run({name:'second'});
          workers[0].reply({job:workers[0].sent[0].data.job,error:'bad pixels'});
          workers[0].reply({job:workers[0].sent[1].data.job,value:'recovered'});
          const value={first:await first,second:(await second).value,workers:workers.length,active:pool.active,queued:pool.queued};
          pool.close();return value;
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {
        "first": "bad pixels",
        "second": "recovered",
        "workers": 1,
        "active": 0,
        "queued": 0,
    }


def test_worker_pool_replaces_failed_worker_and_cleans_up():
    result = run_javascript(
        """(async()=>{
          const pool=new WorkerPool({size:1,createWorker});
          const first=pool.run({name:'first'}).catch(error=>error.message);
          const second=pool.run({name:'second'});
          const old=workers[0];old.fail('worker crashed');
          workers[1].reply({job:workers[1].sent[0].data.job,value:'recovered'});
          const value={first:await first,second:(await second).value,oldTerminated:old.terminated,workers:workers.length,active:pool.active,queued:pool.queued};
          pool.close();return value;
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {
        "first": "worker crashed",
        "second": "recovered",
        "oldTerminated": True,
        "workers": 2,
        "active": 0,
        "queued": 0,
    }


def test_worker_pool_cleans_up_after_post_message_failure():
    result = run_javascript(
        """(async()=>{
          const pool=new WorkerPool({size:1,createWorker});
          workers[0].throwMessage='clone failed';
          const first=pool.run({name:'first'}).catch(error=>error.message);
          const second=pool.run({name:'second'});
          workers[0].reply({job:workers[0].sent[0].data.job,value:'second done'});
          const value={first:await first,second:(await second).value,posts:workers[0].sent.map(item=>item.data.name),active:pool.active,queued:pool.queued};
          pool.close();return value;
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {
        "first": "clone failed",
        "second": "second done",
        "posts": ["second"],
        "active": 0,
        "queued": 0,
    }


def test_worker_pool_close_rejects_work_and_removes_abort_listeners():
    result = run_javascript(
        """(async()=>{
          const pool=new WorkerPool({size:1,createWorker}),firstSignal=new FakeSignal(),secondSignal=new FakeSignal();
          const first=pool.run({name:'first'},{signal:firstSignal}).catch(error=>error.name);
          const second=pool.run({name:'second'},{signal:secondSignal}).catch(error=>error.name);
          pool.close('page closed');
          return {first:await first,second:await second,terminated:workers[0].terminated,active:pool.active,queued:pool.queued,closed:pool.closed,listeners:[firstSignal.listeners.size,secondSignal.listeners.size]};
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {
        "first": "AbortError",
        "second": "AbortError",
        "terminated": True,
        "active": 0,
        "queued": 0,
        "closed": True,
        "listeners": [0, 0],
    }


def test_worker_pool_passes_progress_messages_and_keeps_the_job_running():
    """2026-11-03: a worker sends a fast GPU image first, then the exact one."""
    result = run_javascript(
        """(async()=>{
          const pool=new WorkerPool({size:1,createWorker});
          const progress=[];
          const done=pool.run({name:'render'},{onProgress:value=>progress.push(value.rgba)});
          const job=workers[0].sent[0].data.job;
          workers[0].reply({job,progress:true,rgba:'gpu'});
          const activeAfterProgress=pool.active;
          workers[0].reply({job,rgba:'exact'});
          const value={progress,final:(await done).rgba,activeAfterProgress,active:pool.active};
          pool.close();return value;
        })()""",
        WORKER_SETUP,
    )

    assert result["value"] == {"progress": ["gpu"], "final": "exact", "activeAfterProgress": 1, "active": 0}
