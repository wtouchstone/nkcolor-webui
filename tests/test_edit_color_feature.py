"""Real-browser checks for the isolated Edit color controller."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "edit-color.js"


@pytest.fixture(scope="module")
def browser():
    sources = [
        STATIC / "curve-editor.js",
        STATIC / "histogram-view.js",
        STATIC / "range-control.js",
        STATIC / "scrub-number.js",
        STATIC / "features" / "edit-pixels.js",
        MODULE,
    ]
    with running_browser() as page:
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(path.read_text() for path in sources))})")
        page.evaluate(
            """
            globalThis.makeEditColorFeature=(options={})=>{
              document.body.replaceChildren();
              const svg=(name='svg')=>document.createElementNS('http://www.w3.org/2000/svg',name);
              const sidebar=document.createElement('aside');
              sidebar.style.cssText='height:40px;overflow:auto';
              const sentinel=document.createElement('div');sentinel.style.height='400px';sidebar.append(sentinel);
              const overviewCanvas=document.createElement('canvas');overviewCanvas.width=320;overviewCanvas.height=160;
              const shadowClipping=document.createElement('span'),highlightClipping=document.createElement('span');
              const histogramModeToggle=document.createElement('button');
              const tonePlot=svg(),toneLine=svg('path'),toneHandles=svg('g'),toneHistogram=svg('g'),
                toneAxisHandles=svg('g'),toneMidpoint=svg('g'),tonePixelProbe=svg('g');
              tonePlot.setAttribute('viewBox','0 0 320 320');tonePlot.style.cssText='width:320px;height:320px';
              tonePlot.getBoundingClientRect=()=>({left:0,top:0,width:320,height:320,right:320,bottom:320});
              tonePlot.setPointerCapture=()=>{};tonePlot.releasePointerCapture=()=>{};tonePlot.hasPointerCapture=()=>true;
              tonePlot.append(toneHistogram,toneLine,tonePixelProbe,toneHandles,toneAxisHandles,toneMidpoint);
              const toneChannel=document.createElement('select');
              for(const name of ['master','red','green','blue']){const option=document.createElement('option');option.value=name;option.textContent=name;toneChannel.append(option)}
              const lchPlot=svg(),lchLine=svg('path'),lchHandles=svg('g'),lchHistogram=svg('g');
              lchPlot.setAttribute('viewBox','0 0 320 320');lchPlot.style.cssText='width:320px;height:320px';
              lchPlot.getBoundingClientRect=tonePlot.getBoundingClientRect;
              lchPlot.setPointerCapture=()=>{};lchPlot.releasePointerCapture=()=>{};lchPlot.hasPointerCapture=()=>true;
              lchPlot.append(lchHistogram,lchLine,lchHandles);
              const lchChannel=document.createElement('select');
              for(const name of ['lightness','chroma','hue']){const option=document.createElement('option');option.value=name;option.textContent=name;lchChannel.append(option)}
              const brightness=document.createElement('input');brightness.type='range';brightness.min='-100';brightness.max='100';
              const brightnessValue=document.createElement('input');brightnessValue.type='number';
              const wheel=document.createElement('canvas');wheel.width=160;wheel.height=160;wheel.dataset.grade='shadows';
              // The feature sizes a wheel to its displayed width (2026-10-29).
              wheel.style.width='160px';
              wheel.style.cssText='width:160px;height:160px';wheel.getBoundingClientRect=()=>({left:0,top:0,width:160,height:160,right:160,bottom:160});
              wheel.setPointerCapture=()=>{};wheel.releasePointerCapture=()=>{};wheel.hasPointerCapture=()=>true;
              const gradeHue=document.createElement('input');gradeHue.dataset.grade='shadows';gradeHue.dataset.gradeValue='hue';
              const gradeStrength=document.createElement('input');gradeStrength.dataset.grade='shadows';gradeStrength.dataset.gradeValue='strength';
              const exactModeStatus=document.createElement('span'),autoBlack=document.createElement('button'),
                autoWhite=document.createElement('button'),autoBoth=document.createElement('button');
              const cms=document.createElement('input');cms.type='checkbox';cms.checked=true;
              const cmsControl=document.createElement('label');
              const highlightRecovery=document.createElement('input');highlightRecovery.type='checkbox';
              const bandingCorrection=document.createElement('input');bandingCorrection.type='checkbox';
              const infraredDust=document.createElement('select');
              for(const name of ['off','normal','fine']){const option=document.createElement('option');option.value=name;infraredDust.append(option)}
              infraredDust.disabled=true;
              const infraredDustControl=document.createElement('label'),infraredDustHelp=document.createElement('p');
              infraredDustControl.append(infraredDust);
              const range=(maximum)=>{const input=document.createElement('input');input.type='range';input.min='0';input.max=String(maximum);input.value='0';return input};
              const enhancementRoc=range(10),enhancementGem=range(4),enhancementDeeShadow=range(100),
                enhancementDeeHighlight=range(100),enhancementDeeThreshold=range(255);
              const numberOutput=()=>{const input=document.createElement('input');input.type='number';return input};
              const enhancementRocValue=numberOutput(),enhancementGemValue=numberOutput(),
                enhancementDeeShadowValue=numberOutput(),enhancementDeeHighlightValue=numberOutput(),
                enhancementDeeThresholdValue=numberOutput();
              const enhancementDeeEnabled=document.createElement('input');enhancementDeeEnabled.type='checkbox';
              const enhancementDeeControls=document.createElement('div');
              const resetAll=document.createElement('button');
              const nikonColorBalance=document.createElement('input');nikonColorBalance.type='checkbox';nikonColorBalance.checked=true;
              const inversionBalanceControls=document.createElement('div');inversionBalanceControls.className='hidden';
              const balanceRange=()=>{const input=document.createElement('input');input.type='range';input.min='-0.5';input.max='0.5';input.step='0.001';input.value='0';return input};
              const inversionBalanceRed=balanceRange(),inversionBalanceBlue=balanceRange(),
                inversionBalanceRedValue=numberOutput(),inversionBalanceBlueValue=numberOutput();
              inversionBalanceControls.append(inversionBalanceRed,inversionBalanceRedValue,inversionBalanceBlue,inversionBalanceBlueValue);
              const nikonBalanceRequests=[];
              const ls5000BlackSection=document.createElement('div');ls5000BlackSection.className='hidden';
              const ls5000BlackClip=document.createElement('input');ls5000BlackClip.type='checkbox';
              const ls5000ChannelMix=document.createElement('input');ls5000ChannelMix.type='checkbox';
              const ls5000ChannelMixControl=document.createElement('label');ls5000ChannelMixControl.append(ls5000ChannelMix);
              ls5000BlackSection.append(ls5000BlackClip,ls5000ChannelMixControl);
              sidebar.append(nikonColorBalance,inversionBalanceControls,ls5000BlackSection);
              sidebar.append(overviewCanvas,shadowClipping,highlightClipping,histogramModeToggle,
                toneChannel,tonePlot,lchChannel,lchPlot,brightness,brightnessValue,wheel,
                gradeHue,gradeStrength,exactModeStatus,cmsControl,highlightRecovery,bandingCorrection,
                infraredDustControl,infraredDustHelp,enhancementRoc,enhancementRocValue,
                enhancementGem,enhancementGemValue,enhancementDeeEnabled,enhancementDeeControls,
                enhancementDeeShadow,enhancementDeeShadowValue,enhancementDeeHighlight,
                enhancementDeeHighlightValue,enhancementDeeThreshold,
                enhancementDeeThresholdValue,resetAll);
              cmsControl.append(cms);
              document.body.append(sidebar);
              const identity=()=>[[0,0],[1,1]],hueIdentity=()=>[[0,.5],[1,.5]];
              const state={analysis_rect:null,curves:{red:identity(),green:identity(),blue:identity()},
                matrix:[[1,0,0],[0,1,0],[0,0,1]],highlight_recovery:false,
                cms:true,infrared_dust:'off',
                enhancement:{gem:0,roc:0,dee:{enabled:false,shadow:0,highlight:0,threshold:0}},
                output:{curves:{master:identity(),red:identity(),green:identity(),blue:identity()},
                brightness:0,contrast:0,temperature:0,balance:[0,0,0],
                luminance:0,saturation:0,vibrance:0,hue:0,
                lch:{lightness:identity(),chroma:identity(),hue:hueIdentity()},
                grading:{shadows:[0,0],midtones:[0,0],highlights:[0,0]}},
                grading_set:{shadows:false,midtones:false,highlights:false}};
              const events=[],pixelCalls=[],lifecycleSnapshots=[];let cropPixels={id:'crop-a'};
              const zero=()=>new Array(256).fill(0),source={red:zero(),green:zero(),blue:zero(),white:zero()},
                live={red:zero(),green:zero(),blue:zero(),white:zero()},
                lch={lightness:zero(),chroma:zero(),hue:zero()};
              source.white[0]=12;source.red[10]=4;source.green[20]=5;source.blue[30]=6;
              live.white[255]=15;live.red[210]=8;live.green[220]=9;live.blue[230]=10;
              lch.lightness[90]=7;lch.chroma[100]=6;lch.hue[110]=5;
              let analysis={sourceHistograms:source,liveHistograms:live,lchHistograms:lch,
                clipping:{total:100,shadows:[4,0,2],highlights:[0,5,5],anyShadows:5,anyHighlights:8}};
              const feature=new NkcolorEditColorFeature.EditColorFeature({
                elements:{sidebar,overviewCanvas,shadowClipping,highlightClipping,histogramModeToggle,
                  tone:{plot:tonePlot,line:toneLine,handles:toneHandles,histogram:toneHistogram,
                    axisHandles:toneAxisHandles,midpoint:toneMidpoint,pixelProbe:tonePixelProbe,
                    channel:toneChannel,autoBlack,autoWhite,autoBoth},
                  lch:{plot:lchPlot,line:lchLine,handles:lchHandles,histogram:lchHistogram,channel:lchChannel},
                  sliders:[{input:brightness,output:brightnessValue,
                    read:()=>state.output.brightness*100,write:value=>{state.output.brightness=value/100}}],
                  gradingWheels:[wheel],gradeNumbers:[gradeHue,gradeStrength],exactModeStatus,
                  cms,cmsControl,highlightRecovery,bandingCorrection,infraredDust,infraredDustControl,
                  infraredDustHelp,enhancementRoc,enhancementRocValue,enhancementGem,
                  enhancementGemValue,enhancementDeeEnabled,enhancementDeeControls,
                  enhancementDeeShadow,enhancementDeeShadowValue,
                  enhancementDeeHighlight,enhancementDeeHighlightValue,
                  enhancementDeeThreshold,enhancementDeeThresholdValue,resetAll,
                  nikonColorBalance,inversionBalanceControls,inversionBalanceRed,
                  inversionBalanceRedValue,inversionBalanceBlue,inversionBalanceBlueValue,
                  ls5000BlackSection,ls5000BlackClip,ls5000ChannelMix,ls5000ChannelMixControl},
                state,
                inversion:{requestNikonBalance:async()=>{nikonBalanceRequests.push(1);return options.nikonBalance||{red:.2,blue:.05}},
                  setBanding:options.setBanding},
                components:{
                  CurveEditor:NkcolorCurveEditor.CurveEditor,
                  HistogramView:NkcolorHistogramView.HistogramView,
                  RangeControl:NkcolorRangeControl.RangeControl,
                  ScrubNumber:NkcolorScrubNumber.ScrubNumber,
                },
                curves:{evaluate:NkcolorCurveEditor.evaluateCurve,
                  equal:NkcolorCurveEditor.curveFunctionsEqual,identity,hueIdentity,
                  hueShift:(points,x)=>NkcolorCurveEditor.evaluateCurve(points,x)-.5,
                  ...(options.curves||{})},
                pixels:{
                  analyze:(pixels,current)=>{pixelCalls.push(['analyze',pixels.id,current.output.brightness]);return analysis},
                  drawWheel:options.nativeAlgorithms?undefined:
                    (canvas,value,set)=>pixelCalls.push(['wheel',canvas.dataset.grade,[...value],set]),
                },
                readCropPixels:()=>cropPixels,
                callbacks:{preview:detail=>events.push(['preview',detail.kind]),
                  commit:detail=>events.push(['commit',detail.kind]),
                  autoTone:options.nativeAlgorithms?undefined:
                    (which,current)=>{events.push(['auto',which]);current.output.curves.red=[[.1,0],[1,1]]},
                  drawToneProbe:options.nativeAlgorithms?undefined:
                    (detail=>{if(detail.element){detail.element.dataset.mode=detail.mode;
                      detail.element.dataset.probe=JSON.stringify(detail.probe)}})},
                exact:{available:()=>true,changes:options.nativeAlgorithms?undefined:()=>[],note:()=>options.exactNote||''},
                lifecycle:options.lifecycle?{
                  commitBatch:detail=>events.push(['lifecycle','commit-batch',detail.kind]),
                  scheduleState:detail=>events.push(['lifecycle','schedule',detail.kind]),
                  queueLive:detail=>events.push(['lifecycle','queue-live',detail.kind]),
                  loadSettledPreview:detail=>events.push(['lifecycle','settled',detail.kind]),
                  queueHistograms:detail=>events.push(['lifecycle','histograms',detail.kind]),
                  markNikonRebuild:detail=>events.push(['lifecycle','rebuild',detail.kind]),
                  reload:detail=>{events.push(['lifecycle','reload',detail.kind]);
                    lifecycleSnapshots.push({curves:JSON.parse(JSON.stringify(detail.state.curves)),
                      matrix:JSON.parse(JSON.stringify(detail.state.matrix))})},
                }:undefined,
              });
              return {feature,state,events,pixelCalls,sidebar,sentinel,overviewCanvas,shadowClipping,
                highlightClipping,histogramModeToggle,tonePlot,toneHistogram,toneAxisHandles,
                toneMidpoint,tonePixelProbe,autoBlack,autoWhite,autoBoth,lchPlot,
                brightness,brightnessValue,wheel,gradeHue,gradeStrength,exactModeStatus,
                cms,cmsControl,highlightRecovery,bandingCorrection,infraredDust,infraredDustControl,
                infraredDustHelp,enhancementRoc,enhancementGem,enhancementDeeEnabled,
                enhancementDeeControls,enhancementDeeShadow,enhancementDeeHighlight,
                enhancementDeeThreshold,resetAll,nikonColorBalance,inversionBalanceControls,
                inversionBalanceRedValue,inversionBalanceBlueValue,nikonBalanceRequests,
                ls5000BlackSection,ls5000BlackClip,ls5000ChannelMix,ls5000ChannelMixControl,
                lifecycleSnapshots,setAnalysis:value=>{analysis=value},setCrop:value=>{cropPixels=value}};
            };
            """
        )
        yield page


def test_a_straight_curve_point_is_a_render_no_op(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();
          fixture.events.length=0;
          fixture.tonePlot.dispatchEvent(new PointerEvent('pointerdown',{
            pointerId:7,button:0,clientX:160,clientY:160,bubbles:true,
          }));
          fixture.tonePlot.dispatchEvent(new PointerEvent('pointerup',{
            pointerId:7,button:0,clientX:160,clientY:160,bubbles:true,
          }));
          const answer={points:fixture.state.output.curves.master.map(point=>point.map(value=>+value.toFixed(6))),
            commits:fixture.events.filter(item=>item[0]==='commit'),
            equal:NkcolorCurveEditor.curveFunctionsEqual([[0,0],[1,1]],fixture.state.output.curves.master)};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "points": [[0, 0], [0.5, 0.5], [1, 1]],
        "commits": [],
        "equal": True,
    }


def test_histogram_uses_the_crop_and_only_curve_mode_switches(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();
          await fixture.feature.refreshHistograms();
          const sourcePath=fixture.toneHistogram.lastElementChild.getAttribute('d');
          const overviewBefore=fixture.overviewCanvas.toDataURL();
          fixture.histogramModeToggle.click();
          const livePath=fixture.toneHistogram.lastElementChild.getAttribute('d');
          const overviewAfter=fixture.overviewCanvas.toDataURL();
          const answer={calls:fixture.pixelCalls.filter(item=>item[0]==='analyze'),
            mode:fixture.feature.histogramMode,sourcePath,livePath,
            pathsDiffer:sourcePath!==livePath,overviewStable:overviewBefore===overviewAfter,
            pressed:fixture.histogramModeToggle.getAttribute('aria-pressed')};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result["calls"] == [["analyze", "crop-a", 0]]
    assert result["mode"] == "live"
    assert result["pathsDiffer"] is True
    assert result["overviewStable"] is True
    assert result["pressed"] == "true"


def test_clipping_indicators_show_channel_counts(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();await fixture.feature.refreshHistograms();
          const read=element=>({active:element.classList.contains('active'),
            color:element.style.color,label:element.getAttribute('aria-label')});
          const answer={shadow:read(fixture.shadowClipping),highlight:read(fixture.highlightClipping)};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result["shadow"] == {
        "active": True,
        "color": "rgb(240, 52, 240)",
        "label": "Shadows clipped: 5.0% · R 4.0% · G 0% · B 2.0%",
    }
    assert result["highlight"] == {
        "active": True,
        "color": "rgb(52, 240, 240)",
        "label": "Highlights clipped: 8.0% · R 0% · G 5.0% · B 5.0%",
    }


def test_slider_previews_then_commits_once(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();fixture.events.length=0;
          fixture.brightness.value='25';fixture.brightness.dispatchEvent(new Event('input',{bubbles:true}));
          const afterInput={value:fixture.state.output.brightness,readout:fixture.brightnessValue.value,
            events:[...fixture.events]};
          fixture.brightness.dispatchEvent(new Event('change',{bubbles:true}));
          const answer={afterInput,events:[...fixture.events]};fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "afterInput": {"value": 0.25, "readout": "25", "events": [["preview", "slider"]]},
        "events": [["preview", "slider"], ["commit", "slider"]],
    }


def test_slider_value_accepts_numeric_input_and_double_click_resets(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();fixture.events.length=0;
          fixture.brightnessValue.value='33';
          fixture.brightnessValue.dispatchEvent(new Event('change',{bubbles:true}));
          const typed={state:fixture.state.output.brightness,slider:fixture.brightness.value,
            value:fixture.brightnessValue.value,events:[...fixture.events]};
          fixture.events.length=0;
          fixture.brightness.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
          const reset={state:fixture.state.output.brightness,slider:fixture.brightness.value,
            value:fixture.brightnessValue.value,events:[...fixture.events]};
          fixture.feature.dispose();return{typed,reset};
        })()
        """
    )

    assert result == {
        "typed": {
            "state": 0.33,
            "slider": "33",
            "value": "33",
            "events": [["preview", "slider"], ["commit", "slider"]],
        },
        "reset": {
            "state": 0,
            "slider": "0",
            "value": "0",
            "events": [["preview", "slider"], ["commit", "slider"]],
        },
    }


def test_nikon_enhancements_and_rgbi_dust_are_live_saved_controls(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();fixture.events.length=0;
          const unavailable=fixture.infraredDust.disabled;
          fixture.feature.setInfraredAvailability(true);
          fixture.infraredDust.value='fine';
          fixture.infraredDust.dispatchEvent(new Event('change',{bubbles:true}));
          fixture.enhancementRoc.value='7';
          fixture.enhancementRoc.dispatchEvent(new Event('input',{bubbles:true}));
          fixture.enhancementRoc.dispatchEvent(new Event('change',{bubbles:true}));
          fixture.enhancementGem.value='3';
          fixture.enhancementGem.dispatchEvent(new Event('change',{bubbles:true}));
          fixture.enhancementDeeEnabled.checked=true;
          fixture.enhancementDeeEnabled.dispatchEvent(new Event('change',{bubbles:true}));
          fixture.enhancementDeeShadow.value='21';
          fixture.enhancementDeeShadow.dispatchEvent(new Event('change',{bubbles:true}));
          const answer={unavailable,available:!fixture.infraredDust.disabled,
            state:fixture.state,events:[...fixture.events],
            deeDisabled:fixture.enhancementDeeShadow.disabled};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result["unavailable"] is True
    assert result["available"] is True
    assert result["state"]["infrared_dust"] == "fine"
    assert result["state"]["enhancement"] == {
        "gem": 3,
        "roc": 7,
        "dee": {"enabled": True, "shadow": 21, "highlight": 0, "threshold": 0},
    }
    assert result["deeDisabled"] is False
    assert [event for event in result["events"] if event[0] == "commit"] == [
        ["commit", "infrared-dust"],
        ["commit", "digital-roc"],
        ["commit", "digital-gem"],
        ["commit", "digital-dee"],
        ["commit", "digital-dee"],
    ]


def test_dust_control_enable_rule_and_hover_text(browser):
    """The dust control follows the capture's infrared plane and says why."""
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();
          const read=()=>({disabled:fixture.infraredDust.disabled,
            title:fixture.infraredDustControl.title,
            help:fixture.infraredDustHelp.textContent,
            aria:fixture.infraredDustControl.getAttribute('aria-disabled')});
          fixture.feature.setInfraredAvailability(false);
          const off=read();
          fixture.feature.setInfraredAvailability(true);
          const on=read();
          fixture.feature.dispose();return {off,on};
        })()
        """
    )

    assert result["off"]["disabled"] is True
    assert result["off"]["aria"] == "true"
    assert "no infrared layer" in result["off"]["title"]
    assert "During scan" in result["off"]["title"]
    assert "After scan" in result["off"]["help"]
    assert result["on"]["disabled"] is False
    assert result["on"]["aria"] == "false"
    assert "Removes dust" in result["on"]["title"]


def test_grading_lost_capture_finishes_once(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();fixture.events.length=0;
          fixture.wheel.dispatchEvent(new PointerEvent('pointerdown',{
            pointerId:11,button:0,clientX:125,clientY:80,bubbles:true,
          }));
          fixture.wheel.dispatchEvent(new PointerEvent('pointermove',{
            pointerId:11,buttons:1,clientX:80,clientY:25,bubbles:true,
          }));
          fixture.wheel.dispatchEvent(new PointerEvent('lostpointercapture',{
            pointerId:11,bubbles:true,
          }));
          fixture.wheel.dispatchEvent(new PointerEvent('pointerup',{
            pointerId:11,button:0,clientX:80,clientY:25,bubbles:true,
          }));
          const answer={grade:fixture.state.output.grading.shadows.map(value=>+value.toFixed(4)),
            set:fixture.state.grading_set.shadows,events:[...fixture.events]};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    # 2026-10-29: wheel distances scale with the canvas (design size 120).
    # On this 160-pixel canvas the strength radius is 57.33, so 55 / 57.33.
    assert result["grade"] == [90, 0.9593]
    assert result["set"] is True
    assert result["events"] == [
        ["preview", "grading"],
        ["preview", "grading"],
        ["commit", "grading"],
    ]


def test_sync_and_histogram_refresh_preserve_sidebar_identity(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();fixture.sidebar.scrollTop=31;
          const sidebar=fixture.sidebar,sentinel=fixture.sentinel,children=[...sidebar.children];
          fixture.feature.sync();await fixture.feature.refreshHistograms();fixture.feature.sync();
          const answer={sameSidebar:fixture.sidebar===sidebar,sameSentinel:fixture.sentinel===sentinel,
            sameChildren:children.every((child,index)=>sidebar.children[index]===child),scrollTop:sidebar.scrollTop};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "sameSidebar": True,
        "sameSentinel": True,
        "sameChildren": True,
        "scrollTop": 31,
    }


def test_tone_endpoint_midpoint_and_probe_controls_are_preserved(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();
          fixture.feature.setToneProbe({source:[12,34,56],live:[21,43,65]});
          const answer={axes:[...fixture.toneAxisHandles.children].map(item=>({
              axis:item.dataset.curveAxis,index:item.dataset.curveIndex,
            })),midpoint:fixture.toneMidpoint.firstElementChild?.dataset.curveMidpoint,
            probe:fixture.tonePixelProbe.dataset.probe,mode:fixture.tonePixelProbe.dataset.mode};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "axes": [
            {"axis": "x", "index": "0"},
            {"axis": "y", "index": "0"},
            {"axis": "x", "index": "1"},
            {"axis": "y", "index": "1"},
        ],
        "midpoint": "1",
        "probe": '{"source":[12,34,56],"live":[21,43,65]}',
        "mode": "source",
    }


def test_auto_tone_uses_the_shared_commit_lifecycle(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();fixture.feature.bind();fixture.events.length=0;
          fixture.autoBlack.click();
          const answer={curve:fixture.state.output.curves.red,events:[...fixture.events]};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "curve": [[0.1, 0], [1, 1]],
        "events": [
            ["auto", "black"],
            ["preview", "auto-tone"],
            ["commit", "auto-tone"],
        ],
    }


def test_only_inversion_inputs_make_an_image_not_exact(browser):
    """User rule: exactness depends on the inversion alone. Color edits,
    highlight recovery and other downstream processing never count."""
    result = browser.evaluate(
        """
        (()=>{
          const identity=()=>[[0,0],[1,1]],hueIdentity=()=>[[0,.5],[1,.5]];
          const state={
            analysis_rect:[.1,.2,.8,.9],
            curves:{red:[[0,0],[.4,.3],[1,1]],green:identity(),blue:identity()},
            matrix:[[1,.1,0],[0,1,0],[0,0,1]],
            output:{curves:{master:[[0,0],[.5,.4],[1,1]],red:identity(),green:identity(),blue:identity()},
              brightness:.1,contrast:0,temperature:0,balance:[0,0,0],
              luminance:.1,saturation:0,vibrance:0,hue:0,
              lch:{lightness:[[0,0],[.4,.3],[1,1]],chroma:identity(),hue:hueIdentity()},
              grading:{shadows:[30,.2],midtones:[0,0],highlights:[0,0]}},
            highlight_recovery:true,
          };
          return NkcolorEditColorFeature.exactDeviations(state);
        })()
        """
    )

    assert result == ["Analysis rectangle", "Pre-calibration"]


def test_tone_probe_svg_geometry_has_a_deterministic_hash(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const group=document.createElementNS('http://www.w3.org/2000/svg','g');
          const zero=()=>new Array(256).fill(0),histograms={red:zero(),green:zero(),blue:zero(),white:zero()};
          histograms.green[33]=2;histograms.green[34]=8;histograms.green[35]=2;
          NkcolorEditColorFeature.drawTonePixelProbe({element:group,
            probe:{source:[12,34,56],live:[21,43,65]},mode:'source',channel:'green',
            histograms,color:'#67d391'});
          const markup=group.innerHTML;
          const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(markup));
          return {markup,digest:[...new Uint8Array(digest)].map(value=>value.toString(16).padStart(2,'0')).join('')};
        })()
        """
    )

    assert result["markup"] == (
        '<circle cx="64.66666666666666" cy="50.79999999999998" r="5" '
        'fill="#67d391" class="pixel-probe-dot"><title>Hovered pixel: 34</title></circle>'
    )
    assert result["digest"] == "e9d68a481ba60b22d74d45bc7dc815a0f5f739849eec2aeb888c05cc8890d33b"


def test_auto_tone_endpoints_use_all_rgb_channels_and_the_existing_margin(browser):
    result = browser.evaluate(
        """
        (()=>{
          const identity=()=>[[0,0],[1,1]],state={output:{curves:{
            master:identity(),red:identity(),green:identity(),blue:identity(),
          }}};
          const pixels=new Uint8ClampedArray([
            10,20,30,255, 200,150,100,255, 0,0,0,0,
          ]);
          const changed=NkcolorEditColorFeature.autoToneEndpoints(state,pixels,'both');
          return {changed,curves:state.output.curves};
        })()
        """
    )

    assert result["changed"] is True
    assert result["curves"]["master"] == [[0, 0], [1, 1]]
    assert result["curves"]["red"] == [[10 / 255, 0], [200 / 255, 1]]
    assert result["curves"]["green"] == [[20 / 255, 0], [150 / 255, 1]]
    assert result["curves"]["blue"] == [[30 / 255, 0], [100 / 255, 1]]


def test_grading_wheel_pixels_and_handles_have_a_deterministic_hash(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const canvas=document.createElement('canvas');canvas.width=160;canvas.height=160;
          NkcolorEditColorFeature.drawGradingWheelPixels(canvas,[45,.5],true);
          const pixels=canvas.getContext('2d').getImageData(0,0,160,160).data;
          const digest=await crypto.subtle.digest('SHA-256',pixels);
          return {digest:[...new Uint8Array(digest)].map(value=>value.toString(16).padStart(2,'0')).join(''),
            center:Array.from(pixels.slice((80*160+80)*4,(80*160+80)*4+4)),
            handle:Array.from(pixels.slice((56*160+104)*4,(56*160+104)*4+4))};
        })()
        """
    )

    assert result["digest"] == "e18f645ba7e077f1081b05a7da81c198908073810417f92816c7f4598d24520e"
    # 2026-10-29: pixels sample their centre, so this pixel is half a pixel
    # off the wheel centre and has a trace of hue.
    assert result["center"] == [237, 235, 236, 255]
    assert result["handle"] == [255, 255, 255, 255]


def test_grading_wheel_edges_are_smooth_and_the_canvas_matches_the_screen(browser):
    """2026-10-29: the wheels showed jagged edges. The 120-pixel canvas was
    stretched to the panel and the screen, and its edges were on or off."""
    result = browser.evaluate(
        """
        (()=>{
          const canvas=document.createElement('canvas');canvas.width=120;canvas.height=120;
          canvas.style.width='90px';document.body.append(canvas);
          const resized=NkcolorEditColorFeature.fitWheelCanvas(canvas,2);
          const size=[canvas.width,canvas.height];
          const again=NkcolorEditColorFeature.fitWheelCanvas(canvas,2);
          NkcolorEditColorFeature.drawGradingWheelPixels(canvas,[0,0],false);
          const data=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
          let partial=0;for(let i=3;i<data.length;i+=4)if(data[i]>0&&data[i]<255)partial++;
          canvas.remove();
          return {resized,size,again,partial};
        })()
        """
    )

    assert result["resized"] is True
    assert result["size"] == [180, 180]
    assert result["again"] is False
    # Pixels on the outer edge and the ring edge are part covered.
    assert result["partial"] > 100


def test_feature_owns_the_default_probe_endpoint_wheel_and_exact_algorithms(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditColorFeature({nativeAlgorithms:true});
          fixture.setCrop(new Uint8ClampedArray([10,20,30,255,200,150,100,255]));
          fixture.feature.bind();
          fixture.feature.setToneProbe({source:[12,34,56],live:[21,43,65]});
          fixture.autoBoth.click();
          fixture.state.analysis_rect=[.1,.2,.8,.9];
          fixture.feature.syncExactStatus();
          const wheelPixels=fixture.wheel.getContext('2d').getImageData(0,0,160,160).data;
          const wheelDigest=await crypto.subtle.digest('SHA-256',wheelPixels);
          const answer={probe:fixture.tonePixelProbe.innerHTML,
            red:fixture.state.output.curves.red,green:fixture.state.output.curves.green,
            blue:fixture.state.output.curves.blue,exact:fixture.exactModeStatus.textContent,
            wheel:[...new Uint8Array(wheelDigest)].map(value=>value.toString(16).padStart(2,'0')).join('')};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert "Hovered pixel: 31" in result["probe"]
    assert result["red"] == [[10 / 255, 0], [200 / 255, 1]]
    assert result["green"] == [[20 / 255, 0], [150 / 255, 1]]
    assert result["blue"] == [[30 / 255, 0], [100 / 255, 1]]
    assert result["exact"] == "Modified from exact Nikon · Analysis rectangle"
    assert result["wheel"] == "84223665c4fcfbe9e0cd68a672753fe89e90dccc5669a1588cd3d7000049f9a8"


def test_owned_lifecycle_preserves_live_and_completed_edit_order(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature({lifecycle:true});fixture.feature.bind();
          const originalSync=fixture.feature.syncExactStatus.bind(fixture.feature);
          fixture.feature.syncExactStatus=()=>{fixture.events.push(['lifecycle','exact']);return originalSync()};
          fixture.events.length=0;
          fixture.brightness.value='25';
          fixture.brightness.dispatchEvent(new Event('input',{bubbles:true}));
          const afterInput=[...fixture.events];
          fixture.brightness.dispatchEvent(new Event('change',{bubbles:true}));
          const answer={afterInput,events:[...fixture.events]};fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "afterInput": [
            ["lifecycle", "exact"],
            ["lifecycle", "queue-live", "slider"],
        ],
        "events": [
            ["lifecycle", "exact"],
            ["lifecycle", "queue-live", "slider"],
            ["lifecycle", "commit-batch", "slider"],
            ["lifecycle", "schedule", "slider"],
            ["lifecycle", "exact"],
            ["lifecycle", "settled", "slider"],
            ["lifecycle", "histograms", "slider"],
        ],
    }


def test_active_slider_blocks_control_sync_until_pointer_release(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature({lifecycle:true});fixture.feature.bind();
          let captured=null;
          fixture.brightness.setPointerCapture=id=>{captured=id};
          fixture.brightness.hasPointerCapture=id=>captured===id;
          fixture.brightness.releasePointerCapture=id=>{if(captured===id)captured=null};
          fixture.brightness.dispatchEvent(new PointerEvent('pointerdown',{
            pointerId:9,button:0,bubbles:true,
          }));
          fixture.brightness.value='25';
          fixture.brightness.dispatchEvent(new Event('input',{bubbles:true}));
          fixture.state.output.brightness=.9;
          fixture.feature.sync();
          const during={active:fixture.feature.interactionActive,value:fixture.brightness.value};
          fixture.brightness.dispatchEvent(new PointerEvent('pointerup',{
            pointerId:9,button:0,bubbles:true,
          }));
          const after={active:fixture.feature.interactionActive,value:fixture.brightness.value};
          const events=[...fixture.events];fixture.feature.dispose();
          return{during,after,events};
        })()
        """
    )

    assert result["during"] == {"active": True, "value": "25"}
    assert result["after"] == {"active": False, "value": "25"}
    assert [event[:2] for event in result["events"]].count(
        ["lifecycle", "settled"]
    ) == 1


def test_banding_toggle_reopens_the_image_before_the_new_render(browser):
    result = browser.evaluate(
        """
        (async()=>{
          let release;const asked=[];
          const fixture=makeEditColorFeature({lifecycle:true,
            setBanding:enabled=>{asked.push(enabled);fixture.events.push(['server',enabled]);
              return new Promise(resolve=>{release=resolve})}});
          fixture.feature.bind();fixture.events.length=0;
          fixture.bandingCorrection.checked=true;
          fixture.bandingCorrection.dispatchEvent(new Event('change',{bubbles:true}));
          const waiting={events:[...fixture.events],disabled:fixture.bandingCorrection.disabled,
            state:fixture.state.banding_correction};
          release(true);await new Promise(resolve=>setTimeout(resolve,0));
          const done={events:[...fixture.events],disabled:fixture.bandingCorrection.disabled};
          fixture.state.banding_correction=false;fixture.feature.sync();
          const synced=fixture.bandingCorrection.checked;
          fixture.feature.dispose();
          return {asked,waiting,done,synced};
        })()
        """
    )

    assert result == {
        "asked": [True],
        "waiting": {
            "events": [
                ["lifecycle", "commit-batch", "banding-correction"],
                ["lifecycle", "schedule", "banding-correction"],
                ["server", True],
            ],
            "disabled": True,
            "state": True,
        },
        "done": {
            "events": [
                ["lifecycle", "commit-batch", "banding-correction"],
                ["lifecycle", "schedule", "banding-correction"],
                ["server", True],
                ["lifecycle", "rebuild", "banding-correction"],
                ["lifecycle", "settled", "banding-correction"],
            ],
            "disabled": False,
        },
        "synced": False,
    }


def test_cms_and_highlight_controls_preserve_state_order_and_availability(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature({lifecycle:true});fixture.feature.bind();
          const originalSync=fixture.feature.syncExactStatus.bind(fixture.feature);
          fixture.feature.syncExactStatus=()=>{fixture.events.push(['lifecycle','exact']);return originalSync()};
          fixture.feature.setCmsAvailability(false);
          const unavailable={disabled:fixture.cms.disabled,checked:fixture.cms.checked,
            state:fixture.state.cms,unavailable:fixture.cmsControl.classList.contains('unavailable'),
            title:fixture.cmsControl.title,aria:fixture.cmsControl.getAttribute('aria-disabled')};
          fixture.events.length=0;fixture.cms.checked=true;
          fixture.cms.dispatchEvent(new Event('change',{bubbles:true}));
          const disabledEvents=[...fixture.events];
          fixture.feature.setCmsAvailability(true);fixture.events.length=0;
          fixture.cms.checked=true;fixture.cms.dispatchEvent(new Event('change',{bubbles:true}));
          const cmsEvents=[...fixture.events];
          fixture.events.length=0;fixture.highlightRecovery.checked=true;
          fixture.highlightRecovery.dispatchEvent(new Event('change',{bubbles:true}));
          const highlightEvents=[...fixture.events];
          const answer={unavailable,disabledEvents,cmsEvents,highlightEvents,
            state:{cms:fixture.state.cms,highlight:fixture.state.highlight_recovery},
            available:{disabled:fixture.cms.disabled,title:fixture.cmsControl.title,
              aria:fixture.cmsControl.getAttribute('aria-disabled')}};
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "unavailable": {
            "disabled": True,
            "checked": False,
            "state": False,
            "unavailable": True,
            "title": "Nikon CMS is unavailable because this scan does not identify a scanner with a supported Nikon color profile.",
            "aria": "true",
        },
        "disabledEvents": [],
        "cmsEvents": [
            ["lifecycle", "commit-batch", "cms"],
            ["lifecycle", "schedule", "cms"],
            ["lifecycle", "settled", "cms"],
        ],
        "highlightEvents": [
            ["lifecycle", "commit-batch", "highlight-recovery"],
            ["lifecycle", "schedule", "highlight-recovery"],
            ["lifecycle", "exact"],
            ["lifecycle", "rebuild", "highlight-recovery"],
            ["lifecycle", "settled", "highlight-recovery"],
        ],
        "state": {"cms": True, "highlight": True},
        "available": {
            "disabled": False,
            "title": "Use the Nikon CMS color transform.",
            "aria": "false",
        },
    }


def test_nikon_color_balance_toggle_hands_its_values_to_the_sliders(browser):
    """User request, 2026-11-02: turning Nikon's colour balance off gives the
    user its red and blue values, starting from Nikon's own."""
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditColorFeature({lifecycle:true});fixture.feature.bind();
          const toggle=fixture.nikonColorBalance,controls=fixture.inversionBalanceControls;
          const view=()=>({checked:toggle.checked,hidden:controls.classList.contains('hidden'),
            red:fixture.inversionBalanceRedValue.value,blue:fixture.inversionBalanceBlueValue.value,
            state:JSON.parse(JSON.stringify(fixture.state.inversion_balance)),
            requests:fixture.nikonBalanceRequests.length});
          const initial=view();
          fixture.events.length=0;
          toggle.checked=false;toggle.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const off=view(),offEvents=[...fixture.events];
          fixture.inversionBalanceRedValue.value='0.3';
          fixture.inversionBalanceRedValue.dispatchEvent(new Event('change'));
          const moved=view();
          toggle.checked=true;toggle.dispatchEvent(new Event('change'));
          const on=view();
          toggle.checked=false;toggle.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const again=view();
          fixture.feature.dispose();
          return {initial,off,offEvents,moved,on,again};
        })()
        """
    )

    assert result["initial"] == {
        "checked": True, "hidden": True, "red": "0.000", "blue": "0.000",
        "state": {"nikon": True}, "requests": 0,
    }
    assert result["off"] == {
        "checked": False, "hidden": False, "red": "0.200", "blue": "0.050",
        "state": {"nikon": False, "red": 0.2, "blue": 0.05}, "requests": 1,
    }
    assert result["offEvents"] == [
        ["lifecycle", "commit-batch", "inversion-balance"],
        ["lifecycle", "schedule", "inversion-balance"],
        ["lifecycle", "rebuild", "inversion-balance"],
        ["lifecycle", "settled", "inversion-balance"],
    ]
    assert result["moved"]["state"] == {"nikon": False, "red": 0.3, "blue": 0.05}
    assert result["on"]["state"] == {"nikon": True, "red": 0.3, "blue": 0.05}
    assert result["on"]["hidden"] is True
    # Turning it off again keeps the user's values and asks Nikon nothing.
    assert result["again"]["state"] == {"nikon": False, "red": 0.3, "blue": 0.05}
    assert result["again"]["requests"] == 1


def test_nikon_color_balance_past_the_slider_end_starts_at_the_end(browser):
    """Backlog, 2026-11-07: frame 005's own blue shift was past 0.5, which the
    server rejects. Turning Nikon's balance off starts the sliders at their end."""
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditColorFeature({lifecycle:true,nikonBalance:{red:.8,blue:-.7}});
          fixture.feature.bind();
          const toggle=fixture.nikonColorBalance;
          toggle.checked=false;toggle.dispatchEvent(new Event('change'));
          await new Promise(resolve=>setTimeout(resolve,0));
          const state=JSON.parse(JSON.stringify(fixture.state.inversion_balance));
          const shown=[fixture.inversionBalanceRedValue.value,fixture.inversionBalanceBlueValue.value];
          fixture.feature.dispose();
          return {state,shown};
        })()
        """
    )

    assert result["state"] == {"nikon": False, "red": 0.5, "blue": -0.5}
    assert result["shown"] == ["0.500", "-0.500"]


def test_a_manual_color_balance_makes_the_image_not_exact(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature({nativeAlgorithms:true});fixture.feature.bind();
          fixture.state.inversion_balance={nikon:false,red:.1,blue:0};
          fixture.feature.syncExactStatus();
          const text=fixture.exactModeStatus.textContent;
          fixture.feature.dispose();return text;
        })()
        """
    )
    assert result == "Modified from exact Nikon · Manual color balance"


def test_a_pipeline_that_is_not_validated_says_so(browser):
    """User direction, 2026-11-13: mark a port no Nikon Scan output was
    compared with as not validated. A change still reads as modified."""
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature({nativeAlgorithms:true,exactNote:'Not compared.'});
          fixture.feature.bind();
          fixture.feature.syncExactStatus();
          const plain={text:fixture.exactModeStatus.textContent,title:fixture.exactModeStatus.title,
            dashed:fixture.exactModeStatus.classList.contains('unvalidated')};
          fixture.state.inversion_balance={nikon:false,red:.1,blue:0};
          fixture.feature.syncExactStatus();
          const changed=fixture.exactModeStatus.textContent;
          fixture.feature.dispose();return {plain,changed};
        })()
        """
    )
    assert result["plain"] == {"text": "Exact Nikon, not validated", "title": "Not compared.", "dashed": True}
    assert result["changed"] == "Modified from exact Nikon · Manual color balance"


def test_reset_all_and_dispose_are_single_and_complete(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature({lifecycle:true});
          fixture.state.curves.red=[[0,0],[.4,.3],[1,1]];
          fixture.state.curves.green=[[0,.1],[1,.9]];
          fixture.state.matrix=[[1,.1,0],[.2,1,0],[0,0,.8]];
          fixture.feature.bind();fixture.feature.bind();fixture.events.length=0;
          fixture.resetAll.click();
          const afterReset={events:[...fixture.events],curves:JSON.parse(JSON.stringify(fixture.state.curves)),
            matrix:JSON.parse(JSON.stringify(fixture.state.matrix)),
            reloadState:fixture.lifecycleSnapshots[0]};
          fixture.feature.dispose();fixture.resetAll.click();fixture.highlightRecovery.click();
          return {afterReset,eventsAfterDispose:[...fixture.events],
            highlightAfterDispose:fixture.state.highlight_recovery};
        })()
        """
    )

    assert result == {
        "afterReset": {
            "events": [["lifecycle", "reload", "reset-all"]],
            "curves": {
                "red": [[0, 0], [1, 1]],
                "green": [[0, 0], [1, 1]],
                "blue": [[0, 0], [1, 1]],
            },
            "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "reloadState": {
                "curves": {
                    "red": [[0, 0], [1, 1]],
                    "green": [[0, 0], [1, 1]],
                    "blue": [[0, 0], [1, 1]],
                },
                "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            },
        },
        "eventsAfterDispose": [["lifecycle", "reload", "reset-all"]],
        "highlightAfterDispose": False,
    }


def test_grey_midpoint_drag_sets_the_channel_gamma_and_adds_no_point(browser):
    # Nikon Scan's Curves triangle: NikonScan4.ds 0x1010cd40 (position) and
    # 0x10110bd0 (drag). User direction 2026-10-09.
    result = browser.evaluate(
        """
        (()=>{
          const math=NkcolorEditPixelsFeature.createPixelMath({evaluate:NkcolorCurveEditor.evaluateCurve,
            curveIsIdentity:()=>false,hueCurveIsIdentity:()=>true});
          const fixture=makeEditColorFeature({curves:{toneValue:math.toneCurveValue,
            toneMidpoint:math.toneMidpointInput,toneGamma:math.toneGammaForMidpoint}});
          fixture.feature.bind();
          const triangleX=()=>Number(fixture.toneMidpoint.firstElementChild.getAttribute('points').split(/[ ,]/)[4]);
          const toInput=x=>(x-30)/260;
          const answer={start:toInput(triangleX())};
          fixture.state.output.curves.master=[[0.2,0],[1,1]];
          fixture.feature.drawToneCurve();
          answer.afterBlack=toInput(triangleX());
          // The curve line is the plot's only path; the reference lines go
          // before it (2026-11-10).
          const curveLine=fixture.tonePlot.querySelector(':scope > path');
          const line=curveLine.getAttribute('d');
          const marker=fixture.toneMidpoint.firstElementChild;
          const at=input=>30+input*260;
          marker.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:3,
            clientX:triangleX(),clientY:300}));
          fixture.tonePlot.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,pointerId:3,
            clientX:at(0.2+0.8*0.25),clientY:300}));
          fixture.tonePlot.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,pointerId:3,
            clientX:at(0.2+0.8*0.25),clientY:300}));
          answer.gamma=fixture.state.output.curve_gamma.master;
          answer.points=fixture.state.output.curves.master;
          answer.afterDrag=toInput(triangleX());
          answer.lineChanged=curveLine.getAttribute('d')!==line;
          answer.commits=fixture.events.filter(item=>item[0]==='commit').map(item=>item[1]);
          answer.otherGamma=fixture.state.output.curve_gamma.red;
          fixture.state.output.curves.master=[[0.2,0],[0.6,1]];
          fixture.feature.drawToneCurve();
          answer.afterWhite=toInput(triangleX());
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result["start"] == pytest.approx(0.5)
    assert result["afterBlack"] == pytest.approx(0.6)
    assert result["gamma"] == pytest.approx(2.0)
    assert result["points"] == [[0.2, 0], [1, 1]]
    assert result["afterDrag"] == pytest.approx(0.4)
    assert result["lineChanged"] is True
    assert result["commits"] == ["curve-gamma"]
    assert result["otherGamma"] == 1
    assert result["afterWhite"] == pytest.approx(0.2 + 0.4 * 0.25)


def test_black_and_white_input_points_stay_two_graph_pixels_apart(browser):
    # Nikon Scan keeps the black input point two graph pixels left of the
    # white one and the white two right of the black (NikonScan4.ds
    # 0x10111a54, 0x10111ef2).
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature();
          fixture.feature.bind();
          const at=input=>30+input*260;
          const axis=index=>fixture.toneAxisHandles.querySelector(`[data-curve-axis="x"][data-curve-index="${index}"]`);
          const drag=(target,from,to)=>{
            target.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:5,clientX:at(from),clientY:305}));
            fixture.tonePlot.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,pointerId:5,clientX:at(to),clientY:305}));
            fixture.tonePlot.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,pointerId:5,clientX:at(to),clientY:305}));
          };
          const answer={};
          fixture.state.output.curves.master=[[0,0],[0.5,1]];fixture.feature.drawToneCurve();
          drag(axis(0),0,0.9);
          answer.black=fixture.state.output.curves.master[0][0];
          fixture.state.output.curves.master=[[0.5,0],[1,1]];fixture.feature.drawToneCurve();
          drag(axis(1),1,0.1);
          answer.white=fixture.state.output.curves.master[1][0];
          fixture.feature.dispose();return answer;
        })()
        """
    )

    assert result["black"] == pytest.approx(0.5 - 2 / 260)
    assert result["white"] == pytest.approx(0.5 + 2 / 260)


def test_curve_point_stays_on_the_curve_with_the_grey_midpoint_moved(browser):
    # User report, 2026-11-13: with the grey midpoint moved, an added point
    # was drawn off the curve, and a drag moved the point but not the curve.
    # Nikon Scan draws an interior point at its stored value plus the gamma
    # term (NikonScan4.ds 0x1010cc67 to 0x1010ccb6) and a drag stores the
    # pointer value minus that term (0x10111e29 to 0x10111e62).
    result = browser.evaluate(
        """
        (()=>{
          const math=NkcolorEditPixelsFeature.createPixelMath({evaluate:NkcolorCurveEditor.evaluateCurve,
            curveIsIdentity:()=>false,hueCurveIsIdentity:()=>true});
          const fixture=makeEditColorFeature({curves:{toneValue:math.toneCurveValue,
            toneMidpoint:math.toneMidpointInput,toneGamma:math.toneGammaForMidpoint,
            tonePointShown:math.tonePointShown,tonePointStored:math.tonePointStored}});
          fixture.feature.bind();
          const gamma=2;
          fixture.state.output.curves.master=[[0,0],[1,1]];
          fixture.state.output.curve_gamma={master:gamma,red:1,green:1,blue:1};
          fixture.feature.drawToneCurve();
          const px=x=>30+260*x,py=y=>290-260*y;
          const fromY=value=>(290-value)/260;
          const curveAt=x=>{
            const d=fixture.tonePlot.querySelector(':scope > path').getAttribute('d');
            const pts=d.split(/[ML]/).filter(Boolean).map(item=>item.trim().split(' ').map(Number));
            const target=px(x);
            for(let i=1;i<pts.length;i+=1){
              if(pts[i][0]>=target){const t=(target-pts[i-1][0])/(pts[i][0]-pts[i-1][0]);
                return fromY(pts[i-1][1]+t*(pts[i][1]-pts[i-1][1]))}
            }
            return null;
          };
          const look=index=>{
            const points=fixture.state.output.curves.master;
            const dot=fixture.tonePlot.querySelectorAll('.curve-handle-dot')[index];
            const x=points[index][0];
            return {x,dot:fromY(Number(dot.getAttribute('cy'))),line:curveAt(x),
              transfer:math.toneCurveValue(points,gamma,x),points:points.map(point=>point.slice())};
          };
          fixture.tonePlot.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0,pointerId:6,
            clientX:px(0.38),clientY:py(0.53)}));
          const added=look(1);
          fixture.tonePlot.dispatchEvent(new PointerEvent('pointermove',{bubbles:true,pointerId:6,
            clientX:px(0.5),clientY:py(0.75)}));
          const dragged=look(1);
          fixture.tonePlot.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,pointerId:6,
            clientX:px(0.5),clientY:py(0.75)}));
          fixture.feature.dispose();
          return {added,dragged};
        })()
        """
    )

    from nkcolor_webui.output_edit import apply_curve_gamma
    from nkcolor_webui.output_edit.curves import evaluate_curve_python

    for name, target in (("added", (0.38, 0.53)), ("dragged", (0.5, 0.75))):
        state = result[name]
        assert state["x"] == pytest.approx(target[0], abs=1e-6)
        # The point is drawn under the pointer, on the drawn curve, and the
        # browser and server transfer functions go through it.
        assert state["dot"] == pytest.approx(target[1], abs=1e-6)
        assert state["line"] == pytest.approx(target[1], abs=2e-3)
        assert state["transfer"] == pytest.approx(target[1], abs=1e-6)
        curve = tuple(tuple(point) for point in state["points"])
        x = np.asarray([state["x"]])
        server = apply_curve_gamma(evaluate_curve_python(x.astype(np.float32), curve), x, curve, 2.0)
        assert float(server[0]) == pytest.approx(target[1], abs=1e-5)


def test_banding_switch_is_disabled_only_on_a_certain_super_fine_scan(browser):
    """User direction, 2026-11-06: disable the switch and say Super Fine and
    one CCD row only when the scan command says Super Fine."""
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditColorFeature({lifecycle:true,setBanding:async enabled=>enabled});
          fixture.feature.bind();
          const box=fixture.bandingCorrection;
          const start={disabled:box.disabled,title:box.title};
          fixture.feature.setBandingAvailability(false);
          const fine={disabled:box.disabled,title:box.title};
          fixture.feature.setBandingAvailability(true);
          const back={disabled:box.disabled,title:box.title};
          box.checked=true;box.dispatchEvent(new Event('change',{bubbles:true}));
          await new Promise(resolve=>setTimeout(resolve,0));
          const afterToggle=box.disabled;
          fixture.feature.dispose();
          return {start,fine,back,afterToggle};
        })()
        """
    )

    assert result["start"] == {"disabled": False, "title": ""}
    assert result["fine"] == {
        "disabled": True,
        "title": "Not available: this scan was made in Super Fine mode, which reads one CCD row, "
                 "so it has no multi-line banding to correct.",
    }
    assert result["back"] == {"disabled": False, "title": ""}
    assert result["afterToggle"] is False


def test_ls5000_black_shows_only_for_an_ls8000_scan_and_rebuilds_nikon(browser):
    """User request, 2026-11-10: the setting shows only for an LS-8000 scan."""
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditColorFeature({lifecycle:true});
          const {feature,state,events}=fixture;
          feature.bind();
          const view=()=>({hidden:fixture.ls5000BlackSection.classList.contains('hidden'),
            clip:fixture.ls5000BlackClip.checked,mix:fixture.ls5000ChannelMix.checked,
            mixDisabled:fixture.ls5000ChannelMix.disabled,
            mixTitle:fixture.ls5000ChannelMixControl.title,payload:feature.ls5000BlackPayload()});
          const start=view();
          state.ls5000_black={clip:true,channel_mix:true};feature.sync();
          const otherScanner=view();
          feature.setLs5000BlackAvailability(true);
          const ls8000=view();
          fixture.ls5000BlackClip.checked=false;
          fixture.ls5000BlackClip.dispatchEvent(new Event('change',{bubbles:true}));
          const clipOff=view();
          const stateAfterClipOff=JSON.parse(JSON.stringify(state.ls5000_black));
          fixture.ls5000BlackClip.checked=true;
          fixture.ls5000BlackClip.dispatchEvent(new Event('change',{bubbles:true}));
          fixture.ls5000ChannelMix.checked=false;
          fixture.ls5000ChannelMix.dispatchEvent(new Event('change',{bubbles:true}));
          const clipOnly=view();
          feature.setLs5000BlackAvailability(false);
          const hiddenAgain=view();
          return {start,otherScanner,ls8000,clipOff,stateAfterClipOff,clipOnly,hiddenAgain,
            events:events.filter(event=>event[2]==='ls5000-black').map(event=>event[1])};
        })()
        """
    )
    assert result["start"]["hidden"] is True
    assert result["start"]["payload"] is None
    assert result["start"]["mixDisabled"] is True
    assert result["start"]["mixTitle"] == "Turn on the LS-8000 black point fix to use the channel mix."
    # A saved choice on another scanner stays saved but is not sent
    assert result["otherScanner"]["hidden"] is True
    assert result["otherScanner"]["clip"] is True
    assert result["otherScanner"]["payload"] is None
    assert result["ls8000"]["hidden"] is False
    assert result["ls8000"]["payload"] == {"clip": True, "channel_mix": True}
    assert result["ls8000"]["mixDisabled"] is False
    assert result["ls8000"]["mixTitle"] == ""
    # The channel mix works only with the clip; its choice is kept
    assert result["clipOff"]["payload"] is None
    assert result["clipOff"]["mixDisabled"] is True
    assert result["stateAfterClipOff"] == {"clip": False, "channel_mix": True}
    assert result["clipOnly"]["payload"] == {"clip": True, "channel_mix": False}
    assert result["hiddenAgain"]["hidden"] is True
    assert result["hiddenAgain"]["payload"] is None
    # Each change saves the edit and rebuilds Nikon's tables
    assert result["events"] == ["commit-batch", "schedule", "rebuild", "settled"] * 3


def test_ls5000_black_marks_the_inversion_as_modified_only_where_it_applies(browser):
    result = browser.evaluate(
        """
        (()=>{
          const changes=NkcolorEditColorFeature.exactDeviations;
          const identity=()=>[[0,0],[1,1]];
          const state={analysis_rect:null,curves:{red:identity(),green:identity(),blue:identity()},
            matrix:[[1,0,0],[0,1,0],[0,0,1]]};
          return {
            off:changes({...state,ls5000_black:{clip:false,channel_mix:true}},{ls5000Black:true}),
            clip:changes({...state,ls5000_black:{clip:true}},{ls5000Black:true}),
            both:changes({...state,ls5000_black:{clip:true,channel_mix:true}},{ls5000Black:true}),
            otherScanner:changes({...state,ls5000_black:{clip:true,channel_mix:true}}),
          };
        })()
        """
    )
    assert result == {
        "off": [],
        "clip": ["LS-8000 black point fix"],
        "both": ["LS-8000 black point fix and channel mix"],
        "otherScanner": [],
    }
