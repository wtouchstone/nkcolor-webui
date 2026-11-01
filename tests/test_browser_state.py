import json
from pathlib import Path
import shutil
import subprocess

import pytest

from browser_harness import CHROME, running_browser


BROWSER_STATE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "browser-state.js"
)
NODE = shutil.which("node")


def run_browser_state(expression):
    script = f"""
const fs = require('fs');
const vm = require('vm');
const context = {{globalThis: {{}}}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(BROWSER_STATE))}, 'utf8'), context);
const {{KeyedList, AppStore}} = context.globalThis.NkcolorBrowserState;

class FakeNode {{
  constructor(name) {{ this.name = name; this.parentNode = null; this.value = null; }}
}}

class FakeContainer {{
  constructor() {{ this.children = []; this.scrollTop = 0; this.scrollLeft = 0; }}
  insertBefore(node, position) {{
    if (node.parentNode) node.parentNode.removeChild(node);
    const index = position === null ? this.children.length : this.children.indexOf(position);
    if (index < 0) throw new Error('position is not a child');
    this.children.splice(index, 0, node);
    node.parentNode = this;
    return node;
  }}
  removeChild(node) {{
    const index = this.children.indexOf(node);
    if (index < 0) throw new Error('node is not a child');
    this.children.splice(index, 1);
    node.parentNode = null;
    return node;
  }}
}}

let answer;
try {{ answer = {{ok: true, value: ({expression})}}; }}
catch (error) {{ answer = {{ok: false, name: error.name, message: error.message}}; }}
process.stdout.write(JSON.stringify(answer));
"""
    completed = subprocess.run(
        [NODE, "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


pytestmark = pytest.mark.skipif(NODE is None, reason="Node is required")


def test_keyed_list_keeps_node_identity_and_handlers_when_items_reorder():
    result = run_browser_state(
        """(() => {
          const container = new FakeContainer();
          let creates = 0;
          const list = new KeyedList(container, {
            key: item => item.id,
            create: item => {
              creates += 1;
              const node = new FakeNode(item.id);
              node.value = item.value;
              node.handler = () => item.id;
              return node;
            },
            update: (node, item) => { node.value = item.value; },
          });
          list.set([{id: 'a', value: 1}, {id: 'b', value: 2}, {id: 'c', value: 3}]);
          const original = Object.fromEntries(container.children.map(node => [node.name, node]));
          list.set([{id: 'c', value: 30}, {id: 'a', value: 10}, {id: 'b', value: 20}]);
          return {
            order: container.children.map(node => node.name),
            same: container.children.every(node => node === original[node.name]),
            handlers: container.children.map(node => node.handler()),
            values: container.children.map(node => node.value),
            creates,
            keys: Array.from(list.keys()),
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "order": ["c", "a", "b"],
            "same": True,
            "handlers": ["c", "a", "b"],
            "values": [30, 10, 20],
            "creates": 3,
            "keys": ["c", "a", "b"],
        },
    }


def test_keyed_list_preserves_all_configured_scroll_positions():
    result = run_browser_state(
        """(() => {
          const outer = {scrollTop: 125, scrollLeft: 9};
          const container = new FakeContainer();
          container.scrollTop = 44;
          container.scrollLeft = 3;
          const list = new KeyedList(container, {
            key: item => item.id,
            scrollContainers: () => [outer, container],
            create: item => {
              outer.scrollTop = 0;
              container.scrollTop = 0;
              return new FakeNode(item.id);
            },
            update: node => {
              outer.scrollTop = 1;
              container.scrollLeft = 0;
              return node;
            },
          });
          list.set([{id: 'a'}, {id: 'b'}]);
          outer.scrollTop = 125;
          outer.scrollLeft = 9;
          container.scrollTop = 44;
          container.scrollLeft = 3;
          list.set([{id: 'b'}, {id: 'a'}, {id: 'c'}]);
          return {
            outer: [outer.scrollTop, outer.scrollLeft],
            container: [container.scrollTop, container.scrollLeft],
          };
        })()"""
    )

    assert result == {"ok": True, "value": {"outer": [125, 9], "container": [44, 3]}}


@pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
def test_keyed_list_preserves_real_browser_identity_focus_and_scroll():
    source = BROWSER_STATE.read_text()
    with running_browser() as browser:
        result = browser.evaluate(
            f"""(() => {{
              {source}
              const outer = document.createElement('div');
              outer.style.cssText = 'height:100px;width:100px;overflow:auto';
              const container = document.createElement('div');
              outer.append(container);
              document.body.append(outer);
              const list = new globalThis.NkcolorBrowserState.KeyedList(container, {{
                key: item => item.id,
                scrollContainers: outer,
                create: item => {{
                  const node = document.createElement('button');
                  node.style.cssText = 'display:block;height:40px;width:160px';
                  node.textContent = item.id;
                  return node;
                }},
                update: (node, item) => {{ node.textContent = item.id; }},
              }});
              const initial = Array.from({{length: 30}}, (_, index) => ({{id: `frame-${{index}}`}}));
              list.set(initial);
              const focused = list.node('frame-10');
              focused.focus();
              outer.scrollTop = 300;
              outer.scrollLeft = 20;
              const reordered = [initial[29], ...initial.slice(0, 29)];
              list.set(reordered);
              const answer = {{
                same: list.node('frame-10') === focused,
                focused: document.activeElement === focused,
                top: outer.scrollTop,
                left: outer.scrollLeft,
                first: container.firstElementChild.textContent,
              }};
              outer.remove();
              return answer;
            }})()"""
        )

    assert result == {
        "same": True,
        "focused": True,
        "top": 300,
        "left": 20,
        "first": "frame-29",
    }


def test_keyed_list_disposes_removed_and_replaced_nodes_once():
    result = run_browser_state(
        """(() => {
          const container = new FakeContainer();
          const disposed = [];
          const list = new KeyedList(container, {
            key: item => item.id,
            create: item => new FakeNode(`${item.id}:${item.revision}`),
            update: (node, item, previous) => item.revision === previous.revision
              ? node : new FakeNode(`${item.id}:${item.revision}`),
            dispose: (node, item, key) => disposed.push([node.name, item.revision, key]),
          });
          list.set([{id: 'a', revision: 1}, {id: 'b', revision: 1}]);
          const oldA = list.node('a');
          list.set([{id: 'a', revision: 2}, {id: 'c', revision: 1}]);
          return {
            order: container.children.map(node => node.name),
            replaced: list.node('a') !== oldA,
            disposed,
            size: list.size,
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "order": ["a:2", "c:1"],
            "replaced": True,
            "disposed": [["a:1", 1, "a"], ["b:1", 1, "b"]],
            "size": 2,
        },
    }


@pytest.mark.parametrize(
    ("items", "message"),
    [
        ("[{id: 'a'}, {id: 'a'}]", "Duplicate KeyedList key: a"),
        ("[{id: null}]", "KeyedList keys must not be null"),
    ],
)
def test_keyed_list_rejects_invalid_keys_before_it_changes_the_list(items, message):
    result = run_browser_state(
        f"""(() => {{
          const container = new FakeContainer();
          const list = new KeyedList(container, {{key: item => item.id, create: item => new FakeNode(item.id)}});
          list.set([{{id: 'kept'}}]);
          try {{ list.set({items}); }} catch (error) {{
            return {{message: error.message, order: container.children.map(node => node.name), keys: Array.from(list.keys())}};
          }}
        }})()"""
    )

    assert result == {
        "ok": True,
        "value": {"message": message, "order": ["kept"], "keys": ["kept"]},
    }


def test_app_store_notifies_only_the_changed_named_section():
    result = run_browser_state(
        """(() => {
          const store = new AppStore({scan: {frames: []}, editor: {active: null}, export: {items: []}});
          const calls = {scan: 0, editor: 0, export: 0};
          for (const name of Object.keys(calls)) store.subscribe(name, () => { calls[name] += 1; });
          store.set('scan', {frames: [{id: 1}]});
          store.set('scan', {frames: [{id: 1}]});
          return {calls, versions: Object.fromEntries(Array.from(store.names(), name => [name, store.version(name)]))};
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "calls": {"scan": 1, "editor": 0, "export": 0},
            "versions": {"scan": 1, "editor": 0, "export": 0},
        },
    }


def test_app_store_snapshots_are_immutable_and_detached_from_input():
    result = run_browser_state(
        """(() => {
          const initial = {frames: [{id: 1}]};
          const store = new AppStore({scan: initial, editor: {active: null}});
          initial.frames[0].id = 99;
          initial.frames.push({id: 2});
          const section = store.get('scan');
          const mutationRejected = !Reflect.set(section.frames[0], 'id', 7);
          const snapshot = store.snapshot();
          return {
            section,
            frozen: Object.isFrozen(section) && Object.isFrozen(section.frames) && Object.isFrozen(section.frames[0]),
            mutationRejected,
            snapshotFrozen: Object.isFrozen(snapshot),
            sameSection: snapshot.scan === section,
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "section": {"frames": [{"id": 1}]},
            "frozen": True,
            "mutationRejected": True,
            "snapshotFrozen": True,
            "sameSection": True,
        },
    }


def test_app_store_update_immediate_subscription_and_unsubscribe():
    result = run_browser_state(
        """(() => {
          const store = new AppStore({editor: {active: null}});
          const calls = [];
          const unsubscribe = store.subscribe('editor', (next, previous, details) => {
            calls.push({next, previous, details});
          }, {immediate: true});
          store.update('editor', previous => ({...previous, active: 'frame-1'}));
          unsubscribe();
          unsubscribe();
          store.set('editor', {active: 'frame-2'});
          return {calls, current: store.get('editor'), version: store.version('editor')};
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "calls": [
                {
                    "next": {"active": None},
                    "details": {"section": "editor", "version": 0},
                },
                {
                    "next": {"active": "frame-1"},
                    "previous": {"active": None},
                    "details": {"section": "editor", "version": 1},
                },
            ],
            "current": {"active": "frame-2"},
            "version": 2,
        },
    }


@pytest.mark.parametrize(
    "expression",
    [
        "new AppStore({scan: {}}).get('editor')",
        "new AppStore({scan: {}}).set('editor', {})",
        "new AppStore({scan: {}}).subscribe('', () => {})",
        "new AppStore({scan: new Map()})",
    ],
)
def test_app_store_rejects_unknown_sections_and_non_plain_state(expression):
    result = run_browser_state(expression)

    assert result["ok"] is False
    assert result["name"] in {"RangeError", "TypeError"}
