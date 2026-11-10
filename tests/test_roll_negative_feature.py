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
          const status=document.createElement('p'),type=document.createElement('select');
          for(const value of ['c41','ecn2']){const o=document.createElement('option');o.value=value;type.append(o)}
          const developed=document.createElement('input');developed.type='checkbox';
          const host=document.createElement('label');host.append(developed);
          const balance=document.createElement('select');
          for(const value of ['daylight','tungsten']){const o=document.createElement('option');o.value=value;balance.append(o)}
          document.body.append(status,type,host,balance);
          const posted=[];let film={type:'c41',ecn2_development:false,balance:'daylight'};
          const base={available:true,measured:true,state:'ready',image_count:3,measured_image_count:3,
            base_frames:[3,3,3],message:'Measured.'};
          let revision=1;
          const controller=new NkcolorRollNegativeFeature.RollNegativeFeature({
            elements:{status,filmType:type,ecn2Development:developed,ecn2DevelopmentHost:host,filmBalance:balance},
            services:{
              requestStatus:async()=>({...base,revision,film}),
              requestFilm:async value=>{posted.push(value);film=value;revision++;return{...base,revision,film}},
              schedule:()=>0,cancel:()=>{},
            }});
          controller.setContext('/roll',[{id:'a',process:'negative'}]);
          await new Promise(resolve=>setTimeout(resolve,0));
          const plain={hidden:host.classList.contains('hidden'),daylight:controller.corrects('daylight'),
            tungsten:controller.corrects('tungsten'),none:controller.corrects(null)};
          type.value='ecn2';type.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const ecn2={hidden:host.classList.contains('hidden'),corrects:controller.corrects('daylight')};
          type.value='c41';type.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          developed.checked=true;developed.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          balance.value='tungsten';balance.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const repeat=await controller.setFilm(controller.film());
          const answer={plain,ecn2,posted,repeat,film:controller.film()};
          controller.dispose();
          type.value='ecn2';type.dispatchEvent(new Event('change'));
          answer.afterDispose=posted.length;
          status.remove();type.remove();host.remove();balance.remove();
          return answer;
        })()
        """
    )
    # Plain C-41: only a frame in the other light needs the server
    assert result["plain"] == {"hidden": False, "daylight": False, "tungsten": True, "none": False}
    assert result["ecn2"] == {"hidden": True, "corrects": True}
    assert result["posted"] == [
        {"type": "ecn2", "ecn2_development": False, "balance": "daylight", "chart_light": "sunlight"},
        {"type": "c41", "ecn2_development": False, "balance": "daylight", "chart_light": "sunlight"},
        {"type": "c41", "ecn2_development": True, "balance": "daylight", "chart_light": "sunlight"},
        # With no chart light control, the charts keep the film's own light
        {"type": "c41", "ecn2_development": True, "balance": "tungsten", "chart_light": "tungsten"},
    ]
    assert result["repeat"] is False
    assert result["film"] == {"type": "c41", "ecn2_development": True, "balance": "tungsten",
                              "chart_light": "tungsten"}
    assert result["afterDispose"] == 4


def test_the_test_chart_light_is_greyed_out_until_charts_are_marked(browser):
    """User direction (2026-11-09): "test charts shot in" tungsten, sunlight,
    flash or overcast; "grey it out if no test charts are identified"."""
    result = browser.evaluate(
        """
        (async()=>{
          const status=document.createElement('p'),type=document.createElement('select');
          for(const value of ['c41','ecn2']){const o=document.createElement('option');o.value=value;type.append(o)}
          const balance=document.createElement('select');
          for(const value of ['daylight','tungsten']){const o=document.createElement('option');o.value=value;balance.append(o)}
          const light=document.createElement('select'),host=document.createElement('label');
          for(const value of ['tungsten','sunlight','flash','overcast']){const o=document.createElement('option');o.value=value;light.append(o)}
          host.append(light);document.body.append(status,type,balance,host);
          const posted=[];let film={type:'c41',ecn2_development:false,balance:'daylight'};
          const base={available:true,measured:true,state:'ready',image_count:3,measured_image_count:3,
            base_frames:[3,3,3],message:'Measured.'};
          let revision=1;
          const controller=new NkcolorRollNegativeFeature.RollNegativeFeature({
            elements:{status,filmType:type,filmBalance:balance,chartLight:light,chartLightHost:host},
            services:{
              requestStatus:async()=>({...base,revision,film}),
              requestFilm:async value=>{posted.push(value);film=value;revision++;return{...base,revision,film}},
              schedule:()=>0,cancel:()=>{},
            }});
          controller.setContext('/roll',[{id:'a',process:'negative'}]);
          await new Promise(resolve=>setTimeout(resolve,0));
          controller.setChartsUsable(false,'Mark at least 2 grey patches.');
          const before={disabled:light.disabled,value:light.value,title:host.title,balance:balance.disabled};
          controller.setChartsUsable(true,'Mark at least 2 grey patches.');
          const usable={disabled:light.disabled,title:host.title};
          light.value='flash';light.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          balance.value='tungsten';balance.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const answer={before,usable,posted,shown:light.value};
          controller.dispose();status.remove();type.remove();balance.remove();host.remove();
          return answer;
        })()
        """
    )
    assert result["before"] == {"disabled": True, "value": "sunlight", "title": "Mark at least 2 grey patches.",
                                "balance": False}
    assert result["usable"] == {"disabled": False, "title": ""}
    assert result["posted"] == [
        {"type": "c41", "ecn2_development": False, "balance": "daylight", "chart_light": "flash"},
        # A picked chart light stays when the film balance changes
        {"type": "c41", "ecn2_development": False, "balance": "tungsten", "chart_light": "flash"},
    ]
    assert result["shown"] == "flash"
