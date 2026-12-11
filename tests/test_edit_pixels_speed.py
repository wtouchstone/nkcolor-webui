"""The fast Edit pixel path gives the reference bytes and does less work.

Reported 2026-10-09: LCH was extremely laggy and curves updated at about
4 frames a second. Measured on a 1200 x 800 frame: a hue-point drag frame took
1160 ms of pixel work plus 282 ms of histogram work; a tone-curve frame took
63 ms plus 89 ms. The colour controls now keep a table per colour, the hue step
keeps its per-colour input across a hue drag, and the histogram buckets of a
colour are kept. These tests pin exact output and the speed-critical reuse.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"


@pytest.fixture(scope="module")
def page():
    with running_blank_browser() as browser:
        browser.socket.settimeout(300)
        for name in ("hue-curve.js", "curve-editor.js", "features/edit-pixels.js"):
            browser.evaluate(f"(0, eval)({json.dumps((STATIC / name).read_text())})")
        browser.evaluate(
            r"""
            globalThis.speedFixture=(()=>{
              const {evaluateCurve}=NkcolorCurveEditor,H=NkcolorHueCurve;
              const curveIsIdentity=points=>points.length>=2&&points[0][0]===0&&points[0][1]===0
                &&points.at(-1)[0]===1&&points.at(-1)[1]===1&&points.every(point=>Math.abs(point[0]-point[1])<1e-12);
              const make=()=>NkcolorEditPixelsFeature.createPixelMath({evaluate:evaluateCurve,curveIsIdentity,
                hueCurveIsIdentity:H.hueCurveIsIdentity});
              const id=()=>[[0,0],[1,1]];
              const base=()=>({curves:{master:id(),red:id(),green:id(),blue:id()},temperature:0,balance:[0,0,0],
                contrast:0,brightness:0,grading:{shadows:[0,0],midtones:[0,0],highlights:[0,0]},
                luminance:0,saturation:0,vibrance:0,hue:0,lch:{lightness:id(),chroma:id(),hue:[],hue_offset:0}});
              let seed=12345;const random=()=>{seed=(Math.imul(seed,1103515245)+12345)>>>0;return seed/4294967296};
              function image(width,height){
                const pixels=new Uint8ClampedArray(width*height*4);
                for(let y=0;y<height;y++)for(let x=0;x<width;x++){
                  const index=(y*width+x)*4,noise=random()*24-12;
                  pixels[index]=255*x/width+noise;pixels[index+1]=255*y/height+noise;
                  pixels[index+2]=128+100*Math.sin(x/17+y/23)+noise;pixels[index+3]=random()<.01?0:255;
                }
                return pixels;
              }
              // The reference: the per-pixel code path, one colour at a time.
              function reference(math,source,output){
                const luts=math.outputLuts(output),offsets=math.gradingOffsets(output),target=new Uint8ClampedArray(source.length);
                for(let index=0;index<source.length;index+=4){
                  if(source[index+3]===0)continue;
                  const red=luts[0][source[index]],green=luts[1][source[index+1]],blue=luts[2][source[index+2]],
                    luma=Math.max(0,Math.min(255,Math.round(.2126*red+.7152*green+.0722*blue)));
                  const rgb=math.applyColorControls(Math.max(0,Math.min(255,Math.round(red+offsets[0][luma]))),
                    Math.max(0,Math.min(255,Math.round(green+offsets[1][luma]))),
                    Math.max(0,Math.min(255,Math.round(blue+offsets[2][luma]))),output);
                  target[index]=rgb[0];target[index+1]=rgb[1];target[index+2]=rgb[2];target[index+3]=255;
                }
                return target;
              }
              function referenceLch(pixels){
                const result={lightness:new Array(256).fill(0),chroma:new Array(256).fill(0),hue:new Array(256).fill(0)};
                for(let index=0;index<pixels.length;index+=4){
                  if(pixels[index+3]===0)continue;
                  const r=pixels[index]/255,g=pixels[index+1]/255,b=pixels[index+2]/255,luma=.2126*r+.7152*g+.0722*b;
                  result.lightness[Math.round(luma*255)]++;
                  result.chroma[Math.round(Math.min(1,Math.hypot(r-luma,b-luma)/Math.SQRT2)*255)]++;
                  result.hue[Math.round(H.rgbHueTurns(r,g,b)*255)]++;
                }
                return result;
              }
              const firstDifference=(a,b)=>{for(let i=0;i<a.length;i++)if(a[i]!==b[i])return i;return -1};
              return {make,base,image,reference,referenceLch,firstDifference};
            })();
            """
        )
        yield browser


def test_fast_colour_controls_match_the_reference_bytes_through_a_drag(page):
    result = page.evaluate(
        r"""
        (()=>{
          const F=speedFixture,math=F.make(),source=F.image(160,120),out=[];
          const steps=[];
          for(let i=0;i<4;i++)steps.push(o=>{o.lch.hue=[[0.1,0,0.15],[0.3,0.1+0.08*i,0.15],[0.62,-0.2,0.2]]});
          for(let i=0;i<3;i++)steps.push(o=>{o.lch.hue=[[0.3,0.4,0.15]];o.lch.hue_offset=0.05*(i+1)});
          steps.push(o=>{o.saturation=0.3;o.vibrance=-0.2});
          steps.push(o=>{o.lch.lightness=[[0,0],[0.5,0.62],[1,1]];o.lch.chroma=[[0,0],[0.3,0.45],[1,1]]});
          steps.push(o=>{o.curves.red=[[0,0.03],[0.5,0.45],[1,1]];o.hue=0.1;o.luminance=0.2;
            o.lch.hue=[[0.2,0.3,0.2],[0.7,-0.3,0.25]];o.grading.shadows=[200,0.4]});
          steps.push(o=>{o.curves.master=[[0,0],[0.4,0.55],[1,1]];o.saturation=0.1});
          steps.push(o=>{o.curves.master=[[0,0],[0.4,0.6],[1,1]];o.saturation=0.1});
          steps.push(()=>{});
          for(const step of steps){
            const output=F.base();step(output);
            const fast=new Uint8ClampedArray(source.length);
            math.editPixels(source,fast,math.outputLuts(output),math.gradingOffsets(output),output);
            const expected=F.reference(math,source,output);
            const analysis=math.analyze(source,output);
            out.push({pixel:F.firstDifference(fast,expected),
              lch:JSON.stringify(analysis.lchHistograms)===JSON.stringify(F.referenceLch(expected)),
              source:JSON.stringify(analysis.sourceHistograms)===JSON.stringify(math.countRgbHistograms(source))});
          }
          return out;
        })()
        """
    )
    assert result == [{"pixel": -1, "lch": True, "source": True}] * len(result)


def test_fast_encode_matches_the_direct_calculation_at_every_step(page):
    result = page.evaluate(
        r"""
        (()=>{
          const H=NkcolorHueCurve,encode=v=>{const c=Math.max(0,Math.min(1,v));
            return c<=0.0031308?c*12.92:1.055*c**(1/2.4)-0.055};
          const direct=v=>Math.round(Math.max(0,Math.min(1,encode(v)))*255);
          let bad=0;
          for(let code=0;code<256;code++){
            const v=(code+0.5)/255,linear=v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4;
            for(const delta of [-1e-9,-1e-13,-1e-16,0,1e-16,1e-13,1e-9]){
              const x=linear+delta;if(H.encodeByte(x)!==direct(x))bad++;
            }
          }
          for(let i=0;i<=200000;i++){const x=-0.05+1.1*i/200000;if(H.encodeByte(x)!==direct(x))bad++}
          if(!Object.is(H.encodeByte(NaN),direct(NaN)))bad++;
          return bad;
        })()
        """
    )
    assert result == 0


def test_a_hue_drag_frame_does_far_less_work_than_the_reference(page):
    result = page.evaluate(
        r"""
        (()=>{
          const F=speedFixture,math=F.make(),source=F.image(600,400),target=new Uint8ClampedArray(source.length);
          const frame=i=>{const o=F.base();o.lch.hue=[[0.1,0,0.15],[0.3,0.1+0.01*i,0.15],[0.6,0,0.15]];return o};
          let output=frame(0);
          math.editPixels(source,target,math.outputLuts(output),math.gradingOffsets(output),output);
          let fast=Infinity;
          for(let i=1;i<6;i++){output=frame(i);const t=performance.now();
            math.editPixels(source,target,math.outputLuts(output),math.gradingOffsets(output),output);
            fast=Math.min(fast,performance.now()-t)}
          let slow=Infinity;
          for(let i=0;i<2;i++){const t=performance.now();F.reference(math,source,frame(10+i));slow=Math.min(slow,performance.now()-t)}
          return {fast,slow};
        })()
        """
    )
    assert result["fast"] < 0.4 * result["slow"], result


def test_an_output_edit_reuses_the_base_and_a_base_setting_fetches_a_new_one(page):
    result = page.evaluate(
        r"""
        (async()=>{
          const canvas=document.createElement('canvas');let payload=null;let pixels='a:one';const requests=[];
          const id=()=>[[0,0],[1,1]];
          const edit=()=>({curves:{red:id(),green:id(),blue:id()},matrix:[[1,0,0],[0,1,0],[0,0,1]],light:'tungsten',
            analysis_rect:null,density_bounds:null,output:{curves:{master:id()}},cms:true,highlight_recovery:false,
            enhancement:{gem:0,roc:0,dee:{enabled:false}},infrared_dust:'off',edit_preview_pixels:1800,quality:'display'});
          const feature=new NkcolorEditPixelsFeature.EditPixelsFeature({
            elements:{liveCanvas:canvas},objectUrls:{set:()=>'',delete:()=>true},
            curves:{evaluate:NkcolorCurveEditor.evaluateCurve,curveIsIdentity:()=>true,hueCurveIsIdentity:NkcolorHueCurve.hueCurveIsIdentity},
            services:{createBaseImage:()=>new Image(),basePayload:()=>payload,
              requestBase:async value=>{requests.push(value);return{clientPixels:{rgba:new ArrayBuffer(16),width:2,height:2}}},
              output:()=>({}),geometry:()=>({}),cropGeometry:()=>null,outputSize:(w,h)=>[w,h],
              createCanvas:()=>document.createElement('canvas'),activeId:()=>'a',pixelsKey:()=>pixels,densityBounds:()=>null,
              requestProbe:async()=>({}),schedule:()=>{}},
          });
          payload=edit();await feature.ensureBase(false);
          payload=edit();payload.output.curves.master=[[0,0],[0.5,0.7],[1,1]];await feature.ensureBase(false);
          const afterOutput=requests.length;
          payload=edit();payload.enhancement.roc=2;await feature.ensureBase(false);
          const afterRoc=requests.length;
          payload=edit();payload.infrared_dust='on';await feature.ensureBase(false);
          const afterDust=requests.length;
          // A base made outside ensureBase (a pre-calibration rebuild) with the
          // shared key is reused by the next settled output edit.
          payload=edit();payload.curves.red=[[0,0],[0.5,0.6],[1,1]];
          feature.acceptClientBase({rgba:new ArrayBuffer(16),width:2,height:2},feature.baseKeyFor(payload,false));
          payload.output.curves.master=[[0,0],[0.3,0.4],[1,1]];await feature.ensureBase(false);
          const afterRebuild=requests.length;
          // A rescan writes the same file: same frame ID and settings, new
          // scan pixels (2026-12-02: "every scan is showing me the same image")
          pixels='a:two';await feature.ensureBase(false);
          return {afterOutput,afterRoc,afterDust,afterRebuild,afterRescan:requests.length};
        })()
        """
    )
    assert result == {"afterOutput": 1, "afterRoc": 2, "afterDust": 3, "afterRebuild": 3, "afterRescan": 4}
