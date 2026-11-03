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
  const diagnose=document.createElement('button');
  document.body.append(diagnose);
  const calls={diagnose:0,confirm:[],ready:[],followed:[],errors:[]};
  let ready='';let answer=true;
  const controller=new NkcolorBandingFeature.BandingFeature({
    elements:{diagnose},services:{
      requestDiagnostics:async()=>{calls.diagnose++;return{state:'queued',kind:'banding-diagnostics',items:[]}},
      followJob:job=>calls.followed.push(job.kind),
      checkReady:kind=>{calls.ready.push(kind);return ready},
      confirm:message=>{calls.confirm.push(message);return answer},
      onError:error=>calls.errors.push(error.message),
    }});
  const settle=()=>new Promise(resolve=>setTimeout(resolve,0));
  const view=()=>({label:diagnose.textContent,disabled:diagnose.disabled});
  const cleanup=()=>{controller.dispose();diagnose.remove()};
"""


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-banding-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        yield page


def test_calibrate_banding_is_gone_from_the_scan_panel():
    """User, 2026-11-03: banding is corrected in the Edit tab. Calibrate
    banding is archived in the workspace at archive/banding-calibration/."""
    page = (MODULE.parents[1] / "index.html").read_text()
    assert 'id="calibrateBanding"' not in page
    assert 'id="bandingStatus"' not in page
    assert 'id="bandingDiagnostics"' in page
    assert "requestCalibrate" not in MODULE.read_text()


def test_diagnostics_asks_first_then_holds_the_button_until_its_job_ends(browser):
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          const before=view();
          diagnose.click();await settle();
          const asked=view();
          // The job still shows the previous kind while ours is queued.
          const stale=controller.jobChanged({kind:'scan',state:'queued'});
          controller.jobChanged({kind:'banding-diagnostics',state:'scanning'});
          const running=view();
          const done=controller.jobChanged({kind:'banding-diagnostics',state:'complete'});await settle();
          const after=view();
          cleanup();return{before,asked,stale,running,done,after,calls};
        })()"""
    )

    assert result["before"] == {"label": "Banding diagnostics", "disabled": False}
    assert result["calls"]["ready"] == ["banding-diagnostics"]
    assert len(result["calls"]["confirm"]) == 1
    assert "Super Fine" in result["calls"]["confirm"][0]
    assert "Calibrate banding" not in result["calls"]["confirm"][0]
    assert result["calls"]["diagnose"] == 1
    assert result["calls"]["followed"] == ["banding-diagnostics"]
    busy = {"label": "Capturing…", "disabled": True}
    assert result["asked"] == busy
    assert result["stale"] is False
    assert result["running"] == busy
    assert result["done"] is True
    assert result["after"] == result["before"]


def test_declining_the_prompt_or_missing_a_frame_starts_nothing(browser):
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          answer=false;diagnose.click();await settle();
          const declined={calls:calls.diagnose,view:view()};
          answer=true;ready='Select a frame to capture banding diagnostics.';diagnose.click();await settle();
          cleanup();return{declined,calls};
        })()"""
    )

    assert result["declined"]["calls"] == 0
    assert result["declined"]["view"]["disabled"] is False
    assert len(result["calls"]["confirm"]) == 1
    assert result["calls"]["errors"] == ["Select a frame to capture banding diagnostics."]


def test_a_single_line_scanner_disables_the_button_without_hover_text(browser):
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-50 ED',false);await settle();
          const value={disabled:diagnose.disabled,title:diagnose.title};
          cleanup();return value;
        })()"""
    )

    # 2026-10-27: the user removed the single-line hover text.
    assert result == {"disabled": True, "title": ""}


def test_other_scanner_jobs_do_not_change_the_button(browser):
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          const changed=controller.jobChanged({kind:'scan',state:'scanning'});
          const value={changed,...view()};
          cleanup();return value;
        })()"""
    )

    assert result == {"changed": False, "label": "Banding diagnostics", "disabled": False}


def test_other_scanner_work_ends_diagnostics_whose_last_update_was_missed(browser):
    # User report, 2026-10-30: a banding button stayed busy.
    result = browser.evaluate(
        "(async()=>{" + SETUP + """
          controller.setScanner('LS-8000 ED',true);await settle();
          diagnose.click();await settle();
          const queued=controller.jobChanged({kind:'scan',state:'queued'});
          const stillBusy=diagnose.textContent;
          controller.jobChanged({kind:'banding-diagnostics',state:'scanning'});
          const later=controller.jobChanged({kind:'thumbnail',state:'scanning'});await settle();
          const value={queued,stillBusy,later,...view()};
          cleanup();return value;
        })()"""
    )

    assert result == {
        "queued": False, "stillBusy": "Capturing…", "later": True,
        "label": "Banding diagnostics", "disabled": False,
    }
