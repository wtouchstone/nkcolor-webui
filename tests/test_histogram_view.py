import json
from pathlib import Path
import shutil
import subprocess

import pytest

from browser_harness import CHROME, running_blank_browser


HISTOGRAM_VIEW = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "histogram-view.js"
)
NODE = shutil.which("node")


def run_histogram(expression):
    script = f"""
const fs = require('fs');
const vm = require('vm');
const context = {{globalThis: {{}}}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(HISTOGRAM_VIEW))}, 'utf8'), context);
const histogram = context.globalThis.NkcolorHistogramView;
let answer;
try {{ answer = {{ok: true, value: ({expression})}}; }}
catch (error) {{ answer = {{ok: false, name: error.name, message: error.message}}; }}
process.stdout.write(JSON.stringify(answer));
"""
    completed = subprocess.run(
        [NODE, "-e", script], check=True, capture_output=True, text=True
    )
    return json.loads(completed.stdout)


pytestmark = pytest.mark.skipif(NODE is None, reason="Node is required")


def test_top_histogram_uses_exactly_96_buckets_without_changing_input_counts():
    result = run_histogram(
        """(() => {
          const counts = Array.from({length: 256}, (_, index) => index + 1);
          const before = JSON.stringify(counts);
          const buckets = histogram.bucketCounts(counts, 96);
          const displayed = histogram.displayHistogram(counts, 96);
          return {
            bucketLength: buckets.length,
            displayLength: displayed.length,
            inputUnchanged: before === JSON.stringify(counts),
            inputTotal: counts.reduce((sum, value) => sum + value, 0),
            bucketTotal: buckets.reduce((sum, value) => sum + value, 0),
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "bucketLength": 96,
            "displayLength": 96,
            "inputUnchanged": True,
            "inputTotal": 32896,
            "bucketTotal": 32896,
        },
    }


def test_curve_histogram_keeps_all_256_values_and_uses_light_linear_smoothing():
    result = run_histogram(
        """(() => {
          const impulse = new Array(256).fill(0);
          impulse[100] = 4;
          const smoothed = histogram.smoothHistogram(impulse);
          const normalized = histogram.normalizedCurveHistogram(impulse);
          return {
            length: normalized.length,
            smoothed: smoothed.slice(98, 103),
            normalized: normalized.slice(98, 103),
            input: impulse.slice(98, 103),
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "length": 256,
            "smoothed": [0, 1, 2, 1, 0],
            "normalized": [0, 0.5, 1, 0.5, 0],
            "input": [0, 0, 4, 0, 0],
        },
    }


def test_density_and_curve_paths_keep_current_90_and_92_percent_heights():
    result = run_histogram(
        """(() => ({
          density: histogram.areaPath([0, 1], x => 18 + 268 * x, y => 202 - 184 * y, .9),
          curveArea: histogram.areaPath([0, 1], x => 30 + 260 * x, y => 290 - 260 * y, .92),
          curveLine: histogram.linePath([0, 1]),
        }))()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "density": "M 18 202 L 18 202 L 286 36.400000000000006 L 286 202 Z",
            "curveArea": "M 30 290 L 30 290 L 290 50.79999999999998 L 290 290 Z",
            "curveLine": "M 30 290 L 290 50.79999999999998",
        },
    }


@pytest.mark.parametrize(
    ("channel", "name", "values"),
    [
        ("master", "white", [4, 5, 6]),
        ("red", "red", [1, 2, 3]),
        ("green", "green", [7, 8, 9]),
        ("blue", "blue", [10, 11, 12]),
    ],
)
def test_rgb_curve_selection_uses_white_for_master_and_the_selected_color(
    channel, name, values
):
    result = run_histogram(
        f"histogram.selectRgbHistogram({{red:[1,2,3],white:[4,5,6],green:[7,8,9],blue:[10,11,12]}}, {json.dumps(channel)})"
    )

    assert result == {"ok": True, "value": {"name": name, "values": values}}


def test_histogram_interpolation_clamps_and_interpolates_without_mutation():
    result = run_histogram(
        """(() => {
          const values = [0, .5, 1];
          const before = JSON.stringify(values);
          return {
            low: histogram.histogramValueAt(values, -1),
            middle: histogram.histogramValueAt(values, .25),
            high: histogram.histogramValueAt(values, 2),
            unchanged: before === JSON.stringify(values),
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {"low": 0, "middle": 0.25, "high": 1, "unchanged": True},
    }


def test_adapters_leave_histogram_counts_and_clipping_data_untouched():
    result = run_histogram(
        """(() => {
          const input = {
            channel: 'red',
            histograms: {red: [0, 3, 1], green: [2, 0, 0], blue: [0, 1, 2], white: [1, 1, 1]},
            clipping: {total: 3, shadows: [1, 0, 0], highlights: [0, 0, 1]},
            color: '#fff',
          };
          const before = JSON.stringify(input);
          histogram.HISTOGRAM_ADAPTERS.combinedRgb(input);
          histogram.HISTOGRAM_ADAPTERS.density(input);
          histogram.HISTOGRAM_ADAPTERS.curve(input);
          histogram.HISTOGRAM_ADAPTERS.lch({...input, values: input.histograms.red});
          return {unchanged: before === JSON.stringify(input), clipping: input.clipping};
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "unchanged": True,
            "clipping": {"total": 3, "shadows": [1, 0, 0], "highlights": [0, 0, 1]},
        },
    }


@pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
def test_every_histogram_mode_draws_and_clears_in_a_real_browser():
    source = HISTOGRAM_VIEW.read_text()
    with running_blank_browser(profile_prefix="nkcolor-histogram-test-") as browser:
        result = browser.evaluate(
            f"""(() => {{
              {source}
              const api = globalThis.NkcolorHistogramView;
              const counts = Object.fromEntries(['red','green','blue','white'].map((name, channel) => [
                name, Array.from({{length: 256}}, (_, index) => index === 20 + channel * 30 ? 100 : 0),
              ]));
              const original = JSON.stringify(counts);

              const canvas = document.createElement('canvas');
              canvas.width = 320; canvas.height = 160; document.body.append(canvas);
              const combined = new api.HistogramView({{mode: 'combined-rgb-canvas', target: canvas}});
              combined.draw(counts);
              const canvasDrawn = Array.from(canvas.getContext('2d').getImageData(0, 0, 320, 160).data)
                .some((value, index) => index % 4 === 3 && value !== 0);
              combined.clear();
              const canvasCleared = !Array.from(canvas.getContext('2d').getImageData(0, 0, 320, 160).data)
                .some(value => value !== 0);

              const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
              const densityPath = document.createElementNS(svg.namespaceURI, 'path');
              const curveGroup = document.createElementNS(svg.namespaceURI, 'g');
              const lchGroup = document.createElementNS(svg.namespaceURI, 'g');
              const probeGroup = document.createElementNS(svg.namespaceURI, 'g');
              svg.append(densityPath, curveGroup, lchGroup, probeGroup); document.body.append(svg);

              const density = new api.HistogramView({{mode: 'density-svg', target: densityPath, probeTarget: probeGroup}});
              density.draw({{channel: 'red', histograms: counts, probe: {{cx: 44, cy: 55, color: '#fff', title: 'Hovered pixel'}}}});
              const densityDrawn = densityPath.getAttribute('d').startsWith('M 18 202')
                && densityPath.style.stroke === 'rgb(237, 102, 102)';
              const probeDrawn = probeGroup.querySelector('circle')?.getAttribute('cx') === '44'
                && probeGroup.querySelector('title')?.textContent === 'Hovered pixel';
              density.clear();
              const densityCleared = densityPath.getAttribute('d') === '' && probeGroup.childElementCount === 0;

              const curve = new api.HistogramView({{mode: 'curve-svg', target: curveGroup}});
              curve.draw({{channel: 'master', histograms: counts}});
              const curveDrawn = curveGroup.children.length === 2
                && curveGroup.children[0].classList.contains('tone-histogram-fill')
                && curveGroup.children[1].classList.contains('tone-histogram-path')
                && !curveGroup.children[1].getAttribute('d').endsWith('Z');
              curve.clear();
              const curveCleared = curveGroup.childElementCount === 0;

              const lch = new api.HistogramView({{mode: 'lch-svg', target: lchGroup}});
              lch.draw({{channel: 'chroma', histograms: {{chroma: counts.green}}, color: '#d9a7ff'}});
              const lchDrawn = lchGroup.children.length === 2
                && lchGroup.children[1].style.stroke === 'rgb(217, 167, 255)';
              lch.clear();
              const lchCleared = lchGroup.childElementCount === 0;

              const answer = {{
                canvasDrawn, canvasCleared, densityDrawn, densityCleared,
                curveDrawn, curveCleared, lchDrawn, lchCleared, probeDrawn,
                countsUnchanged: original === JSON.stringify(counts),
              }};
              canvas.remove(); svg.remove();
              return answer;
            }})()"""
        )

    assert result == {
        "canvasDrawn": True,
        "canvasCleared": True,
        "densityDrawn": True,
        "densityCleared": True,
        "curveDrawn": True,
        "curveCleared": True,
        "lchDrawn": True,
        "lchCleared": True,
        "probeDrawn": True,
        "countsUnchanged": True,
    }


@pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
def measure_histogram_updates():
    source = HISTOGRAM_VIEW.read_text()
    with running_blank_browser(profile_prefix="nkcolor-histogram-test-") as browser:
        return browser.evaluate(
            f"""(() => {{
              {source}
              const canvas = document.createElement('canvas');
              canvas.width = 320; canvas.height = 160; document.body.append(canvas);
              const view = new globalThis.NkcolorHistogramView.HistogramView({{
                mode: 'combined-rgb-canvas', target: canvas,
              }});
              const counts = Object.fromEntries(['red','green','blue','white'].map((name, channel) => [
                name, Array.from({{length: 256}}, (_, index) => (index + 1) * (channel + 1)),
              ]));
              const started = performance.now();
              for (let index = 0; index < 38; index += 1) view.draw(counts);
              const elapsed = performance.now() - started;
              const answer = {{draws: view.drawCount, elapsed, unchanged: counts.red[0] === 1 && counts.white[255] === 1024}};
              canvas.remove();
              return answer;
            }})()"""
        )


@pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")
def test_38_representative_histogram_updates_have_exact_draw_count():
    result = measure_histogram_updates()

    assert result["draws"] == 38
    assert result["unchanged"] is True
    assert result["elapsed"] < 2000


@pytest.mark.parametrize("mode", ["", "rgb", "svg", "combined"])
def test_unknown_modes_are_rejected(mode):
    result = run_histogram(
        f"new histogram.HistogramView({{mode:{json.dumps(mode)},target:{{}}}})"
    )

    assert result["ok"] is False
    assert result["name"] == "RangeError"
