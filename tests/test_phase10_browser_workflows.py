"""Browser workflow gates for the Phase 10 controller boundaries."""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture
def browser():
    with running_browser() as page:
        yield page


def test_tab_switch_during_active_render_keeps_the_selected_workspace(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          const originalRequest=apiClient.request.bind(apiClient);
          let resolveRender;
          apiClient.request=(path,body,options)=>{
            if(path==='/api/render')return new Promise(resolve=>{resolveRender=resolve});
            return originalRequest(path,body,options);
          };
          try{
            const item={id:'render-a',name:'Render A',process:'ready',cache_ready:true,
              nikon_available:true,frame_rotation:0};
            workspaceState.setLibrary([item]);libraryItems=workspaceState.getProject().library;
            // Pre-calibration is an experimental preference, off by default
            workspaceState.setPreferences({...workspaceState.getPreferences(),experimental:{precalibration:true}});applyPrecalibrationPreference();
            editWorkspace.hydrate({available:true,activeId:item.id,libraryItems},{render:false});
            document.querySelector('.tab[data-tab="edit"]').click();
            await new Promise(resolve=>setTimeout(resolve,0));
            const queued=queueRender('display');
            await new Promise(resolve=>setTimeout(resolve,0));
            const during={active:editRenderFeature.active,busy:document.body.classList.contains('busy'),
              tab:shellFeature.activeTab};
            document.querySelector('.tab[data-tab="precalibration"]').click();
            await new Promise(resolve=>setTimeout(resolve,0));
            resolveRender(new Response(new Blob(['rendered'],{type:'image/jpeg'}),{headers:{
              'X-Nkcolor-Quality':'display','X-Nkcolor-Render-Ms':'12',
              'X-Nkcolor-Exposures':'1/1/1','X-Nkcolor-Crop':'null'}}));
            await editRenderFeature.whenIdle();
            return{queued,during,after:{tab:shellFeature.activeTab,
              mode:document.getElementById('mainLayout').classList.contains('precalibration-mode'),
              selected:document.querySelector('.tab.active')?.dataset.tab,
              renderActive:editRenderFeature.active,busy:document.body.classList.contains('busy'),
              label:document.getElementById('viewLabel').textContent,
              hasImage:document.getElementById('preview').src.startsWith('blob:')}};
          }finally{apiClient.request=originalRequest}
        })()
        """
    )

    assert result == {
        "queued": True,
        "during": {"active": True, "busy": True, "tab": "edit"},
        "after": {
            "tab": "precalibration",
            "mode": True,
            "selected": "precalibration",
            "renderActive": False,
            "busy": False,
            "label": "Edited Nikon output",
            "hasImage": True,
        },
    }


def test_browser_edit_open_does_not_start_a_server_image_render(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          const requests=[];
          const originalRequest=apiClient.request.bind(apiClient);
          const originalEligible=precalibrationClientRenderer.editorEligible.bind(precalibrationClientRenderer);
          const originalEnsure=editPixelsFeature.ensureBase.bind(editPixelsFeature);
          const originalRender=editPixelsFeature.renderLive.bind(editPixelsFeature);
          const item={id:'client-edit-a',name:'Client Edit A',process:'ready',cache_ready:true,
            nikon_available:true,preview:false,frame:0,frame_rotation:0};
          apiClient.request=async(path,body,options)=>{
            requests.push(path);
            if(path==='/api/geometry')return{real_crop:[.1,.2,.9,.8],safe_crop:[.1,.2,.9,.8]};
            if(path==='/api/crop-source.jpg')throw new Error('server image render must not start');
            return originalRequest(path,body,options);
          };
          precalibrationClientRenderer.editorEligible=()=>true;
          editPixelsFeature.ensureBase=async()=>{
            const canvas=document.getElementById('livePreview');canvas.width=1800;canvas.height=1200;
            return true;
          };
          editPixelsFeature.renderLive=()=>{document.getElementById('imageFrame').classList.add('live');return true};
          try{
            workspaceState.setProject({path:'/client-edit',library:[item]});
            libraryItems=workspaceState.getProject().library;
            editWorkspace.hydrate({available:true,activeId:item.id,libraryItems},{render:false});
            const loaded=await editPreviewFeature.load({preserveView:false});
            return{loaded,requests,source:editViewportFeature.source,
              live:document.getElementById('imageFrame').classList.contains('live')};
          }finally{
            apiClient.request=originalRequest;
            precalibrationClientRenderer.editorEligible=originalEligible;
            editPixelsFeature.ensureBase=originalEnsure;
            editPixelsFeature.renderLive=originalRender;
          }
        })()
        """
    )

    assert result["loaded"] is True
    assert [path for path in result["requests"] if path != "/api/debug-log"] == [
        "/api/geometry"
    ]
    assert "/api/debug-log" in result["requests"]
    assert result["source"]["width"] == 1800
    assert result["source"]["height"] == 1200
    assert result["live"] is True


def test_session_poll_does_not_restart_the_scan_that_is_opening(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          const originalRequest=apiClient.request.bind(apiClient);
          const originalLoad=editPreviewFeature.load.bind(editPreviewFeature);
          let resolveSelection;
          let selectionRequests=0;
          const item={id:'slow-scan',name:'Slow scan.tiff',process:'negative',
            cache_ready:true,prepared:true,nikon_available:false,infrared_available:false,
            preview:false,frame:0,frame_rotation:0,thumbnail_version:1};
          apiClient.request=async(path,body,options)=>{
            if(path==='/api/library/select'){
              selectionRequests+=1;
              return new Promise(resolve=>{resolveSelection=resolve});
            }
            if(path==='/api/histograms')return{capture_id:item.id,pending:true};
            return originalRequest(path,body,options);
          };
          editPreviewFeature.load=async()=>{
            document.getElementById('emptyPreview').style.display='none';
            return true;
          };
          try{
            workspaceState.setProject({path:'/roll',library:[item]});
            libraryItems=workspaceState.getProject().library;
            editWorkspace.hydrate({available:false,activeId:null,libraryItems},{render:false});
            const opening=selectLibraryItem(item,false);
            await Promise.resolve();
            const during=editSelectionSnapshot();
            await observeSessionEnvelope({project_path:'/roll',library:[item],
              active_capture_id:item.id,job:null});
            const afterPoll={requests:selectionRequests,snapshot:editSelectionSnapshot()};
            resolveSelection({active_capture_id:item.id,library:[item],cms_supported:false,
              nikon_available:false});
            const opened=await opening;
            return{during,afterPoll,opened,requests:selectionRequests,
              active:activeCapture(),empty:document.getElementById('emptyPreview').style.display};
          }finally{
            apiClient.request=originalRequest;
            editPreviewFeature.load=originalLoad;
          }
        })()
        """
    )

    assert result["during"]["active"] is True
    assert result["during"]["pending"] is False
    assert result["during"]["targetId"] == "slow-scan"
    assert result["afterPoll"]["requests"] == 1
    assert result["afterPoll"]["snapshot"]["version"] == result["during"]["version"]
    assert result["afterPoll"]["snapshot"]["targetId"] == "slow-scan"
    assert result["opened"] is True
    assert result["requests"] == 1
    assert result["active"] == "slow-scan"
    assert result["empty"] == "none"


def test_server_only_edit_controls_replace_the_stale_browser_preview(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          const item={id:'rgbi-a',name:'RGBI A',process:'ready',cache_ready:true,
            nikon_available:true,infrared_available:true,preview:false,frame:0,frame_rotation:0};
          workspaceState.setProject({path:'/rgbi',library:[item]});
          libraryItems=workspaceState.getProject().library;
          editWorkspace.hydrate({available:true,activeId:item.id,libraryItems,
            exactNikonAvailable:true},{render:false});
          state.cms=false;
          precalibrationClientRenderer._environment={backend:'cpu',workerCount:1,
            editorExact:true};
          precalibrationClientRenderer._areaDecisions.editor='client';
          editPixelsFeature.basePixels=new Uint8ClampedArray([1,2,3,255]);
          const originalLoad=editWorkspace.loadFullPreview.bind(editWorkspace);
          const originalLive=editPixelsFeature.renderLive.bind(editPixelsFeature);
          const calls=[];
          editWorkspace.loadFullPreview=(original,preserve)=>{
            calls.push(['server',state.enhancement.roc,state.infrared_dust]);
            return Promise.resolve(true)};
          editPixelsFeature.renderLive=()=>{calls.push(['browser']);return true};
          try{
            state.enhancement={gem:0,roc:7,
              dee:{enabled:false,shadow:0,highlight:0,threshold:0}};
            state.infrared_dust='off';
            await loadSettledEditorPreview();
            state.enhancement={gem:0,roc:0,
              dee:{enabled:false,shadow:0,highlight:0,threshold:0}};
            state.infrared_dust='fine';
            await loadSettledEditorPreview();
            return calls;
          }finally{
            editWorkspace.loadFullPreview=originalLoad;
            editPixelsFeature.renderLive=originalLive;
          }
        })()
        """
    )

    assert result == [["server", 7, "off"], ["server", 0, "fine"]]


def test_preview_to_scan_replacement_runs_through_scan_notification_and_edit_selection(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          document.querySelector('.tab[data-tab="scan"]').click();
          const originalRequest=apiClient.request.bind(apiClient),requests=[],selectCalls=[],errors=[];
          const originalSelect=editWorkspace.select.bind(editWorkspace);
          editWorkspace.select=(item,showEditor)=>{selectCalls.push([item?.id,showEditor]);
            return originalSelect(item,showEditor)};
          const rejection=event=>errors.push(String(event.reason?.stack||event.reason));
          window.addEventListener('unhandledrejection',rejection);
          const imageBlob=await(await fetch('/test/blue.png')).blob();
          const preview={id:'preview-a',name:'Preview A',process:'ready',cache_ready:true,
            nikon_available:true,preview:true,frame:0,frame_rotation:0};
          const scanned={id:'scan-a',name:'Frame 1',process:'ready',cache_ready:true,
            nikon_available:true,preview:false,frame:0,frame_rotation:0};
          apiClient.request=async(path,body,options)=>{
            requests.push(path);
            if(path==='/api/library/select')return{active_capture_id:'scan-a',library:[preview,scanned],
              cms_supported:true,nikon_available:true};
            if(path==='/api/crop-source.jpg')return new Response(imageBlob,{headers:{
              'X-Nkcolor-Render-Ms':'8','Server-Timing':'render;dur=8'}});
            if(path==='/api/edit-base.jpg')return new Response(imageBlob);
            if(path==='/api/geometry')return{real_crop:[.1,.2,.9,.8],safe_crop:[.1,.2,.9,.8]};
            if(path==='/api/histograms')return{capture_id:'scan-a',red:[0,1],green:[0,1],
              blue:[0,1],bounds:[[0,1],[0,1],[0,1]]};
            return originalRequest(path,body,options);
          };
          try{
            workspaceState.setProject({path:'/roll',library:[preview]});
            libraryItems=workspaceState.getProject().library;
            const saved=savedEditState.complete();saved.output.brightness=.31;
            saved.geometry.crop=[.15,.2,.85,.8];saved.geometry.crop_modified=true;
            savedEditState.write('capture:preview-a',saved);savedEditState.setActive(preview);
            savedEditState.restore(saved,true,0);
            editWorkspace.hydrate({available:true,activeId:'preview-a',libraryItems,
              exactNikonAvailable:true},{render:false});
            const frame={index:0,frame:1,offset:7,preview_capture_id:'preview-a',preview_offset:7,
              queued:false,state:'preview'};
            scanFrames=[frame];
            // 2026-11-01: the server gives the scan its preview's edit when it
            // lands (_adopt_frame_edit); the shared state brings it here.
            savedEditState.write('capture:scan-a',JSON.parse(JSON.stringify(saved)));
                scanFeature.syncJob({state:'scanning',kind:'scan',items:[{frame:1,kind:'scan',
                  state:'complete',capture_id:'scan-a',offset:7,quarter_turns:0}]});
                const copiedBeforeSelection=savedEditState.read('capture:scan-a');
                const deadline=performance.now()+3000;
                const visible=()=>document.getElementById('preview').src.startsWith('blob:')
                  ||document.getElementById('imageFrame').classList.contains('live');
                while((activeCapture()!=='scan-a'||editSelectionSnapshot().active||!visible())&&performance.now()<deadline){
                  await new Promise(resolve=>setTimeout(resolve,10));
                }
            return{sameFrame:scanFrames[0]===frame,frame:{scan:frame.scan_capture_id,
                offset:frame.scan_offset,replacement:frame.activeReplacementStarted},
              library:libraryItems.map(item=>item.id),active:activeCapture(),
              selection:editSelectionSnapshot(),copiedBrightness:copiedBeforeSelection.output.brightness,
                  restoredBrightness:state.output.brightness,requestPaths:requests,selectCalls,errors,
                  previewLoaded:document.getElementById('preview').src.startsWith('blob:'),
                  liveLoaded:document.getElementById('imageFrame').classList.contains('live')};
          }finally{apiClient.request=originalRequest;editWorkspace.select=originalSelect;
            window.removeEventListener('unhandledrejection',rejection)}
        })()
        """
    )

    assert result["sameFrame"] is True
    assert result["frame"] == {"scan": "scan-a", "offset": 7, "replacement": True}
    assert result["library"] == ["preview-a", "scan-a"]
    assert "/api/library/select" in result["requestPaths"], result
    assert result["active"] == "scan-a", result
    assert result["selectCalls"] == [["scan-a", False]]
    assert result["errors"] == []
    assert result["selection"]["active"] is False
    assert result["selection"]["pending"] is False
    assert result["copiedBrightness"] == 0.31
    assert result["restoredBrightness"] == 0.31
    assert any(
        path in result["requestPaths"]
        for path in ("/api/crop-source.jpg", "/api/edit-base.jpg")
    )
    assert result["previewLoaded"] or result["liveLoaded"]


def test_saved_edit_reload_restores_image_controls_and_crop(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
              const originalRequest=apiClient.request.bind(apiClient),requests=[];
          const imageBlob=await(await fetch('/test/blue.png')).blob();
          const recoveredBase=await(await fetch('/test/slow-red.png')).blob();
          const item={id:'saved-a',name:'Saved A',process:'ready',cache_ready:true,
            nikon_available:true,preview:false,frame:0,frame_rotation:1};
          const saved=savedEditState.complete();
          saved.output.brightness=.42;saved.output.contrast=-.15;
          saved.cms=true;saved.highlight_recovery=true;
          saved.geometry={...saved.geometry,quarter_turns:1,rotation:3.5,
            crop:[.2,.25,.8,.75],crop_modified:true,autocrop:false};
          apiClient.request=async(path,body,options)=>{
            requests.push(path);
            if(path==='/api/debug-log')return{ok:true};
            if(path==='/api/library/select')return{active_capture_id:item.id,library:[item],
              cms_supported:true,nikon_available:true};
            if(path==='/api/crop-source.jpg')return new Response(imageBlob,{headers:{
              'X-Nkcolor-Render-Ms':'9','Server-Timing':'render;dur=9'}});
            if(path==='/api/edit-base.jpg')return new Response(
              body.highlight_recovery?recoveredBase:imageBlob
            );
            if(path==='/api/geometry')return{real_crop:[.2,.25,.8,.75],safe_crop:[.18,.23,.82,.77]};
            if(path==='/api/histograms')return{capture_id:item.id,red:[0,1],green:[0,1],
              blue:[0,1],bounds:[[0,1],[0,1],[0,1]]};
            return originalRequest(path,body,options);
          };
          // This test is about the saved edit; the image takes the server
          // path (the fake frame has no pixels for a browser render).
          const originalEligible=precalibrationClientRenderer.editorEligible.bind(precalibrationClientRenderer);
          precalibrationClientRenderer.editorEligible=()=>false;
          try{
            workspaceState.setProject({path:'/saved-roll',library:[item]});
            libraryItems=workspaceState.getProject().library;
            editWorkspace.hydrate({available:false,activeId:null,libraryItems},{render:false});
            savedEditState.write('capture:saved-a',saved);
            const opened=await selectLibraryItem(item,true);
            const histogramDeadline=performance.now()+3000;
            while(editColorFeature.histograms.live.white.reduce((sum,value)=>sum+value,0)===0
              &&performance.now()<histogramDeadline){await new Promise(resolve=>setTimeout(resolve,10))}
            const recoveredHistogram=JSON.stringify(editColorFeature.histograms.live);
            const editBaseBefore=requests.filter(path=>path==='/api/edit-base.jpg').length;
            document.getElementById('highlightRecovery').checked=false;
            document.getElementById('highlightRecovery').dispatchEvent(new Event('change',{bubbles:true}));
            const updateDeadline=performance.now()+3000;
            while(requests.filter(path=>path==='/api/edit-base.jpg').length===editBaseBefore
              &&performance.now()<updateDeadline){await new Promise(resolve=>setTimeout(resolve,10))}
            while(JSON.stringify(editColorFeature.histograms.live)===recoveredHistogram
              &&performance.now()<updateDeadline){await new Promise(resolve=>setTimeout(resolve,10))}
            const geometry=editGeometryFeature.displayedGeometry();
            return{opened,active:activeCapture(),tab:shellFeature.activeTab,
              image:{loaded:document.getElementById('preview').src.startsWith('blob:'),
                width:document.getElementById('preview').naturalWidth,
                label:document.getElementById('viewLabel').textContent},
              state:{brightness:state.output.brightness,contrast:state.output.contrast,cms:state.cms,
                highlight:state.highlight_recovery,geometry},
              controls:{brightness:document.getElementById('brightness').value,
                contrast:document.getElementById('contrast').value,
                cms:document.getElementById('cms').checked,
                highlight:document.getElementById('highlightRecovery').checked,
                autocrop:document.getElementById('autocrop').checked,
                rotation:document.getElementById('rotationValue').value},
              crop:{runtime:currentCropGeometry(),displayed:editGeometryFeature.displayedCrop()},
              requests,
              histogram:{recovered:recoveredHistogram,
                current:JSON.stringify(editColorFeature.histograms.live),
                total:editColorFeature.histograms.live.white.reduce((sum,value)=>sum+value,0)}};
          }finally{apiClient.request=originalRequest;precalibrationClientRenderer.editorEligible=originalEligible}
        })()
        """
    )

    assert result["opened"] is True
    assert result["active"] == "saved-a"
    assert result["tab"] == "edit"
    assert result["image"] == {
        "loaded": True,
        "width": 1,
        "label": "Edited Nikon output",
    }
    assert result["state"]["brightness"] == 0.42
    assert result["state"]["contrast"] == -0.15
    assert result["state"]["cms"] is True
    assert result["state"]["highlight"] is False
    assert result["state"]["geometry"]["crop"] == [0.2, 0.25, 0.8, 0.75]
    assert result["state"]["geometry"]["crop_modified"] is True
    assert result["controls"] == {
        "brightness": "42",
        "contrast": "-15",
        "cms": True,
        "highlight": False,
        "autocrop": False,
        "rotation": "3.50",
    }
    assert result["crop"] == {
        "runtime": {"real_crop": [0.2, 0.25, 0.8, 0.75], "safe_crop": [0.18, 0.23, 0.82, 0.77]},
        "displayed": [0.2, 0.25, 0.8, 0.75],
    }
    assert "/api/library/select" in result["requests"]
    assert "/api/crop-source.jpg" in result["requests"]
    assert result["requests"].count("/api/edit-base.jpg") >= 2
    assert result["histogram"]["total"] > 0
    assert result["histogram"]["current"] != result["histogram"]["recovered"]


def test_hold_for_original_never_resizes_the_live_canvas(browser):
    # 2026-10-09 regression: Hold for original drew a small server draft into
    # the live canvas. The next slider drag wrote the full-size live pixels
    # into that small canvas, so the view showed one corner, zoomed in.
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          const requests=[];
          const originalRequest=apiClient.request.bind(apiClient);
          const originalEligible=precalibrationClientRenderer.editorEligible.bind(precalibrationClientRenderer);
          const originalEnsure=editPixelsFeature.ensureBase.bind(editPixelsFeature);
          const originalRender=editPixelsFeature.renderLive.bind(editPixelsFeature);
          const originalHistograms=editPixelsFeature.prepareHistograms.bind(editPixelsFeature);
          const item={id:'hold-a',name:'Hold A',process:'ready',cache_ready:true,
            nikon_available:true,preview:false,frame:0,frame_rotation:0};
          const png=await (await fetch('/test/blue.png')).blob();
          apiClient.request=async(path,body,options)=>{
            requests.push([path,body?.output?.brightness]);
            if(path==='/api/geometry')return{real_crop:[.1,.2,.9,.8],safe_crop:[.1,.2,.9,.8]};
            if(path==='/api/crop-source.jpg')return new Response(png,{headers:{'X-Nkcolor-Render-Ms':'3'}});
            if(path==='/api/render')throw new Error('Hold for original must not use the draft render');
            return originalRequest(path,body,options);
          };
          precalibrationClientRenderer.editorEligible=()=>true;
          editPixelsFeature.ensureBase=async()=>{
            const canvas=document.getElementById('livePreview');canvas.width=1800;canvas.height=1200;
            return true;
          };
          editPixelsFeature.renderLive=()=>{document.getElementById('imageFrame').classList.add('live');return true};
          editPixelsFeature.prepareHistograms=async()=>true;
          const canvas=document.getElementById('livePreview'),frame=document.getElementById('imageFrame');
          const button=document.getElementById('showOriginal');
          const press=type=>button.dispatchEvent(new PointerEvent(type,{bubbles:true,button:0,buttons:type==='pointerdown'?1:0,pointerId:1}));
          try{
            workspaceState.setProject({path:'/hold',library:[item]});
            libraryItems=workspaceState.getProject().library;
            editWorkspace.hydrate({available:true,activeId:item.id,libraryItems},{render:false});
            state.output.brightness=.5;
            await editPreviewFeature.load({preserveView:false});
            press('pointerdown');
            await new Promise(resolve=>setTimeout(resolve,200));
            const held={canvas:[canvas.width,canvas.height],live:frame.classList.contains('live'),
              mode:editPreviewSnapshot().sourceMode,label:document.getElementById('viewLabel').textContent};
            press('pointerup');
            await new Promise(resolve=>setTimeout(resolve,200));
            const released={canvas:[canvas.width,canvas.height],live:frame.classList.contains('live'),
              mode:editPreviewSnapshot().sourceMode,label:document.getElementById('viewLabel').textContent};
            return{held,released,renders:requests.filter(([path])=>path==='/api/render').length,
              original:requests.filter(([path])=>path==='/api/crop-source.jpg').map(([,value])=>value)};
          }finally{
            apiClient.request=originalRequest;
            precalibrationClientRenderer.editorEligible=originalEligible;
            editPixelsFeature.ensureBase=originalEnsure;
            editPixelsFeature.renderLive=originalRender;
            editPixelsFeature.prepareHistograms=originalHistograms;
            state.output.brightness=0;
          }
        })()
        """
    )

    # Since 2026-11-19 the original renders in the browser too (user: "we
    # need to be moving this to client"): no server request, and the live
    # canvas keeps its size.
    assert result == {
        "held": {"canvas": [1800, 1200], "live": True, "mode": "client", "label": "Original Nikon output"},
        "released": {"canvas": [1800, 1200], "live": True, "mode": "client", "label": "Edited Nikon output"},
        "renders": 0,
        "original": [],
    }
