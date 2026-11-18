"""Real-browser check of the density curve's source background.

User direction, 2026-11-18: fill the background of each stretch of a
pre-calibration curve by where its data comes from: green for test chart
greys, yellow for the roll's frames, red where no data supports it (the
curve is extended there). Neutralize sends the stretches with its result.
"""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

SOURCES = {
    "red": [{"source": "roll", "range": [0.05, 0.2]}, {"source": "charts", "range": [0.2, 0.45]},
            {"source": "roll", "range": [0.45, 0.7]}],
    "green": [{"source": "charts", "range": [0.1, 0.3]}],
    "blue": [],
}


def test_the_density_curve_fills_each_stretch_by_its_source():
    with running_browser() as page:
        result = page.evaluate(
            """
            (async()=>{
              workspaceState.setPreferences({...workspaceState.getPreferences(),
                experimental:{precalibration:true}});
              applyPrecalibrationPreference();
              document.querySelector('.tab[data-tab="precalibration"]').click();
              const channel=document.getElementById('curveChannel');
              const group=document.getElementById('densitySources');
              const read=()=>[...group.children].map(rect=>({
                source:rect.getAttribute('class').replace('density-source density-source-',''),
                start:Math.round((Number(rect.getAttribute('x'))-18)/268*1000)/1000,
                end:Math.round((Number(rect.getAttribute('x'))+Number(rect.getAttribute('width'))-18)/268*1000)/1000,
                title:rect.querySelector('title')?.textContent||'',
                fill:getComputedStyle(rect).fill}));
              const before=read();
              precalibrationFeature.setDensitySources(%s);
              channel.value='red';precalibrationFeature.drawDensity();const red=read();
              channel.value='green';precalibrationFeature.drawDensity();const green=read();
              channel.value='blue';precalibrationFeature.drawDensity();const blue=read();
              // Behind the histogram and the curve
              const plot=document.getElementById('curvePlot');
              const order=[...plot.children].map(node=>node.id).filter(Boolean);
              precalibrationFeature.setDensitySources(null);const cleared=read();
              return {before,red,green,blue,order,cleared};
            })()
            """ % __import__("json").dumps(SOURCES)
        )

    assert result["before"] == [] and result["cleared"] == []
    parts = [(item["source"], item["start"], item["end"]) for item in result["red"]]
    assert parts == [("none", 0.0, 0.05), ("roll", 0.05, 0.2), ("charts", 0.2, 0.45),
                     ("roll", 0.45, 0.7), ("none", 0.7, 1.0)]
    titles = {item["source"]: item["title"] for item in result["red"]}
    assert titles == {"none": "No data: the curve is extended here", "roll": "From the roll frames",
                      "charts": "From the test chart greys"}
    fills = {item["source"]: item["fill"] for item in result["red"]}
    assert fills == {"charts": "rgb(103, 211, 145)", "roll": "rgb(233, 174, 72)", "none": "rgb(237, 102, 102)"}
    assert [(item["source"], item["start"], item["end"]) for item in result["green"]] == [
        ("none", 0.0, 0.1), ("charts", 0.1, 0.3), ("none", 0.3, 1.0)]
    # A channel no input decided is extended everywhere
    assert [(item["source"], item["start"], item["end"]) for item in result["blue"]] == [("none", 0.0, 1.0)]
    assert result["order"].index("densitySources") < result["order"].index("histogram")
    assert result["order"].index("densitySources") < result["order"].index("curveLine")
