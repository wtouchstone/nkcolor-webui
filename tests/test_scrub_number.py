"""Real-browser behavior checks for the shared ScrubNumber primitive."""

from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
SCRUB_NUMBER = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "scrub-number.js"
)


PAGE = b"""<!doctype html><meta charset="utf-8"><body>
<script>
globalThis.scrubDocumentListeners = {};
globalThis.scrubOriginalAdd = document.addEventListener.bind(document);
document.addEventListener = (name, listener, options) => {
  if (['pointermove', 'pointerup', 'pointercancel', 'pointerlockchange'].includes(name)) {
    scrubDocumentListeners[name] = (scrubDocumentListeners[name] || 0) + 1;
  }
  return scrubOriginalAdd(name, listener, options);
};
</script>
<script src="/scrub-number.js"></script>
<script>
document.addEventListener = scrubOriginalAdd;
</script>
</body>"""


class ScrubHandler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        return

    def do_GET(self):
        if self.path == "/":
            body, content_type = PAGE, "text/html; charset=utf-8"
        elif self.path == "/scrub-number.js":
            body = SCRUB_NUMBER.read_bytes()
            content_type = "text/javascript; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def running_scrub_browser():
    server = ThreadingHTTPServer(("127.0.0.1", 0), ScrubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with running_blank_browser(profile_prefix="nkcolor-scrub-test-") as page:
            page.call("Page.enable")
            page.call("Page.bringToFront")
            page.call("Page.navigate", {"url": "http://127.0.0.1:%d/" % server.server_port})
            page.wait_for("globalThis.NkcolorScrubNumber !== undefined", timeout=10)
            yield page
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def browser():
    with running_scrub_browser() as page:
        yield page


def test_pointer_lock_threshold_horizontal_drag_and_single_finish(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const input = document.createElement('input');
          input.type = 'text'; input.value = '10';
          document.body.append(input);
          let locked = null, captures = 0, releases = 0, exits = 0;
          Object.defineProperty(document, 'pointerLockElement', {configurable: true, get: () => locked});
          document.exitPointerLock = () => { exits += 1; locked = null; };
          input.requestPointerLock = () => { locked = input; };
          input.setPointerCapture = () => { captures += 1; };
          input.hasPointerCapture = () => true;
          input.releasePointerCapture = () => { releases += 1; };
          const addInputListener = input.addEventListener.bind(input);
          let elementListeners = 0;
          input.addEventListener = (...args) => { elementListeners += 1; return addInputListener(...args); };
          const calls = {begin: 0, set: [], finish: []};
          const scrub = new ScrubNumber(input, {
            get: () => 10,
            valueAt: (start, movement) => Math.max(0, Math.min(12, start + movement)),
            set: (value, live) => { calls.set.push([value, live]); input.value = value; },
            begin: () => { calls.begin += 1; },
            finish: (moved, cancelled) => calls.finish.push([moved, cancelled]),
          });
          input.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 7, clientX: 100, bubbles: true, cancelable: true}));
          document.dispatchEvent(new PointerEvent('pointermove', {pointerId: 7, clientX: 100, movementX: 1, bubbles: true, cancelable: true}));
          const belowThreshold = calls.set.length;
          document.dispatchEvent(new PointerEvent('pointermove', {pointerId: 7, clientX: 100, movementX: 2, bubbles: true, cancelable: true}));
          document.dispatchEvent(new PointerEvent('pointermove', {pointerId: 7, clientX: 100, movementX: -5, bubbles: true, cancelable: true}));
          document.dispatchEvent(new PointerEvent('pointerup', {pointerId: 7, bubbles: true, cancelable: true}));
          document.dispatchEvent(new PointerEvent('pointerup', {pointerId: 7, bubbles: true, cancelable: true}));
          const answer = {
            calls, belowThreshold, captures, releases, exits,
            active: input.classList.contains('active'),
            globalActive: ScrubNumber.active !== null,
            elementListeners,
            listeners: globalThis.scrubDocumentListeners,
          };
          scrub.destroy(); input.remove();
          delete document.pointerLockElement;
          return answer;
        })()
        """
    )

    assert result == {
        "calls": {
            "begin": 1,
            "set": [[12, True], [8, True]],
            "finish": [[True, False]],
        },
        "belowThreshold": 0,
        "captures": 1,
        "releases": 1,
        "exits": 1,
        "active": False,
        "globalActive": False,
        "elementListeners": 4,
        "listeners": {
            "pointermove": 1,
            "pointerup": 1,
            "pointercancel": 1,
            "pointerlockchange": 1,
        },
    }


def test_click_without_drag_focuses_and_selects_for_typing(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const input = document.createElement('input');
          input.value = '1234'; document.body.append(input);
          input.requestPointerLock = () => {};
          input.setPointerCapture = () => {};
          input.hasPointerCapture = () => false;
          const finishes = [];
          const scrub = new ScrubNumber(input, {
            get: () => Number(input.value), valueAt: (start, movement) => start + movement,
            set: value => { input.value = value; },
            finish: (moved, cancelled) => finishes.push([moved, cancelled]),
          });
          input.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 8, clientX: 20, bubbles: true}));
          document.dispatchEvent(new PointerEvent('pointerup', {pointerId: 8, bubbles: true}));
          const answer = {
            focused: document.activeElement === input,
            selection: [input.selectionStart, input.selectionEnd],
            finishes,
          };
          scrub.destroy(); input.remove();
          return answer;
        })()
        """
    )

    assert result == {
        "focused": True,
        "selection": [0, 4],
        "finishes": [[False, False]],
    }


def test_enter_commits_by_blur_and_escape_restores_the_edit_start(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const input = document.createElement('input');
          input.value = '10'; document.body.append(input);
          let stored = 10, blurs = 0;
          const sets = [];
          input.addEventListener('input', () => { stored = Number(input.value); });
          input.addEventListener('blur', () => { blurs += 1; });
          const scrub = new ScrubNumber(input, {
            get: () => stored,
            valueAt: (start, movement) => start + movement,
            set: (value, live) => { sets.push([value, live]); stored = value; input.value = value; },
          });

          input.focus(); input.value = '17'; input.dispatchEvent(new Event('input', {bubbles: true}));
          input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}));
          const afterEnter = {value: input.value, focused: document.activeElement === input, stored};

          input.focus(); input.value = '23'; input.dispatchEvent(new Event('input', {bubbles: true}));
          input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true, cancelable: true}));
          const afterEscape = {value: input.value, focused: document.activeElement === input, stored};
          const answer = {afterEnter, afterEscape, blurs, sets};
          scrub.destroy(); input.remove();
          return answer;
        })()
        """
    )

    assert result == {
        "afterEnter": {"value": "17", "focused": False, "stored": 17},
        "afterEscape": {"value": "17", "focused": False, "stored": 17},
        "blurs": 2,
        "sets": [[17, False]],
    }


@pytest.mark.parametrize("ending_event", ["pointercancel", "pointerlockchange"])
def test_cancel_and_lost_pointer_lock_finish_once(browser, ending_event):
    result = browser.evaluate(
        """
        (() => {
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const input = document.createElement('input'); input.value = '4'; document.body.append(input);
          let locked = null;
          Object.defineProperty(document, 'pointerLockElement', {configurable: true, get: () => locked});
          document.exitPointerLock = () => { locked = null; document.dispatchEvent(new Event('pointerlockchange')); };
          input.requestPointerLock = () => { locked = input; };
          input.setPointerCapture = () => {};
          input.hasPointerCapture = () => false;
          const finishes = [];
          const scrub = new ScrubNumber(input, {
            get: () => 4, valueAt: (start, movement) => start + movement, set: () => {},
            finish: (moved, cancelled) => finishes.push([moved, cancelled]),
          });
          input.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 9, clientX: 10, bubbles: true}));
          document.dispatchEvent(new PointerEvent('pointermove', {pointerId: 9, clientX: 10, movementX: 3, bubbles: true}));
          if (%s === 'pointercancel') {
            document.dispatchEvent(new PointerEvent('pointercancel', {pointerId: 9, bubbles: true}));
          } else {
            locked = null;
            document.dispatchEvent(new Event('pointerlockchange'));
          }
          document.dispatchEvent(new PointerEvent('pointerup', {pointerId: 9, bubbles: true}));
          const answer = {finishes, active: ScrubNumber.active !== null};
          scrub.destroy(); input.remove(); delete document.pointerLockElement;
          return answer;
        })()
        """ % repr(ending_event)
    )

    assert result == {"finishes": [[True, True]], "active": False}


def test_destroy_cancels_active_work_and_removes_the_element_listener(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const input = document.createElement('input'); input.value = '5'; document.body.append(input);
          input.requestPointerLock = () => {};
          input.setPointerCapture = () => {};
          input.hasPointerCapture = () => false;
          const finishes = [];
          const scrub = new ScrubNumber(input, {
            get: () => 5, valueAt: (start, movement) => start + movement, set: () => {},
            finish: (moved, cancelled) => finishes.push([moved, cancelled]),
          });
          input.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 10, clientX: 0, bubbles: true}));
          document.dispatchEvent(new PointerEvent('pointermove', {pointerId: 10, clientX: 3, bubbles: true}));
          scrub.destroy();
          input.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 11, clientX: 0, bubbles: true}));
          document.dispatchEvent(new PointerEvent('pointerup', {pointerId: 11, bubbles: true}));
          const answer = {finishes, active: ScrubNumber.active !== null, destroyed: scrub.destroyed};
          input.remove();
          return answer;
        })()
        """
    )

    assert result == {
        "finishes": [[True, True]],
        "active": False,
        "destroyed": True,
    }


def test_a_refused_pointer_lock_is_not_an_unhandled_rejection(browser):
    """Crop fuzzing, 2026-12-06: Chrome answers `requestPointerLock` with a
    promise and can refuse the lock. The refusal was not caught."""
    result = browser.evaluate(
        """
        (async () => {
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const input = document.createElement('input');
          input.type = 'text'; input.value = '1';
          document.body.append(input);
          const unhandled = [];
          const listener = event => { unhandled.push(String(event.reason)); event.preventDefault(); };
          addEventListener('unhandledrejection', listener);
          input.requestPointerLock = () => Promise.reject(new Error('lock refused'));
          input.setPointerCapture = () => {}; input.hasPointerCapture = () => false;
          const set = [];
          const scrub = new ScrubNumber(input, {get: () => 1, valueAt: (start, dx) => start + dx, set: value => set.push(value)});
          input.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 3, clientX: 100, bubbles: true, cancelable: true}));
          document.dispatchEvent(new PointerEvent('pointermove', {pointerId: 3, clientX: 110, bubbles: true, cancelable: true}));
          document.dispatchEvent(new PointerEvent('pointerup', {pointerId: 3, bubbles: true, cancelable: true}));
          await new Promise(resolve => setTimeout(resolve, 50));
          removeEventListener('unhandledrejection', listener);
          scrub.destroy(); input.remove();
          return {unhandled, set};
        })()
        """
    )

    assert result == {"unhandled": [], "set": [11]}
