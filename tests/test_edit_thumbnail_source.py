"""The Edit frame list thumbnail always shows the edited render.

User report, 2026-11-13: the thumbnail bar followed the Raw negative button,
and sometimes stayed on the raw negative. The open frame's thumbnail is drawn
from the viewer. The raw negative and the original Nikon output also go into
the viewer's image element, and the browser-built preview draws into the live
canvas and leaves the image element as it was.
"""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture
def browser():
    with running_browser() as page:
        yield page


def test_thumbnail_never_shows_the_raw_negative_or_the_original(browser):
    result = browser.evaluate(
        """
        (async()=>{
          sessionFeature.stopPolling();scanFeature.stopMediaPolling();
          const solid=async(red,green,blue)=>{
            const canvas=new OffscreenCanvas(120,80),context=canvas.getContext('2d');
            context.fillStyle=`rgb(${red},${green},${blue})`;context.fillRect(0,0,120,80);
            return canvas.convertToBlob({type:'image/png'});
          };
          const edited=await solid(0,0,255),original=await solid(255,255,0),raw=await solid(255,0,0);
          const originalRequest=apiClient.request.bind(apiClient);
          const originalEligible=precalibrationClientRenderer.editorEligible.bind(precalibrationClientRenderer);
          const originalEnsure=editPixelsFeature.ensureBase.bind(editPixelsFeature);
          const originalRender=editPixelsFeature.renderLive.bind(editPixelsFeature);
          const originalHistograms=editPixelsFeature.prepareHistograms.bind(editPixelsFeature);
          const item={id:'thumb-a',name:'Thumb A',process:'ready',cache_ready:true,
            nikon_available:true,preview:false,frame:0,frame_rotation:0};
          apiClient.request=async(path,body,options)=>{
            if(path==='/api/geometry')return{real_crop:[0,0,1,1],safe_crop:[0,0,1,1]};
            if(path==='/api/crop-source.jpg')return new Response(serveOriginal?original:edited,{headers:{'X-Nkcolor-Render-Ms':'3'}});
            if(path==='/api/raw-negative.jpg')return new Response(raw,{headers:{'X-Nkcolor-Capture-Id':item.id}});
            return originalRequest(path,body,options);
          };
          let browserPreview=false,serveOriginal=false;
          precalibrationClientRenderer.editorEligible=()=>browserPreview;
          editPixelsFeature.ensureBase=async()=>{
            const canvas=document.getElementById('livePreview');canvas.width=120;canvas.height=80;
            const context=canvas.getContext('2d');context.fillStyle='rgb(0,255,0)';context.fillRect(0,0,120,80);
            return true;
          };
          editPixelsFeature.renderLive=()=>{document.getElementById('imageFrame').classList.add('live');return true};
          editPixelsFeature.prepareHistograms=async()=>true;
          const thumbnail=async()=>{
            const entry=libraryItems.find(value=>value.id===item.id);
            const source=frameLibraryFeature.thumbnailSource(entry);
            if(!source.startsWith('data:'))return 'server';
            const image=new Image();image.src=source;await image.decode();
            const canvas=document.createElement('canvas');canvas.width=image.naturalWidth;canvas.height=image.naturalHeight;
            const context=canvas.getContext('2d');context.drawImage(image,0,0);
            const [red,green,blue]=context.getImageData(canvas.width>>1,canvas.height>>1,1,1).data;
            if(red>200&&green>200&&blue<60)return 'original';
            if(red>200&&green<60&&blue<60)return 'raw';
            if(red<60&&green>200&&blue<60)return 'browser edit';
            if(red<60&&green<60&&blue>200)return 'server edit';
            return `other ${red},${green},${blue}`;
          };
          try{
            workspaceState.setProject({path:'/thumbs',library:[item]});
            libraryItems=workspaceState.getProject().library;
            editWorkspace.hydrate({available:true,activeId:item.id,libraryItems},{render:false});
            const answer={};
            await editPreviewFeature.load({preserveView:false});
            answer.serverEdit=await thumbnail();
            await editPreviewFeature.toggleRaw();
            answer.rawShown=editPreviewSnapshot().rawActive;
            // A crop or geometry edit redraws the thumbnail while the raw
            // negative is on screen.
            editWorkspace.acceptEditedGeometry(currentCropGeometry());
            answer.geometryWhileRaw=await thumbnail();
            // Raw negative off: the browser builds the edited preview in the
            // live canvas; the image element still holds the raw negative.
            browserPreview=true;
            await editPreviewFeature.toggleRaw();
            answer.rawOff=await thumbnail();
            // Hold for original: the original Nikon output goes into the
            // image element.
            serveOriginal=true;
            await editPreviewFeature.load({original:true});
            answer.original=await thumbnail();
            return answer;
          }finally{
            apiClient.request=originalRequest;
            precalibrationClientRenderer.editorEligible=originalEligible;
            editPixelsFeature.ensureBase=originalEnsure;
            editPixelsFeature.renderLive=originalRender;
            editPixelsFeature.prepareHistograms=originalHistograms;
          }
        })()
        """
    )

    assert result == {
        "serverEdit": "server edit",
        "rawShown": True,
        "geometryWhileRaw": "server edit",
        "rawOff": "browser edit",
        "original": "browser edit",
    }
