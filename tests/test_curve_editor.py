import json
from pathlib import Path
import shutil
import subprocess

import pytest


CURVE_EDITOR = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "curve-editor.js"
)
NODE = shutil.which("node")


def run_editor(expression):
    script = f"""
const fs = require('fs');
const vm = require('vm');
const context = {{globalThis: {{}}}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(CURVE_EDITOR))}, 'utf8'), context);
const {{CurveEditor, CURVE_EDITOR_MODES, evaluateCurve, curveFunctionsEqual}} = context.globalThis.NkcolorCurveEditor;

class FakePlot {{
  constructor(mode) {{
    const config = CURVE_EDITOR_MODES[mode];
    this.listeners = new Map();
    this.captured = new Set();
    this.box = {{left: 0, top: 0, width: config.viewWidth, height: config.viewHeight}};
    this.viewBox = {{baseVal: {{width: config.viewWidth, height: config.viewHeight}}}};
  }}
  addEventListener(name, handler) {{
    if (!this.listeners.has(name)) this.listeners.set(name, []);
    this.listeners.get(name).push(handler);
  }}
  removeEventListener(name, handler) {{
    const handlers = this.listeners.get(name) || [];
    this.listeners.set(name, handlers.filter(candidate => candidate !== handler));
  }}
  dispatch(name, event) {{
    if (name === 'lostpointercapture') this.captured.delete(event.pointerId);
    for (const handler of this.listeners.get(name) || []) handler(event);
  }}
  setPointerCapture(id) {{ this.captured.add(id); }}
  hasPointerCapture(id) {{ return this.captured.has(id); }}
  releasePointerCapture(id) {{ this.captured.delete(id); }}
  getBoundingClientRect() {{ return this.box; }}
  listenerCount() {{ return Array.from(this.listeners.values()).reduce((sum, value) => sum + value.length, 0); }}
}}

function target(index = null, axis = null, midpoint = false) {{
  const value = {{dataset: {{}}}};
  if (index !== null) value.dataset.curveIndex = String(index);
  if (axis !== null) value.dataset.curveAxis = axis;
  if (midpoint) value.dataset.curveMidpoint = '1';
  value.closest = selector => selector === '[data-curve-index]' && index !== null ? value : null;
  return value;
}}

function event(mode, x, y, options = {{}}) {{
  const config = CURVE_EDITOR_MODES[mode];
  return {{
    button: options.button === undefined ? 0 : options.button,
    pointerId: options.pointerId === undefined ? 7 : options.pointerId,
    clientX: config.originX + x * config.contentWidth,
    clientY: config.originY + (1 - y) * config.contentHeight,
    target: options.target || target(),
    prevented: false,
    stopped: false,
    preventDefault() {{ this.prevented = true; }},
    stopPropagation() {{ this.stopped = true; }},
  }};
}}

function setup(mode, key = 'red', initial = null, extra = {{}}) {{
  const plot = new FakePlot(mode);
  const points = initial || (key === 'hue' ? [] : [[0, 0], [1, 1]]);
  const counts = {{draw: 0, preview: 0, commit: 0, histogram: 0, probe: 0}};
  const editor = new CurveEditor({{
    mode,
    plot,
    selection: () => ({{key, points}}),
    draw: () => {{ counts.draw += 1; }},
    preview: () => {{ counts.preview += 1; }},
    commit: () => {{ counts.commit += 1; }},
    histogram: () => {{ counts.histogram += 1; }},
    probe: () => {{ counts.probe += 1; }},
    ...extra,
  }});
  return {{plot, points, counts, editor}};
}}

let answer;
try {{ answer = {{ok: true, value: ({expression})}}; }}
catch (error) {{ answer = {{ok: false, name: error.name, message: error.message, stack: error.stack}}; }}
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


@pytest.mark.parametrize(
    ("mode", "key", "expected"),
    [
        ("density", "red", [0.25, 0.75]),
        ("rgb-tone", "master", [0.25, 0.75]),
        ("lch", "lightness", [0.25, 0.75]),
    ],
)
def test_each_mode_uses_its_current_curve_coordinates(mode, key, expected):
    result = run_editor(
        f"""(() => {{
          const {{editor}} = setup({json.dumps(mode)}, {json.dumps(key)});
          return editor.position(event({json.dumps(mode)}, .25, .75), false);
        }})()"""
    )

    assert result == {"ok": True, "value": expected}


@pytest.mark.parametrize(
    ("mode", "key", "initial_y"),
    [
        ("density", "red", 0.5),
        ("rgb-tone", "master", 0.5),
        ("lch", "lightness", 0.5),
    ],
)
def test_each_mode_adds_a_point_on_pointer_down(mode, key, initial_y):
    result = run_editor(
        f"""(() => {{
          const state = setup({json.dumps(mode)}, {json.dumps(key)});
          const down = event({json.dumps(mode)}, .5, {initial_y});
          state.plot.dispatch('pointerdown', down);
          return {{
            points: state.points,
            counts: state.counts,
            captured: state.plot.hasPointerCapture(7),
            drag: !!state.editor.drag,
            prevented: down.prevented,
            stopped: down.stopped,
          }};
        }})()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "points": [[0, 0], [0.5, initial_y], [1, 1]],
            "counts": {"draw": 1, "preview": 1, "commit": 0, "histogram": 1, "probe": 1},
            "captured": True,
            "drag": True,
            "prevented": True,
            "stopped": True,
        },
    }


@pytest.mark.parametrize("mode", ["density", "rgb-tone", "lch"])
def test_straight_added_points_are_exact_no_ops_in_every_mode(mode):
    result = run_editor(
        f"""(() => {{
          const state = setup({json.dumps(mode)}, 'lightness');
          const before = Array.from({{length: 4097}}, (_, index) => evaluateCurve(state.points, index / 4096));
          state.editor.addAtLargestGap();
          const after = Array.from({{length: 4097}}, (_, index) => evaluateCurve(state.points, index / 4096));
          return {{
            points: state.points,
            exact: before.every((value, index) => Object.is(value, after[index])),
            functionEqual: curveFunctionsEqual([[0, 0], [1, 1]], state.points),
            counts: state.counts,
          }};
        }})()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "points": [[0, 0], [0.5, 0.5], [1, 1]],
            "exact": True,
            "functionEqual": True,
            "counts": {"draw": 1, "preview": 1, "commit": 1, "histogram": 1, "probe": 1},
        },
    }


@pytest.mark.parametrize(
    ("mode", "key"),
    [
        ("density", "red"),
        ("rgb-tone", "master"),
        ("lch", "lightness"),
    ],
)
def test_curve_points_follow_the_pointer_without_snapping(mode, key):
    result = run_editor(
        f"""(() => {{
          const state = setup({json.dumps(mode)}, {json.dumps(key)}, [[0, 0], [.5, .5], [1, 1]]);
          state.plot.dispatch('pointerdown', event({json.dumps(mode)}, .5, .5, {{target: target(1)}}));
          state.plot.dispatch('pointermove', event({json.dumps(mode)}, .5, .505));
          state.plot.dispatch('pointerup', event({json.dumps(mode)}, .5, .505));
          return state.points[1];
        }})()"""
    )

    assert result["ok"] is True
    assert result["value"] == pytest.approx([0.5, 0.505])


@pytest.mark.parametrize("mode", ["density", "rgb-tone", "lch"])
def test_outward_drag_deletes_an_interior_point_and_commits_once(mode):
    result = run_editor(
        f"""(() => {{
          const state = setup({json.dumps(mode)}, 'lightness', [[0, 0], [.5, .5], [1, 1]]);
          state.plot.dispatch('pointerdown', event({json.dumps(mode)}, .5, .5, {{target: target(1)}}));
          state.plot.dispatch('pointermove', event({json.dumps(mode)}, 1.2, .5));
          state.plot.dispatch('pointerup', event({json.dumps(mode)}, 1.2, .5));
          return {{points: state.points, counts: state.counts, drag: state.editor.drag}};
        }})()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "points": [[0, 0], [1, 1]],
            "counts": {"draw": 1, "preview": 1, "commit": 1, "histogram": 1, "probe": 1},
            "drag": None,
        },
    }


@pytest.mark.parametrize("mode", ["density", "rgb-tone", "lch"])
def test_endpoint_axis_controls_change_only_the_selected_axis(mode):
    result = run_editor(
        f"""(() => {{
          const xState = setup({json.dumps(mode)}, 'lightness');
          xState.plot.dispatch('pointerdown', event({json.dumps(mode)}, 0, 0, {{target: target(0, 'x')}}));
          xState.plot.dispatch('pointermove', event({json.dumps(mode)}, .2, .8));
          xState.plot.dispatch('pointerup', event({json.dumps(mode)}, .2, .8));
          const yState = setup({json.dumps(mode)}, 'lightness');
          yState.plot.dispatch('pointerdown', event({json.dumps(mode)}, 0, 0, {{target: target(0, 'y')}}));
          yState.plot.dispatch('pointermove', event({json.dumps(mode)}, .2, .3));
          yState.plot.dispatch('pointerup', event({json.dumps(mode)}, .2, .3));
          return {{xPoint: xState.points[0], yPoint: yState.points[0]}};
        }})()"""
    )

    assert result["ok"] is True
    assert result["value"]["xPoint"] == pytest.approx([0.2, 0])
    assert result["value"]["yPoint"] == pytest.approx([0, 0.3])


def test_lch_hue_adds_a_nikon_point_anywhere_on_the_ring():
    # NikonScan4.ds 0x1010b570: v = R y / 3 with y from -1 (bottom) to +1
    # (top); a new point gets w = min(|v| / 2, 0.5), then w = |y| / 2 while
    # it is dragged (docs/research/32-nikon-hue-editor.md).
    result = run_editor(
        """(() => {
          const state = setup('lch', 'hue');
          state.plot.dispatch('pointerdown', event('lch', .02, .75));
          const added = state.points.map(point => point.slice());
          state.plot.dispatch('pointermove', event('lch', .02, 1));
          state.plot.dispatch('pointerup', event('lch', .02, 1));
          return {added, dragged: state.points, active: state.editor.activeIndex, commits: state.counts.commit};
        })()"""
    )

    assert result["ok"] is True
    value = result["value"]
    assert value["added"][0] == pytest.approx([0.02, 1 / 6, 1 / 12])
    assert value["dragged"][0] == pytest.approx([0.02, 1 / 3, 0.5])
    assert value["active"] == 0
    assert value["commits"] == 1


def test_lch_hue_drag_keeps_width_and_follows_the_range():
    result = run_editor(
        """(() => {
          const one = setup('lch', 'hue', [[.3, 0, .1], [.6, .1, .2]]);
          one.plot.dispatch('pointerdown', event('lch', .6, .65, {target: target(1)}));
          one.plot.dispatch('pointermove', event('lch', .62, .5));
          one.plot.dispatch('pointerup', event('lch', .62, .5));
          const two = setup('lch', 'hue', [[.5, 0, .1]], {hueRange: () => 2});
          two.plot.dispatch('pointerdown', event('lch', .5, .5, {target: target(0)}));
          two.plot.dispatch('pointermove', event('lch', .5, 1));
          two.plot.dispatch('pointerup', event('lch', .5, 1));
          return {one: one.points, two: two.points};
        })()"""
    )

    assert result["ok"] is True
    assert result["value"]["one"][1] == pytest.approx([0.62, 0.0, 0.2])
    assert result["value"]["two"][0] == pytest.approx([0.5, 2 / 3, 0.1])


def test_lch_hue_point_is_deleted_only_beyond_20_pixels_outside():
    result = run_editor(
        """(() => {
          const near = setup('lch', 'hue', [[.5, .1, .1]]);
          near.plot.dispatch('pointerdown', event('lch', .5, .65, {target: target(0)}));
          near.plot.dispatch('pointermove', event('lch', .5, 1.05));
          near.plot.dispatch('pointerup', event('lch', .5, 1.05));
          const far = setup('lch', 'hue', [[.5, .1, .1]]);
          far.plot.dispatch('pointerdown', event('lch', .5, .65, {target: target(0)}));
          far.plot.dispatch('pointermove', event('lch', .5, 1.2));
          far.plot.dispatch('pointerup', event('lch', .5, 1.2));
          return {near: near.points, far: far.points, farActive: far.editor.activeIndex};
        })()"""
    )

    assert result["ok"] is True
    assert result["value"]["near"] == [pytest.approx([0.5, 1 / 3, 0.1])]
    assert result["value"]["far"] == []
    assert result["value"]["farActive"] is None


@pytest.mark.parametrize("end_event", ["pointerup", "pointercancel", "lostpointercapture"])
def test_pointer_end_paths_release_the_drag_and_commit(end_event):
    result = run_editor(
        f"""(() => {{
          const state = setup('rgb-tone', 'master', [[0, 0], [.5, .5], [1, 1]]);
          state.plot.dispatch('pointerdown', event('rgb-tone', .5, .5, {{target: target(1)}}));
          state.plot.dispatch('pointermove', event('rgb-tone', .6, .7));
          state.plot.dispatch({json.dumps(end_event)}, event('rgb-tone', .6, .7));
          return {{drag: state.editor.drag, captured: state.plot.hasPointerCapture(7), commits: state.counts.commit}};
        }})()"""
    )

    assert result == {"ok": True, "value": {"drag": None, "captured": False, "commits": 1}}


def test_selected_histogram_and_probe_hooks_receive_the_current_channel():
    result = run_editor(
        """(() => {
          const keys = [];
          const state = setup('density', 'green', null, {
            histogram: selection => keys.push(`histogram:${selection.key}`),
            probe: selection => keys.push(`probe:${selection.key}`),
          });
          state.editor.addAtLargestGap();
          return keys;
        })()"""
    )

    assert result == {"ok": True, "value": ["histogram:green", "probe:green"]}


def test_representative_drag_has_six_listeners_and_one_render_per_move():
    result = run_editor(
        """(() => {
          const state = setup('rgb-tone', 'master', [[0, 0], [.5, .5], [1, 1]]);
          const listeners = state.plot.listenerCount();
          state.plot.dispatch('pointerdown', event('rgb-tone', .5, .5, {target: target(1)}));
          for (let step = 1; step <= 20; step += 1) {
            state.plot.dispatch('pointermove', event('rgb-tone', .5 + step / 1000, .5 + step / 500));
          }
          state.plot.dispatch('pointerup', event('rgb-tone', .52, .54));
          return {
            listeners,
            renders: state.counts.draw,
            previews: state.counts.preview,
            commits: state.counts.commit,
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {"listeners": 6, "renders": 20, "previews": 20, "commits": 1},
    }


def test_destroy_removes_all_handlers_and_ends_an_active_drag():
    result = run_editor(
        """(() => {
          const state = setup('density', 'red', [[0, 0], [.5, .5], [1, 1]]);
          state.plot.dispatch('pointerdown', event('density', .5, .5, {target: target(1)}));
          state.editor.destroy();
          state.editor.destroy();
          return {
            listeners: state.plot.listenerCount(),
            drag: state.editor.drag,
            captured: state.plot.hasPointerCapture(7),
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {"listeners": 0, "drag": None, "captured": False},
    }


@pytest.mark.parametrize("mode", ["unknown", "tone", "rgb"])
def test_unknown_modes_are_rejected(mode):
    result = run_editor(
        f"new CurveEditor({{mode: {json.dumps(mode)}, plot: new FakePlot('density'), selection: () => ({{points: []}}), draw: () => {{}}}})"
    )

    assert result["ok"] is False
    assert result["name"] == "RangeError"


def test_special_handle_drag_changes_its_own_value_and_adds_no_point():
    # Nikon's grey triangle runs inside the shared curve editor
    # (NikonScan4.ds 0x10110bd0): a drag adds no curve point.
    result = run_editor(
        """(() => {
          const moves = [];
          let finished = 0;
          const {plot, points, counts} = setup('rgb-tone', 'master', null, {
            special: (event) => event.target.dataset.curveMidpoint === undefined ? null : {
              handle: {move: pointer => { moves.push(pointer[0]); }, finish: () => { finished += 1; }},
            },
          });
          plot.dispatch('pointerdown', event('rgb-tone', .5, -.05, {target: target(null, null, true)}));
          plot.dispatch('pointermove', event('rgb-tone', .3, -.05));
          plot.dispatch('pointerup', event('rgb-tone', .3, -.05));
          return {points, moves, finished, counts, captured: plot.captured.size};
        })()"""
    )

    assert result["ok"] is True
    value = result["value"]
    assert value["points"] == [[0, 0], [1, 1]]
    assert value["moves"] == [pytest.approx(0.3)]
    assert value["finished"] == 1
    assert value["counts"]["commit"] == 0
    assert value["counts"]["draw"] == 1
    assert value["captured"] == 0


def test_special_point_selection_keeps_its_existing_behaviour():
    result = run_editor(
        """(() => {
          const {plot, points, counts} = setup('rgb-tone', 'master', [[0, 0], [0.5, 0.5], [1, 1]], {
            special: () => ({index: 1, axis: 'x'}),
          });
          plot.dispatch('pointerdown', event('rgb-tone', .5, .5));
          plot.dispatch('pointermove', event('rgb-tone', .6, .9));
          plot.dispatch('pointerup', event('rgb-tone', .6, .9));
          return {points, commits: counts.commit};
        })()"""
    )

    assert result["ok"] is True
    assert result["value"]["points"][1] == [pytest.approx(0.6), 0.5]
    assert result["value"]["commits"] == 1
