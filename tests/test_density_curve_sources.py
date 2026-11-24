"""Real-browser check of the density curve's source background.

User direction, 2026-11-18: fill the background of each stretch of a
pre-calibration curve by where its data comes from: green for test chart
greys, yellow for the roll's frames, red where no data supports it (the
curve is extended there). Neutralize sends the stretches with its result.
A key under the curve names each colour (user request, 2026-11-18).
"""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

SOURCES = {
    "red": [{"source": "roll", "range": [0.05, 0.2]}, {"source": "charts", "range": [0.2, 0.45]},
            {"source": "roll", "range": [0.45, 0.6]}, {"source": "greys", "range": [0.6, 0.7]}],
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
                fill:getComputedStyle(rect).fill}));
              const keyBox=document.getElementById('densitySourceKey');
              const key=()=>({hidden:keyBox.hidden,items:[...keyBox.children].map(item=>({
                source:item.dataset.source,label:item.textContent,
                swatch:getComputedStyle(item.querySelector('.density-source-swatch')).backgroundColor}))});
              const before=read();const keyBefore=key();
              precalibrationFeature.setDensitySources(%s);
              channel.value='red';precalibrationFeature.drawDensity();const red=read();const keyShown=key();
              channel.value='green';precalibrationFeature.drawDensity();const green=read();
              channel.value='blue';precalibrationFeature.drawDensity();const blue=read();
              // Behind the histogram and the curve
              const plot=document.getElementById('curvePlot');
              const order=[...plot.children].map(node=>node.id).filter(Boolean);
              precalibrationFeature.setDensitySources(null);const cleared=read();const keyCleared=key();
              return {before,red,green,blue,order,cleared,keyBefore,keyShown,keyCleared};
            })()
            """ % __import__("json").dumps(SOURCES)
        )

    assert result["before"] == [] and result["cleared"] == []
    parts = [(item["source"], item["start"], item["end"]) for item in result["red"]]
    assert parts == [("none", 0.0, 0.05), ("roll", 0.05, 0.2), ("charts", 0.2, 0.45),
                     ("roll", 0.45, 0.6), ("greys", 0.6, 0.7), ("none", 0.7, 1.0)]
    # The key names each colour, in the same colours, only while there are sources
    assert result["keyBefore"]["hidden"] is True and result["keyCleared"]["hidden"] is True
    assert result["keyShown"]["hidden"] is False
    assert [(item["source"], item["label"]) for item in result["keyShown"]["items"]] == [
        ("charts", "Test chart greys"), ("greys", "Picked greys"), ("roll", "Roll frames"),
        ("none", "No data (extended)")]
    # Roll frames orange, picked greys yellow (user direction, 2026-11-23)
    assert [item["swatch"] for item in result["keyShown"]["items"]] == [
        "rgb(103, 211, 145)", "rgb(255, 225, 77)", "rgb(240, 138, 36)", "rgb(237, 102, 102)"]
    fills = {item["source"]: item["fill"] for item in result["red"]}
    assert fills == {"charts": "rgb(103, 211, 145)", "greys": "rgb(255, 225, 77)", "roll": "rgb(240, 138, 36)",
                     "none": "rgb(237, 102, 102)"}
    assert [(item["source"], item["start"], item["end"]) for item in result["green"]] == [
        ("none", 0.0, 0.1), ("charts", 0.1, 0.3), ("none", 0.3, 1.0)]
    # A channel no input decided is extended everywhere
    assert [(item["source"], item["start"], item["end"]) for item in result["blue"]] == [("none", 0.0, 1.0)]
    assert result["order"].index("densitySources") < result["order"].index("histogram")
    assert result["order"].index("densitySources") < result["order"].index("curveLine")
