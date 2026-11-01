from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
MODULE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "banding.js"
)

SETUP = """
  const toggle=document.createElement('input');toggle.type='checkbox';
  const calibrate=document.createElement('button');
  const status=document.createElement('p');
  document.body.append(toggle,calibrate,status);
  const calls={status:0,calibrate:0,confirm:[],followed:[],errors:[]};
  let saved={calibrated:false,dpi:null,created_utc:null,error:null};
  let ready='';let answer=true;
  const controller=new NkcolorBandingFeature.BandingFeature({
    elements:{toggle,calibrate,status},services:{
      requestStatus:async()=>{calls.status++;return saved},
      requestCalibrate:async()=>{calls.calibrate++;return{state:'queued',kind:'banding-calibration',items:[]}},
      followJob:job=>calls.followed.push(job.kind),
      checkReady:()=>ready,
      confirm:message=>{calls.confirm.push(message);return answer},
      onError:error=>calls.errors.push(error.message),
    }});
  const settle=()=>new Promise(resolve=>setTimeout(resolve,0));
  const cleanup=()=>{controller.dispose();toggle.remove();calibrate.remove();status.remove()};
"""


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-banding-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        yield page


def test_calibration_asks_first_then_follows_the_job_and_reads_the_result(browser):
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          const before={toggle:toggle.disabled,status:status.textContent,title:toggle.title};
          calibrate.click();await settle();
          const busy={label:calibrate.textContent,disabled:calibrate.disabled};
          saved={calibrated:true,dpi:4000,created_utc:'2026-10-27',error:null};
          controller.jobChanged({kind:'banding-calibration',state:'scanning'});
          controller.jobChanged({kind:'banding-calibration',state:'complete'});await settle();
          const after={toggle:toggle.disabled,status:status.textContent,label:calibrate.textContent,
            disabled:calibrate.disabled};
          cleanup();return{before,busy,after,calls};
        })()"""
    )

    assert result["before"] == {
        "toggle": True, "status": "Not calibrated.", "title": "Calibrate banding first.",
    }
    assert len(result["calls"]["confirm"]) == 1
    assert "Super Fine" in result["calls"]["confirm"][0]
    assert result["calls"]["calibrate"] == 1
    assert result["calls"]["followed"] == ["banding-calibration"]
    assert result["busy"] == {"label": "Calibrating…", "disabled": True}
    assert result["after"] == {
        "toggle": False, "status": "Calibrated at 4000 dpi.",
        "label": "Calibrate banding", "disabled": False,
    }


def test_declining_the_prompt_or_missing_a_frame_starts_nothing(browser):
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          answer=false;calibrate.click();await settle();
          answer=true;ready='Select a frame to calibrate banding.';calibrate.click();await settle();
          cleanup();return calls;
        })()"""
    )

    assert result["calibrate"] == 0
    assert len(result["confirm"]) == 1
    assert result["errors"] == ["Select a frame to calibrate banding."]


def test_a_single_line_scanner_disables_both_controls_without_hover_text(browser):
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-50 ED',false);await settle();
          const value={toggle:toggle.disabled,button:calibrate.disabled,
            title:calibrate.title+toggle.title,
            status:status.textContent,requests:calls.status};
          cleanup();return value;
        })()"""
    )

    assert result["toggle"] is True
    assert result["button"] is True
    # 2026-10-27: the user removed the single-line hover text.
    assert result["title"] == ""
    assert result["status"] == ""
    assert result["requests"] == 0


def test_other_scanner_jobs_do_not_change_the_banding_controls(browser):
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          const changed=controller.jobChanged({kind:'scan',state:'scanning'});
          const value={changed,disabled:calibrate.disabled,requests:calls.status};
          cleanup();return value;
        })()"""
    )

    assert result == {"changed": False, "disabled": False, "requests": 1}


def test_other_scanner_work_ends_a_calibration_whose_last_update_was_missed(browser):
    # User report, 2026-10-30: the button stayed on "Calibrating…".
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          calibrate.click();await settle();
          const queued=controller.jobChanged({kind:'scan',state:'queued'});
          const stillBusy=calibrate.textContent;
          controller.jobChanged({kind:'banding-calibration',state:'scanning'});
          const later=controller.jobChanged({kind:'thumbnail',state:'scanning'});await settle();
          const value={queued,stillBusy,later,label:calibrate.textContent,disabled:calibrate.disabled,
            requests:calls.status};
          cleanup();return value;
        })()"""
    )

    assert result["queued"] is False
    assert result["stillBusy"] == "Calibrating…"
    assert result["later"] is True
    assert result["label"] == "Calibrate banding"
    assert result["disabled"] is False
    assert result["requests"] == 2


DIAGNOSTICS_SETUP = """
  const toggle=document.createElement('input');toggle.type='checkbox';
  const calibrate=document.createElement('button');
  const diagnose=document.createElement('button');
  const status=document.createElement('p');
  document.body.append(toggle,calibrate,diagnose,status);
  const calls={status:0,calibrate:0,diagnose:0,confirm:[],ready:[],followed:[],errors:[]};
  let saved={calibrated:true,dpi:4000,created_utc:'2026-10-27',error:null};
  let ready='';let answer=true;
  const controller=new NkcolorBandingFeature.BandingFeature({
    elements:{toggle,calibrate,diagnose,status},services:{
      requestStatus:async()=>{calls.status++;return saved},
      requestCalibrate:async()=>{calls.calibrate++;return{state:'queued',kind:'banding-calibration',items:[]}},
      requestDiagnostics:async()=>{calls.diagnose++;return{state:'queued',kind:'banding-calibration',items:[]}},
      followJob:job=>calls.followed.push(job.kind),
      checkReady:kind=>{calls.ready.push(kind);return ready},
      confirm:message=>{calls.confirm.push(message);return answer},
      onError:error=>calls.errors.push(error.message),
    }});
  const settle=()=>new Promise(resolve=>setTimeout(resolve,0));
  const view=()=>({calibrate:calibrate.textContent,calibrateDisabled:calibrate.disabled,
    diagnose:diagnose.textContent,diagnoseDisabled:diagnose.disabled});
  const cleanup=()=>{controller.dispose();toggle.remove();calibrate.remove();diagnose.remove();status.remove()};
"""


def test_diagnostics_asks_first_then_holds_both_buttons_until_its_job_ends(browser):
    result = browser.evaluate(
        "(async()=>{" + DIAGNOSTICS_SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          const before=view();
          diagnose.click();await settle();
          const asked=view();
          // The job still shows the previous calibration kind while queued.
          const stale=controller.jobChanged({kind:'banding-calibration',state:'queued'});
          controller.jobChanged({kind:'banding-diagnostics',state:'scanning'});
          const running=view();
          const done=controller.jobChanged({kind:'banding-diagnostics',state:'complete'});await settle();
          const after=view();
          cleanup();return{before,asked,stale,running,done,after,calls};
        })()"""
    )

    assert result["before"] == {
        "calibrate": "Calibrate banding", "calibrateDisabled": False,
        "diagnose": "Banding diagnostics", "diagnoseDisabled": False,
    }
    assert result["calls"]["ready"] == ["banding-diagnostics"]
    assert len(result["calls"]["confirm"]) == 1
    assert "does not change the calibration" in result["calls"]["confirm"][0]
    assert result["calls"]["diagnose"] == 1 and result["calls"]["calibrate"] == 0
    busy = {
        "calibrate": "Calibrate banding", "calibrateDisabled": True,
        "diagnose": "Capturing…", "diagnoseDisabled": True,
    }
    assert result["asked"] == busy
    assert result["stale"] is False
    assert result["running"] == busy
    assert result["done"] is True
    assert result["after"] == result["before"]
    assert result["calls"]["status"] == 2


def test_other_scanner_work_ends_diagnostics_and_declining_starts_nothing(browser):
    result = browser.evaluate(
        "(async()=>{" + DIAGNOSTICS_SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          answer=false;diagnose.click();await settle();
          const declined={calls:calls.diagnose,view:view()};
          answer=true;ready='Select a frame to capture banding diagnostics.';diagnose.click();await settle();
          ready='';diagnose.click();await settle();
          controller.jobChanged({kind:'banding-diagnostics',state:'scanning'});
          const missed=controller.jobChanged({kind:'thumbnail',state:'scanning'});await settle();
          const after=view();
          // A calibration that starts after diagnostics shows as a calibration.
          calibrate.click();await settle();
          controller.jobChanged({kind:'banding-diagnostics',state:'complete'});
          const calibrating=view();
          // A running diagnostics job means the calibration ended before it.
          controller.jobChanged({kind:'banding-diagnostics',state:'scanning'});
          const switched=view();
          cleanup();return{declined,missed,after,calibrating,switched,calls};
        })()"""
    )

    assert result["declined"]["calls"] == 0
    assert result["declined"]["view"]["diagnoseDisabled"] is False
    assert result["calls"]["errors"] == ["Select a frame to capture banding diagnostics."]
    assert result["missed"] is True
    assert result["after"]["diagnose"] == "Banding diagnostics"
    assert result["after"]["diagnoseDisabled"] is False
    assert result["calibrating"]["calibrate"] == "Calibrating…"
    assert result["calibrating"]["diagnoseDisabled"] is True
    assert result["switched"]["calibrate"] == "Calibrate banding"
    assert result["switched"]["diagnose"] == "Capturing…"
