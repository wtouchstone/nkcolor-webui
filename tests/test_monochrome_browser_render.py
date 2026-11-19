"""A black and white negative renders in the browser (user direction,
2026-11-19: "b&w needs to work on browser").

Reported defect: the browser renderer refused every frame with
``monochrome`` set, so the server rendered each black and white preview and
thumbnail. The browser now ends such a frame in Nikon Scan's Grayscale mix,
``(2 R + 5 G + B) >> 3`` on the 16-bit values, where the server does
(``apply_cms_stage``). A request for CMS renders with CMS off, as on the
server, because the black and white pipeline has no Nikon CMS.

The test starts the web UI on a synthetic LS-50 black and white capture and
compares the browser's tables and pixels with the server's reference render,
byte for byte, with CMS off and on, for the Edit and the Pre-cal areas.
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

RENDER = """(async()=>{
  const r=precalibrationClientRenderer,item=libraryItems.find(entry=>entry.monochrome);
  if(!item)return JSON.stringify({error:'no monochrome item'});
  const base=editPayload('display',false),out={eligible:r.eligible(item,{...base,cms:false},true),
    editorEligible:r.editorEligible(item,{...base,cms:false})};
  for(const [area,cms] of [['editor',false],['editor',true],['precal',false],['precal',true]]){
    const edit={...base,cms};
    r._areaDecisions={precal:null,editor:null,precalCms:null,editorCms:null};
    try{
      const result=await r._renderRgba(item,edit,{geometry:{autocrop:true,rotation:0,quarter_turns:0,flip_horizontal:false,flip_vertical:false},
        quality:'display',applyGeometry:false,area});
      const rgba=new Uint8Array(result.rgba);let grey=true;
      for(let index=0;index<rgba.length;index+=4)if(rgba[index]!==rgba[index+1]||rgba[index]!==rgba[index+2]){grey=false;break}
      let levels=new Set();for(let index=0;index<rgba.length;index+=4)levels.add(rgba[index]);
      out[`${area}${cms?' cms':''}`]={exact:result.exact,math:result.pixelMath,grey,levels:levels.size,pixels:rgba.length/4};
    }catch(error){out[`${area}${cms?' cms':''}`]={error:String(error&&error.message||error)}}
  }
  return JSON.stringify(out);
})()"""


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _wait_prepared(url: str, limit: float = 120) -> None:
    deadline = time.time() + limit
    while time.time() < deadline:
        try:
            with urlopen(url + "/api/status", timeout=10) as response:
                status = json.load(response)
            library = status.get("library") or []
            if library and all(item.get("prepared") for item in library):
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError("the server did not prepare the black and white capture")


def test_a_black_and_white_negative_renders_in_the_browser_exactly(tmp_path):
    roll = tmp_path / "roll"
    roll.mkdir()
    _write_bw(roll / "bw.tiff")
    data = tmp_path / "data"
    data.mkdir()
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    log = open(tmp_path / "server.log", "w")
    server = subprocess.Popen(
        [sys.executable, "-m", "nkcolor_webui", "--host", "127.0.0.1", "--port", str(port),
         "--data-folder", str(data), "--project", str(roll)],
        cwd=SOURCE,
        stdout=subprocess.DEVNULL,
        stderr=log,
        env={**os.environ, "NKCOLOR_CRASH_LOG": str(tmp_path / "nkcolor-server.log")},
    )
    try:
        _wait_prepared(url)
        with running_blank_browser(profile_prefix="nkcolor-monochrome-browser-") as page:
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
            result = json.loads(page.evaluate(RENDER))
    finally:
        server.terminate()
        server.wait(timeout=30)
        log.close()

    assert result.get("eligible") is True, result
    assert result.get("editorEligible") is True, result
    for name in ("editor", "editor cms", "precal", "precal cms"):
        case = result[name]
        assert "error" not in case, (name, case, (tmp_path / "server.log").read_text()[-2000:])
        assert case["exact"] is True, (name, case)
        assert case["grey"] is True, (name, case)
        assert case["levels"] > 1, (name, case)
        # The Rust (WebAssembly) Grayscale step ran; the worker uses it only
        # after it gives the JavaScript reference's bytes.
        assert case["math"] == "wasm", (name, case)
