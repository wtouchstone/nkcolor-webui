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
    assert result["keys"] == ["RollNegativeFeature", "normalizedStatus", "normalizedFilm", "filmCorrects"]


def test_a_failed_status_request_keeps_polling_a_running_measurement(browser):
    """User report, 2026-11-07: "stuck on measuring 39 roll images". One
    failed status request stopped the polls, so the status never moved."""
    result = browser.evaluate(
        """
        (async()=>{
          const status=document.createElement('p');document.body.append(status);
          const calls={errors:0,scheduled:[]};
          let fail=false;
          let response={available:true,measured:false,state:'measuring',image_count:39,
            measured_image_count:0,base_frames:[0,0,0],revision:1,message:'Measuring 39 roll images.'};
          const controller=new NkcolorRollNegativeFeature.RollNegativeFeature({
            elements:{status},services:{
              requestStatus:async()=>{if(fail)throw new Error('server busy');return response},
              onError:()=>{calls.errors++},
              schedule:callback=>{calls.scheduled.push(callback);return calls.scheduled.length},cancel:()=>{},
            }});
          controller.setContext('/roll',[{id:'a',process:'negative'}]);
          await new Promise(resolve=>setTimeout(resolve,0));
          fail=true;
          await controller.refresh();
          const pollsAfterError=calls.scheduled.length;
          fail=false;
          response={...response,measured:true,state:'ready',measured_image_count:39,base_frames:[39,39,39],
            revision:2,message:'Measured 39 images.'};
          await calls.scheduled[calls.scheduled.length-1]();
          const answer={errors:calls.errors,pollsAfterError,text:status.textContent};
          controller.dispose();status.remove();
          return answer;
        })()
        """
    )
    assert result["errors"] == 1 and result["pollsAfterError"] == 2
    assert result["text"] == "Measured 39 images."

def test_film_settings_post_draw_and_decide_server_renders(browser):
    """The roll's film settings (user direction, 2026-11-05; copy approved):
    film type, "Developed in ECN-2" under C-41 only, and the light the film is
    balanced for. A change posts once; the response redraws the controls."""
    result = browser.evaluate(
        """
        (async()=>{
          const status=document.createElement('p');
          const alignBase=document.createElement('input');alignBase.type='checkbox';
          const anchorBlack=document.createElement('input');anchorBlack.type='checkbox';
          const slopes=document.createElement('select');
          for(const value of ['nikon_c41','ecn2','measured']){const o=document.createElement('option');o.value=value;slopes.append(o)}
          const lightBalance=document.createElement('select');
          for(const value of ['off','daylight','tungsten']){const o=document.createElement('option');o.value=value;lightBalance.append(o)}
          const remeasureButton=document.createElement('button');
          const clearButton=document.createElement('button');
          const neutralizeSection=document.createElement('div');
          document.body.append(status,alignBase,anchorBlack,slopes,lightBalance,remeasureButton,clearButton,neutralizeSection);
          const posted=[];let remeasured=0,cleared=0;
          let film={align_base:false,anchor_black:false,slopes:'nikon_c41',light_balance:'off'};
          let measured=true;
          const base={available:true,state:'ready',image_count:3,measured_image_count:3,
            base_frames:[3,3,3],message:'Measured.'};
          let revision=1;
          const controller=new NkcolorRollNegativeFeature.RollNegativeFeature({
            elements:{status,alignBase,anchorBlack,slopes,lightBalance,remeasureButton,clearButton,neutralizeSection},
            services:{
              requestStatus:async()=>({...base,measured,revision,film}),
              requestFilm:async value=>{posted.push(value);film=value;revision++;return{...base,measured,revision,film}},
              requestRemeasure:async()=>{remeasured++;revision++;return{...base,measured:true,revision,film}},
              requestClear:async()=>{cleared++;measured=false;revision++;return{...base,measured:false,state:'idle',revision,film}},
              schedule:()=>0,cancel:()=>{},
            }});
          controller.setContext('/roll',[{id:'a',process:'negative'}]);
          await new Promise(resolve=>setTimeout(resolve,0));
          const plain={
            neutralizeHidden:neutralizeSection.classList.contains('hidden'),
            daylight:controller.corrects('daylight'),
            tungsten:controller.corrects('tungsten'),
            exclude:controller.corrects('exclude'),
          };
          slopes.value='measured';slopes.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const measuredMode={
            neutralizeHidden:neutralizeSection.classList.contains('hidden'),
            corrects:controller.corrects('daylight'),
          };
          lightBalance.value='tungsten';lightBalance.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const tungstenMode={
            daylight:controller.corrects('daylight'),
            tungsten:controller.corrects('tungsten'),
            exclude:controller.corrects('exclude'),
          };
          remeasureButton.click();
          await new Promise(resolve=>setTimeout(resolve,0));
          clearButton.click();
          await new Promise(resolve=>setTimeout(resolve,0));
          const answer={plain,measuredMode,tungstenMode,posted,remeasured,cleared,clearDisabled:clearButton.disabled,film:controller.film()};
          controller.dispose();
          status.remove();alignBase.remove();anchorBlack.remove();slopes.remove();lightBalance.remove();
          remeasureButton.remove();clearButton.remove();neutralizeSection.remove();
          return answer;
        })()
        """
    )
    assert result["plain"] == {"neutralizeHidden": True, "daylight": False, "tungsten": False, "exclude": False}
    assert result["measuredMode"] == {"neutralizeHidden": False, "corrects": False}
    assert result["tungstenMode"] == {"daylight": True, "tungsten": False, "exclude": False}
    assert result["remeasured"] == 1 and result["cleared"] == 1 and result["clearDisabled"] is True
    assert result["film"] == {
        "align_base": False, "anchor_black": False,
        "slopes": "measured", "light_balance": "tungsten",
    }
