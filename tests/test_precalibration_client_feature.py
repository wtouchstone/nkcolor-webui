"""Real-browser checks for the isolated client Pre-calibration renderer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "precalibration-client.js"


@pytest.fixture(scope="module")
def browser():
    with running_browser(wait_for_app=False) as page:
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.makePrecalibrationClientFixture=(settings={})=>{
              class FakeWorkerPool{
                static instances=[];
                constructor(options){this.options=options;this.runs=[];this.closed=false;
                  this.result=settings.workerResult||{rgba:new Uint8ClampedArray([
                    1,2,3,255,4,5,6,255,7,8,9,255,10,11,12,255,
                  ]),width:2,height:2};FakeWorkerPool.instances.push(this)}
                run(data,options){this.runs.push({data,options});
                  return settings.workerReject?Promise.reject(new Error(settings.workerReject)):
                    Promise.resolve(this.result)}
                close(reason){this.closed=reason||true}
              }
              const identity=()=>[[0,0],[1,1]],defaultOutput={curves:{master:identity(),red:identity(),
                green:identity(),blue:identity()},brightness:0,contrast:0,balance:[0,0,0],temperature:0,
                luminance:0,saturation:0,vibrance:0,hue:0,
                lch:{lightness:identity(),chroma:identity(),hue:[[0,.5],[1,.5]]},
                grading:{shadows:[0,0],midtones:[0,0],highlights:[0,0]}};
              const sourceBuffer=new Uint16Array([0,1,2,3,4,5,6,7,8,9,10,11]).buffer;
              const tableBuffer=new Uint16Array([100,200,300,400,500,600]).buffer;
              const sourceHeaders={'X-Nkcolor-Shape':'2, 2, 3','X-Nkcolor-Native-Bits':'14',
                'X-Nkcolor-Captured-Exposures':'101, 202, 303'};
              const modelHeaders={'X-Nkcolor-Selected-Exposures':'111, 222, 333',
                'X-Nkcolor-Final-Reference':'0.11, 0.22, 0.33',
                'X-Nkcolor-Density-Bounds':'[[0.1,1.1],[0.2,1.2],[0.3,1.3]]'};
              const requests=[],sourceSerializations=[],modelSerializations=[],canvases=[],encodes=[];
              let sourceFailures=Number(settings.sourceFailures)||0;
              const response=(headers,buffer,fail=false)=>({headers:{get:name=>headers[name]??null},
                arrayBuffer:()=>fail?Promise.reject(new Error('source failed')):Promise.resolve(buffer)});
              const request=(path,payload,options)=>{
                requests.push({path,payload,options});
                if(path.includes('precal-source')){
                  const fail=sourceFailures>0;sourceFailures--;return Promise.resolve(response(sourceHeaders,sourceBuffer,fail));
                }
                return Promise.resolve(response(modelHeaders,tableBuffer));
              };
              const createCanvas=()=>{const canvas=document.createElement('canvas');canvases.push(canvas);
                canvas.toBlob=(callback,type,quality)=>{encodes.push({width:canvas.width,height:canvas.height,type,quality});
                  callback(settings.nullBlob?null:new Blob(['encoded-jpeg'],{type}))};return canvas};
              const renderer=new NkcolorPrecalibrationClient.PrecalibrationClientRenderer({
                components:{WorkerPool:FakeWorkerPool},workerCount:settings.workerCount||3,
                createWorker:()=>({kind:'worker'}),workerSupported:settings.workerSupported??true,
                request,serializers:{source:value=>{sourceSerializations.push(value);return{source:value}},
                  model:value=>{modelSerializations.push(value);return{model:value}}},
                cleanGeometry:geometry=>{const clean={...geometry};delete clean.debug_crop;return clean},
                defaultOutput,
                maxSourceBytes:settings.maxSourceBytes,
                factories:{createCanvas,createImageData:(data,width,height)=>new ImageData(data,width,height)},
              });
              const item={id:'capture-a',nikon_available:true};
              const edit={cms:false,highlight_recovery:false,geometry:{autocrop:true,rotation:0,
                quarter_turns:1,flip_horizontal:false,flip_vertical:false,debug_crop:[1,2,3,4]},
                output:structuredClone(defaultOutput),curves:{red:identity(),green:identity(),blue:identity()},
                matrix:[[1,.1,0],[0,1,.2],[.3,0,1]]};
              return {renderer,item,edit,defaultOutput,FakeWorkerPool,requests,sourceSerializations,
                modelSerializations,sourceBuffer,tableBuffer,canvases,encodes,
                setSourceHeaders:value=>Object.assign(sourceHeaders,value),
                setModelHeaders:value=>Object.assign(modelHeaders,value)};
            };
            """
        )
        yield page


def test_eligibility_allows_cms_and_keeps_other_guards(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makePrecalibrationClientFixture(),{renderer,item,edit}=fixture;
          const values={eligible:renderer.eligible(item,edit,true),disabled:renderer.eligible(item,edit,false)};
          item.nikon_available=false;values.noNikon=renderer.eligible(item,edit,true);item.nikon_available=true;
          edit.cms=true;values.cms=renderer.eligible(item,edit,true);edit.cms=false;
          edit.highlight_recovery=true;values.recovery=renderer.eligible(item,edit,true);edit.highlight_recovery=false;
          edit.geometry.rotation=.001;values.rotation=renderer.eligible(item,edit,true);edit.geometry.rotation=0;
          edit.shadow_rolloff=true;values.rolloff=renderer.eligible(item,edit,true);edit.shadow_rolloff=false;
          item.monochrome=true;values.monochrome=renderer.eligible(item,edit,true);
          renderer._serializeCapture=value=>value;
          values.monochromeEditor=renderer.editorEligible(item,edit);
          delete item.monochrome;values.colourEditor=renderer.editorEligible(item,edit);
          values.fullEditor=renderer.editorEligible(item,{...edit,preview_resolution:'full'});
          edit.output.brightness=.01;values.output=renderer.eligible(item,edit,true);
          renderer._applyOutput=rgba=>rgba;values.outputWithEditMath=renderer.eligible(item,edit,true);renderer._applyOutput=null;
          edit.output.brightness=0;
          const serverOnly={gem:{enhancement:{gem:2}},roc:{enhancement:{roc:3}},dee:{enhancement:{dee:{enabled:true}}},dust:{infrared_dust:'normal'},fringe:{fringe_correction:true}};
          values.serverOnlyThumbnail={};values.serverOnlyEditor={};
          for(const [name,extra] of Object.entries(serverOnly)){
            values.serverOnlyThumbnail[name]=renderer.eligible(item,{...edit,...extra},true);
            values.serverOnlyEditor[name]=renderer.editorEligible(item,{...edit,...extra});
          }
          const unsupported=makePrecalibrationClientFixture({workerSupported:false});
          values.worker=unsupported.renderer.eligible(unsupported.item,unsupported.edit,true);
          renderer.dispose();unsupported.renderer.dispose();return values;
        })()
        """
    )

    assert result == {
        "eligible": True,
        "disabled": False,
        "noNikon": False,
        "cms": True,
        # Highlight recovery and the shadow roll-off render in the browser
        # from the server's model (user direction, 2026-11-18)
        "recovery": True,
        # The server rotates the source, as the browser test's reference does
        # (user, 2026-11-19: "rotation causes a thumbnail server render? what
        # the fuck")
        "rotation": True,
        "rolloff": True,
        # A black and white negative renders in the browser with Nikon Scan's
        # Grayscale mix (user direction, 2026-11-19: "b&w needs to work on
        # browser")
        "monochrome": True,
        "monochromeEditor": True,
        "colourEditor": True,
        # Full detail renders the whole scan in the browser (2026-11-19)
        "fullEditor": True,
        # Edit output controls need the Edit preview's pixel math
        "output": False,
        "outputWithEditMath": True,
        # The server's thumbnails apply Digital GEM, ROC, DEE, infrared dust
        # removal and the colour fringe correction. The browser cannot run
        # them, so a thumbnail or card with one of them renders on the server
        # (defect, 2026-11-19: the thumbnail check missed the first four).
        "serverOnlyThumbnail": {"gem": False, "roc": False, "dee": False, "dust": False, "fringe": False},
        "serverOnlyEditor": {"gem": False, "roc": False, "dee": False, "dust": False, "fringe": False},
        "worker": False,
    }


def test_force_override_ignores_speed_but_not_an_inexact_result(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makePrecalibrationClientFixture(),renderer=fixture.renderer;
          renderer._serializeCapture=value=>value;
          renderer._environment={backend:'cpu',workerCount:1,editorCmsExact:true,precalCmsExact:false};
          renderer._areaDecisions.editorCms='server';renderer._areaDecisions.precalCms='server';
          const automatic={editor:renderer.decisionFor('editor',true),precal:renderer.decisionFor('precal',true)};
          const enabled=renderer.setForceClient(true);
          const forced={editor:renderer.decisionFor('editor',true),precal:renderer.decisionFor('precal',true),
            editorEligible:renderer.editorEligible(fixture.item,{...fixture.edit,cms:true}),forceClient:renderer.forceClient};
          renderer.setForceClient(false);
          const restored=renderer.decisionFor('editor',true);renderer.dispose();
          return{automatic,enabled,forced,restored};
        })()
        """
    )

    assert result == {
        "automatic": {"editor": "server", "precal": "server"},
        "enabled": True,
        "forced": {
            "editor": "client",
            "precal": "server",
            "editorEligible": True,
            "forceClient": True,
        },
        "restored": "server",
    }


def test_failed_editor_reference_check_falls_back_once_without_blocking_edit(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makePrecalibrationClientFixture(),renderer=fixture.renderer;
          renderer._serializeCapture=value=>value;
          renderer._environment={backend:'cpu',workerCount:1};
          let waited;
          const waiter=new Promise(resolve=>{renderer._areaWaiters.editor.push(
            value=>{waited=value;resolve()})});
          let message='';
          try{
            await renderer._measureBuilder(fixture.item,fixture.edit,{sourceKey:'source'},null,
              Promise.resolve({error:new Error('bad reference')}),'editor');
          }catch(error){message=error.message}
          await waiter;
          const failedDecision=renderer.decisionFor('editor');
          renderer._renderRgba=()=>Promise.reject(new Error('bad reference'));
          renderer._areaDecisions.editor=null;
          const editor=await renderer.renderEditor(fixture.item,fixture.edit);
          const answer={message,waited,failedDecision,decision:renderer.decisionFor('editor'),
            exact:renderer._environment.editorExact,editor};
          renderer.dispose();return answer;
        })()
        """
    )

    # The failed render goes to the server; the decision stays open, so the
    # next render tries the browser again (2026-11-19). A waiting render
    # wakes with no decision and runs the test itself (2026-11-21).
    assert result == {
        "message": "bad reference",
        "waited": None,
        "failedDecision": None,
        "decision": None,
        "editor": None,
    }


def test_one_browser_test_runs_while_many_renders_wait(browser):
    """Defect, 2026-11-21 (North Cascades roll): the 15 Pre-cal cards each
    ran the browser test, a server render and a browser render each."""
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makePrecalibrationClientFixture(),renderer=fixture.renderer;
          renderer._serializeCapture=value=>value;
          renderer._environment={backend:'cpu',workerCount:1};
          let references=0,locals=0;
          renderer._measureServer=async()=>{references+=1;await new Promise(r=>setTimeout(r,30));
            return{tables:new Uint8Array([1]).buffer,rgba:new Uint8Array([2]).buffer,width:1,height:1,elapsedMs:1}};
          renderer._prepareFrame=async()=>({sourceKey:'s'});
          renderer._needsServerModel=()=>false;
          renderer._runLocal=async()=>{locals+=1;return{tables:new Uint8Array([1]).buffer,rgba:new Uint8Array([2]).buffer,width:1,height:1}};
          const options={area:'precal',geometry:fixture.edit.geometry,quality:'thumbnail',applyGeometry:true};
          await Promise.all([1,2,3,4,5].map(()=>renderer._renderRgbaOnce(fixture.item,fixture.edit,options)));
          const answer={references,locals,decision:renderer.decisionFor('precal'),checking:renderer._checking.precal};
          renderer.dispose();return answer;
        })()
        """
    )
    assert result == {"references": 1, "locals": 5, "decision": "client", "checking": False}


def test_a_browser_test_across_a_roll_change_decides_nothing(browser):
    """Defect, 2026-11-21: a light change landed between the server's frame
    setup and its reference; the test failed and saved "server" for Pre-cal,
    so every card rendered on the server from then on."""
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makePrecalibrationClientFixture(),renderer=fixture.renderer;
          renderer._serializeCapture=value=>value;
          renderer._environment={backend:'cpu',workerCount:1};
          const server={revision:'1:8',tables:new Uint8Array([1]).buffer,rgba:new Uint8Array([9]).buffer,width:1,height:1,elapsedMs:1};
          renderer._runServerModel=async()=>({revision:'1:7',tables:new Uint8Array([1]).buffer,rgba:new Uint8Array([2]).buffer,width:1,height:1});
          const changed=await renderer._measureBuilder(fixture.item,fixture.edit,{sourceKey:'s'},null,
            Promise.resolve({server}),'precal',true);
          const afterChange=renderer.decisionFor('precal');
          renderer._runServerModel=async()=>({revision:'changing',tables:new Uint8Array([1]).buffer,rgba:new Uint8Array([2]).buffer,width:1,height:1});
          await renderer._measureBuilder(fixture.item,fixture.edit,{sourceKey:'s'},null,
            Promise.resolve({server:{...server,revision:'changing'}}),'precal',true);
          const afterChanging=renderer.decisionFor('precal');
          renderer._runServerModel=async()=>({revision:'1:8',tables:new Uint8Array([1]).buffer,rgba:new Uint8Array([2]).buffer,width:1,height:1});
          await renderer._measureBuilder(fixture.item,fixture.edit,{sourceKey:'s'},null,
            Promise.resolve({server}),'precal',true);
          const firstMismatch=renderer.decisionFor('precal');
          await renderer._measureBuilder(fixture.item,fixture.edit,{sourceKey:'s'},null,
            Promise.resolve({server}),'precal',true);
          const answer={fallback:changed.serverFallback,shown:Array.from(new Uint8Array(changed.rgba)),
            afterChange,afterChanging,firstMismatch,sameState:renderer.decisionFor('precal')};
          renderer.dispose();return answer;
        })()
        """
    )
    # A real mismatch in one roll state: tested twice, then "server"
    assert result == {"fallback": True, "shown": [9], "afterChange": None, "afterChanging": None,
                      "firstMismatch": None, "sameState": "server"}


def test_environment_benchmark_measures_each_available_worker_count(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makePrecalibrationClientFixture({workerCount:4}),renderer=fixture.renderer,calls=[];
          renderer._temporaryBenchmark=async(workers,jobs,backend)=>{
            calls.push({workers,jobs,backend});
            const cpuTimes={1:40,2:24,3:18,4:22};
            return{workerCount:workers,elapsedMs:backend==='gpu'?30:cpuTimes[workers],checksum:166637};
          };
          const result=await renderer.benchmarkEnvironment('worker-count-test');
          renderer.dispose();return{workers:result.workerCount,timings:result.workerTimings,calls};
        })()
        """
    )

    assert result == {
        "workers": 3,
        "timings": [
            {"workers": 1, "elapsedMs": 40},
            {"workers": 2, "elapsedMs": 24},
            {"workers": 3, "elapsedMs": 18},
            {"workers": 4, "elapsedMs": 22},
        ],
        "calls": [
            {"workers": 1, "jobs": 4, "backend": "cpu"},
            {"workers": 2, "jobs": 4, "backend": "cpu"},
            {"workers": 3, "jobs": 4, "backend": "cpu"},
            {"workers": 4, "jobs": 4, "backend": "cpu"},
            {"workers": 1, "jobs": 4, "backend": "gpu"},
        ],
    }


def test_source_cache_payload_headers_worker_job_transfer_and_digest(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makePrecalibrationClientFixture(),signal=new AbortController().signal;
          const first=await fixture.renderer.render(fixture.item,fixture.edit,7,{signal});
          const second=await fixture.renderer.render(fixture.item,fixture.edit,8,{signal});
          const pool=fixture.FakeWorkerPool.instances[0],run=pool.runs[0],data=run.data;
          const normalized={
            requests:fixture.requests.map(entry=>({path:entry.path,payload:entry.payload,
              hasSignal:entry.options?.signal===signal})),
            sourceSerializations:fixture.sourceSerializations,
            modelSerializations:fixture.modelSerializations,
            job:{sourceBytes:data.sourceBuffer.byteLength,tableBytes:data.tableBuffer.byteLength,
              width:data.width,height:data.height,nativeBits:data.nativeBits,
              capturedExposures:data.capturedExposures,selectedExposures:data.selectedExposures,
              finalReference:data.finalReference,densityBounds:data.densityBounds,
              curves:data.curves,matrix:data.matrix},
            transferIsTable:run.options.transfer.length===1&&run.options.transfer[0]===data.tableBuffer,
            workerSignal:run.options.signal===signal,poolSize:pool.options.size,
            cacheSize:fixture.renderer.sourceCacheSize,
            blobTypes:[first.type,second.type],blobSizes:[first.size,second.size],encodes:fixture.encodes,
          };
          const bytes=new TextEncoder().encode(JSON.stringify(normalized));
          normalized.digest=[...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))]
            .map(value=>value.toString(16).padStart(2,'0')).join('');
          fixture.renderer.dispose();return normalized;
        })()
        """
    )

    assert result["requests"] == [
        {"path": "/api/library/precal-source.bin", "payload": {"source": {"id": "capture-a", "geometry": {
            "autocrop": True, "rotation": 0, "quarter_turns": 1,
            "flip_horizontal": False, "flip_vertical": False,
        }}}, "hasSignal": False},
        {"path": "/api/library/precal-model.bin", "payload": {"model": {"id": "capture-a", "edit": result["modelSerializations"][0]["edit"]}}, "hasSignal": True},
        {"path": "/api/library/precal-model.bin", "payload": {"model": {"id": "capture-a", "edit": result["modelSerializations"][1]["edit"]}}, "hasSignal": True},
    ]
    assert len(result["sourceSerializations"]) == 1
    assert len(result["modelSerializations"]) == 2
    assert result["job"] == {
        "sourceBytes": 24,
        "tableBytes": 12,
        "width": 2,
        "height": 2,
        "nativeBits": 14,
        "capturedExposures": [101, 202, 303],
        "selectedExposures": [111, 222, 333],
        "finalReference": [0.11, 0.22, 0.33],
        "densityBounds": [[0.1, 1.1], [0.2, 1.2], [0.3, 1.3]],
        "curves": {"red": [[0, 0], [1, 1]], "green": [[0, 0], [1, 1]], "blue": [[0, 0], [1, 1]]},
        "matrix": [[1, 0.1, 0], [0, 1, 0.2], [0.3, 0, 1]],
    }
    assert result["transferIsTable"] is True
    assert result["workerSignal"] is True
    assert result["poolSize"] == 3
    assert result["cacheSize"] == 1
    assert result["blobTypes"] == ["image/jpeg", "image/jpeg"]
    assert result["blobSizes"] == [12, 12]
    assert result["encodes"] == [
        {"width": 2, "height": 2, "type": "image/jpeg", "quality": 0.86},
        {"width": 2, "height": 2, "type": "image/jpeg", "quality": 0.86},
    ]
    assert result["digest"] == "a6f7a7e0a9694d5985691dbf068811d4c39461b02584b694dc10330daedfb7f2"


def test_cache_key_uses_clean_geometry_and_failed_sources_are_evicted(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makePrecalibrationClientFixture({sourceFailures:1});let firstError='';
          try{await fixture.renderer.render(fixture.item,fixture.edit,1,{})}catch(error){firstError=error.message}
          const afterFailure=fixture.renderer.sourceCacheSize;
          await fixture.renderer.render(fixture.item,fixture.edit,2,{});
          fixture.edit.geometry.debug_crop=[9,9,9,9];
          await fixture.renderer.render(fixture.item,fixture.edit,3,{});
          fixture.edit.geometry.rotation=.5;
          await fixture.renderer.render(fixture.item,fixture.edit,4,{});
          const answer={firstError,afterFailure,sourceRequests:fixture.requests
            .filter(entry=>entry.path.includes('precal-source')).length,
            sourceSerializations:fixture.sourceSerializations,cacheSize:fixture.renderer.sourceCacheSize};
          fixture.renderer.dispose();return answer;
        })()
        """
    )

    assert result["firstError"] == "source failed"
    assert result["afterFailure"] == 0
    assert result["sourceRequests"] == 3
    assert result["cacheSize"] == 2
    assert all("debug_crop" not in value["geometry"] for value in result["sourceSerializations"])


def test_38_sources_remain_cached_until_the_project_cache_is_cleared(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const sourceBytes=24;
          const fixture=makePrecalibrationClientFixture({maxSourceBytes:38*sourceBytes});
          const items=Array.from({length:38},(_,index)=>({...fixture.item,id:`capture-${index}`}));
          for(const item of items)await fixture.renderer.render(item,fixture.edit,1,{});
          const afterFill={size:fixture.renderer.sourceCacheSize,
            bytes:fixture.renderer.sourceCacheBytes,requests:fixture.requests
              .filter(entry=>entry.path.includes('precal-source')).length};

          await fixture.renderer.render(items[0],fixture.edit,2,{});
          const afterHit={size:fixture.renderer.sourceCacheSize,
            bytes:fixture.renderer.sourceCacheBytes,requests:fixture.requests
              .filter(entry=>entry.path.includes('precal-source')).length};

          const limit=fixture.renderer.setMemoryLimit(sourceBytes*2);
          await fixture.renderer.render(items[37],fixture.edit,3,{});
          await fixture.renderer.render(items[0],fixture.edit,4,{});
          await fixture.renderer.render(items[36],fixture.edit,5,{});
          const afterEviction={limit,size:fixture.renderer.sourceCacheSize,
            bytes:fixture.renderer.sourceCacheBytes,requests:fixture.requests
              .filter(entry=>entry.path.includes('precal-source')).length};

          fixture.renderer.clearSources();
          const afterClear={size:fixture.renderer.sourceCacheSize,
            bytes:fixture.renderer.sourceCacheBytes};
          await fixture.renderer.render(items[5],fixture.edit,6,{});
          fixture.renderer.dispose();
          return {afterFill,afterHit,afterEviction,afterClear,
            afterDispose:{size:fixture.renderer.sourceCacheSize,
              bytes:fixture.renderer.sourceCacheBytes}};
        })()
        """
    )

    assert result == {
        "afterFill": {"size": 38, "bytes": 912, "requests": 38},
        "afterHit": {"size": 38, "bytes": 912, "requests": 38},
        "afterEviction": {"limit": None, "size": 38, "bytes": 912, "requests": 38},
        "afterClear": {"size": 0, "bytes": 0},
        "afterDispose": {"size": 0, "bytes": 0},
    }


def test_removed_source_memory_limit_is_an_unbounded_compatibility_noop(browser):
    result = browser.evaluate(
        """
        (()=>{
          const fixture=makePrecalibrationClientFixture();
          const messages=[-1,1.5,Infinity].map(value=>{
            try{fixture.renderer.setMemoryLimit(value);return ''}
            catch(error){return error.message}
          });
          fixture.renderer.dispose();return messages;
        })()
        """
    )

    assert result == ["", "", ""]


def test_shape_validation_null_blob_abort_and_dispose_cleanup(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const shape=makePrecalibrationClientFixture();shape.setSourceHeaders({'X-Nkcolor-Shape':'2,2,4'});
          let shapeError='';try{await shape.renderer.render(shape.item,shape.edit,1,{})}catch(error){shapeError=error.message}
          const nullBlob=makePrecalibrationClientFixture({nullBlob:true});let blobError='';
          try{await nullBlob.renderer.render(nullBlob.item,nullBlob.edit,1,{})}catch(error){blobError=error.message}
          const abort=makePrecalibrationClientFixture(),controller=new AbortController();
          await abort.renderer.render(abort.item,abort.edit,1,{signal:controller.signal});
          const pool=abort.FakeWorkerPool.instances[0],workerSignal=pool.runs[0].options.signal===controller.signal;
          const shapeCache=shape.renderer.sourceCacheSize;shape.renderer.dispose();nullBlob.renderer.dispose();
          abort.renderer.clearSources();const afterClear=abort.renderer.sourceCacheSize;abort.renderer.dispose();
          return {shapeError,shapeCache,blobError,workerSignal,afterClear,
            closed:pool.closed,disposedCache:abort.renderer.sourceCacheSize};
        })()
        """
    )

    assert result == {
        "shapeError": "The client preview source has an invalid shape.",
        "shapeCache": 0,
        "blobError": "The client preview could not be encoded.",
        "workerSignal": True,
        "afterClear": 0,
        "closed": "client pixel cache cleared",
        "disposedCache": 0,
    }


def test_jpeg_encoding_scales_longest_side_to_480(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const rgba=new Uint8ClampedArray(960*240*4);for(let index=3;index<rgba.length;index+=4)rgba[index]=255;
          const fixture=makePrecalibrationClientFixture({workerResult:{rgba,width:960,height:240}});
          await fixture.renderer.render(fixture.item,fixture.edit,1,{});
          const answer={encode:fixture.encodes[0],source:[fixture.canvases[0].width,fixture.canvases[0].height],
            output:[fixture.canvases[1].width,fixture.canvases[1].height]};fixture.renderer.dispose();return answer;
        })()
        """
    )

    assert result == {
        "encode": {"width": 480, "height": 120, "type": "image/jpeg", "quality": 0.86},
        "source": [960, 240],
        "output": [480, 120],
    }


def test_stateful_renderer_rejects_a_nonexact_browser_for_each_tab(browser):
    result = browser.evaluate(
        """
        (async()=>{
          class Pool{
            constructor(){this.runs=[]}
            affinityIndex(){return 0}
            run(data,options={}){this.runs.push({action:data.action,cms:Boolean(data.cms),transfer:options.transfer?.length||0});
              if(data.action==='render')return Promise.resolve({width:1,height:1,
                rgba:new Uint8ClampedArray([1,2,3,255]).buffer,
                tables:new Uint16Array([1,2]).buffer,modelMs:1,renderMs:1});
              return Promise.resolve({loaded:true})}
            close(){}
          }
          const headers=value=>({get:name=>value[name]??null});
          const makeResponse=(values,buffer)=>({headers:headers(values),arrayBuffer:()=>Promise.resolve(buffer)});
          const calls=[];
          const request=(path)=>{calls.push(path);
            if(path.includes('precal-context'))return Promise.resolve(makeResponse({
              'X-Nkcolor-Shape':'1,1,3','X-Nkcolor-Profile':'test','X-Nkcolor-Variant':'1',
              'X-Nkcolor-Native-Bits':'14','X-Nkcolor-Analysis-Rect':'0,0,0,0',
              'X-Nkcolor-Startup-Exposures':'1,1,1','X-Nkcolor-Meter-Exposures':'1,1,1',
              'X-Nkcolor-Exposure-Bits':'32','X-Nkcolor-Reference':'0,0,0','X-Nkcolor-Span':'1,1,1'},
              new Uint16Array([1,2,3]).buffer));
            if(path.includes('precal-assets'))return Promise.resolve(makeResponse({
              'X-Nkcolor-Profile':'test','X-Nkcolor-Part-Lengths':'2,2,2,2'},new Uint16Array(4).buffer));
            if(path.includes('cml4-assets'))return Promise.resolve(makeResponse({
              'X-Nkcolor-Profile':'test','X-Nkcolor-Part-Lengths':'2,2,2,2,2,2,2,2,2'},new Uint16Array(9).buffer));
            if(path.includes('precal-source'))return Promise.resolve(makeResponse({
              'X-Nkcolor-Shape':'1,1,3','X-Nkcolor-Native-Bits':'14',
              'X-Nkcolor-Captured-Exposures':'1,1,1'},new Uint16Array([4,5,6]).buffer));
            const tables=new Uint16Array([1,2]),rgba=new Uint8ClampedArray([9,8,7,255]);
            const body=new Uint8Array(tables.byteLength+rgba.byteLength);
            body.set(new Uint8Array(tables.buffer));body.set(rgba,tables.byteLength);
            return Promise.resolve(makeResponse({'X-Nkcolor-Shape':'1,1,4',
              'X-Nkcolor-Table-Bytes':String(tables.byteLength)},body.buffer));
          };
          const canvas=()=>{const value=document.createElement('canvas');
            value.toBlob=callback=>callback(new Blob(['server']));return value};
          const identity=[[0,0],[1,1]],output={curves:{master:identity,red:identity,green:identity,blue:identity},
            brightness:0,contrast:0,balance:[0,0,0],temperature:0,luminance:0,saturation:0,vibrance:0,hue:0,
            lch:{lightness:identity,chroma:identity,hue:[[0,.5],[1,.5]]},grading:{shadows:[0,0],midtones:[0,0],highlights:[0,0]}};
          const renderer=new NkcolorPrecalibrationClient.PrecalibrationClientRenderer({components:{WorkerPool:Pool},
            workerCount:1,createWorker:()=>({}),request,serializers:{source:value=>value,model:value=>value,
              capture:value=>value,reference:value=>value},cleanGeometry:value=>value,defaultOutput:output,
            factories:{createCanvas:canvas,createImageData:(data,width,height)=>new ImageData(data,width,height)}});
          renderer._environment={backend:'cpu',workerCount:1};renderer._selectedWorkerCount=1;
          const item={id:'frame',nikon_available:true},edit={cms:false,highlight_recovery:false,
            edit_preview_pixels:1800,geometry:{rotation:0},output,curves:{red:identity,green:identity,blue:identity},
            matrix:[[1,0,0],[0,1,0],[0,0,1]]};
          // A mismatch is tested twice before "server" is saved (2026-11-21)
          await renderer.render(item,edit,1,{});const precalOnce=renderer.decisionFor('precal');
          await renderer.render(item,edit,1,{});
          const precal=renderer.decisionFor('precal');
          edit.cms=true;await renderer.render(item,edit,2,{});await renderer.render(item,edit,2,{});
          const precalCms=renderer.decisionFor('precal',true);edit.cms=false;
          const editorOnce=await renderer.renderEditor(item,edit);
          const editor=await renderer.renderEditor(item,edit);
          const answer={precalOnce,onceFallback:editorOnce.serverFallback,precal,precalCms,editor:renderer.decisionFor('editor'),serverFallback:editor.serverFallback,
            rgba:Array.from(new Uint8ClampedArray(editor.rgba)),sourceRequests:calls.filter(path=>path.includes('precal-source')).length,
            cml4Requests:calls.filter(path=>path.includes('cml4-assets')).length,
            cmsJobs:renderer._pool.runs.filter(run=>run.action==='render'&&run.cms).length,
            sourceTransfers:renderer._pool.runs.filter(run=>run.action==='load-source').map(run=>run.transfer)};
          renderer.dispose();return answer;
        })()
        """
    )

    assert result == {
        "precalOnce": None,
        "onceFallback": True,
        "precal": "server",
        "precalCms": "server",
        "editor": "server",
        "serverFallback": True,
        "rgba": [9, 8, 7, 255],
        "sourceRequests": 2,
        "cml4Requests": 1,
        "cmsJobs": 2,
        "sourceTransfers": [1, 1],
    }


def test_server_model_steps_render_in_the_browser(browser):
    """User direction, 2026-11-18: "i have the setting to do it on the client.
    it should do it on the client". The LS-8000 clip, highlight recovery, the
    manual colour balance, the shadow roll-off and the film process
    correction are built into the server's model; the browser renders the
    pixels."""
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makePrecalibrationClientFixture(),{renderer,item,edit}=fixture;
          renderer._serializeCapture=value=>value;
          const values={};
          for(const [name,change] of [['plain',{}],['clip',{ls5000_black:{clip:true,channel_mix:false}}],
            ['clipOff',{ls5000_black:{clip:false,channel_mix:true}}],['recovery',{highlight_recovery:true}],
            ['balance',{inversion_balance:{nikon:false,red:0,blue:0}}],['rolloff',{shadow_rolloff:true}]]){
            const changed={...edit,...change};
            values[name]=[renderer.eligible(item,changed,true),renderer.editorEligible(item,changed),
              renderer._needsServerModel(item,changed)];
          }
          renderer._requiresServer=()=>true;
          values.process=[renderer.eligible(item,edit,true),renderer.editorEligible(item,edit),
            renderer._needsServerModel(item,edit)];
          const headers={'X-Nkcolor-Selected-Exposures':'1,2,3','X-Nkcolor-Final-Reference':'0.1,0.2,0.3',
            'X-Nkcolor-Density-Bounds':'[[0,1],[0,1],[0,1]]','X-Nkcolor-Table-Bytes':'12',
            'X-Nkcolor-Span':'0.9,0.8,1.2','X-Nkcolor-Exposure-Bits':'64','X-Nkcolor-Rolloff':'2,2,2,0.5,0.5,0.5,0.1,0.1,0.1,0,0,1,1,0,0,1,1,0,0,1,1',
            'X-Nkcolor-Light-Key':'capture-a:abc','X-Nkcolor-Highlight-Headroom':'1.25'};
          const requests=[];
          renderer._request=(path,payload)=>{requests.push({path,payload});
            return Promise.resolve({headers:{get:name=>path.includes('precal-light')?(name==='X-Nkcolor-Light-Key'?'capture-a:abc':null):(headers[name]??null)},
              arrayBuffer:()=>Promise.resolve(new ArrayBuffer(path.includes('precal-light')?6*65536:36))})};
          await renderer._runServerModel(item,{...edit,highlight_recovery:true,shadow_rolloff:true},'source-a',null);
          await renderer._runServerModel(item,{...edit,highlight_recovery:true,shadow_rolloff:true},'source-a',null);
          const runs=fixture.FakeWorkerPool.instances[0].runs.map(run=>run.data);
          const light=runs.filter(data=>data.action==='load-light'),render=runs.filter(data=>data.action==='render-model');
          values.requests=requests.map(entry=>entry.path);
          values.light=light.map(data=>[data.lightKey,data.tablesBuffer.byteLength]);
          values.render=render.map(data=>({tableBytes:data.tableBytes,span:data.span,exposureBits:data.exposureBits,
            rolloff:data.rolloff.length,lightKey:data.lightKey,headroom:data.headroom}));
          renderer.dispose();return values;
        })()
        """
    )

    assert result["plain"] == [True, True, False]
    assert result["clipOff"] == [True, True, False]
    for name in ("clip", "recovery", "balance", "rolloff", "process"):
        assert result[name] == [True, True, True], name
    # The film process tables load once per worker
    assert result["requests"] == [
        "/api/library/precal-model.bin",
        "/api/library/precal-light.bin",
        "/api/library/precal-model.bin",
    ]
    assert result["light"] == [["capture-a:abc", 6 * 65536]]
    assert result["render"] == [{
        "tableBytes": 12, "span": [0.9, 0.8, 1.2], "exposureBits": 64,
        "rolloff": 21, "lightKey": "capture-a:abc", "headroom": 1.25,
    }] * 2


def test_one_failed_browser_render_does_not_send_the_tab_to_the_server(browser):
    # 2026-11-19: one failed render (for example, the pixel cache cleared by a
    # roll film change while it ran) marked the whole tab "server" until the
    # decision was cleared. Now only a result that differs from the server's
    # does.
    result = browser.evaluate(
        """
        (()=>{
          const {renderer}=makePrecalibrationClientFixture();
          renderer._areaDecisions.editor=null;renderer._areaDecisions.precal='client';
          renderer._renderFailed('editor');renderer._renderFailed('precal');
          const values={editor:renderer.decisionFor('editor'),precal:renderer.decisionFor('precal')};
          renderer.dispose();return values;
        })()
        """
    )
    assert result == {"editor": None, "precal": "client"}


def test_render_editor_requests_editor_quality_with_exact_max_pixels_and_thumbnails_do_not_downscale(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const fixture=makePrecalibrationClientFixture(),{renderer,item,edit}=fixture;
          const seen=[];
          renderer._areaDecisions.editor='client';
          renderer._renderRgba=async(_item,_edit,options)=>{
            seen.push({area:options.area,quality:options.quality,maxPixels:options.maxPixels ?? null});
            return{rgba:new Uint8Array(4).buffer,width:1,height:1};
          };
          for(const pixels of [600,1800,2400]){
            await renderer.renderEditor(item,{...edit,edit_preview_pixels:pixels,preview_resolution:'fast'});
          }
          let canvases=0,draws=0;
          renderer._createCanvas=()=>{
            canvases+=1;
            return{width:0,height:0,getContext:()=>({putImageData:()=>{},drawImage:()=>{draws+=1}}),toBlob:cb=>cb(new Blob(['ok']))};
          };
          renderer._createImageData=(data,w,h)=>({data,width:w,height:h});
          renderer._serializeCapture=value=>value;
          await renderer.render(item,edit,1,{});
          renderer.dispose();
          return{seen,canvases,draws};
        })()
        """
    )
    assert result == {
        "seen": [
            {"area": "editor", "quality": "editor", "maxPixels": 600},
            {"area": "editor", "quality": "editor", "maxPixels": 1800},
            {"area": "editor", "quality": "editor", "maxPixels": 2400},
            {"area": "precal", "quality": "thumbnail", "maxPixels": None},
        ],
        "canvases": 1,
        "draws": 0,
    }
