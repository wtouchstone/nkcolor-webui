"""Real-browser checks for the isolated Edit pixel service."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "edit-pixels.js"
HUE_MODULE = STATIC / "hue-curve.js"
CROP_MODULE = STATIC / "crop-geometry.js"


@pytest.fixture(scope="module")
def browser():
    with running_browser(wait_for_app=False) as page:
        page.evaluate(f"(0, eval)({json.dumps(HUE_MODULE.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(CROP_MODULE.read_text())})")
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.makeEditPixelsFixture=()=>{
              document.body.replaceChildren();
              const identity=()=>[[0,0],[1,1]],hueIdentity=()=>[];
              const evaluate=(points,x)=>{
                if(x<=points[0][0])return points[0][1];
                for(let index=1;index<points.length;index++){
                  const right=points[index];
                  if(x<=right[0]){const left=points[index-1],span=right[0]-left[0];
                    return span<=0?right[1]:left[1]+(right[1]-left[1])*(x-left[0])/span}
                }
                return points.at(-1)[1];
              };
              const curveIsIdentity=points=>points.length>=2&&points[0][0]===0&&points[0][1]===0
                &&points.at(-1)[0]===1&&points.at(-1)[1]===1
                &&points.every(point=>Math.abs(point[0]-point[1])<1e-12);
              const {hueCurveIsIdentity}=globalThis.NkcolorHueCurve;
              const output={curves:{master:identity(),red:identity(),green:identity(),blue:identity()},
                temperature:0,balance:[0,0,0],contrast:0,brightness:0,
                grading:{shadows:[0,0],midtones:[0,0],highlights:[0,0]},
                luminance:0,saturation:0,vibrance:0,hue:0,
                lch:{lightness:identity(),chroma:identity(),hue:hueIdentity()}};
              const base=document.createElement('canvas');base.width=4;base.height=2;
              Object.defineProperties(base,{naturalWidth:{get:()=>base.width},naturalHeight:{get:()=>base.height}});
              const basePixels=new Uint8ClampedArray([
                10,20,30,255, 40,50,60,255, 70,80,90,255, 100,110,120,255,
                130,140,150,255, 160,170,180,255, 190,200,210,255, 220,230,240,255,
              ]);
              base.getContext('2d').putImageData(new ImageData(basePixels,4,2),0,0);
              const liveCanvas=document.createElement('canvas'),liveContainer=document.createElement('div');
              liveContainer.append(liveCanvas);document.body.append(base,liveContainer);
              let baseKey='base-a',geometry={quarter_turns:0,flip_horizontal:false,
                flip_vertical:false,rotation:0},cropGeometry={real_crop:[.25,0,.75,1]},
                activeId='capture-a',densityBounds=[[0,1],[0,1],[0,1]];
              const scheduled=[],histograms=[],toneProbes=[],densityProbes=[],timings=[],requests=[];
              const resolvers=[],rejecters=[];
              const feature=new NkcolorEditPixelsFeature.EditPixelsFeature({
                elements:{liveCanvas,liveContainer},liveLimit:1200,histogramLimit:512,
                curves:{evaluate,curveIsIdentity,hueCurveIsIdentity},
                services:{baseImage:()=>base,baseKey:()=>baseKey,output:()=>output,
                  geometry:()=>geometry,cropGeometry:()=>cropGeometry,
                  outputSize:(width,height,current)=>current.quarter_turns%2?[height,width]:[width,height],
                  createCanvas:()=>document.createElement('canvas'),
                  activeId:()=>activeId,densityBounds:()=>densityBounds,
                  requestProbe:payload=>new Promise((resolve,reject)=>{
                    requests.push(payload);resolvers.push(resolve);rejecters.push(reject)}),
                  setHistograms:value=>histograms.push(value),clearHistograms:()=>histograms.push(null),
                  setToneProbe:value=>toneProbes.push(value),setDensityProbe:value=>densityProbes.push(value),
                  recordTiming:(...values)=>timings.push(values),now:()=>100,
                  schedule:callback=>scheduled.push(callback)},
              });
              return {feature,output,base,basePixels,liveCanvas,liveContainer,scheduled,histograms,
                toneProbes,densityProbes,timings,requests,resolvers,rejecters,evaluate,curveIsIdentity,
                hueCurveIsIdentity,setBaseKey:value=>{baseKey=value},setGeometry:value=>{geometry=value},
                setCrop:value=>{cropGeometry=value},setActive:value=>{activeId=value},
                setBounds:value=>{densityBounds=value},flush:()=>{while(scheduled.length)scheduled.shift()()}};
            };
            """
        )
        yield page


def test_constructor_requires_only_pixel_dependencies(browser):
    result = browser.evaluate(
        """
        (()=>{
          const canvas=document.createElement('canvas');
          try{new NkcolorEditPixelsFeature.EditPixelsFeature({elements:{liveCanvas:canvas}})}
          catch(error){return error.message}
          return '';
        })()
        """
    )

    assert result == "EditPixelsFeature needs a baseImage function."


def test_identity_and_straight_points_preserve_every_output_byte_and_bin(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditPixelsFixture(),math=fixture.feature.math;
          const straight=[[0,0],[.2,.2],[.5,.5],[.8,.8],[1,1]];
          for(const name of ['master','red','green','blue'])fixture.output.curves[name]=straight.map(point=>[...point]);
          const source=new Uint8ClampedArray(256*4);
          for(let code=0;code<256;code++){
            const index=code*4;source[index]=code;source[index+1]=255-code;
            source[index+2]=(code*37)%256;source[index+3]=code%17?255:0;
          }
          const edited=new Uint8ClampedArray(source.length),counts=[0,1,2,3].map(()=>new Uint32Array(256));
          math.editPixels(source,edited,math.outputLuts(fixture.output),
            math.gradingOffsets(fixture.output),fixture.output,counts);
          const analysis=math.analyze(source,fixture.output);
          return {source:Array.from(source),edited:Array.from(edited),
            counts:counts.map(values=>Array.from(values)),analysis};
        })()
        """
    )

    source = result["source"]
    expected = source[:]
    for index in range(0, len(expected), 4):
        if expected[index + 3] == 0:
            expected[index : index + 4] = [0, 0, 0, 0]
    assert result["edited"] == expected

    expected_counts = [[0] * 256 for _ in range(4)]
    for index in range(0, len(expected), 4):
        if expected[index + 3] == 0:
            continue
        red, green, blue = expected[index : index + 3]
        expected_counts[0][red] += 1
        expected_counts[1][green] += 1
        expected_counts[2][blue] += 1
        expected_counts[3][round(0.2126 * red + 0.7152 * green + 0.0722 * blue)] += 1
    assert result["counts"] == expected_counts
    assert result["analysis"]["sourceHistograms"]["red"] == expected_counts[0]
    assert result["analysis"]["liveHistograms"]["green"] == expected_counts[1]
    assert result["analysis"]["liveHistograms"]["blue"] == expected_counts[2]
    assert result["analysis"]["liveHistograms"]["white"] == expected_counts[3]


def test_all_color_math_matches_the_pre_extraction_functions(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditPixelsFixture(),math=fixture.feature.math,output=fixture.output;
          output.curves.master=[[0,0],[.32,.21],[.73,.84],[1,1]];
          output.curves.red=[[0,0],[.44,.51],[1,1]];
          output.curves.green=[[0,0],[.58,.46],[1,1]];
          output.curves.blue=[[0,0],[.35,.29],[1,1]];
          output.temperature=.17;output.balance=[.11,-.07,.05];output.contrast=.13;output.brightness=-.09;
          output.grading={shadows:[35,.21],midtones:[190,.16],highlights:[280,.12]};
          output.luminance=.08;output.saturation=.19;output.vibrance=-.12;output.hue=.07;
          output.lch.lightness=[[0,0],[.4,.33],[1,1]];
          output.lch.chroma=[[0,0],[.6,.72],[1,1]];
          output.lch.hue=[[.31,.32,.2],[.72,-.22,.15]];
          const source=new Uint8ClampedArray(1024);
          for(let index=0;index<source.length;index+=4){const pixel=index/4;
            source[index]=(pixel*53+7)%256;source[index+1]=(pixel*97+19)%256;
            source[index+2]=(pixel*193+31)%256;source[index+3]=pixel%29?255:0}
          const target=new Uint8ClampedArray(source.length);
          math.editPixels(source,target,math.outputLuts(output),math.gradingOffsets(output),output);
          const analysis=math.analyze(source,output);
          return crypto.subtle.digest('SHA-256',target).then(buffer=>({
            bytes:Array.from(target),digest:[...new Uint8Array(buffer)].map(value=>value.toString(16).padStart(2,'0')).join(''),
            source:analysis.sourceHistograms,live:analysis.liveHistograms,lch:analysis.lchHistograms,
            clipping:analysis.clipping,
          }));
        })()
        """
    )

    assert len(result["bytes"]) == 1024
    assert result["digest"] == "0357f0c973fe6af3471a3211da39a46e6d544166107fc955ca35fcfc59ca5f6d"
    assert sum(result["source"]["white"]) == 247
    assert sum(result["live"]["red"]) == 247
    assert sum(result["lch"]["lightness"]) == 247
    assert sum(result["lch"]["chroma"]) == 247
    assert sum(result["lch"]["hue"]) == 247
    assert result["clipping"] == {
        "total": 247,
        "shadows": [80, 52, 14],
        "highlights": [49, 35, 54],
        "anyShadows": 146,
        "anyHighlights": 135,
    }


def test_live_preview_and_crop_histogram_use_stable_sources(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditPixelsFixture(),feature=fixture.feature;
          const prepared=feature.prepareLiveBase(),queuedAfterPrepare=fixture.scheduled.length;
          const firstQueue=feature.queueLive(),secondQueue=feature.queueLive();fixture.flush();
          const crop=Array.from(feature.cropPixels()),same=feature.cropPixels()===feature.cropBasePixels;
          const sample=feature.sampleTone([.75,.75]);
          return {prepared,queuedAfterPrepare,firstQueue,secondQueue,
            live:Array.from(fixture.liveCanvas.getContext('2d').getImageData(0,0,4,2).data),
            liveClass:fixture.liveContainer.classList.contains('live'),crop,same,sample,
            histogramCount:fixture.histograms.length,timingNames:fixture.timings.map(item=>item[0])};
        })()
        """
    )

    assert result == {
        "prepared": True,
        "queuedAfterPrepare": 1,
        "firstQueue": True,
        "secondQueue": False,
        "live": [
            10, 20, 30, 255, 40, 50, 60, 255, 70, 80, 90, 255, 100, 110, 120, 255,
            130, 140, 150, 255, 160, 170, 180, 255, 190, 200, 210, 255, 220, 230, 240, 255,
        ],
        "liveClass": True,
        "crop": [40, 50, 60, 255, 70, 80, 90, 255, 160, 170, 180, 255, 190, 200, 210, 255],
        "same": True,
        "sample": {"source": [190, 200, 210], "live": [190, 200, 210], "beforeHue": [190, 200, 210]},
        "histogramCount": 2,
        "timingNames": ["histogram render", "live color frame", "histogram render"],
    }


def test_probe_queue_rejects_stale_results_and_clear_disposes_state(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditPixelsFixture(),feature=fixture.feature;feature.prepareLiveBase();fixture.flush();
          feature.queueProbe([.1,.1]);feature.queueProbe([.9,.9]);
          const before={requests:fixture.requests.map(item=>item.point),tones:[...fixture.toneProbes]};
          fixture.resolvers[0]({capture_id:'capture-a',density:[.1,.2,.3]});await Promise.resolve();await Promise.resolve();
          const afterFirst={requests:fixture.requests.map(item=>item.point),density:[...fixture.densityProbes]};
          fixture.resolvers[1]({capture_id:'capture-a',density:[.7,.8,.9]});await Promise.resolve();await Promise.resolve();
          const afterSecond=[...fixture.densityProbes];
          feature.clearProbe();feature.dispose();
          return {before,afterFirst,afterSecond,finalTone:fixture.toneProbes.at(-1),
            finalDensity:fixture.densityProbes.at(-1),canvas:[fixture.liveCanvas.width,fixture.liveCanvas.height],
            histograms:fixture.histograms.at(-1)};
        })()
        """
    )

    assert result["before"]["requests"] == [[0.1, 0.1]]
    assert len(result["before"]["tones"]) == 2
    assert result["afterFirst"] == {"requests": [[0.1, 0.1], [0.9, 0.9]], "density": []}
    assert result["afterSecond"] == [[0.7, 0.8, 0.9]]
    assert result["finalTone"] is None
    assert result["finalDensity"] is None
    assert result["canvas"] == [0, 0]
    assert result["histograms"] is None


def test_failed_probe_does_not_block_the_latest_request(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditPixelsFixture(),feature=fixture.feature;feature.prepareLiveBase();fixture.flush();
          feature.queueProbe([.2,.2]);feature.queueProbe([.8,.8]);
          fixture.rejecters[0](new Error('probe failed'));await Promise.resolve();await Promise.resolve();
          const afterFailure=fixture.requests.map(item=>item.point);
          fixture.resolvers[1]({capture_id:'capture-a',density:[.4,.5,.6]});
          await Promise.resolve();await Promise.resolve();
          const answer={afterFailure,density:[...fixture.densityProbes]};feature.dispose();return answer;
        })()
        """
    )

    assert result == {
        "afterFailure": [[0.2, 0.2], [0.8, 0.8]],
        "density": [[0.4, 0.5, 0.6]],
    }


def test_base_preview_cache_hit_invalidation_and_disposal(browser):
    result = browser.evaluate(
        """
        (async()=>{
          document.body.replaceChildren();
          const liveCanvas=document.createElement('canvas');
          const requests=[],images=[],timings=[],urlEvents=[];
          let prepares=0,revision=1,highlightRecovery=false;
          const feature=new NkcolorEditPixelsFeature.EditPixelsFeature({
            elements:{liveCanvas},
            curves:{evaluate:(points,x)=>x,curveIsIdentity:()=>true,hueCurveIsIdentity:()=>true},
            objectUrls:{
              set:(key,blob)=>{const url=`blob:${blob.size}`;urlEvents.push(['set',key,url]);return url},
              delete:key=>{urlEvents.push(['delete',key]);return true},
            },
            services:{
              createBaseImage:()=>{const image={complete:false,naturalWidth:4,naturalHeight:2,
                src:'',decode:async()=>{image.complete=true;image.decodes=(image.decodes||0)+1}};
                images.push(image);return image},
              basePayload:original=>({curves:{revision},matrix:[[1]],density_bounds:[[0,1]],
                cms:true,highlight_recovery:highlightRecovery,original,quality:'display'}),
              requestBase:async payload=>{requests.push(payload);return{blob:async()=>new Blob(['base'])}},
              output:()=>({curves:{},grading:{}}),geometry:()=>({}),cropGeometry:()=>null,
              outputSize:(width,height)=>[width,height],createCanvas:()=>document.createElement('canvas'),
              activeId:()=>null,densityBounds:()=>null,requestProbe:async()=>({}),
              recordTiming:(...values)=>timings.push(values),now:()=>100,
              schedule:callback=>callback(),
            },
          });
          feature.prepareLiveBase=()=>{prepares++;return true};
          await Promise.all([feature.ensureBase(false),feature.ensureBase(false)]);
          const first={requests:requests.length,images:images.length,decodes:images[0].decodes,
            prepares,key:feature.baseKey,url:feature.baseUrl};
          await feature.ensureBase(false);
          const cached={requests:requests.length,images:images.length,prepares};
          highlightRecovery=true;await feature.ensureBase(false);
          const recovery={requests:requests.length,images:images.length,prepares,key:feature.baseKey};
          feature.invalidateBase();revision=2;await feature.ensureBase(false);
          const invalidated={requests:requests.length,images:images.length,prepares,key:feature.baseKey};
          feature.dispose();
          return {first,cached,recovery,invalidated,timings,urlEvents,src:feature.baseImage?.src||''};
        })()
        """
    )

    assert result["first"]["requests"] == 1
    assert result["first"]["images"] == 1
    assert result["first"]["decodes"] == 1
    assert result["first"]["prepares"] == 1
    assert result["first"]["url"] == "blob:4"
    assert json.loads(result["first"]["key"]) == {
        # The open frame's scan pixels (2026-12-02); this feature has no source
        "pixels": None,
        "curves": {"revision": 1},
        "matrix": [[1]],
        "shadow_rolloff": False,
        "analysis_rect": None,
        "density_bounds": [[0, 1]],
        "cms": True,
        "highlight_recovery": False,
        "enhancement": None,
        "infrared_dust": None,
        "inversion_balance": None,
        "ls5000_black": None,
        "edit_preview_pixels": None,
        "original": False,
    }
    assert result["cached"] == {"requests": 1, "images": 1, "prepares": 1}
    assert result["recovery"]["requests"] == 2
    assert result["recovery"]["images"] == 2
    assert result["recovery"]["prepares"] == 2
    assert '"highlight_recovery":true' in result["recovery"]["key"]
    assert result["invalidated"]["requests"] == 3
    assert result["invalidated"]["images"] == 3
    assert result["invalidated"]["prepares"] == 3
    assert result["first"]["key"] != result["invalidated"]["key"]
    assert [item[0] for item in result["timings"]] == [
        "editor base fetch and decode",
        "editor base fetch and decode",
        "editor base fetch and decode",
    ]
    assert result["urlEvents"][-1] == ["delete", "editor-base"]
    assert result["src"] == ""


def test_prepare_histograms_loads_a_base_before_it_queues(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makeEditPixelsFixture(),calls=[];
          fixture.feature.ensureBase=async original=>{calls.push(['base',original]);return true};
          fixture.feature.queueHistograms=()=>{calls.push(['histogram']);return true};
          const ready=await fixture.feature.prepareHistograms(true);
          fixture.feature.ensureBase=async()=>false;
          const stale=await fixture.feature.prepareHistograms(false);
          return{ready,stale,calls,lastHistogram:fixture.histograms.at(-1)};
        })()
        """
    )

    assert result == {
        "ready": True,
        "stale": False,
        "calls": [["base", True], ["histogram"]],
        "lastHistogram": None,
    }


def test_stale_base_preview_load_cannot_replace_the_latest_image(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const liveCanvas=document.createElement('canvas'),pending=[],images=[],sets=[];
          let revision=1,prepares=0;
          const feature=new NkcolorEditPixelsFeature.EditPixelsFeature({
            elements:{liveCanvas},
            curves:{evaluate:(points,x)=>x,curveIsIdentity:()=>true,hueCurveIsIdentity:()=>true},
            objectUrls:{set:(key,blob)=>{sets.push(blob.size);return`blob:${blob.size}`},delete:()=>true},
            services:{
              createBaseImage:()=>{const image={complete:false,naturalWidth:4,naturalHeight:2,
                src:'',decode:async()=>{image.complete=true}};images.push(image);return image},
              basePayload:original=>({curves:{revision},matrix:[[1]],density_bounds:[[0,1]],
                cms:true,highlight_recovery:false,original}),
              requestBase:payload=>new Promise(resolve=>pending.push({payload,resolve})),
              output:()=>({curves:{},grading:{}}),geometry:()=>({}),cropGeometry:()=>null,
              outputSize:(width,height)=>[width,height],createCanvas:()=>document.createElement('canvas'),
              activeId:()=>null,densityBounds:()=>null,requestProbe:async()=>({}),schedule:callback=>callback(),
            },
          });
          feature.prepareLiveBase=()=>{prepares++;return true};
          const oldLoad=feature.ensureBase(false);revision=2;const newLoad=feature.ensureBase(false);
          pending[1].resolve({blob:async()=>new Blob(['newer'])});await newLoad;
          pending[0].resolve({blob:async()=>new Blob(['old'])});await oldLoad;
          const answer={requests:pending.map(item=>item.payload.curves.revision),sets,
            imageCount:images.length,src:feature.baseImage.src,key:feature.baseKey,prepares};
          feature.dispose();return answer;
        })()
        """
    )

    assert result["requests"] == [1, 2]
    assert result["sets"] == [5]
    assert result["imageCount"] == 1
    assert result["src"] == "blob:5"
    assert '"revision":2' in result["key"]
    assert result["prepares"] == 1


def test_viewer_binding_maps_moves_clears_leave_and_detaches_on_dispose(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditPixelsFixture(),viewer=document.createElement('div'),moves=[],clears=[];
          document.body.append(viewer);
          fixture.feature.queueProbe=point=>{moves.push(point);return true};
          fixture.feature.clearProbe=()=>{clears.push('clear')};
          fixture.feature.bindViewer(viewer,event=>event.clientX>0?[event.clientX,event.clientY]:null);
          viewer.dispatchEvent(new PointerEvent('pointermove',{clientX:4,clientY:7}));
          viewer.dispatchEvent(new PointerEvent('pointermove',{clientX:0,clientY:9}));
          viewer.dispatchEvent(new PointerEvent('pointerleave'));
          const before={moves:[...moves],clears:clears.length};
          fixture.feature.dispose();
          viewer.dispatchEvent(new PointerEvent('pointermove',{clientX:8,clientY:3}));
          viewer.dispatchEvent(new PointerEvent('pointerleave'));
          return {before,after:{moves:[...moves],clears:clears.length}};
        })()
        """
    )

    assert result == {
        "before": {"moves": [[4, 7]], "clears": 2},
        "after": {"moves": [[4, 7]], "clears": 3},
    }


def test_the_hover_reads_the_full_size_pixel_under_the_pointer(browser):
    """User report, 2026-11-18: zoomed in on the film base, the readout showed
    the sky next to it. It read the histogram's 512 pixel copy of the crop."""
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makeEditPixelsFixture(),feature=fixture.feature;
          // A 2048 by 6 image: a 2 pixel strip at columns 1001-1002, a ramp elsewhere
          const width=2048,height=6,pixels=new Uint8ClampedArray(width*height*4);
          for(let y=0;y<height;y++)for(let x=0;x<width;x++){const i=(y*width+x)*4;
            const strip=x>=1001&&x<1003;pixels[i]=strip?250:x%200;pixels[i+1]=strip?5:y*40;pixels[i+2]=(x*7+y)%256;pixels[i+3]=255}
          fixture.base.width=width;fixture.base.height=height;
          fixture.base.getContext('2d').putImageData(new ImageData(pixels,width,height),0,0);
          fixture.setCrop({real_crop:[0,0,1,1]});fixture.setBaseKey('wide');
          const strip=feature.sampleTone([1001.5/width,.5]).source;
          // Every turn and flip: the read is the source pixel under the point,
          // found by undoing the canvas transform of cropPixels
          const mismatches=[],crop=[.1,.2,.9,.8];
          for(const geometry of [
            {quarter_turns:0,flip_horizontal:false,flip_vertical:false,rotation:0},
            {quarter_turns:1,flip_horizontal:false,flip_vertical:false,rotation:0},
            {quarter_turns:2,flip_horizontal:true,flip_vertical:false,rotation:0},
            {quarter_turns:3,flip_horizontal:false,flip_vertical:true,rotation:0},
          ]){
            fixture.setGeometry(geometry);fixture.setCrop({real_crop:crop});
            const turned=geometry.quarter_turns%2,ow=turned?height:width,oh=turned?width:height;
            for(const point of [[.1,.3],[.5,.5],[.73,.61],[.99,.01]]){
              const X=Math.floor(crop[0]*ow+point[0]*(crop[2]-crop[0])*ow)+.5,Y=Math.floor(crop[1]*oh+point[1]*(crop[3]-crop[1])*oh)+.5;
              const dx=(X-ow/2)*(geometry.flip_horizontal?-1:1),dy=(Y-oh/2)*(geometry.flip_vertical?-1:1);
              const angle=geometry.quarter_turns*Math.PI/2,c=Math.round(Math.cos(angle)),s=Math.round(Math.sin(angle));
              const sx=Math.floor(dx*c-dy*s+width/2),sy=Math.floor(dx*s+dy*c+height/2),i=(sy*width+sx)*4;
              const read=Array.from(feature.pointPixel(point).slice(0,3)),source=[pixels[i],pixels[i+1],pixels[i+2]];
              if(read.join()!==source.join())mismatches.push({geometry:geometry.quarter_turns,point,read,source});
            }
          }
          return {strip,mismatches};
        })()
        """
    )

    assert result["strip"] == [250, 5, (1001 * 7 + 3) % 256]
    assert result["mismatches"] == []


def test_full_detail_keeps_every_pixel_of_a_server_base(browser):
    """User report (2026-11-21): "full resolution previews are low
    resolution, but only sometimes". A Full detail base from the server was
    cut to the live limit; a base from the browser never was."""
    result = browser.evaluate(
        """
        (async()=>{
          document.body.replaceChildren();
          const liveCanvas=document.createElement('canvas');
          let resolution='fast';
          const feature=new NkcolorEditPixelsFeature.EditPixelsFeature({
            elements:{liveCanvas},liveLimit:2,
            curves:{evaluate:(points,x)=>x,curveIsIdentity:()=>true,hueCurveIsIdentity:()=>true},
            objectUrls:{set:(key,blob)=>`blob:${blob.size}`,delete:()=>true},
            services:{
              createBaseImage:()=>{const image=document.createElement('canvas');image.width=4;image.height=2;
                Object.defineProperties(image,{naturalWidth:{get:()=>4},naturalHeight:{get:()=>2}});
                image.decode=async()=>{image.complete=true};return image},
              basePayload:original=>({curves:{},matrix:[[1]],density_bounds:[[0,1]],cms:false,
                preview_resolution:resolution,original,quality:'display'}),
              requestBase:async()=>({blob:async()=>new Blob(['base'])}),
              output:()=>({curves:{},grading:{}}),geometry:()=>({}),cropGeometry:()=>null,
              outputSize:(width,height)=>[width,height],createCanvas:()=>document.createElement('canvas'),
              activeId:()=>null,densityBounds:()=>null,requestProbe:async()=>({}),
              recordTiming:()=>{},now:()=>100,schedule:callback=>callback(),
            },
          });
          feature.queueHistograms=()=>{};
          await feature.ensureBase(false);
          const fast=[liveCanvas.width,liveCanvas.height];
          resolution='full';feature.invalidateBase();await feature.ensureBase(false);
          const full=[liveCanvas.width,liveCanvas.height];
          resolution='fast';feature.invalidateBase();await feature.ensureBase(false);
          const back=[liveCanvas.width,liveCanvas.height];
          feature.dispose();
          return {fast,full,back};
        })()
        """
    )

    assert result == {"fast": [2, 1], "full": [4, 2], "back": [2, 1]}


def test_hdr_highlight_recovery_uses_unrotated_crop_and_updates_histograms(browser):
    result = browser.evaluate(
        """
        (() => {
          const {EditPixelsFeature} = globalThis.NkcolorEditPixelsFeature;
          const {geometryMetadata} = globalThis.NkcolorCropGeometry;
          // 16x16 unrotated image, rotated 180 deg (quarter_turns=2).
          // Top 4 unrotated rows (y in 0..4) are bright border (scale=2.4),
          // while the cropped photo (unrotated y in 4..16, rotated y in 0..12)
          // has uniform grey=240 and scale=1.0.
          const width = 16, height = 16;
          const geometry = {
            quarter_turns: 2,
            flip_horizontal: false,
            flip_vertical: false,
            rotation: 0,
            crop: [0, 0, 1, 0.75],
            crop_modified: true,
            autocrop: false,
            autocrop_buffer: 0,
            debug_crop: false,
          };
          const cropGeometry = geometryMetadata(geometry, [0, 0, 1, 1], [height, width]);
          const liveCanvas = document.createElement('canvas');
          let recoveryOn = true;
          let lastHistograms = null;
          const seenCropBounds = [];
          const identityOutput = {
            curves: {
              master: [[0, 0], [1, 1]],
              red: [[0, 0], [1, 1]],
              green: [[0, 0], [1, 1]],
              blue: [[0, 0], [1, 1]],
            },
            temperature: 0,
            balance: [0, 0, 0],
            contrast: 0,
            brightness: 0,
            grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]},
            luminance: 0,
            saturation: 0,
            vibrance: 0,
            hue: 0,
            lch: {lightness: [[0, 0], [1, 1]], chroma: [[0, 0], [1, 1]], hue: [], hue_offset: 0},
          };
          const feature = new EditPixelsFeature({
            elements: {liveCanvas},
            curves: {
              evaluate: (_points, x) => x,
              curveIsIdentity: () => true,
              hueCurveIsIdentity: () => true,
            },
            services: {
              createBaseImage: () => new Image(),
              output: () => identityOutput,
              highlightRecovery: () => recoveryOn,
              geometry: () => geometry,
              cropGeometry: () => cropGeometry,
              outputSize: (w, h) => [w, h],
              createCanvas: () => document.createElement('canvas'),
              activeId: () => 'hdr-rot-test',
              densityBounds: () => null,
              requestProbe: async () => ({}),
              setHistograms: value => { lastHistograms = value; },
              clearHistograms: () => { lastHistograms = null; },
              recordTiming: () => {},
              now: () => 100,
              schedule: callback => callback(),
            },
          });
          // Attach an HDR math hook that records the bounds it received and
          // scales pixel brightness down whenever max scale in those bounds > 1.
          feature.math = {
            ...feature.math,
            hdrOutputLuts: () => null,
            editPixelsHdr: (src, scale, w, h, crop, _luts, _offsets, _output, target) => {
              seenCropBounds.push(crop.slice());
              const x0 = Math.floor(crop[0] * w), x1 = Math.ceil(crop[2] * w);
              const y0 = Math.floor(crop[1] * h), y1 = Math.ceil(crop[3] * h);
              let peak = 1.0;
              for (let y = y0; y < y1; y++) {
                for (let x = x0; x < x1; x++) {
                  const s = scale ? scale[y * w + x] : 1.0;
                  if (s > peak) peak = s;
                }
              }
              // Simulate shoulder effect: higher peak lowers 240 pixels.
              const factor = peak > 1.01 ? 0.85 : 1.0;
              for (let i = 0; i < src.length; i += 4) {
                target[i] = Math.round(src[i] * factor);
                target[i + 1] = Math.round(src[i + 1] * factor);
                target[i + 2] = Math.round(src[i + 2] * factor);
                target[i + 3] = 255;
              }
            },
          };

          const makeRgba = value => {
            const buf = new ArrayBuffer(width * height * 4);
            const arr = new Uint8ClampedArray(buf);
            for (let i = 0; i < arr.length; i += 4) {
              arr[i] = value; arr[i + 1] = value; arr[i + 2] = value; arr[i + 3] = 255;
            }
            return buf;
          };
          const makeScale = (borderScale, innerScale) => {
            const buf = new ArrayBuffer(width * height * 4);
            const arr = new Float32Array(buf);
            for (let y = 0; y < height; y++) {
              for (let x = 0; x < width; x++) {
                arr[y * width + x] = y < 4 ? borderScale : innerScale;
              }
            }
            return buf;
          };

          // Case 1: unclipped inside rotated crop (border has 2.4, crop has 1.0).
          // Must map rotated crop [0, 0, 1, 0.75] -> unrotated [0, 0.25, 1, 1]
          // so peak stays 1.0 and sky stays at 240 (NOT pulled down to 204).
          feature.acceptClientBase(
            {width, height, rgba: makeRgba(240), highlightScale: makeScale(2.4, 1.0)},
            'key-unclipped',
          );
          feature.renderLive();
          const unclippedPeakBin = lastHistograms.liveHistograms.white.lastIndexOf(
            Math.max(...lastHistograms.liveHistograms.white),
          );

          // Case 2: genuinely clipped inside crop (innerScale=1.8).
          // Histogram must reflect the HDR shoulder output (204), not baseImage (240).
          feature.acceptClientBase(
            {width, height, rgba: makeRgba(240), highlightScale: makeScale(1.0, 1.8)},
            'key-clipped',
          );
          feature.renderLive();
          const clippedOnPeakBin = lastHistograms.liveHistograms.white.lastIndexOf(
            Math.max(...lastHistograms.liveHistograms.white),
          );
          const clippedOnSourceBin = lastHistograms.sourceHistograms.white.lastIndexOf(
            Math.max(...lastHistograms.sourceHistograms.white),
          );

          // Case 3: toggle highlight recovery OFF -> histogram returns to 240.
          recoveryOn = false;
          feature.acceptClientBase(
            {width, height, rgba: makeRgba(240)},
            'key-off',
          );
          feature.renderLive();
          const offPeakBin = lastHistograms.liveHistograms.white.lastIndexOf(
            Math.max(...lastHistograms.liveHistograms.white),
          );

          feature.dispose();
          return {
            firstCropBounds: seenCropBounds[0],
            unclippedPeakBin,
            clippedOnPeakBin,
            clippedOnSourceBin,
            offPeakBin,
          };
        })()
        """
    )

    assert result["firstCropBounds"] == pytest.approx([0.0, 0.25, 1.0, 1.0], abs=1e-9)
    assert result["unclippedPeakBin"] == 240
    assert result["clippedOnPeakBin"] == 204
    assert result["clippedOnSourceBin"] == 204
    assert result["offPeakBin"] == 240


def test_highlight_recovery_caches_off_and_on_bases_and_skips_duplicate_hdr_source_pass(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {EditPixelsFeature} = NkcolorEditPixelsFeature;
          const {ObjectUrlStore} = NkcolorBrowserResources;
          const width = 8, height = 8;
          const makeRgba = value => {
            const bytes = new Uint8ClampedArray(width * height * 4);
            for (let i = 0; i < width * height; i += 1) {
              bytes[i * 4] = value;
              bytes[i * 4 + 1] = value;
              bytes[i * 4 + 2] = value;
              bytes[i * 4 + 3] = 255;
            }
            return bytes.buffer;
          };
          const makeScale = value => {
            const s = new Float32Array(width * height);
            s.fill(value);
            return s.buffer;
          };
          const identityOutput = {
            curves: {master: [[0, 0], [1, 1]], red: [[0, 0], [1, 1]], green: [[0, 0], [1, 1]], blue: [[0, 0], [1, 1]]},
            curve_gamma: {master: 1, red: 1, green: 1, blue: 1},
            brightness: 0, contrast: 0, balance: [0, 0, 0], temperature: 0,
            luminance: 0, saturation: 0, vibrance: 0, hue: 0,
            lch: {lightness: [[0, 0], [1, 1]], chroma: [[0, 0], [1, 1]], hue: [], hue_offset: 0},
            grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]},
          };
          let recoveryOn = false;
          let knee = 0.90;
          let requestCount = 0;
          let hdrCalls = [];
          const liveCanvas = document.createElement('canvas');
          const feature = new EditPixelsFeature({
            elements: {liveCanvas},
            objectUrls: new ObjectUrlStore(),
            curves: {evaluate: (_pts, x) => x, curveIsIdentity: () => true, hueCurveIsIdentity: () => true},
            services: {
              createBaseImage: () => new Image(),
              basePayload: () => ({
                curves: {red: [[0, 0], [1, 1]], green: [[0, 0], [1, 1]], blue: [[0, 0], [1, 1]]},
                matrix: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                cms: true,
                highlight_recovery: recoveryOn,
                geometry: {quarter_turns: 0, flip_horizontal: false, flip_vertical: false, rotation: 0},
              }),
              requestBase: async payload => {
                requestCount += 1;
                return {
                  clientPixels: payload.highlight_recovery
                    ? {width, height, rgba: makeRgba(240), highlightScale: makeScale(1.25)}
                    : {width, height, rgba: makeRgba(240)},
                };
              },
              output: () => identityOutput,
              highlightRecovery: () => recoveryOn,
              highlightRecoveryKnee: () => knee,
              geometry: () => ({quarter_turns: 0, flip_horizontal: false, flip_vertical: false, rotation: 0}),
              cropGeometry: () => ({real_crop: [0, 0, 1, 1], source_shape: [height, width], output_shape: [height, width]}),
              outputSize: (w, h) => [w, h],
              createCanvas: () => document.createElement('canvas'),
              activeId: () => 'cap-1',
              pixelsKey: () => 'hash-1',
              densityBounds: () => null,
              requestProbe: async () => ({}),
              schedule: cb => cb(),
            },
          });
          feature.math = {
            ...feature.math,
            hdrOutputLuts: () => ({tables: new Float32Array(3), topSlopes: new Float32Array(3)}),
            editPixelsHdr: (src, scale, w, h, bounds, luts, offsets, out, target, hist, k, cachedPeak) => {
              hdrCalls.push({k, cachedPeak});
              target.set(src);
              return target;
            },
            lastEditHdrPeak: () => 1.25,
          };

          // Load OFF, then ON, then toggle OFF -> ON -> OFF -> ON:
          // Only 2 base requests total (one OFF, one ON); subsequent toggles hit cache!
          await feature.ensureBase(false);
          recoveryOn = true;
          await feature.ensureBase(false);
          feature.renderLive();
          const callsAfterFirstOn = hdrCalls.length;

          // Sliding the knee passes cachedPeak = 1.25 (skips Pass 1!) and makes 0 base requests.
          knee = 0.70;
          feature.renderLive();
          const kneeCall = hdrCalls[hdrCalls.length - 1];

          recoveryOn = false;
          await feature.ensureBase(false);
          recoveryOn = true;
          await feature.ensureBase(false);
          const requestsAfterToggles = requestCount;

          feature.dispose();
          return {callsAfterFirstOn, kneeCall, requestsAfterToggles};
        })()
        """
    )

    assert result["requestsAfterToggles"] == 2
    # Identity output reuses liveCanvas for source histogram -> only ONE editPixelsHdr call!
    assert result["callsAfterFirstOn"] == 1
    assert result["kneeCall"]["k"] == pytest.approx(0.70)
    assert result["kneeCall"]["cachedPeak"] == pytest.approx(1.25)

