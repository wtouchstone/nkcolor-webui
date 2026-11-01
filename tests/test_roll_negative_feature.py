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


def test_measure_polls_shows_factors_and_mode_change_invalidates(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const mode=document.createElement('select');
          for(const value of ['off','roll']){const o=document.createElement('option');o.value=value;mode.append(o)}
          const measure=document.createElement('button');
          const status=document.createElement('p');const factors=document.createElement('p');
          document.body.append(mode,measure,status,factors);
          const calls={measure:0,mode:[],changed:0,scheduled:[]};
          let response={available:true,mode:'off',measured:false,state:'idle',image_count:3,
            measured_image_count:0,base_frames:[0,0,0],factors:null,revision:1,message:'Ready.'};
          const controller=new NkcolorRollNegativeFeature.RollNegativeFeature({
            elements:{mode,measure,status,factors},services:{
              requestStatus:async()=>response,
              requestMeasure:async()=>{calls.measure++;return{...response,state:'queued',message:'Queued.'}},
              requestMode:async value=>{calls.mode.push(value);response={...response,mode:value,revision:response.revision+1};return response},
              onChanged:()=>{calls.changed++},
              schedule:callback=>{calls.scheduled.push(callback);return calls.scheduled.length},cancel:()=>{},
            }});
          controller.setContext('/roll',[{id:'a',process:'negative'}]);
          await new Promise(resolve=>setTimeout(resolve,0));
          const disabledBefore=mode.disabled;
          measure.click();await new Promise(resolve=>setTimeout(resolve,0));
          response={...response,measured:true,state:'ready',measured_image_count:3,base_frames:[3,3,3],
            factors:{tungsten:[0.929,1,1.149],sunlight:[0.874,1,1.297]},revision:2,message:'Measured.'};
          await calls.scheduled.at(-1)();
          const factorText=factors.textContent;const activeBefore=controller.slopeActive();
          mode.value='roll';mode.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const answer={calls:{measure:calls.measure,mode:calls.mode,changed:calls.changed},
            disabledBefore,factorText,activeBefore,activeAfter:controller.slopeActive(),
            title:measure.title};
          controller.dispose();mode.remove();measure.remove();status.remove();factors.remove();
          return answer;
        })()
        """
    )
    assert result["disabledBefore"] is True
    assert result["calls"]["measure"] == 1
    assert result["calls"]["mode"] == ["roll"]
    assert result["calls"]["changed"] == 2
    assert "blue x1.15" in result["factorText"] and "blue x1.30" in result["factorText"]
    assert result["activeBefore"] is False and result["activeAfter"] is True
