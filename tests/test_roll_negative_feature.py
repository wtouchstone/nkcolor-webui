from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
MODULE = (
    Path(__file__).resolve().parents[1]
    / "src" / "nkcolor_webui" / "static" / "features" / "roll-negative.js"
)


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-roll-negative-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        yield page


def test_status_polls_while_measuring_and_a_new_measurement_invalidates(browser):
    """The film base is measured by an analysis run (2026-11-04). The
    feature shows its status, polls while it runs, and reports a change."""
    result = browser.evaluate(
        """
        (async()=>{
          const status=document.createElement('p');document.body.append(status);
          const calls={changed:0,scheduled:[]};
          let response={available:true,measured:false,state:'measuring',image_count:3,
            measured_image_count:0,base_frames:[0,0,0],revision:1,message:'Measuring 3 roll images.'};
          const controller=new NkcolorRollNegativeFeature.RollNegativeFeature({
            elements:{status},services:{
              requestStatus:async()=>response,
              onChanged:()=>{calls.changed++},
              schedule:callback=>{calls.scheduled.push(callback);return calls.scheduled.length},cancel:()=>{},
            }});
          controller.setContext('/roll',[{id:'a',process:'negative'}]);
          await new Promise(resolve=>setTimeout(resolve,0));
          const busyText=status.textContent,polls=calls.scheduled.length;
          response={...response,measured:true,state:'ready',measured_image_count:3,base_frames:[3,3,3],
            revision:2,message:'Measured.'};
          await calls.scheduled[calls.scheduled.length-1]();
          const answer={busyText,polls,changed:calls.changed,text:status.textContent,
            after:calls.scheduled.length,keys:Object.keys(NkcolorRollNegativeFeature)};
          controller.dispose();status.remove();
          return answer;
        })()
        """
    )
    assert result["busyText"] == "Measuring 3 roll images." and result["polls"] == 1
    assert result["changed"] == 1 and result["text"] == "Measured."
    assert result["after"] == 1
    assert result["keys"] == ["RollNegativeFeature", "normalizedStatus"]
