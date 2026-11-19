"""Renders moved from the server to the browser (user direction, 2026-11-19:
"we need to be moving this to client. move what we can while keeping
accuracy"; "rotation causes a thumbnail server render? what the fuck").

Reported defects: Full detail, the original view, a rotated Pre-cal card and
a frame list thumbnail with Edit changes all rendered on the server, and the
browser test sent every render to the server when the server answered faster
from its cache. Now each renders in the browser. The test starts the web UI
on a synthetic LS-50 colour capture and compares the browser's pixels with
the server's, byte for byte.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

from browser_harness import CHROME, running_blank_browser
from test_monochrome_capture import _write_bw


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

SOURCE = Path(__file__).resolve().parents[1] / "src"
GEOMETRY = "{autocrop:true,rotation:0,quarter_turns:0,flip_horizontal:false,flip_vertical:false}"

CHECK = """(async()=>{
  const r=precalibrationClientRenderer,item=libraryItems[0];
  const equal=(a,b)=>{const x=new Uint8Array(a),y=new Uint8Array(b);if(x.length!==y.length)return false;for(let i=0;i<x.length;i++)if(x[i]!==y[i])return false;return true};
  const out={},base=editPayload('display',false);
  const run=async(name,fn)=>{try{out[name]=await fn()}catch(error){out[name]={error:String(error&&error.message||error)}}};
  r._areaDecisions={precal:null,editor:null,precalCms:null,editorCms:null};
  // The server answers faster than the browser: the browser still renders.
  r._measureServerOriginal=r._measureServer;
  r._measureServer=async(...args)=>({...(await r._measureServerOriginal(...args)),elapsedMs:0});
  await run('decision',async()=>{await r.renderEditor(item,{...base,preview_resolution:'fast'});return r.decisionFor('editor',Boolean(base.cms))});
  r._measureServer=r._measureServerOriginal;
  await run('full',async()=>{
    const edit={...base,preview_resolution:'full'};
    const local=await r.renderEditor(item,edit);
    if(!local)return{error:'no browser render'};
    const server=await r._measureServer(item,edit,{quality:'full',applyGeometry:false});
    return{exact:equal(local.rgba,server.rgba),width:local.width};
  });
  await run('original',async()=>{
    r._areaDecisions.editor=null;r._areaDecisions.editorCms=null;
    const result=await r._renderRgba(item,editPayload('display',true),{geometry:%(geometry)s,quality:'display',applyGeometry:false,area:'editor'});
    await result.serverResult;return{exact:result.exact};
  });
  await run('rotated card',async()=>{
    const edit={...base,geometry:{...base.geometry,rotation:1.5}};
    r._areaDecisions.precal=null;r._areaDecisions.precalCms=null;
    const eligible=r.eligible(item,edit,true);
    const result=await r._renderRgba(item,edit,{geometry:edit.geometry,quality:'display',applyGeometry:true,area:'precal'});
    await result.serverResult;return{eligible,exact:result.exact};
  });
  await run('thumbnail',async()=>{
    state.output.vibrance=0.2;savedEditState.saveCurrent();await pushSharedState();
    const fetched=[];const realFetch=window.fetch;window.fetch=(url,...rest)=>{fetched.push(String(url));return realFetch(url,...rest)};
    const blob=await clientEditedThumbnail(`/api/library/edited-thumb.jpg?id=${encodeURIComponent(item.id)}&v=test`,undefined);
    window.fetch=realFetch;
    return{browser:Boolean(blob),server:fetched.filter(url=>url.includes('edited-thumb')).length};
  });
  return JSON.stringify(out);
})()""" % {"geometry": GEOMETRY}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def test_full_detail_original_rotation_and_thumbnails_render_in_the_browser(tmp_path):
    roll = tmp_path / "roll"
    roll.mkdir()
    _write_bw(roll / "colour.tiff", method="nikon-negative")
    data = tmp_path / "data"
    data.mkdir()
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    log = open(tmp_path / "server.log", "w")
    server = subprocess.Popen(
        [sys.executable, "-m", "nkcolor_webui", "--host", "127.0.0.1", "--port", str(port),
         "--data-folder", str(data), "--project", str(roll)],
        cwd=SOURCE, stdout=subprocess.DEVNULL, stderr=log,
        env={**os.environ, "NKCOLOR_CRASH_LOG": str(tmp_path / "nkcolor-server.log")},
    )
    try:
        deadline = time.time() + 120
        while time.time() < deadline:
            try:
                with urlopen(url + "/api/status", timeout=10) as response:
                    library = json.load(response).get("library") or []
                if library and all(item.get("prepared") for item in library):
                    break
            except OSError:
                pass
            time.sleep(0.5)
        with running_blank_browser(profile_prefix="nkcolor-migration-") as page:
            page.socket.settimeout(120)
            page.call("Page.enable")
            page.call("Page.navigate", {"url": url + "/"})
            page.wait_for(
                "Boolean(typeof editWorkspace!=='undefined'&&editWorkspace&&typeof libraryItems!=='undefined'&&libraryItems.length)",
                timeout=60,
            )
            # The page can reload once at start (a new server id); wait again.
            time.sleep(1)
            page.wait_for("Boolean(typeof editWorkspace!=='undefined'&&editWorkspace&&typeof libraryItems!=='undefined'&&libraryItems.length)", timeout=60)
            page.evaluate("shellFeature.activate('edit')")
            page.evaluate("selectLibraryItem(libraryItems[0])")
            # Let the app's own first renders finish before the checks.
            page.wait_for("document.getElementById('livePreview').width>0", timeout=60)
            time.sleep(2)
            result = json.loads(page.evaluate(CHECK))
    finally:
        server.terminate()
        server.wait(timeout=30)
        log.close()

    assert result["decision"] == "client", result
    assert result["full"].get("exact") is True, result
    assert result["original"].get("exact") is True, result
    assert result["rotated card"] == {"eligible": True, "exact": True}, result
    assert result["thumbnail"] == {"browser": True, "server": 0}, result
