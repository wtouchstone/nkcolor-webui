"""Scan frames show only while a scanner is connected (user direction,
2026-11-18: "i don't want the scan tab hidden. i just want no FRAMES shown
and when in edit mode i don't want it to show LIKE there are frames ready to
be scanned").

Reported defect: with no scanner, the Edit frame list still added the saved
Scan frames. A frame without a capture showed as "Frame 2 · Not queued", and a
scanned capture showed as "Frame 1 · Scanned" in place of its name.
"""

from __future__ import annotations

import json

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

READ = """
(()=>{
  renderFrameLists(true);
  const captions=selector=>[...document.querySelectorAll(selector)]
    .map(node=>node.textContent.trim()).filter(Boolean);
  return JSON.stringify({
    scanTab:!document.querySelector('[data-mode="scan"], #scanTab')?.hidden,
    scan:document.querySelectorAll('#scanFrameGrid .frame-card, #scanFrameGrid [data-list-key^="frame:"]').length,
    edit:captions('#editFrameList .edit-frame-card'),
  });
})()
"""


def test_the_frame_lists_show_scan_frames_only_with_a_scanner():
    with running_browser() as page:
        page.evaluate(
            """
            writeApplicationRuntime({
              libraryItems:[{id:'cap1',name:'Roll (001).tiff',process:'ready',cache_ready:true}],
              scanFrames:[
                {index:0,frame:1,offset:0,queued:true,scan_capture_id:'cap1'},
                {index:1,frame:2,offset:0,queued:false},
              ],
              scannerConnected:false,
            });
            """
        )
        without = json.loads(page.evaluate(READ))
        page.evaluate("writeApplicationRuntime({scannerConnected:true})")
        attached = json.loads(page.evaluate(READ))

    assert without["scanTab"] is True
    assert without["scan"] == 0
    assert len(without["edit"]) == 1
    assert "Roll (001).tiff" in without["edit"][0]
    assert not any("Frame" in caption or "queued" in caption.lower() for caption in without["edit"])

    assert attached["scan"] == 2, attached
    assert any("Frame 1 · Queued" in caption for caption in attached["edit"]), attached
    assert any("Frame 2 · Not queued" in caption for caption in attached["edit"]), attached
