"""Server load from idle pages (Windows trace drive, 2026-11-18): every page
fetched the whole debug log each second, polled the scanner each second with
none attached, followed other browsers' frame choices, and a page whose
shadow roll-off was unset saved the same state about 10 times a second."""

from __future__ import annotations

from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


def test_each_browser_is_independent_unless_it_asks_to_follow():
    """User direction (2026-11-18): "remove following as a default"."""
    app = (STATIC / "app.js").read_text()
    assert "followSession=new URLSearchParams(location.search).get('follow')==='1'" in app


def test_the_debug_log_is_fetched_only_when_it_is_on_screen():
    with running_browser() as page:
        result = page.evaluate(
            """
            (async()=>{
              const calls=[];const original=shellFeature._request;
              shellFeature._request=async path=>{calls.push(path);return {lines:[]}};
              const section=document.getElementById('debugLogSection');
              shellFeature.activate('edit');
              const hidden=await shellFeature.refreshDebugLog();
              shellFeature.activate('scan');section.open=true;
              const shown=await shellFeature.refreshDebugLog();
              section.open=false;const closed=await shellFeature.refreshDebugLog();
              shellFeature._request=original;
              return {hidden,shown,closed,calls};
            })()
            """
        )
    assert result == {"hidden": False, "shown": True, "closed": False, "calls": ["/api/debug-log"]}


def test_shadow_rolloff_is_always_true_or_false_in_the_shared_edit():
    with running_browser() as page:
        result = page.evaluate(
            """
            (()=>{
              savedEditState.restoreDocument({curves:state.curves,matrix:state.matrix});
              const unset=savedEditState.snapshot().shadow_rolloff;
              savedEditState.restoreDocument({curves:state.curves,matrix:state.matrix,shadow_rolloff:true});
              const on=savedEditState.snapshot().shadow_rolloff;
              return {unset,on};
            })()
            """
        )
    assert result == {"unset": False, "on": True}
