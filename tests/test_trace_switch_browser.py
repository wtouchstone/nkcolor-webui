"""The Preferences trace switch drives the server trace (user request, 2026-11-10)."""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

import pytest

from browser_harness import CHROME, BrowserTestHandler, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


class TraceHandler(BrowserTestHandler):
    """The browser test server with a trace that can be switched."""

    trace = {"on": False, "path": "", "level": "", "ends_at": None, "full_available": False}
    switches: list = []
    client_events: list = []

    def do_GET(self):
        if urlparse(self.path).path == "/api/trace":
            return self._json(type(self).trace)
        return super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/trace/switch", "/api/trace"):
            return super().do_POST()
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        if path == "/api/trace":
            type(self).client_events.extend(body.get("events", []))
            return self._json({"ok": True})
        type(self).switches.append(body)
        if body.get("on"):
            type(self).trace = {
                "on": True, "path": "C:/logs/nkcolor-trace-20261110-120000.log", "level": "light",
                "ends_at": time.time() + 1800, "full_available": False,
            }
        else:
            type(self).trace = {"on": False, "path": "", "level": "", "ends_at": None, "full_available": False}
        return self._json(type(self).trace)


@pytest.fixture(scope="module")
def browser():
    with running_browser(handler=TraceHandler) as page:
        yield page


def test_the_preferences_switch_turns_the_trace_on_and_off(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const settle=async test=>{for(let i=0;i<100&&!test();i++)await new Promise(r=>setTimeout(r,20))};
          const input=$('traceSwitch'), status=$('traceStatus');
          const out={section:input.closest('section').querySelector('h2').textContent,
            label:input.closest('label').textContent, startChecked:input.checked,
            startStatus:status.textContent};
          preferencesFeature.open();
          input.click();
          await settle(()=>NkcolorTrace.state.on===true&&!input.disabled);
          out.onChecked=input.checked;
          out.onStatus=status.textContent;
          out.browserOn=NkcolorTrace.state.on;
          out.level=NkcolorTrace.state.level;
          NkcolorTrace.record('test','after switch on',performance.now(),0);
          NkcolorTrace.flush();
          await new Promise(r=>setTimeout(r,200));
          input.click();
          await settle(()=>NkcolorTrace.state.on===false&&!input.disabled);
          out.offChecked=input.checked;
          out.offStatus=status.textContent;
          out.browserOff=NkcolorTrace.state.on;
          $('preferencesDialog').close();
          return out;
        })()
        """
    )

    assert result["section"] == "Experimental"
    assert result["label"] == "Enable trace logging."
    assert result["startChecked"] is False and result["startStatus"] == ""
    assert result["onChecked"] is True and result["browserOn"] is True and result["level"] == "light"
    assert result["onStatus"].startswith("The trace is on until ") and result["onStatus"].endswith(".")
    assert result["offChecked"] is False and result["offStatus"] == "" and result["browserOff"] is False
    assert TraceHandler.switches == [{"on": True}, {"on": False}]
    names = [event.get("name") for event in TraceHandler.client_events]
    assert "trace on" in names and "after switch on" in names


def test_opening_preferences_shows_a_trace_switched_on_elsewhere(browser):
    TraceHandler.trace = {
        "on": True, "path": "C:/logs/nkcolor-trace.log", "level": "full",
        "ends_at": None, "full_available": True,
    }
    result = browser.evaluate(
        """
        (async()=>{
          const input=$('traceSwitch');
          preferencesFeature.open();
          for(let i=0;i<100&&!input.checked;i++)await new Promise(r=>setTimeout(r,20));
          const out={checked:input.checked, status:$('traceStatus').textContent, level:NkcolorTrace.state.level};
          $('preferencesDialog').close();
          return out;
        })()
        """
    )
    TraceHandler.trace = {"on": False, "path": "", "level": "", "ends_at": None, "full_available": False}

    assert result == {"checked": True, "status": "The trace is on until the server stops.", "level": "full"}
