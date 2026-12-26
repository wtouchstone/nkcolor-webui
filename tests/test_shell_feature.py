"""Real-browser checks for the page shell controller."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


SHELL_FEATURE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "shell.js"
)

GLYPHS = SHELL_FEATURE.parents[1] / "glyphs.js"

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    source = SHELL_FEATURE.read_text()
    with running_blank_browser(profile_prefix="nkcolor-shell-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(GLYPHS.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(source)})")
        page.evaluate(
            """
            (() => {
              globalThis.flushShellEvents = async () => {
                await Promise.resolve();
                await Promise.resolve();
                await new Promise(resolve => requestAnimationFrame(() => resolve()));
                await Promise.resolve();
              };
              globalThis.makeShell = (options = {}) => {
                document.body.replaceChildren();
                document.body.className = '';
                document.documentElement.style.removeProperty('--edit-rail-width');
                const make = (tag, id = '') => {
                  const element = document.createElement(tag);
                  if (id) element.id = id;
                  return element;
                };
                const nav = make('nav');
                const names = options.order || ['scan', 'precalibration', 'edit', 'export'];
                const labels = {scan: 'Scan', precalibration: 'Pre-calibration', edit: 'Edit', export: 'Export'};
                const tabs = names.map(name => {
                  const button = make('button');
                  button.className = 'tab';
                  button.dataset.tab = name;
                  button.textContent = labels[name];
                  nav.append(button);
                  return button;
                });
                const mainLayout = make('main', 'mainLayout');
                const panels = {};
                for (const name of ['scan', 'precalibration', 'edit', 'export']) {
                  const panel = make('aside', `${name}Panel`);
                  panel.style.cssText = 'width:160px;height:40px;overflow:auto';
                  const field = make('input', `${name}Field`);
                  const filler = make('div');
                  filler.style.height = '200px';
                  panel.append(field, filler);
                  mainLayout.append(panel);
                  panels[name] = panel;
                }
                const editRail = make('section', 'editRail');
                editRail.style.cssText = 'width:240px;height:40px;overflow:auto';
                const railChild = make('div');
                railChild.dataset.identity = 'rail-child';
                railChild.style.height = '200px';
                editRail.append(railChild);
                const editRailResize = make('div', 'editRailResize');
                const fullscreenViewer = make('button', 'fullscreenViewer');
                const followSession = make('button', 'followSession');
                const workActivityText = make('span');
                const workActivityDot = make('span');
                const progressTrack = make('span');
                const workProgressBar = make('span');
                progressTrack.append(workProgressBar);
                const workTaskList = make('div');
                const debugLogSection = make('details');
                const debugLog = make('pre');
                const copyDebugLog = make('button');
                const downloadDebugLog = make('button');
                const clearDebugLog = make('button');
                debugLogSection.append(debugLog, copyDebugLog, downloadDebugLog, clearDebugLog);
                const preview = make('img');
                document.body.append(
                  nav, mainLayout, editRail, editRailResize, fullscreenViewer, followSession,
                  workActivityText, workActivityDot, progressTrack, workTaskList,
                  debugLogSection, preview,
                );
                const state = {
                  workspace: [], events: [], layout: 0, center: 0, cleanup: 0,
                  flush: 0, downloads: 0, interval: null, clearedIntervals: 0,
                };
                const workspaces = {};
                for (const name of ['scan', 'precalibration', 'edit', 'export']) {
                  workspaces[name] = {
                    setActive: active => state.workspace.push([name, active]),
                  };
                }
                const values = new Map(Object.entries(options.storage || {}));
                const storage = {
                  getItem: key => values.has(key) ? values.get(key) : null,
                  setItem: (key, value) => values.set(key, value),
                  values,
                };
                const elements = {
                  body: document.body, root: document.documentElement, mainLayout, tabs, panels,
                  editRail, editRailResize, fullscreenViewer, followSession,
                  workActivityText, workActivityDot, workProgressBar, workTaskList,
                  debugLogSection, debugLog, copyDebugLog, downloadDebugLog, clearDebugLog,
                  preview,
                };
                return {elements, workspaces, state, storage, railChild};
              };
            })()
            """
        )
        yield page


def test_tab_order_is_locked_to_the_chronological_workflow(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ShellFeature, TAB_ORDER} = NkcolorShellFeature;
          const made = makeShell({order: ['edit', 'scan', 'precalibration', 'export']});
          let error = '';
          try {
            new ShellFeature({
              elements: made.elements,
              workspaces: made.workspaces,
              localStorage: made.storage,
            });
          } catch (caught) { error = caught.message; }
          return {order: [...TAB_ORDER], error};
        })()
        """
    )

    assert result == {
        "order": ["scan", "precalibration", "edit", "export"],
        "error": "Shell tabs must be ordered Scan, Pre-calibration, Edit, Export.",
    }


def test_tabs_preserve_nodes_scroll_and_focus_and_support_arrow_keys(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ShellFeature} = NkcolorShellFeature;
          const made = makeShell();
          const feature = new ShellFeature({
            elements: made.elements,
            workspaces: made.workspaces,
            localStorage: made.storage,
            notify: (type, detail) => made.state.events.push([type, detail.name]),
          }).bind();
          const scanPanel = made.elements.panels.scan;
          const scanField = scanPanel.querySelector('input');
          const editNode = made.elements.panels.edit.firstElementChild;
          scanPanel.scrollTop = 57;
          made.elements.editRail.scrollTop = 43;
          scanField.focus();
          await feature.activate('scan');
          const sameTab = {
            focus: document.activeElement.id,
            railScroll: made.elements.editRail.scrollTop,
          };
          made.elements.tabs[0].focus();
          made.elements.tabs[0].dispatchEvent(new KeyboardEvent('keydown', {
            key: 'ArrowRight', bubbles: true, cancelable: true,
          }));
          await flushShellEvents();
          const afterKey = {
            active: feature.activeTab,
            focus: document.activeElement.dataset.tab,
            activeTabs: made.elements.tabs.filter(tab => tab.classList.contains('active')).map(tab => tab.dataset.tab),
            selected: made.elements.tabs.map(tab => tab.getAttribute('aria-selected')),
            activePanels: Object.entries(made.elements.panels).filter(([, panel]) => panel.classList.contains('active')).map(([name]) => name),
            modes: [...made.elements.mainLayout.classList],
            editNodeSame: editNode === made.elements.panels.edit.firstElementChild,
            railNodeSame: made.railChild === made.elements.editRail.firstElementChild,
            railScroll: made.elements.editRail.scrollTop,
          };
          feature.dispose();
          return {sameTab, afterKey};
        })()
        """
    )

    assert result["sameTab"] == {"focus": "scanField", "railScroll": 43}
    assert result["afterKey"] == {
        "active": "precalibration",
        "focus": "precalibration",
        "activeTabs": ["precalibration"],
        "selected": ["false", "true", "false", "false"],
        "activePanels": ["precalibration"],
        "modes": ["precalibration-mode"],
        "editNodeSame": True,
        "railNodeSame": True,
        "railScroll": 43,
    }


def test_a_late_tab_completion_cannot_replace_the_newer_tab(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ShellFeature} = NkcolorShellFeature;
          const made = makeShell();
          const finish = {};
          for (const name of ['scan', 'edit']) {
            made.workspaces[name].activate = () => new Promise(resolve => { finish[name] = resolve; });
          }
          const feature = new ShellFeature({
            elements: made.elements,
            workspaces: made.workspaces,
            localStorage: made.storage,
            notify: (type, detail) => made.state.events.push([type, detail.name]),
          }).bind();
          const oldActivation = feature.activate('scan');
          const newActivation = feature.activate('edit');
          finish.edit();
          const fresh = await newActivation;
          finish.scan();
          const stale = await oldActivation;
          const answer = {
            active: feature.activeTab,
            activeTab: made.elements.tabs.find(tab => tab.classList.contains('active')).dataset.tab,
            fresh: fresh.stale,
            stale: stale.stale,
            completed: made.state.events.filter(([type]) => type === 'activated'),
          };
          feature.dispose();
          return answer;
        })()
        """
    )

    assert result == {
        "active": "edit",
        "activeTab": "edit",
        "fresh": False,
        "stale": True,
        "completed": [["activated", "edit"]],
    }


def test_rail_pointer_and_keyboard_resize_are_clamped_saved_and_disposable(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ShellFeature, RAIL_STORAGE_KEY} = NkcolorShellFeature;
          const made = makeShell({storage: {'nkcolor-edit-rail-width': '225'}});
          const feature = new ShellFeature({
            elements: made.elements,
            workspaces: made.workspaces,
            localStorage: made.storage,
            layout: {relayout: () => made.state.layout++, center: () => made.state.center++},
          }).bind();
          const resize = made.elements.editRailResize;
          const loaded = document.documentElement.style.getPropertyValue('--edit-rail-width');
          resize.dispatchEvent(new PointerEvent('pointerdown', {button: 0, pointerId: 7, clientX: 100, bubbles: true}));
          resize.dispatchEvent(new PointerEvent('pointermove', {pointerId: 7, clientX: 600, bubbles: true}));
          resize.dispatchEvent(new PointerEvent('pointerup', {pointerId: 7, clientX: 600, bubbles: true}));
          const pointer = {
            width: document.documentElement.style.getPropertyValue('--edit-rail-width'),
            saved: made.storage.values.get(RAIL_STORAGE_KEY),
            active: resize.classList.contains('active'),
            aria: resize.getAttribute('aria-valuenow'),
          };
          resize.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowLeft', bubbles: true, cancelable: true}));
          const keyboard = {
            width: document.documentElement.style.getPropertyValue('--edit-rail-width'),
            saved: made.storage.values.get(RAIL_STORAGE_KEY),
            role: resize.getAttribute('role'),
            orientation: resize.getAttribute('aria-orientation'),
          };
          feature.dispose();
          resize.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true, cancelable: true}));
          return {
            loaded, pointer, keyboard,
            afterDispose: document.documentElement.style.getPropertyValue('--edit-rail-width'),
            layoutCalls: made.state.layout,
          };
        })()
        """
    )

    assert result["loaded"] == "225px"
    assert result["pointer"] == {"width": "420px", "saved": "420", "active": False, "aria": "420"}
    assert result["keyboard"] == {
        "width": "410px",
        "saved": "410",
        "role": "separator",
        "orientation": "vertical",
    }
    assert result["afterDispose"] == "410px"
    assert result["layoutCalls"] >= 4


def test_resize_viewer_and_follow_state_stay_local(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ShellFeature} = NkcolorShellFeature;
          const made = makeShell();
          let fullscreen = false;
          const feature = new ShellFeature({
            elements: made.elements,
            workspaces: made.workspaces,
            localStorage: made.storage,
            initialFollowing: false,
            layout: {relayout: () => made.state.layout++, center: () => made.state.center++},
            fullscreen: {
              enter: async () => { fullscreen = true; },
              exit: async () => { fullscreen = false; },
              isActive: () => fullscreen,
            },
          }).bind();
          await flushShellEvents();
          made.state.layout = 0;
          made.state.center = 0;
          window.dispatchEvent(new Event('resize'));
          window.dispatchEvent(new Event('resize'));
          window.dispatchEvent(new Event('resize'));
          // A new render's image load: the edit render path
          made.elements.preview.dispatchEvent(new Event('load'));
          await flushShellEvents();
          const resize = {layout: made.state.layout, center: made.state.center};
          made.elements.followSession.click();
          made.elements.fullscreenViewer.click();
          await flushShellEvents();
          const active = {
            following: feature.following,
            followText: made.elements.followSession.textContent,
            viewerOnly: feature.viewerOnly,
            body: document.body.classList.contains('viewer-only'),
            pressed: made.elements.fullscreenViewer.getAttribute('aria-pressed'),
            fullscreen,
          };
          fullscreen = false;
          document.dispatchEvent(new Event('fullscreenchange'));
          await flushShellEvents();
          const exited = {
            viewerOnly: feature.viewerOnly,
            body: document.body.classList.contains('viewer-only'),
            pressed: made.elements.fullscreenViewer.getAttribute('aria-pressed'),
          };
          feature.dispose();
          return {resize, active, exited};
        })()
        """
    )

    # A resize lays out once and never centres: the view stays where the
    # user left it (user rule, 2026-11-03)
    assert result["resize"] == {"layout": 1, "center": 0}
    assert result["active"] == {
        "following": True,
        "followText": "Following",
        "viewerOnly": True,
        "body": True,
        "pressed": "true",
        "fullscreen": True,
    }
    assert result["exited"] == {"viewerOnly": False, "body": False, "pressed": "false"}


def test_debug_controls_reject_an_old_reply_and_skip_closed_polling(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ShellFeature} = NkcolorShellFeature;
          const made = makeShell();
          const calls = [];
          let finishOld;
          let debugCount = 0;
          Object.defineProperty(navigator, 'clipboard', {
            configurable: true,
            value: {writeText: async text => calls.push(['copy', text])},
          });
          const request = async (path, body) => {
            calls.push([path, body === undefined ? null : body]);
            if (path === '/api/debug-log/clear') return {};
            debugCount++;
            if (debugCount === 1) return new Promise(resolve => { finishOld = resolve; });
            return {server_log_path: '/tmp/fresh.log', lines: ['fresh']};
          };
          let poll;
          const feature = new ShellFeature({
            elements: made.elements,
            workspaces: made.workspaces,
            localStorage: made.storage,
            request,
            serializeEmpty: value => ({empty: value}),
            downloadDebugLog: () => made.state.downloads++,
            setInterval: callback => { poll = callback; return 81; },
            clearInterval: handle => { if (handle === 81) made.state.clearedIntervals++; },
          }).bind();
          await poll();
          const closedCalls = calls.length;
          made.elements.debugLogSection.open = true;
          const old = feature.refreshDebugLog();
          await Promise.resolve();
          made.elements.clearDebugLog.click();
          await flushShellEvents();
          finishOld({server_log_path: '/tmp/old.log', lines: ['old']});
          await old;
          await flushShellEvents();
          made.elements.copyDebugLog.click();
          made.elements.downloadDebugLog.click();
          await flushShellEvents();
          const answer = {
            closedCalls,
            text: made.elements.debugLog.textContent,
            calls,
            downloads: made.state.downloads,
          };
          feature.dispose();
          answer.clearedIntervals = made.state.clearedIntervals;
          return answer;
        })()
        """
    )

    assert result["closedCalls"] == 0
    assert result["text"] == "Server log: /tmp/fresh.log\n\nfresh"
    assert ["/api/debug-log/clear", {"empty": {}}] in result["calls"]
    assert ["copy", "Server log: /tmp/fresh.log\n\nfresh"] in result["calls"]
    assert result["downloads"] == 1
    assert result["clearedIntervals"] == 1


def test_work_display_and_page_cleanup_have_one_owner(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ShellFeature} = NkcolorShellFeature;
          const made = makeShell();
          let poll;
          const feature = new ShellFeature({
            elements: made.elements,
            workspaces: made.workspaces,
            localStorage: made.storage,
            flushSession: () => made.state.flush++,
            cleanup: [() => made.state.cleanup++, () => made.state.cleanup++],
            setInterval: callback => { poll = callback; return 12; },
            clearInterval: () => {},
          }).bind();
          feature.renderWork({
            active: [{name: 'Open frame', progress: .375}],
            queued: [{name: 'Make thumbnail', wait_ms: 42}],
            failed: [],
          });
          const work = {
            text: made.elements.workActivityText.textContent,
            dot: made.elements.workActivityDot.className,
            width: made.elements.workProgressBar.style.width,
            rows: [...made.elements.workTaskList.children].map(row => [...row.children].map(item => item.textContent)),
          };
          window.dispatchEvent(new PageTransitionEvent('pagehide'));
          feature.dispose();
          window.dispatchEvent(new PageTransitionEvent('pagehide'));
          const before = feature.following;
          made.elements.followSession.click();
          made.elements.tabs[2].click();
          return {
            work,
            flush: made.state.flush,
            cleanup: made.state.cleanup,
            followingUnchanged: before === feature.following,
            tabUnchanged: feature.activeTab,
            pollType: typeof poll,
          };
        })()
        """
    )

    assert result == {
        "work": {
            "text": "Open frame",
            "dot": "scanner-activity-dot busy",
            "width": "38%",
            "rows": [
                ["Open frame", "Now · 38%"],
                ["Make thumbnail", "Next · 42 ms"],
            ],
        },
        "flush": 1,
        "cleanup": 2,
        "followingUnchanged": True,
        "tabUnchanged": "scan",
        "pollType": "function",
    }


def test_failed_work_rows_show_newest_first_without_buttons(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ShellFeature} = NkcolorShellFeature;
          const made = makeShell();
          const failure = (id, name) => ({id, name, error: 'decode failed'});
          const failed = [failure('a', 'Update thumbnail a'), failure('b', 'Update thumbnail b')];
          const feature = new ShellFeature({
            elements: made.elements,
            workspaces: made.workspaces,
            localStorage: made.storage,
            setInterval: () => 5,
            clearInterval: () => {},
          }).bind();
          const list = made.elements.workTaskList;
          feature.renderWork({active: [], queued: [], failed});
          const rows = [...list.children].map(row => [...row.children].map(item => item.textContent));
          const buttons = list.querySelectorAll('button').length;
          feature.dispose();
          return {rows, buttons};
        })()
        """
    )

    assert result["rows"] == [
        ["Update thumbnail b", "Failed · decode failed"],
        ["Update thumbnail a", "Failed · decode failed"],
    ]
    assert result["buttons"] == 0


def test_a_long_header_task_name_keeps_its_start_and_end():
    """User report, 2026-11-13: a long thumbnail task name ran out of the
    header. The line keeps the task and the frame number and cuts the middle."""
    from browser_harness import running_browser

    with running_browser() as page:
        page.call("Emulation.setDeviceMetricsOverride",
                  {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False})
        name = "Update thumbnail Olympus XA Vision3 250D Lake Valhalla (006).tiff"
        result = page.evaluate(
            "(() => { shellFeature.renderWork({active:[{name:%r,progress:null}],queued:[],failed:[]});"
            " const e = document.getElementById('workActivityText');"
            " return {text: e.textContent, fits: e.scrollWidth <= e.clientWidth,"
            " list: document.querySelector('#workTaskList .scanner-task span').textContent}; })()" % name
        )
    assert result["fits"]
    assert result["text"].startswith("Update thumbnail")
    assert result["text"].endswith("(006).tiff")
    assert "…" in result["text"]
    assert result["list"] == name


def test_activate_edit_keeps_rail_scroll_set_by_workspace_set_active(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ShellFeature} = NkcolorShellFeature;
          const made = makeShell();
          made.workspaces.edit.setActive = active => {
            if (active) made.elements.editRail.scrollTop = 120;
          };
          const feature = new ShellFeature({
            elements: made.elements,
            workspaces: made.workspaces,
            localStorage: made.storage,
          }).bind();
          made.elements.editRail.scrollTop = 0;
          await feature.activate('edit');
          const railScroll = made.elements.editRail.scrollTop;
          feature.dispose();
          return {railScroll};
        })()
        """
    )

    assert result == {"railScroll": 120}
