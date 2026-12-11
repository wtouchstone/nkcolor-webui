"""Scan list tiles cut from the framing strip thumbnail."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser

APP = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static" / "app.js"


def _function(name: str) -> str:
    for line in APP.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"function {name}("):
            return line
    raise AssertionError(f"{name} is not in app.js")


@pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
def test_a_two_strip_holder_tile_shows_only_its_own_strip():
    """FH-835S: two strips side by side. Each tile takes its own band of rows.

    User report, 2026-12-04: every tile showed both strips stacked.
    """
    script = "\n".join(
        [
            _function("framingThumbnailRows"),
            _function("drawFramingThumbnail"),
            "function adjustedFrameRect(item){return item.rect}",
            "function frameQuarterTurns(){return 0}",
            "const framingStripImage=document.createElement('canvas');",
            "framingStripImage.width=100;framingStripImage.height=100;",
            "framingStripImage.complete=true;framingStripImage.naturalWidth=100;framingStripImage.naturalHeight=100;",
            "{const c=framingStripImage.getContext('2d');c.fillStyle='rgb(255,0,0)';c.fillRect(0,0,100,50);c.fillStyle='rgb(0,0,255)';c.fillRect(0,50,100,50)}",
            "const bounds=[0,0,1000,1000];",
            "const tile=rect=>{const canvas=document.createElement('canvas');",
            "drawFramingThumbnail(canvas,{rect,thumbnailBounds:bounds,thumbnailFrame:null});",
            "const data=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;",
            "let red=0,blue=0;for(let i=0;i<data.length;i+=4){if(data[i]>200)red++;if(data[i+2]>200)blue++}",
            "return {width:canvas.width,height:canvas.height,red,blue}};",
            "JSON.stringify({first:tile([0,0,500,400]),second:tile([0,600,500,1000])})",
        ]
    )
    with running_blank_browser(profile_prefix="nkcolor-strip-tiles-test-") as page:
        result = json.loads(page.evaluate(f"(()=>{{{script.rsplit(chr(10), 1)[0]}\nreturn {script.rsplit(chr(10), 1)[1]}}})()"))

    # The first row of the strip is the highest X: the low-X strip is the
    # bottom (blue) half, the high-X strip the top (red) half
    assert result["first"]["width"] == 50 and result["first"]["height"] == 40
    assert result["first"]["red"] == 0 and result["first"]["blue"] == 50 * 40
    assert result["second"]["height"] == 40
    assert result["second"]["blue"] == 0 and result["second"]["red"] == 50 * 40
