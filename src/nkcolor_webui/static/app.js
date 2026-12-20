const apiModels=globalThis.NkcolorApiModels;
const {ApiClient}=globalThis.NkcolorApiClient;
const {ObjectUrlStore,WorkerPool}=globalThis.NkcolorBrowserResources;
const {KeyedList,AppStore}=globalThis.NkcolorBrowserState;
const {ImageThumbnail,ThumbnailBlobLoader}=globalThis.NkcolorImageThumbnail;
const {FrameCard,createScanModeAdapter,createEditModeAdapter,createPrecalModeAdapter}=globalThis.NkcolorFrameCard;
const {CurveEditor,evaluateCurve,curveFunctionsEqual:sharedCurveFunctionsEqual}=globalThis.NkcolorCurveEditor;
const {HistogramView,histogramValueAt:sharedHistogramValueAt}=globalThis.NkcolorHistogramView;
const {RangeControl}=globalThis.NkcolorRangeControl;
const {ScrubNumber}=globalThis.NkcolorScrubNumber;
const {RectangleTool,createCropRectangleAdapter,createAnalysisRectangleAdapter}=globalThis.NkcolorRectangleTool;
const {ImageViewport,transformedSize:viewportTransformedSize}=globalThis.NkcolorImageViewport;
const {geometryMetadata:cropGeometryMetadata}=globalThis.NkcolorCropGeometry;
const {PreferencesFeature,DEFAULTS:preferenceDefaults,DEFAULT_MODULES:moduleCatalog}=globalThis.NkcolorPreferencesFeature;
const {HotkeysFeature,HOTKEY_CATALOG:hotkeyCatalog}=globalThis.NkcolorHotkeysFeature;
const {ExportFeature}=globalThis.NkcolorExportFeature;
const {PrecalibrationFeature}=globalThis.NkcolorPrecalibrationFeature;
const {PrecalibrationClientRenderer}=globalThis.NkcolorPrecalibrationClient;
const {BandingFeature}=globalThis.NkcolorBandingFeature;
const {RollNegativeFeature}=globalThis.NkcolorRollNegativeFeature;
const {RollAnalysisFeature}=globalThis.NkcolorRollAnalysisFeature;
const {TestChartIdentifier}=globalThis.NkcolorTestChartIdentifier;
const {ACTIVE_JOB_STATES:activeJobStates,SHARED_CONTROL_IDS:sharedScannerIds,ScanApplicationState,ScanFeature,formatEta,scanEta}=globalThis.NkcolorScanFeature;
const {EditFeature,EditLifecycle}=globalThis.NkcolorEditFeature;
const {EditPreviewFeature}=globalThis.NkcolorEditPreviewFeature;
const {EditRenderFeature}=globalThis.NkcolorEditRenderFeature;
const {ScanFrameListFeature,ScannerActivityView}=globalThis.NkcolorScanFramesFeature;
const {ProjectFeature}=globalThis.NkcolorProjectFeature;
const {SessionFeature}=globalThis.NkcolorSessionFeature;
const {SessionDocumentSection}=globalThis.NkcolorSessionDocument;
const {WorkspaceStateController}=globalThis.NkcolorWorkspaceState;
const {FrameListCoordinator}=globalThis.NkcolorFrameListCoordinator;
const {ApplicationStartupController}=globalThis.NkcolorApplicationStartup;
const {ScanWorkspaceCoordinator}=globalThis.NkcolorScanWorkspace;
const {EditWorkspaceCoordinator}=globalThis.NkcolorEditWorkspace;
const {EditColorFeature}=globalThis.NkcolorEditColorFeature;
const {SavedEditState,mergeDefaults:mergedDefaults}=globalThis.NkcolorSavedEditState;
const {ShellFeature}=globalThis.NkcolorShellFeature;
const {FrameLibraryFeature,ThumbnailPipeline}=globalThis.NkcolorFrameLibraryFeature;
const {EditGeometryFeature}=globalThis.NkcolorEditGeometryFeature;
const {EditHealFeature}=globalThis.NkcolorEditHealFeature;
const {EditPixelsFeature,createPixelMath}=globalThis.NkcolorEditPixelsFeature;
const {EditViewportFeature}=globalThis.NkcolorEditViewportFeature;
function $(id){return document.getElementById(id)}
function svgElement(name,attributes={}){const item=document.createElementNS('http://www.w3.org/2000/svg',name);for(const [key,value] of Object.entries(attributes))item.setAttribute(key,value);return item}
const channels=['red','green','blue'];
const clientBuild='2026-09-14-client-processing-3';
const defaultScanQuarterTurns=apiModels.DEFAULT_SCAN_QUARTER_TURNS;
const identity=()=>[[0,0],[1,1]];
const hueIdentity=()=>[];
const editDefaults=()=>({curves:{red:identity(),green:identity(),blue:identity()},matrix:[[1,0,0],[0,1,0],[0,0,1]],shadow_rolloff:false,analysis_rect:null,output:{curves:{master:identity(),red:identity(),green:identity(),blue:identity()},curve_gamma:{master:1,red:1,green:1,blue:1},brightness:0,contrast:0,balance:[0,0,0],temperature:0,luminance:0,saturation:0,vibrance:0,hue:0,lch:{lightness:identity(),chroma:identity(),hue:hueIdentity(),hue_offset:0},grading:{shadows:[0,0],midtones:[0,0],highlights:[0,0]}},grading_set:{shadows:false,midtones:false,highlights:false},cms:true,highlight_recovery:false,highlight_recovery_knee:0.90,inversion_balance:{nikon:true},banding_correction:preferences?.defaults?.bandingCorrection!==false,fringe_correction:false,ls5000_black:{clip:preferences?.defaults?.ls5000BlackClip===true,channel_mix:preferences?.defaults?.ls5000ChannelMix===true},enhancement:{gem:0,roc:0,dee:{enabled:false,shadow:0,highlight:0,threshold:0}},infrared_dust:'off',optical_dust_detect:false,optical_dust_model:'ml',dust_strokes:[],quality:'display',geometry:{quarter_turns:0,flip_horizontal:false,flip_vertical:false,rotation:0,crop:[0,0,1,1],crop_modified:false,autocrop:true,autocrop_buffer:0,debug_crop:false}});
const sharedStateSchema=apiModels.SHARED_STATE_SCHEMA;
let preferences=JSON.parse(JSON.stringify(preferenceDefaults));
const scannerDefaults={device:'',scanFolder:'',namePrefix:'Scan (',startingIndex:'1',nameDigits:'3',nameSuffix:')',film:'negative',format:'',dpi:'4000',previewDpi:'500',overscan:'0',fullWidth:false,samples:'1',superfine:false,irDustRemoval:'during_scan',dustQuality:'normal',scanOpticalDust:false,whiteBalance:'default',lockAe:false,meter:true,nikonMeter:true,focusMode:'default',focusX:'0.5',focusY:'0.5',focusPosition:'0',forceAutofocus:false,exposureR:'',exposureG:'',exposureB:'',lockPipeline:true,saveThumbnail:false,ejectAfterScan:false};
function normalizedScanner(saved,schema=0){const legacy=saved||{};const result={...scannerDefaults,...legacy};if(!Object.hasOwn(legacy,'irDustRemoval')){const hasLegacy=['dustDriver','clean','infrared'].some(name=>Object.hasOwn(legacy,name));result.irDustRemoval=!hasLegacy||legacy.dustDriver==='nkscan'||legacy.dustDriver==='openice'||legacy.clean===true?'during_scan':legacy.infrared===true?'after_scan':'none'}if(Number(schema||0)<6)Object.assign(result,{film:'negative',whiteBalance:'default',irDustRemoval:'during_scan',meter:true,nikonMeter:true,focusMode:'default',lockPipeline:true,ejectAfterScan:false});for(const id of ['dustDriver','previewDust','infrared','clean','previewClean'])delete result[id];for(const id of ['dpi','previewDpi','overscan','samples','focusX','focusY','focusPosition'])if(result[id]===undefined||result[id]===null||result[id]==='')result[id]=scannerDefaults[id];return result}
const state=editDefaults();
const savedEditState=new SavedEditState({state,defaults:editDefaults,cleanGeometry,debugCrop:()=>$('geometrySection')?.open});
const objectUrls=new ObjectUrlStore();
let precalibrationDragActive=false;
let scanFrames=[],libraryItems=[],directScanner=false,scannerConnected=false;
let scanFeature=null;
let scanApplicationState=null;
let scanWorkspace=null;
let scanRotationTarget=null;
let editWorkspace=null;
let editPreviewFeature=null;
let editRenderFeature=null;
let editColorFeature=null;
let lensCorrectionFeature=null;
let editGeometryFeature=null;
let editHealFeature=null;
let dustModeFeature=null;
let editPixelsFeature=null;
// True while the Edit view shows the original Nikon output in the browser.
let originalShown=false;
let editViewportFeature=null;
let bandingFeature=null;
let rollNegativeFeature=null;
// The frames whose lights the page just changed, while the roll status loads
const pendingFrameConversionChanges=new Set();
let rollAnalysisFeature=null;
let testChartIdentifier=null;
let frameLists=null,scanFrameListFeature=null,frameLibraryFeature=null,scannerAddressDpi=4000;
let exportFormats={tiff:true,png:true,jxl:false};
let dustDrivers={off:{available:true},nkscan:{available:true}};
let currentProjectPath='',followSession=new URLSearchParams(location.search).get('follow')==='1';// Each browser is independent unless it follows (user direction, 2026-11-18)
let projectFeature=null;
const workspaceState=new WorkspaceStateController({components:{AppStore},initial:{project:{path:currentProjectPath,library:libraryItems},scannerJob:null,exportFormats,preferences},normalizePreferences:value=>mergedDefaults(preferenceDefaults,value)});
const framingStripImage=new Image();let framingStripVersion='',framingStripLoading=false;
const clientId=globalThis.crypto&&crypto.randomUUID?crypto.randomUUID():`${Date.now()}-${Math.random()}`;
let imageOpenOperationId='';
let shellFeature=null;
let applicationStartup=null;
function debugEvent(_event,_details={}){}
function statusEvent(event,details={}){
  try{
    const body=apiModels.serializeDebugEventRequest({event,details,client_id:clientId});
    void apiClient.request('/api/debug-log',body).catch(()=>{});
  }catch{}
}
function recordPerformance(_name,_elapsedMs,_bytes=0){}
const apiClient=new ApiClient({onWork:renderWorkActivity,onPerformance:recordPerformance});
let softwareWorkActive=false;
function thumbnailPipelineIdle(){return !softwareWorkActive&&!precalibrationDragActive&&!editSelectionSnapshot().active&&!editGeometrySnapshot().activeGesture&&$('viewerProcessing')?.classList.contains('hidden')!==false&&!document.body.classList.contains('busy')}
const thumbnailLoadLimit=Math.max(2,Math.min(4,Number(navigator.hardwareConcurrency)||4));
const thumbnailPipeline=new ThumbnailPipeline({components:{ImageThumbnail,ThumbnailBlobLoader,ObjectUrlStore},concurrency:thumbnailLoadLimit,maxEntries:Number.MAX_SAFE_INTEGER,maxBytes:Number.MAX_SAFE_INTEGER,isIdle:thumbnailPipelineIdle,loadBlob:async(url,{signal})=>(await clientEditedThumbnail(url,signal))||(await apiClient.request(url,undefined,{signal})).blob()});
// Frame list thumbnails render in the browser: the server gives the frame's
// edit (/api/library/thumbnail-edit) and the browser renders the pixels with
// the Edit preview's math. Without a browser render the server thumbnail
// loads.
// The "client processing" switch of the Pre-calibration tab (on by default).
function clientRenderingEnabled(){try{return precalibrationFeature.clientEnabled!==false}catch{return initialClientPrecalibrationEnabled}}
async function clientEditedThumbnail(url,signal){
  const match=/^\/api\/library\/edited-thumb\.jpg\?id=([^&]+)/.exec(String(url));
  if(!match||!clientRenderingEnabled())return null;
  const item=libraryItems.find(entry=>entry.id===decodeURIComponent(match[1]));
  if(!item?.nikon_available)return null;
  try{
    const result=await api('/api/library/thumbnail-edit',apiModels.serializeCaptureIdRequest({id:item.id}),{signal});
    // The server sends the frame's saved edit; the missing values are the
    // defaults, as the server's own render reads them.
    const edit=result?.edit?savedEditState.complete(result.edit):null;
    if(!edit||!precalibrationClientRenderer.eligible(item,edit,true))return null;
    return await precalibrationClientRenderer.render(item,edit,null,{signal});
  }catch(error){if(signal?.aborted)throw error;return null}
}
let forceClientProcessing=false;try{forceClientProcessing=localStorage.getItem('nkcolor-force-client-processing')==='1'}catch{}
// Client hardware acceleration: a fast WebGPU image first, then the exact
// WebAssembly image (user direction, 2026-11-03). On by default; off and
// unavailable when this browser has no WebGPU.
let hardwareAcceleration=true;try{hardwareAcceleration=localStorage.getItem('nkcolor-hardware-acceleration')!=='0'}catch{}
let hardwareAccelerationSupported=null;
const hardwareAccelerationOn=()=>hardwareAcceleration&&hardwareAccelerationSupported!==false;
const precalibrationClientRenderer=new PrecalibrationClientRenderer({components:{WorkerPool},requiresServer:item=>Boolean(rollNegativeFeature?.corrects(rollAnalysisFeature?.frameLight(item?.id)?.light)),workerCount:thumbnailLoadLimit,createWorker:()=>new Worker('/static/precal-worker.js'),request:api,serializers:{source:apiModels.serializeClientPrecalSourceRequest,model:apiModels.serializeClientPrecalModelRequest,capture:apiModels.serializeCaptureIdRequest,reference:apiModels.serializeClientPrecalReferenceRequest},cleanGeometry,defaultOutput:editDefaults().output,applyOutput:(rgba,output)=>{const math=editPixelsFeature.math,target=new Uint8ClampedArray(rgba.length);math.editPixels(rgba,target,math.outputLuts(output),math.gradingOffsets(output),output);return target},factories:{createCanvas:()=>document.createElement('canvas'),createImageData:(data,width,height)=>new ImageData(data,width,height)},storage:localStorage,clientBuild,status:value=>{$('clientProcessingStatus').textContent=value},report:rows=>globalThis.NkcolorPreferencesFeature.renderPerformanceReadout($('clientProcessingReadout'),rows),forceClient:forceClientProcessing,hardwareAcceleration:hardwareAccelerationOn});
function loadThumbnail(image,url){return thumbnailPipeline.load(image,url)}
function releaseThumbnail(image){thumbnailPipeline.release(image)}
// Pre-calibration is an experimental preference, off by default: the release
// is "nikonscan but headless" (user direction, 2026-11-09). Off, its curves and
// matrix stay saved but no render or export gets them, and its tab is hidden.
function precalibrationEnabled(){return workspaceState.getPreferences().experimental?.precalibration===true}
function precalibrationSettings(){if(precalibrationEnabled())return{curves:state.curves,...(state.density_curves?{density_curves:state.density_curves}:{}),matrix:state.matrix,shadow_rolloff:state.shadow_rolloff===true};const defaults=editDefaults();return{curves:defaults.curves,matrix:defaults.matrix,shadow_rolloff:false}}
function applyPrecalibrationPreference(loadRollContext=true){const on=precalibrationEnabled();document.querySelector('.tab[data-tab=precalibration]')?.classList.toggle('hidden',!on);$('preCalibrationPanel')?.classList.toggle('hidden',!on);$('preCalibration')?.classList.toggle('hidden',!on);if(!on&&$('mainLayout').classList.contains('precalibration-mode'))void shellFeature?.activate('edit');if(on&&loadRollContext&&currentProjectPath){rollNegativeFeature?.setContext(currentProjectPath,libraryItems);rollAnalysisFeature?.setContext(currentProjectPath,libraryItems)}frameLists?.invalidate()}
function clientPrecalEdit(item){const saved=savedEditState.complete(savedEditState.read(savedEditState.keyFor(item)));const settings=precalibrationSettings();return precalBalance({...saved,curves:JSON.parse(JSON.stringify(settings.curves)),...(settings.density_curves?{density_curves:JSON.parse(JSON.stringify(settings.density_curves))}:{}),matrix:JSON.parse(JSON.stringify(settings.matrix)),shadow_rolloff:settings.shadow_rolloff,density_bounds:precalibrationFeature?.densityBounds||null})}
let initialClientPrecalibrationEnabled=true;try{initialClientPrecalibrationEnabled=localStorage.getItem('nkcolor-client-precalibration')!=='0'}catch{}
function renderWorkActivity(work={}){const busy=Boolean((Array.isArray(work.active)&&work.active.length)||(Number(work.queued_count)||0)>0);const becameIdle=softwareWorkActive&&!busy;softwareWorkActive=busy;shellFeature?.renderWork(work);if(becameIdle)thumbnailPipeline.notifyIdle()}
let sessionFeature=null;
let lastSharedLibrary='',lastSharedJob='';
const sharedSectionIds=['preCalibration','geometrySection','colorSection','toneCurveSection','colorBalanceSection','colorGradingSection'];

function cleanGeometry(geometry){const result=apiModels.serializeGeometry(geometry);delete result.debug_crop;return result}
function scannerSnapshot(){if(scanFeature)return scanFeature.snapshot();const scanner={};for(const id of sharedScannerIds){const element=$(id);if(element)scanner[id]=element.type==='checkbox'?element.checked:element.value}return scanner}
function publishProjectSection(){workspaceState.setProject({path:currentProjectPath,library:libraryItems})}
function publishScannerSection(job=null){workspaceState.setScannerJob(job)}
function publishAppSections(job=null){publishProjectSection();publishScannerSection(job);workspaceState.setExportFormats(exportFormats);workspaceState.setPreferences(preferences)}
function scheduleSharedState(){return sessionFeature?.scheduleSave()||false}
function syncRenderActivity(activity){if(!activity)return;if(activity.state==='running'){const percent=Number.isFinite(activity.progress)?` · ${Math.round(activity.progress*100)}%`:'';if(String(activity.phase).startsWith('Export'))$('exportStatus').textContent=`${activity.phase}${percent}`;showViewerProcessing(true,`${activity.phase}${percent}`);setRenderStatus(`${activity.phase}${percent}`)}else if(!document.body.classList.contains('busy'))showViewerProcessing(false)}
async function pushSharedState(){const saved=await sessionFeature.saveNow();if(saved)renderFrameLists();return saved}
function syncEditorControls(){return editWorkspace?.syncControls()}
function editSelectionSnapshot(){return editWorkspace?.selectionSnapshot()||{version:0,active:false,pending:false,targetId:null}}
function editPreviewSnapshot(){return editPreviewFeature?.viewSnapshot()||{resolution:'fast',sourceMode:'rendered',rawActive:false}}
function editGeometrySnapshot(){return editGeometryFeature?.interactionSnapshot()||{hasCurrentDraft:false,activeGesture:false,levelMode:false}}
function editorIsAvailable(){return editWorkspace?.available||false}
function activeCapture(){return editWorkspace?.activeId||null}
// A rescan writes the same file, so the frame keeps its ID; its pixels' hash
// changes (user, 2026-12-02: "every scan is showing me the same image ...
// rescanning is a necessary part of the flow")
function activeScanPixels(){const id=activeCapture();const item=id?libraryItems.find(entry=>entry.id===id):null;return item?`${item.id}:${item.scan_hash||''}`:null}
const seenScanHashes=new Map();
function noticeScanHashes(){const active=activeCapture();let activeChanged=false;for(const item of libraryItems){const hash=String(item.scan_hash||'');const before=seenScanHashes.get(item.id);seenScanHashes.set(item.id,hash);if(before===undefined||before===hash)continue;try{precalibrationFeature?.invalidateCapture(item.id)}catch{}if(item.id===active)activeChanged=true}if(activeChanged){editPreviewFeature?.clearRaw();editPixelsFeature?.invalidateBase();void editWorkspace?.requestNikonRebuild()}}
function currentCropGeometry(){return editWorkspace?.cropGeometry||null}
function cropEditIsActive(){return editWorkspace?.cropEditing||false}
function writeApplicationRuntime(patch){if('scanFrames' in patch){scanFrames=patch.scanFrames;scanFeature?.syncFrameNumbers()}if('directScanner' in patch)directScanner=patch.directScanner;if('scannerConnected' in patch)scannerConnected=patch.scannerConnected;if('exportFormats' in patch)exportFormats=patch.exportFormats;if('currentProjectPath' in patch)throw new Error('Only applyOpenFolder sets the open folder.');if('libraryItems' in patch){libraryItems=patch.libraryItems;noticeScanHashes()};if('libraryItems' in patch&&precalibrationEnabled()){rollNegativeFeature?.setContext(currentProjectPath,libraryItems);rollAnalysisFeature?.setContext(currentProjectPath,libraryItems)}if('dustDrivers' in patch)dustDrivers=patch.dustDrivers;const editPatch={};if('libraryItems' in patch)editPatch.libraryItems=patch.libraryItems;if('activeCaptureId' in patch)editPatch.activeId=patch.activeCaptureId;if('editorAvailable' in patch)editPatch.available=patch.editorAvailable;if('exactNikonAvailable' in patch)editPatch.exactNikonAvailable=patch.exactNikonAvailable;if('sourceQuarterTurns' in patch)editPatch.sourceQuarterTurns=patch.sourceQuarterTurns;if('cropGeometry' in patch)editPatch.cropGeometry=patch.cropGeometry;if('cropEditing' in patch)editPatch.cropEditing=patch.cropEditing;if(Object.keys(editPatch).length)editWorkspace?.hydrate(editPatch,{render:false})}
function frameQuarterTurns(item){const value=Number(item?.quarterTurns);return Number.isFinite(value)?((Math.round(value)%4)+4)%4:defaultScanQuarterTurns}
function formatFrameOffset(value){const mm=(Number(value)||0)*25.4/scannerAddressDpi;return (Math.abs(mm)<.005?0:mm).toFixed(2)}
function parseFrameOffset(value){return Math.round((Number(value)||0)*scannerAddressDpi/25.4)}
function scanIndexValue(value,fallback=1){const number=Number(value);return Number.isFinite(number)&&number>=0?Math.trunc(number):fallback}
function normalizeFrame(item){return{...item,scanIndex:Math.max(0,Math.trunc(Number(item.scanIndex ?? item.scan_index ?? item.frame) || 0)),autoOffset:0,offset:Number(item.offset)||0,quarterTurns:frameQuarterTurns(item)}}
function frameAdjustmentLimits(item){const rect=item.rect||[],bounds=item.thumbnailBounds||[];if(rect.length!==4)return[-Infinity,Infinity];const low=bounds.length===4?Number(bounds[0]):0,high=bounds.length===4?Number(bounds[2]):Infinity,extent=Array.isArray(item.thumbnailFrame)&&item.thumbnailFrame.length===3?Number(item.thumbnailFrame[2]):Number(rect[2])-Number(rect[0]);return[low-Number(rect[0]),high-Number(rect[0])-extent]}
function clampFrameAdjustment(item,value){const [low,high]=frameAdjustmentLimits(item);return Math.round(Math.max(low,Math.min(high,Number(value)||0)))}
function adjustedFrameRect(item){if(!Array.isArray(item.rect)||item.rect.length!==4)return item.rect;const shift=clampFrameAdjustment(item,item.offset),[top,left,bottom,right]=item.rect.map(Number);return[top+shift,left,bottom+shift,right]}
function mergeSharedFrames(saved){
  const localFrames=new Map(scanFrames.map(item=>[item.frame,item]));
  let reused=0,created=0;
  const merged=saved.map(raw=>{
    const incoming=normalizeFrame(raw),existing=localFrames.get(incoming.frame);
    if(!existing){created++;return{...NkcolorFrameStatus.shared(incoming),queued:true}}
    // A window keeps its own queue check and its own scanner job fields
    const local=NkcolorFrameStatus.localKeys,kept=Object.fromEntries(local.filter(key=>key in existing).map(key=>[key,existing[key]]));
    for(const key of Object.keys(existing))if(!local.includes(key)&&!(key in incoming))delete existing[key];
    Object.assign(existing,NkcolorFrameStatus.shared(incoming),kept);
    reused++;
    return existing;
  });
  debugEvent('frame-list.reconcile',{reused,created,frame_count:merged.length,queued_count:merged.filter(item=>item.queued).length});
  return merged;
}
function clearEditorState(){return editWorkspace?.clear()}
async function observeSessionEnvelope(envelope){
  const project=applyOpenFolder(envelope.project_path,envelope.project_generation);
  let libraryChanged=false;
  if(project&&Array.isArray(envelope.library)){const encoded=JSON.stringify(envelope.library);if(encoded!==lastSharedLibrary){lastSharedLibrary=encoded;libraryItems=envelope.library;libraryChanged=true;noticeScanHashes()}}
  let jobChanged=false;
  if(envelope.job){const encoded=JSON.stringify(envelope.job);if(encoded!==lastSharedJob){lastSharedJob=encoded;syncJob(envelope.job);jobChanged=true}}
  if(libraryChanged){lensCorrectionFeature?.observeLibrary(libraryItems,activeCapture());projectFeature?.setProject(currentProjectPath,libraryItems);workspaceState.setProject({path:currentProjectPath,library:libraryItems});editWorkspace?.update({libraryItems},{render:false})}if(libraryChanged&&!jobChanged)renderFrameLists();
  const selection=editSelectionSnapshot();
  // Follow only a selection newer than every one this page has seen. An
  // answer that left the server before this page's own selection names the
  // image the page left (user report, 2026-10-30). The selection is not
  // awaited: the shared state is still being applied, and edits made while
  // the image opens must be saved.
  const newerSelection=noteActiveSerial(envelope.active_serial);
  if(project&&envelope.active_capture_id)lastServerActiveId=envelope.active_capture_id;
  if(project&&followSession&&newerSelection&&!selection.active&&envelope.active_capture_id&&envelope.active_capture_id!==activeCapture()){const item=libraryItems.find(entry=>entry.id===envelope.active_capture_id);if(item)void selectLibraryItem(item,false,{follow:true})}
  else if(project&&!envelope.active_capture_id&&activeCapture()&&!libraryItems.some(item=>item.id===activeCapture())){clearEditorState();renderFrameLists(true)}
  publishProjectSection();publishScannerSection(envelope.job||null);
}
async function applySharedState(envelope){return sessionFeature.apply(envelope)}
// The largest selection count of this server that the page has seen, and the
// capture id last reported as active on the server (so turning Follow on
// immediately catches up without waiting for another tab to click again).
let knownActiveSerial=-1,lastServerActiveId=null;
function noteActiveSerial(value){const serial=Number(value);if(!Number.isFinite(serial)||serial<=knownActiveSerial)return false;knownActiveSerial=serial;return true}
function withActiveCapture(payload,captureId=activeCapture()){return captureId?{...payload,capture_id:captureId}:payload}

function api(path,body,options){return apiClient.request(path,body,options)}
function showViewerProcessing(show,message='Processing image…'){$('viewerProcessing').title=message;$('viewerProcessing').setAttribute('aria-label',message);$('viewerProcessing').classList.toggle('hidden',!show)}
// A folder open takes time. Every poll during it still answers with the old
// folder, and a poll that started before it can land after it. Both would put
// the old folder back in the header. Count the open, and keep the generation
// the server gave, so a late answer about an older folder is ignored.
let projectOpensPending=0,appliedProjectGeneration=-1;
function followsProject(envelope){
  if(projectOpensPending>0)return false;
  const generation=Number(envelope?.project_generation);
  if(!Number.isFinite(generation))return true;
  if(generation<appliedProjectGeneration)return false;
  appliedProjectGeneration=generation;
  return true;
}
// The one writer of the open folder from a server answer (status or shared
// state). A finished Open Folder sets it in handleProjectFeature. Nothing else
// may: a scanner job's folder is where that job writes, not the open folder.
function applyOpenFolder(path,generation){
  if(!followsProject({project_generation:generation}))return false;
  if(path&&String(path)!==currentProjectPath){currentProjectPath=String(path);projectFeature?.setProject(currentProjectPath,libraryItems);if(precalibrationEnabled()){rollNegativeFeature?.setContext(currentProjectPath,libraryItems);rollAnalysisFeature?.setContext(currentProjectPath,libraryItems)}}
  return true;
}
// One reader for scanner work that an Open Folder must report. Active and
// queued scans keep the folder they were queued for.
function scannerHoldState(){
  const job=workspaceState.getScannerJob();
  if(!job)return null;
  const items=Array.isArray(job.items)?job.items:[];
  const held=items.filter(item=>activeJobStates.includes(String(item?.state||'')));
  const busy=activeJobStates.includes(String(job.state||'idle'));
  if(!busy&&!held.length)return null;
  const folders=Array.isArray(job.scan_folders)
    ? job.scan_folders.map(String).filter(Boolean) : [];
  return {frames:held.length,folders};
}
function handleProjectFeature(type,detail){
  if(type==='opening'){projectOpensPending+=1;editWorkspace?.clear('Opening folder…');return}
  if(type==='error'){projectOpensPending=Math.max(0,projectOpensPending-1);return}
  if(type!=='opened')return;
  if(detail.mode!=='export')projectOpensPending=Math.max(0,projectOpensPending-1);
  if(detail.mode==='export')return;
  if(Number.isFinite(detail.generation))appliedProjectGeneration=detail.generation;
  workspaceState.setProject({path:detail.path,library:detail.library||[]});
  ({path:currentProjectPath,library:libraryItems}=workspaceState.getProject());
  lastSharedLibrary=JSON.stringify(libraryItems);
  editWorkspace?.update({available:false,activeId:null,libraryItems},{render:false});
  renderFrameLists(true);
  // Pull the opened folder's own roll pre-calibration, scan folder, and frame
  // edits from the server before any follow-up save (such as New folder
  // naming), cancelling any stale pending save from the previous folder.
  const applyOpenedFolder=()=>{if(detail.createdName){const prefix=$('namePrefix');prefix.value=`${detail.createdName} (`;prefix.dispatchEvent(new Event('change'))}else{void scanFeature?.refreshNameSuggestion?.()}};
  if(sessionFeature){void sessionFeature.hydrate({force:true}).then(applyOpenedFolder)}else{applyOpenedFolder()}
}
projectFeature=new ProjectFeature({
  elements:{fileMenuButton:$('fileMenuButton'),fileMenu:$('fileMenu'),openFolderButton:$('openFolderButton'),scanFolderBrowse:$('scanFolderBrowse'),exportFolderBrowse:$('exportFolderBrowse'),dialog:$('folderDialog'),title:$('folderDialogTitle'),path:$('folderPath'),up:$('folderUp'),go:$('folderGo'),places:$('folderPlaces'),breadcrumbs:$('folderBreadcrumbs'),list:$('folderList'),newFolderName:$('newFolderName'),createFolder:$('createFolder'),chooseFolder:$('chooseFolder'),scanFolder:$('scanFolder'),exportFolder:$('exportFolder'),connection:$('connection'),projectName:$('projectName'),emptyPreview:$('emptyPreview'),viewerProcessing:$('viewerProcessing')},
  request:api,
  serializers:{openFolder:apiModels.serializeFolderOpenRequest,createFolder:apiModels.serializeFolderCreateRequest},
  readStartPath:()=>workspaceState.getProject().path,
  scannerHold:scannerHoldState,
  notify:handleProjectFeature,
}).bind();
const preferencesFeature=new PreferencesFeature({
  elements:{dialog:$('preferencesDialog'),fileMenu:$('fileMenu'),previewPixels:$('preferencePreviewPixels'),moduleList:$('preferenceModuleList'),quickList:$('preferenceQuickList'),openZoom:$('preferenceOpenZoom'),showHistogram:$('preferenceShowHistogram'),defaultHighlightRecovery:$('preferenceDefaultHighlightRecovery'),defaultBandingCorrection:$('preferenceDefaultBandingCorrection'),defaultLs5000BlackClip:$('preferenceDefaultLs5000BlackClip'),defaultLs5000ChannelMix:$('preferenceDefaultLs5000ChannelMix'),experimentalPrecalibration:$('preferenceExperimentalPrecalibration'),precalPresetsSection:$('preferencePrecalPresetsSection'),presetStock:$('preferencePresetStock'),presetDevelopment:$('preferencePresetDevelopment'),presetSaveButton:$('preferenceSavePreset'),presetList:$('preferencePresetList'),presetStatus:$('preferencePresetStatus'),hotkeyList:$('preferenceHotkeyList'),saveButton:$('savePreferences'),openButtons:[$('preferencesButton')],editPanel:$('editPanel'),quickActionsHost:$('quickActions'),histogram:$('editHistogram'),colorSection:$('colorSection'),moduleRoots:[...document.querySelectorAll('[data-control-module]')],topModuleRoots:[$('geometrySection'),$('colorSection'),document.querySelector('[data-control-module="output"]')]},
  precalibrationPresets:{
    list:()=>precalibrationFeature.loadPresets(),
    save:(stock,development)=>precalibrationFeature.saveNamedPreset(stock,development),
    apply:id=>precalibrationFeature.applyPreset(id),
    remove:id=>precalibrationFeature.deletePreset(id),
  },
  defaults:preferenceDefaults,
  modules:moduleCatalog,
  quickActionSpecs:[
    {id:'rotate-ccw',glyph:'rotateLeft',title:'Rotate counterclockwise',run:()=>{quarterTurnGeometry('ccw');if(!$('geometrySection').open)finishGeometryEdits()}},
    {id:'rotate-cw',glyph:'rotateRight',title:'Rotate clockwise',run:()=>{quarterTurnGeometry('cw');if(!$('geometrySection').open)finishGeometryEdits()}},
    {id:'auto-black',label:'Auto black',title:'Set all channel black points from the active crop',run:()=>editColorFeature?.autoToneEndpoint('black')},
  ],
  isAvailable:editorIsAvailable,
  onSave:saved=>{const precalWasOn=precalibrationEnabled();workspaceState.setPreferences(saved);preferences=workspaceState.getPreferences();hotkeysFeature?.apply(preferences);applyOpenZoomMode();const precalNowOn=precalibrationEnabled(),precalToggled=precalNowOn!==precalWasOn;applyPrecalibrationPreference(!precalToggled);if(precalToggled){void pushSharedState().then(()=>{if(precalNowOn){void precalibrationFeature?.loadPresets();if(currentProjectPath){rollNegativeFeature?.setContext(currentProjectPath,libraryItems);rollAnalysisFeature?.setContext(currentProjectPath,libraryItems)}}if(editorIsAvailable()){editPixelsFeature?.invalidateBase();loadFullPreview(false,true)}});return}scheduleSharedState();if(editorIsAvailable()){editPixelsFeature?.invalidateBase();loadFullPreview(false,true)}},
});
// The top histogram's height scale, a button on the histogram (user direction, 2026-11-18)
const HISTOGRAM_SCALE_COPY={log:{label:'Log',title:'Log scale'},linear:{label:'Linear',title:'Linear scale'}};
function applyHistogramScale(){const scale=workspaceState.getPreferences().histogramScale==='linear'?'linear':'log';const button=$('histogramScale');if(button){button.textContent=HISTOGRAM_SCALE_COPY[scale].label;button.title=HISTOGRAM_SCALE_COPY[scale].title;button.setAttribute('aria-pressed',String(scale==='log'))}editColorFeature?.setHistogramScale(scale)}
// The pinned histogram covers the top of the Edit bar: a control scrolled into view lands below it
{const histogram=$('editHistogram'),panel=$('editPanel');if(histogram&&panel&&typeof ResizeObserver==='function')new ResizeObserver(()=>{panel.style.scrollPaddingTop=getComputedStyle(histogram).position==='sticky'&&!histogram.classList.contains('hidden')?`${histogram.offsetHeight}px`:''}).observe(histogram)}
$('histogramScale')?.addEventListener('click',()=>{const current=workspaceState.getPreferences();workspaceState.setPreferences({...current,histogramScale:current.histogramScale==='linear'?'log':'linear'});preferences=workspaceState.getPreferences();applyHistogramScale();scheduleSharedState()});
function openZoomMode(){return workspaceState.getPreferences().openZoom==='fit'?'fit':'fit-buffer'}
function applyOpenZoomMode(){
  if(!editViewportFeature)return false;
  const mode=editViewportFeature.zoomMode;
  if(mode!=='fit'&&mode!=='fit-buffer')return false;
  editViewportFeature.setZoomMode(openZoomMode());
  editViewportFeature.relayout();
  return true;
}
function cycleViewerBackground(){
  const order=['black','dark','middle','white'],current=editViewportFeature?.background||'black';
  editViewportFeature?.setBackground(order[(order.indexOf(current)+1)%order.length]);
}
function selectToneCurveChannel(channel){
  const select=$('toneCurveChannel');
  if(!select)return false;
  select.value=channel;
  select.dispatchEvent(new Event('change',{bubbles:true}));
  return true;
}
const hotkeysFeature=new HotkeysFeature({
  target:globalThis,
  catalog:hotkeyCatalog,
  contexts:{
    edit:()=>shellFeature?.activeTab==='edit'&&editorIsAvailable(),
    color:()=>shellFeature?.activeTab==='edit'&&editorIsAvailable()&&Boolean($('colorSection')?.open),
  },
  actions:[
    {id:'tab-scan',run:()=>void shellFeature?.activate('scan')},
    {id:'tab-precalibration',run:()=>void shellFeature?.activate('precalibration')},
    {id:'tab-edit',run:()=>void shellFeature?.activate('edit')},
    {id:'tab-export',run:()=>void shellFeature?.activate('export')},
    {id:'crop-rotate',run:()=>{const section=$('geometrySection');if(section)section.open=!section.open}},
    {id:'zoom-fit',run:()=>editViewportFeature?.fit()},
    {id:'zoom-100',run:()=>setZoom(1)},
    {id:'full-detail',run:()=>void editPreviewFeature?.toggleDetail()},
    {id:'raw-negative',run:()=>void editPreviewFeature?.toggleRaw()},
    {id:'highlight-recovery',run:()=>$('highlightRecovery')?.click()},
    {id:'background-cycle',run:cycleViewerBackground},
    {id:'curve-rgb',run:()=>selectToneCurveChannel('master')},
    {id:'curve-red',run:()=>selectToneCurveChannel('red')},
    {id:'curve-green',run:()=>selectToneCurveChannel('green')},
    {id:'curve-blue',run:()=>selectToneCurveChannel('blue')},
  ],
});
hotkeysFeature.bind();
const hardwareAccelerationControl=$('hardwareAcceleration');
hardwareAccelerationControl.checked=hardwareAcceleration;
globalThis.NkcolorGpuMath.supported().then(supported=>{
  hardwareAccelerationSupported=supported;
  if(supported)return;
  hardwareAccelerationControl.checked=false;hardwareAccelerationControl.disabled=true;
  hardwareAccelerationControl.closest('label').title=hardwareAccelerationControl.title=hardwareAccelerationControl.dataset.unsupported;
});
hardwareAccelerationControl.addEventListener('change',()=>{
  hardwareAcceleration=hardwareAccelerationControl.checked;
  try{localStorage.setItem('nkcolor-hardware-acceleration',hardwareAcceleration?'1':'0')}catch{}
  editPixelsFeature?.queueLive();
});
const forceClientProcessingControl=$('forceClientProcessing');
forceClientProcessingControl.checked=forceClientProcessing;
forceClientProcessingControl.addEventListener('change',()=>{
  forceClientProcessing=forceClientProcessingControl.checked;
  try{localStorage.setItem('nkcolor-force-client-processing',forceClientProcessing?'1':'0')}catch{}
  precalibrationClientRenderer.setForceClient(forceClientProcessing);
  editPixelsFeature?.invalidateBase();
  renderFrameLists(true);
  if(editorIsAvailable())void rebuildNikon();
});
function setRenderStatus(message){$('renderStatus').textContent=message}
function curveIsIdentity(points){return points.length>=2&&points[0][0]===0&&points[0][1]===0&&points.at(-1)[0]===1&&points.at(-1)[1]===1&&points.every(point=>Math.abs(point[0]-point[1])<1e-12)}
const {hueCurveIsIdentity}=globalThis.NkcolorHueCurve;
// "Preview without Nikon color balance" in the Pre-calibration header
// (user direction, 2026-11-27: "nikon color balance preview should override
// the individual image edit settings ... make it clickable button"). It sets
// Nikon's balance for every Pre-calibration card, on or off, over each
// frame's own setting. The saved edits do not change; Edit and export use them.
let precalNoNikonBalance=(()=>{try{return localStorage.getItem('nkcolor-precal-no-nikon-balance')==='1'}catch{return false}})();
function precalBalance(edit){return{...edit,inversion_balance:precalNoNikonBalance?{nikon:false,red:0,blue:0}:{nikon:true}}}
function precalThumbnailUrl(item){return frameLibraryFeature?.thumbnailSource(item,{nikonBalance:!precalNoNikonBalance})||''}
function editPayload(quality='display',original=false){return editWorkspace?.payload(quality,original)}
function queueRender(quality='draft',original=false){return editWorkspace?.queueRender(quality,original)||false}
function loadFullPreview(original=false,preserveView=true){return editWorkspace?.loadFullPreview(original,preserveView)}
function settled(){return editWorkspace?.settle()}
async function refreshClientEditorBase(original=false){
  const item=libraryItems.find(entry=>entry.id===activeCapture());
  const edit=editPayload('display',original);
  if(!precalibrationClientRenderer.editorEligible(item,edit))return false;
  try{
    const key=editPixelsFeature.baseKeyFor(edit,original),requestedAt=editPixelsFeature.requestStamp();
    const result=await precalibrationClientRenderer.renderEditor(item,edit,{onPreview:preview=>{if(item.id!==activeCapture())return;if(editPixelsFeature.acceptClientBase(preview,key,{requestedAt,exact:false}))editPixelsFeature.renderLive()}});
    if(!result||result.serverFallback||item.id!==activeCapture())return false;
    if(!editPixelsFeature.acceptClientBase(result,key,{requestedAt,exact:true}))return false;
    editPixelsFeature.renderLive();
    $('emptyPreview').style.display='none';
    $('viewLabel').textContent=original?'Original Nikon output':'Edited Nikon output';
    $('timing').textContent=`browser · Nikon ${result.modelMs.toFixed(1)} ms · pixels ${result.renderMs.toFixed(1)} ms`;
    setRenderStatus('Browser preview is ready.');
    updateActiveThumbnail();
    renderFrameLists();
    return true;
  }catch(error){setRenderStatus(error.message);return false}
}
async function loadSettledEditorPreview(){
  const item=libraryItems.find(entry=>entry.id===activeCapture());
  const edit=editPayload('display',false);
  if(precalibrationClientRenderer.editorEligible(item,edit)){
    try{
      if(await editPixelsFeature.ensureBase(false)){
        editPixelsFeature.renderLive();
        updateActiveThumbnail();
        renderFrameLists();
        return true;
      }
    }catch(error){setRenderStatus(error.message)}
  }
  return loadFullPreview(false);
}
async function rebuildNikon(){
  if(!$('mainLayout').classList.contains('precalibration-mode')&&await refreshClientEditorBase(false))return true;
  return editWorkspace?.requestNikonRebuild();
}

function displayedGeometry(){return editWorkspace?.displayedGeometry()||state.geometry}
function transformedSize(width,height,geometry=state.geometry){return viewportTransformedSize(width,height,geometry)}
function sourceDetail(width,height,geometry=displayedGeometry()){
  const shape=currentCropGeometry()?.output_shape;
  if(!Array.isArray(shape)||shape.length<2)return 1;
  const full=Number(shape[1]),[outputWidth]=transformedSize(Number(width)||0,Number(height)||0,geometry);
  if(!Number.isFinite(full)||full<=0||!Number.isFinite(outputWidth)||outputWidth<=0)return 1;
  const ratio=full/outputWidth;
  return ratio>1.002?ratio:1;
}
function cropOutputSize(geometry=state.geometry){const image=$('preview'),source=editViewportFeature?.source;return transformedSize(source?.width||image.naturalWidth,source?.height||image.naturalHeight,geometry)}
editViewportFeature=new EditViewportFeature({elements:{viewer:$('viewer'),stage:$('imageStage'),frame:$('imageFrame'),preview:$('preview'),liveLayer:$('livePreview'),zoomValue:$('zoomValue'),zoomOut:$('zoomOut'),zoomIn:$('zoomIn'),zoomButtons:document.querySelectorAll('[data-zoom]'),backgroundButtons:document.querySelectorAll('[data-background]'),showOriginal:$('showOriginal')},components:{ImageViewport},services:{displayedGeometry,cropGeometry:currentCropGeometry,sourceDetail,sourceMode:()=>editPreviewSnapshot().sourceMode,imageIdentity:activeCapture,cropEditing:cropEditIsActive,gestureBlocked:()=>{const snapshot=editGeometrySnapshot();return snapshot.activeGesture||snapshot.levelMode},isAvailable:editorIsAvailable,scheduleState:scheduleSharedState,redrawGuides:()=>drawGuides(),showOriginal:()=>editWorkspace?.loadFullPreview(true),restoreSettled:settled}});
function layoutImage(){return editViewportFeature.layout()}
function relayoutImage(){return editViewportFeature.relayout()}
function setZoom(value,anchorX=null,anchorY=null){return editViewportFeature.setZoom(value,anchorX,anchorY)}
editPreviewFeature=new EditPreviewFeature({
  elements:{image:$('preview'),fullDetail:$('fullDetail'),rawNegative:$('rawNegative')},
  viewport:editViewportFeature,
  objectUrls,
  services:{
    isAvailable:editorIsAvailable,
    activeId:activeCapture,
    loadPreview:async({original,resolution,signal})=>{
      const captureId=activeCapture(),item=libraryItems.find(entry=>entry.id===captureId),edit=editPayload('display',original);
      edit.operation_id=imageOpenOperationId;
      const requestGeometry=()=>api('/api/geometry',withActiveCapture(apiModels.serializeGeometry(state.geometry),captureId),{signal});
      let geometryRequest=null;
      // Full detail and the original render in the browser too; the live
      // image shows the original without the Edit output controls.
      if(precalibrationClientRenderer.editorEligible(item,edit)){
        originalShown=original;
        statusEvent('image.preview.browser',{stage:'path-selected',operation_id:imageOpenOperationId,capture_id:item?.id||null,path:'browser',resolution});
        geometryRequest=requestGeometry();
        geometryRequest.catch(()=>{});
        try{
          statusEvent('image.preview.browser',{stage:'browser-source-start',operation_id:imageOpenOperationId,capture_id:item?.id||null});
          const [ready,geometry]=await Promise.all([editPixelsFeature.ensureBase(original),geometryRequest]);
          statusEvent('image.preview.browser',{stage:'browser-source-done',operation_id:imageOpenOperationId,capture_id:item?.id||null,ready:Boolean(ready)});
          if(signal.aborted){const err=new Error('The preview was cancelled.');err.name='AbortError';throw err}
          if(ready){
            editWorkspace?.acceptPreviewGeometry(geometry);
            editPixelsFeature.renderLive();
            const canvas=$('livePreview');
            return{client:true,width:canvas.width,height:canvas.height,geometry};
          }
        }catch(error){if(signal.aborted)throw error}
      }
      originalShown=false;
      statusEvent('image.preview.browser',{stage:'path-selected',operation_id:imageOpenOperationId,capture_id:item?.id||null,path:'server',resolution});
      const [response,geometry]=await Promise.all([api('/api/crop-source.jpg',withActiveCapture(apiModels.serializeRenderRequest(edit),captureId),{signal}),geometryRequest||requestGeometry()]);
      statusEvent('image.preview.browser',{stage:'headers-ready',operation_id:imageOpenOperationId,capture_id:item?.id||null,status:response.status});
      const bodyStarted=performance.now(),blob=await response.blob();recordPerformance('editor preview body',performance.now()-bodyStarted,blob.size);statusEvent('image.preview.browser',{stage:'body-ready',operation_id:imageOpenOperationId,capture_id:item?.id||null,bytes:blob.size});if(response.headers.get('X-Nkcolor-Optical-Dust-Pending')==='1'){editHealFeature?.schedulePendingOpticalRefresh(response.headers.get('X-Nkcolor-Capture-Id')||captureId)}return{blob,geometry,captureId:response.headers.get('X-Nkcolor-Capture-Id'),renderMs:response.headers.get('X-Nkcolor-Render-Ms'),serverTiming:response.headers.get('Server-Timing')||''}
    },
    loadRaw:async({captureId=activeCapture(),signal}={})=>{const response=await api('/api/raw-negative.jpg',withActiveCapture(apiModels.serializeEmptyJsonRequest({}),captureId),{signal});return{blob:await response.blob(),captureId:response.headers.get('X-Nkcolor-Capture-Id')}},
    sourceFor:({result,image})=>{const cropGeometry=currentCropGeometry(),width=result.client?result.width:image.naturalWidth,height=result.client?result.height:image.naturalHeight,geometry=displayedGeometry();return{width,height,mode:'source',geometry,detail:sourceDetail(width,height,geometry),crop:!cropEditIsActive()&&cropGeometry?.real_crop?cropGeometry.real_crop:[0,0,1,1]}},
    acceptGeometry:geometry=>editWorkspace?.acceptPreviewGeometry(geometry),
    invalidateBase:()=>editPixelsFeature.invalidateBase(),
    updateThumbnail:updateActiveThumbnail,
    renderFrames:renderFrameLists,
    queueHistogram:({original=false,captureId=null,path='unknown'}={})=>{
      statusEvent('image.preview.browser',{stage:'histogram-start',operation_id:imageOpenOperationId,capture_id:captureId,path});
      return editPixelsFeature.prepareHistograms(original).then(ready=>{
        statusEvent('image.preview.browser',{stage:ready?'histogram-ready':'histogram-stale',operation_id:imageOpenOperationId,capture_id:captureId,path});
        return ready;
      }).catch(error=>{
        statusEvent('image.preview.browser',{stage:'histogram-failed',operation_id:imageOpenOperationId,capture_id:captureId,path,error:error instanceof Error?error.message:String(error)});
        return false;
      });
    },
    setBusy:value=>document.body.classList.toggle('busy',value),
    setProcessing:showViewerProcessing,
    setStatus:setRenderStatus,
    setLabel:value=>{$('emptyPreview').style.display='none';$('viewLabel').textContent=value},
    setTiming:value=>{$('timing').textContent=value},
    setLive:value=>$('imageFrame').classList.toggle('live',value),
    scheduleState:scheduleSharedState,
    recordTiming:recordPerformance,
    operationId:()=>imageOpenOperationId,
    report:statusEvent,
  },
});
editPreviewFeature.bind();
editRenderFeature=new EditRenderFeature({
  elements:{body:document.body,liveCanvas:$('livePreview'),imageFrame:$('imageFrame'),emptyPreview:$('emptyPreview'),viewLabel:$('viewLabel'),timing:$('timing')},
  objectUrls,
  services:{
    isAvailable:editorIsAvailable,
    activeId:activeCapture,
    clearRaw:()=>editPreviewFeature.clearRaw(),
    payloadFor:editPayload,
    serializePayload:apiModels.serializeRenderRequest,
    requestRender:(payload,{signal}={})=>api('/api/render',withActiveCapture(payload),{signal}),
    setCropGeometry:geometry=>editWorkspace?.acceptPreviewGeometry(geometry),
    publishDisplay:(blob,options)=>editPreviewFeature.publishRendered(blob,options),
    setCropEditing:value=>editWorkspace?.setCropEditing(value),
    isCropEditing:cropEditIsActive,
    setStatus:setRenderStatus,
    recordPerformance,
    createImage:()=>new Image(),
  },
});

function evaluate(points,x){return evaluateCurve(points,x)}
function curveFunctionsEqual(first,second){return sharedCurveFunctionsEqual(first,second)}
// The Edit GPU renderer: built on first use; null until it is ready, when
// acceleration is off, or after a GPU failure.
let editGpu=null,editGpuLoading=null;
function editGpuRender(pixels,luts,offsets,output){
  if(!hardwareAccelerationOn()||hardwareAccelerationSupported!==true)return null;
  if(!editGpu){
    editGpuLoading||=globalThis.NkcolorGpuMath.createEditRenderer({curveIsIdentity,hueCurveIsIdentity,hslValues:globalThis.NkcolorEditPixelsFeature.hslValues})
      .then(renderer=>{editGpu=renderer}).catch(error=>{hardwareAccelerationSupported=false;console.warn(`Hardware acceleration is off: ${error?.message||error}`)});
    return null;
  }
  return editGpu.render(pixels,luts,offsets,output).catch(error=>{editGpu=null;editGpuLoading=null;console.warn(`GPU frame failed: ${error?.message||error}`);return null});
}
const editPixelMath=createPixelMath({evaluate,curveIsIdentity,hueCurveIsIdentity});
editPixelsFeature=new EditPixelsFeature({
  elements:{liveCanvas:$('livePreview'),liveContainer:$('imageFrame')},
  objectUrls,
  curves:{evaluate,curveIsIdentity,hueCurveIsIdentity},
  services:{createBaseImage:()=>new Image(),basePayload:original=>editPayload('display',original),requestBase:async(payload,options={})=>{const captureId=activeCapture(),item=libraryItems.find(entry=>entry.id===captureId);const local=await precalibrationClientRenderer.renderEditor(item,payload,{onPreview:options.onPreview,signal:options.signal});return local?{clientPixels:local}:api('/api/edit-base.jpg',withActiveCapture(apiModels.serializeRenderRequest(payload),captureId),{signal:options.signal})},output:()=>originalShown?editDefaults().output:state.output,highlightRecovery:()=>Boolean(state.highlight_recovery&&!originalShown),highlightRecoveryKnee:()=>Number.isFinite(Number(state.highlight_recovery_knee))?Number(state.highlight_recovery_knee):0.90,geometry:()=>state.geometry,cropGeometry:currentCropGeometry,outputSize:transformedSize,createCanvas:()=>document.createElement('canvas'),activeId:activeCapture,pixelsKey:activeScanPixels,densityBounds:()=>precalibrationFeature?.densityBounds||null,requestProbe:payload=>api('/api/pixel-probe',withActiveCapture(apiModels.serializePixelProbeRequest(payload))),setHistograms:value=>editColorFeature?.setHistograms(value),clearHistograms:()=>editColorFeature?.clearHistograms(),setToneProbe:value=>editColorFeature?.setToneProbe(value),setDensityProbe:value=>precalibrationFeature?.setDensityProbe(value),recordTiming:recordPerformance,onOpticalDustPending:captureId=>editHealFeature?.schedulePendingOpticalRefresh(captureId),gpuRender:editGpuRender},
});
editPixelsFeature.bindViewer($('viewer'),event=>editViewportFeature.hoveredPoint(event));
// The Edit pixel math in WebAssembly (user direction, 2026-11-03). It loads
// on the first live render of a real image, not at start-up, and runs only
// after it matches the JavaScript reference on test settings. Set
// localStorage nkcolor-pixel-math to "javascript" to keep the reference.
const editMathStatus={implementation:'javascript',mismatch:null,error:null};globalThis.nkcolorEditMath=editMathStatus;
const referenceEditMath=editPixelsFeature.math;let editMathLoading=null;
async function loadNativeEditMath(){let forced=false;try{forced=localStorage.getItem('nkcolor-pixel-math')==='javascript'}catch{}if(forced){editMathStatus.error='kept by nkcolor-pixel-math';return}
  const math=globalThis.NkcolorNativeMath,native=await math.load(),candidate=math.createPixelMath(native,referenceEditMath,{curveIsIdentity,hueCurveIsIdentity,hslValues:globalThis.NkcolorEditPixelsFeature.hslValues});
  const mismatch=await math.checkPixelMath(candidate,createPixelMath({evaluate,curveIsIdentity,hueCurveIsIdentity}),editDefaults().output);
  if(mismatch){editMathStatus.mismatch=mismatch;console.warn(`Edit pixel math stays in JavaScript: WebAssembly differs at ${mismatch}.`);return}
  editPixelsFeature.math=candidate;editMathStatus.implementation='wasm';
  if(editPixelsFeature.baseHighlightScale&&state.highlight_recovery)editPixelsFeature.queueLive();
}
editPixelsFeature.math=Object.freeze({...referenceEditMath,editPixels(source,...rest){
  if(!editMathLoading&&source.length>=4096)editMathLoading=loadNativeEditMath().catch(error=>{editMathStatus.error=error?.message||String(error);console.warn(`Edit pixel math stays in JavaScript: ${editMathStatus.error}`)});
  return referenceEditMath.editPixels(source,...rest);
}});
const hslFeature=new NkcolorEditHslFeature.HslFeature({elements:{parts:$('hslParts')},services:{readOutput:()=>state.output,syncControls:()=>editColorFeature?.sync()}});
// The quick tone sliders (Whites, Highlights, Mids, Shadows, and Blacks) live in features/edit-quick-tones.js.
const quickTonesFeature=new NkcolorEditQuickTones.QuickTonesFeature({services:{readOutput:()=>state.output}});
const outputSliders=[['brightness','brightness'],['contrast','contrast'],['balanceRed','balance',0],['balanceGreen','balance',1],['balanceBlue','balance',2],['temperature','temperature'],['luminance','luminance'],['saturation','saturation'],['vibrance','vibrance'],['hue','hue']].map(([id,key,index])=>({input:$(id),output:$(`${id}Value`),read:()=>100*(index===undefined?state.output[key]:state.output[key][index]),write:value=>{if(index===undefined)state.output[key]=value/100;else state.output[key][index]=value/100}})).concat([...document.querySelectorAll('.hsl-color-slider')].map(input=>({input,output:$(`${input.id}Value`),read:()=>hslFeature.read(input.dataset.hslColor),write:value=>hslFeature.write(input.dataset.hslColor,value)}))).concat(quickTonesFeature.sliders(document.querySelectorAll('.quick-tone-slider'),$));
editColorFeature=new EditColorFeature({
  elements:{sidebar:$('editPanel'),overviewCanvas:$('histogramCombined'),shadowClipping:$('shadowClipping'),highlightClipping:$('highlightClipping'),histogramModeToggle:$('histogramModeToggle'),tone:{plot:$('toneCurvePlot'),line:$('toneCurveLine'),handles:$('toneHandles'),histogram:$('toneHistogram'),channel:$('toneCurveChannel'),axisHandles:$('toneAxisHandles'),midpoint:$('toneMidpointHandle'),pixelProbe:$('tonePixelProbe'),reset:$('toneResetCurve'),resetAll:$('toneResetAll'),autoBlack:$('autoBlack'),autoWhite:$('autoWhite'),autoBoth:$('autoBlackWhite')},lch:{plot:$('lchCurvePlot'),line:$('lchCurveLine'),handles:$('lchCurveHandles'),histogram:$('lchHistogram'),channel:$('lchCurveChannel'),reset:$('lchResetCurve'),resetAll:$('lchResetAll'),grid:$('lchGrid'),hueBackground:$('lchHueBackground'),hueParts:$('lchHueParts'),hueReadout:$('lchHueReadout'),hueInput:$('lchHueInput'),hueOutput:$('lchHueOutput')},sliders:outputSliders,gradingWheels:[...document.querySelectorAll('.grading-wheel')],gradeNumbers:[...document.querySelectorAll('.grade-number')],exactModeStatus:$('exactModeStatus'),cms:$('cms'),cmsControl:$('cmsControl'),highlightRecovery:$('highlightRecovery'),highlightRecoveryControls:$('highlightRecoveryControls'),highlightRecoveryKnee:$('highlightRecoveryKnee'),highlightRecoveryKneeValue:$('highlightRecoveryKneeValue'),bandingCorrection:$('bandingCorrectionEdit'),bandingCorrectionControl:$('bandingCorrectionEditControl'),nikonColorBalance:$('nikonColorBalance'),inversionBalanceControls:$('inversionBalanceControls'),inversionBalanceRed:$('inversionBalanceRed'),inversionBalanceRedValue:$('inversionBalanceRedValue'),inversionBalanceBlue:$('inversionBalanceBlue'),inversionBalanceBlueValue:$('inversionBalanceBlueValue'),ls5000BlackSection:$('ls5000BlackSection'),ls5000BlackClip:$('ls5000BlackClip'),ls5000ChannelMix:$('ls5000ChannelMix'),ls5000ChannelMixControl:$('ls5000ChannelMixControl'),infraredDust:$('editorDustRemoval'),infraredDustControl:$('editorDustRemovalControl'),infraredDustHelp:$('editorDustRemovalHelp'),dustHealTools:$('dustHealTools'),dustBrush:$('dustBrush'),dustMaskEye:$('dustMaskEye'),dustBrushSize:$('dustBrushSize'),enhancementRoc:$('enhancementRoc'),enhancementRocValue:$('enhancementRocValue'),enhancementGem:$('enhancementGem'),enhancementGemValue:$('enhancementGemValue'),enhancementDeeEnabled:$('enhancementDeeEnabled'),enhancementDeeControls:$('enhancementDeeControls'),enhancementDeeShadow:$('enhancementDeeShadow'),enhancementDeeShadowValue:$('enhancementDeeShadowValue'),enhancementDeeHighlight:$('enhancementDeeHighlight'),enhancementDeeHighlightValue:$('enhancementDeeHighlightValue'),enhancementDeeThreshold:$('enhancementDeeThreshold'),enhancementDeeThresholdValue:$('enhancementDeeThresholdValue'),resetAll:$('resetAll'),histogramReadout:$('histogramReadout')},
  state,
  components:{CurveEditor,HistogramView,RangeControl,ScrubNumber},
  curves:{evaluate,toneValue:editPixelMath.toneCurveValue,toneMidpoint:editPixelMath.toneMidpointInput,toneGamma:editPixelMath.toneGammaForMidpoint,tonePointShown:editPixelMath.tonePointShown,tonePointStored:editPixelMath.tonePointStored,hueShift:editPixelMath.hueCurveShift,hueColor:globalThis.NkcolorHueCurve.backgroundColor,equal:curveFunctionsEqual,identity,hueIdentity},
  pixels:{analyze:pixels=>editPixelsFeature.math.analyze(pixels,state.output)},
  readCropPixels:()=>editPixelsFeature.cropPixels(),
  lifecycle:{commitBatch:()=>savedEditState.commitBatch(),scheduleState:scheduleSharedState,queueLive:()=>editPixelsFeature.queueLive(),loadSettledPreview:loadSettledEditorPreview,queueHistograms:()=>editPixelsFeature.queueHistograms(),markNikonRebuild:()=>editWorkspace?.markNikonRebuild(),reload:()=>location.reload()},
  exact:{available:()=>editWorkspace?.exactNikonAvailable||false,note:()=>String(libraryItems.find(entry=>entry.id===activeCapture())?.nikon_note||'')},
  inversion:{requestNikonBalance:async()=>(await api('/api/builder',withActiveCapture(apiModels.serializeBuilderViewRequest({...editWorkspace.payload('display'),inversion_balance:null,channel:0})))).nikon_balance,setBanding:async enabled=>{const id=activeCapture();if(!id)return false;await api('/api/edit/banding',{capture_id:id,enabled:Boolean(enabled)});precalibrationClientRenderer?.clearSources('banding correction changed');editPixelsFeature?.invalidateBase();return true}},
  callbacks:{synced:()=>{hslFeature.sync();lensCorrectionFeature?.sync()}},
}).bind();
applyHistogramScale();
// The Edit tab "Lens correction" (color fringe correction) lives in features/edit-lens-correction.js.
lensCorrectionFeature=new NkcolorEditLensCorrection.LensCorrectionFeature({state,elements:{checkbox:$('fringeCorrection'),status:$('fringeCorrectionStatus')},services:{commitBatch:()=>savedEditState.commitBatch(),scheduleState:scheduleSharedState,invalidateBase:()=>editPixelsFeature?.invalidateBase(),clearClientSources:reason=>precalibrationClientRenderer?.clearSources(reason),loadSettledPreview:loadSettledEditorPreview,activeItem:()=>libraryItems.find(entry=>entry.id===activeCapture())}}).bind();

function committedGeometry(key){return editWorkspace?.committedGeometry(key)||savedEditState.geometry(key)}
async function commitGeometryChanges(options){const result=await editWorkspace?.commitGeometryChanges(options);editHealFeature?.refreshEye();return result}
editHealFeature=new EditHealFeature({
  state,
  elements:{
    imageFrame:$('imageFrame'),
    autoDetect:$('opticalAutoDetect'),
    modelSelect:$('opticalDustModel'),
    brush:$('dustBrush'),
    eye:$('dustMaskEye'),
    undo:$('dustUndo'),
    clear:$('dustClear'),
    size:$('dustBrushSize'),
    sizeValue:$('dustBrushSizeValue'),
    strokeCount:$('dustStrokeCount'),
    hint:$('dustBrushHint'),
    tools:$('dustHealTools'),
  },
  services:{
    displayedGeometry,
    cropGeometry:currentCropGeometry,
    cropEditing:cropEditIsActive,
    activeCapture,
    commit:async()=>{
      savedEditState.commitBatch();
      editPixelsFeature?.invalidateBase();
      await pushSharedState();
      loadSettledEditorPreview();
      editPixelsFeature?.queueHistograms();
    },
    onOpticalDustReady:()=>{
      editPixelsFeature?.invalidateBase();
      loadSettledEditorPreview();
      editPixelsFeature?.queueHistograms();
    },
  },
}).bind();
dustModeFeature=new DustModeFeature({
  state,
  elements:{
    openButton:$('dustModeOpen'),
    overlay:$('dustModeOverlay'),
    prevButton:$('dustModePrev'),
    nextButton:$('dustModeNext'),
    counterText:$('dustModeCounter'),
    miniGrid:$('dustModeGrid'),
    autoDetectCheckbox:$('dustModeAutoDetect'),
    modelSelect:$('dustModeModel'),
    lightButton:$('dustModeLight'),
    darkButton:$('dustModeDark'),
    contrastButton:$('dustModeContrast'),
    sourceButton:$('dustModeSource'),
    maskButton:$('dustModeMask'),
    undoButton:$('dustModeUndo'),
    clearButton:$('dustModeClear'),
    sizeInput:$('dustModeSize'),
    sizeValue:$('dustModeSizeValue'),
    doneButton:$('dustModeDone'),
    imageCanvas:$('dustModeImageCanvas'),
    overlayCanvas:$('dustModeOverlayCanvas'),
    statusText:$('dustModeStatus'),
  },
  services:{
    activeCaptureId:activeCapture,
    syncDustCount:()=>editHealFeature?.sync(),
    saveStrokesAsync:()=>{
      savedEditState.commitBatch();
      pushSharedState();
    },
    onExitDustMode:async()=>{
      savedEditState.commitBatch();
      editPixelsFeature?.invalidateBase();
      await pushSharedState();
      loadSettledEditorPreview();
      editPixelsFeature?.queueHistograms();
      editHealFeature?.sync();
      editHealFeature?.refreshEye();
    },
  },
});
dustModeFeature.bind();
editGeometryFeature=new EditGeometryFeature({
  state,
  elements:{sidebar:$('editPanel'),section:$('geometrySection'),viewer:$('viewer'),overlay:$('levelOverlay'),autocrop:$('autocrop'),autocropBuffer:$('autocropBuffer'),rotationValue:$('rotationValue'),rotationDown:$('rotationDown'),rotationUp:$('rotationUp'),rotateCcw:$('rotateCcw'),rotateCw:$('rotateCw'),flipHorizontal:$('flipHorizontal'),flipVertical:$('flipVertical'),guidedLevel:$('guidedLevel'),applyLevel:$('applyLevel'),levelStatus:$('levelStatus'),acceptCrop:$('acceptCrop'),resetGeometry:$('resetGeometry')},
  components:{RectangleTool,createCropRectangleAdapter,ScrubNumber},
  cleanGeometry,
  committedGeometry,
  services:{
    isAvailable:editorIsAvailable,
    activeId:activeCapture,
    imageBounds:()=>editViewportFeature.frameState,
    relayout:()=>editViewportFeature.relayout({resize:true}),
    setZoomMode:value=>editViewportFeature.setZoomMode(value),
    getZoomMode:()=>editViewportFeature.zoomMode,
    enterCropMode:()=>editViewportFeature.enterCropMode(),
    cancelRender:()=>editRenderFeature.clear(),
    loadFullPreview:({original,preserveView})=>loadFullPreview(original,preserveView),
    requestGeometry:({geometry})=>editPreviewSnapshot().sourceMode==='raw'?api('/api/geometry',withActiveCapture(apiModels.serializeGeometry(geometry))):null,
    computeGeometry:({geometry,current})=>{
      const source=current||currentCropGeometry();
      if(!Array.isArray(source?.detected_raw)||!Array.isArray(source?.source_shape))return null;
      return cropGeometryMetadata(geometry,source.detected_raw,source.source_shape);
    },
    acceptGeometry:geometry=>editWorkspace?.acceptEditedGeometry(geometry),
    quarterTurnsChanged:syncFrameQuarterTurns,
    requestLevel:request=>api('/api/level',apiModels.serializeLevelRequest(request)),
    commit:commitGeometryChanges,
    setLabel:value=>{$('viewLabel').textContent=value},
    setError:value=>{if(editorIsAvailable())$('renderStatus').textContent=value},
    onEditing:value=>editWorkspace?.setCropEditing(value),
    editShortcut:event=>{const delta=event.key==='['?1:-1,scanTarget=scanRotationTarget||scanFrames[0];if(document.body.classList.contains('scan-mode')&&scanTarget){event.preventDefault();rotateScanFrame(scanTarget,delta);return false}return true},
  },
}).bind();
function finishGeometryEdits(){return editWorkspace?.finishGeometryEdits()}
function openCropEditor(){return editWorkspace?.openCropEditor()}
function quarterTurnGeometry(kind){return editWorkspace?.quarterTurnGeometry(kind)}
function markCustom(){$('preset').value='custom';savedEditState.commitBatch();editColorFeature?.syncExactStatus();scheduleSharedState()}
const markDensityCustom=markCustom;
// Pre-calibration curves are saved in density above film base (user direction,
// 2026-11-18). The curve tool works from 0 to 1 over the plot's density bounds;
// each read and write changes between the two with the current bounds.
const DensityCurves=globalThis.NkcolorDensityCurves;
// The curve tool may read a curve while it is built, before its constant is set
function currentDensityBounds(){try{return precalibrationFeature?.densityBounds||null}catch{return null}}
function densityChannelBounds(channel){const bounds=currentDensityBounds();const index=DensityCurves.CHANNELS.indexOf(channel);return Array.isArray(bounds)&&index>=0?bounds[index]:null}
function readDensityCurve(channel){const bounds=densityChannelBounds(channel),saved=state.density_curves?.[channel];return bounds&&saved?DensityCurves.toUnit(saved,bounds[0],bounds[1]):state.curves[channel]}
function writeDensityCurve(channel,points){state.curves[channel]=points;const bounds=densityChannelBounds(channel);if(bounds)state.density_curves={...(state.density_curves||{}),[channel]:DensityCurves.toDensity(points,bounds[0],bounds[1])};else delete state.density_curves}
function readDensityCurves(){if(!state.density_curves)return null;const saved=Object.fromEntries(DensityCurves.CHANNELS.filter(channel=>Array.isArray(state.density_curves[channel])).map(channel=>[channel,state.density_curves[channel].map(point=>[Number(point[0]),Number(point[1])])]));return Object.keys(saved).length?saved:null}
function writeDensityCurves(densityCurves,fallbackCurves=null){if(!densityCurves){delete state.density_curves;return}state.density_curves=densityCurves;const bounds=currentDensityBounds();if(Array.isArray(bounds)&&bounds.length===3)state.curves={...state.curves,...DensityCurves.unitCurves(densityCurves,bounds)};else if(fallbackCurves)state.curves={...state.curves,...fallbackCurves}}
// New bounds (a crop took in more of a frame): the saved curves stay at their
// densities. A roll saved before 2026-11-18 has 0 to 1 curves only; they are
// read over the first bounds known and saved in density from then on.
function densityBoundsChanged(bounds){if(!Array.isArray(bounds)||bounds.length!==3)return;if(!state.density_curves){state.density_curves=DensityCurves.densityCurves(state.curves,bounds);scheduleSharedState();return}const next={...state.curves,...DensityCurves.unitCurves(state.density_curves,bounds)};if(JSON.stringify(next)===JSON.stringify(state.curves))return;state.curves=next;scheduleSharedState();rebuildNikon()}

function drawGuides(){return editGeometryFeature?.draw()}

function scanSettings(selectedFrames=null){return scanFeature.settings(selectedFrames)}
function syncFocusControls(){scanFeature?.syncFocusControls()}
// A frame keeps the link to a preview or scan this page just made until a
// server library lists it. A library answer that left before the capture was
// made does not list it yet, and must not cut the link (2026-10-28).
const unconfirmedCaptures=new Set();
function mergeFrameSources(){const available=new Set(libraryItems.map(source=>source.id));for(const id of available)unconfirmedCaptures.delete(id);const missing=id=>!!id&&!available.has(id)&&!unconfirmedCaptures.has(id);for(const item of scanFrames){if(missing(item.preview_capture_id)){delete item.preview_capture_id;delete item.preview_offset}if(missing(item.scan_capture_id)){delete item.scan_capture_id;delete item.scan_offset}}}
function frameCapture(item){const id=item.scan_capture_id||item.preview_capture_id;return id?libraryItems.find(entry=>entry.id===id)||null:null}
function captureMatchesFrameOffset(item,kind){return NkcolorFrameStatus.captureMatchesOffset(item,kind)}
function scanFrameCapture(item){const id=captureMatchesFrameOffset(item,'scan')?item.scan_capture_id:captureMatchesFrameOffset(item,'preview')?item.preview_capture_id:null;return id?libraryItems.find(entry=>entry.id===id)||null:null}
function editedThumbnailUrl(item){return frameLibraryFeature?.thumbnailSource(item)||''}
function captureItem(captureId,fallbackFrame){return libraryItems.find(entry=>entry.id===captureId)||{id:captureId,frame:fallbackFrame}}
function frameImageUrl(item){if(item.scan_capture_id)return editedThumbnailUrl(captureItem(item.scan_capture_id,item.index));if(item.preview_capture_id)return editedThumbnailUrl(captureItem(item.preview_capture_id,item.index));return''}
function scanFrameImageUrl(item){const capture=scanFrameCapture(item);return capture?editedThumbnailUrl(capture):''}
function stripVersionFor(item){return String(item?.thumbnailVersion||scanFrames.find(frame=>frame.thumbnailVersion)?.thumbnailVersion||0)}
function loadFramingStrip(version){const key=String(version||0);if(!key||key==='0'||framingStripLoading||framingStripVersion===key&&framingStripImage.complete&&framingStripImage.naturalWidth)return;framingStripLoading=true;framingStripVersion=key;framingStripImage.onload=()=>{framingStripLoading=false;renderFrameLists(true)};framingStripImage.onerror=()=>{framingStripLoading=false;framingStripVersion=''};framingStripImage.src=`/api/scanner/strip-thumbnail.jpg?v=${encodeURIComponent(key)}`}
// The strip's rows run across the film. A holder with several strips side by side (FH-835S) puts each strip in its own band of rows, so a frame takes its band as well as its columns. The sensor reads out opposite to increasing X, so the first row is the highest X address (nkscan thumbnail::row_addresses).
function framingThumbnailRows(left,right,bounds,stripHeight){const boundLeft=Number(bounds[1]),boundRight=Number(bounds[3]),scale=(boundRight-boundLeft)/Math.max(1,stripHeight);if(!Number.isFinite(left)||!Number.isFinite(right)||!Number.isFinite(scale)||scale<=0)return[0,stripHeight];const clamp=value=>Math.max(0,Math.min(stripHeight,Math.round((boundRight-value)/scale))),row0=clamp(Math.max(left,right)),row1=clamp(Math.min(left,right));return[row0,row1-row0]}
function drawFramingThumbnail(canvas,item){if(!framingStripImage.complete||!framingStripImage.naturalWidth||!Array.isArray(item.rect)||!Array.isArray(item.thumbnailBounds))return false;const [top,left,bottom,right]=adjustedFrameRect(item).map(Number),stripHeight=framingStripImage.naturalHeight;let sourceX,sourceWidth,sourceY=0,height=stripHeight;if(Array.isArray(item.thumbnailFrame)&&item.thumbnailFrame.length===3){const [start,end,extent]=item.thumbnailFrame.map(Number);sourceWidth=end-start;sourceX=start+(top-Number(item.rect[0]))*sourceWidth/Math.max(1,extent)}else{const [boundTop,,boundBottom]=item.thumbnailBounds.map(Number),scale=(boundBottom-boundTop)/Math.max(1,framingStripImage.naturalWidth);if(!Number.isFinite(scale)||scale<=0)return false;sourceX=(top-boundTop)/scale;sourceWidth=(bottom-top)/scale;[sourceY,height]=framingThumbnailRows(left,right,item.thumbnailBounds,stripHeight);if(height<=0)return false}if(!Number.isFinite(sourceX)||!Number.isFinite(sourceWidth)||sourceWidth<=0)return false;const width=Math.max(1,Math.round(sourceWidth)),turns=frameQuarterTurns(item),sideways=turns%2===1;canvas.width=sideways?height:width;canvas.height=sideways?width:height;const context=canvas.getContext('2d');context.clearRect(0,0,canvas.width,canvas.height);context.translate(canvas.width/2,canvas.height/2);context.rotate(-turns*Math.PI/2);context.drawImage(framingStripImage,sourceX,sourceY,sourceWidth,height,-width/2,-height/2,width,height);return true}
let frameThumbnailUpdate=0;
function updateFrameOffsetThumbnails(item){cancelAnimationFrame(frameThumbnailUpdate);frameThumbnailUpdate=requestAnimationFrame(()=>{const model=scanFrames.find(candidate=>candidate.frame===item.frame)||item;document.querySelectorAll(`canvas[data-framing-frame="${model.frame}"]`).forEach(canvas=>drawFramingThumbnail(canvas,model))})}
function selectLibraryItem(item,showEditor=true,options={}){const out=editWorkspace?.select(item,showEditor,options);document.dispatchEvent(new CustomEvent('nkcolor:selection'));return out}
// The frame list shows the edited render only (user report, 2026-11-13: it
// followed the Raw negative button). The live canvas holds the edited render
// while it is on screen. The image element can hold the raw negative or the
// original Nikon output, so it is used only when it holds the edited render.
function editedRenderSource(){if(originalShown)return null;if($('imageFrame').classList.contains('live')){const canvas=$('livePreview');return canvas.width&&canvas.height?{element:canvas,width:canvas.width,height:canvas.height}:null}const image=$('preview');return editPreviewFeature?.imageShowsEdit()&&image.naturalWidth?{element:image,width:image.naturalWidth,height:image.naturalHeight}:null}
function updateActiveThumbnail(){const activeCaptureId=activeCapture(),cropGeometry=currentCropGeometry(),source=editedRenderSource();if(!activeCaptureId||!source||!cropGeometry)return;const image=source.element,geometry=displayedGeometry(),[outputWidth,outputHeight]=transformedSize(source.width,source.height,geometry),crop=cropGeometry.real_crop||[0,0,1,1],cropWidth=Math.max(1,(crop[2]-crop[0])*outputWidth),cropHeight=Math.max(1,(crop[3]-crop[1])*outputHeight),scale=Math.min(1,280/Math.max(cropWidth,cropHeight)),canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(cropWidth*scale));canvas.height=Math.max(1,Math.round(cropHeight*scale));const context=canvas.getContext('2d');context.translate(-crop[0]*outputWidth*scale,-crop[1]*outputHeight*scale);context.translate(outputWidth*scale/2,outputHeight*scale/2);context.rotate(geometry.rotation*Math.PI/180);context.scale(geometry.flip_horizontal?-1:1,geometry.flip_vertical?-1:1);context.rotate(-geometry.quarter_turns*Math.PI/2);context.drawImage(image,-source.width*scale/2,-source.height*scale/2,source.width*scale,source.height*scale);const thumbnailUrl=canvas.toDataURL('image/jpeg',.82);if(!editGeometrySnapshot().hasCurrentDraft)frameLibraryFeature?.setCaptureThumbnail(activeCaptureId,thumbnailUrl);document.querySelectorAll('.edit-frame-card').forEach(card=>{if(card.dataset.captureId===activeCaptureId){const thumbnail=card.querySelector('img');if(thumbnail)loadThumbnail(thumbnail,thumbnailUrl)}})}
function openFrameMenu(event,item){return frameLibraryFeature?.openContextMenu(event,item)}
function selectableCaptures(){return frameLibraryFeature?.selectableCaptures()||[]}
function selectedCaptures(){return frameLibraryFeature?.selectedCaptures()||[]}
function updateExportSummary(){exportFeature.refreshSelection()}
function createFrameMedia(kind){if(kind!=='canvas')return document.createElement('img');const holder=document.createElement('div'),canvas=document.createElement('canvas');holder.className='framing-thumbnail';holder.append(canvas);return holder}
function drawFrameMedia(element,item){const canvas=element.localName==='canvas'?element:element.querySelector('canvas');canvas.dataset.framingFrame=item.frame;if(!drawFramingThumbnail(canvas,item))loadFramingStrip(stripVersionFor(item))}
function renderPreCalibrationFrames(){return frameLists?.render({sections:['precalibration']})}
bandingFeature=new BandingFeature({
  elements:{diagnose:$('bandingDiagnostics')},
  services:{
    checkReady:()=>scanFrames.some(item=>item.queued)?'':'Select a frame to capture banding diagnostics.',
    requestDiagnostics:()=>api('/api/scanner/banding/diagnostics',apiModels.serializeScanSettings(scanFeature.settings([scanFrames.find(item=>item.queued)]))),
    followJob:job=>scanFeature.followJob(job),
    onError:error=>{$('scannerStatus').textContent=error.message},
  },
});
rollNegativeFeature=new RollNegativeFeature({
  elements:{
    status:$('rollNegativeStatus'),
    alignBase:$('rollAlignBase'),
    anchorBlack:$('rollAnchorBlack'),
    slopes:$('rollSlopes'),
    lightBalance:$('rollLightBalance'),
    remeasureButton:$('remeasureRollBase'),
    clearButton:$('clearRollBase'),
    neutralizeSection:$('neutralizeSection'),
    helpButton:$('rollSettingsHelp'),
    helpDialog:$('rollSettingsHelpDialog'),
    helpCloseButton:$('rollSettingsHelpClose'),
  },
  services:{
    requestStatus:()=>api('/api/precalibration/roll-negative'),
    requestFilm:film=>api('/api/precalibration/roll-film',apiModels.serializeRollFilmRequest(film)),
    requestRemeasure:()=>api('/api/precalibration/roll-negative/remeasure',{}),
    requestClear:()=>api('/api/precalibration/roll-negative/clear',{}),
    onChanged:async()=>{
      // One frame's light changed: only its conversion moved, so only it
      // draws again (2026-11-21: each light click cleared every browser
      // scan and redrew every frame). A new shared density range redraws
      // the cards through the Pre-calibration feature.
      const frames=[...pendingFrameConversionChanges];pendingFrameConversionChanges.clear();
      if(frames.length){
        for(const frame of frames)precalibrationFeature?.invalidateCapture(frame);
        await applicationStartup?.refreshStatus();
        if(frames.includes(activeCapture())){editPixelsFeature?.invalidateBase();await editWorkspace?.requestNikonRebuild()}
        renderFrameLists(true);
        return;
      }
      precalibrationFeature?.syncPresetSelection();
      precalibrationClientRenderer.clearSources();
      editPixelsFeature?.invalidateBase();
      precalibrationFeature?.invalidate();
      frameLists?.invalidate(['scan','precalibration','edit']);
      await applicationStartup?.refreshStatus();
      await editWorkspace?.requestNikonRebuild();
      renderFrameLists(true);
    },
    onError:error=>{setRenderStatus(error.message)},
  },
});
rollAnalysisFeature=new RollAnalysisFeature({
  elements:{identify:$('identifyTestCharts'),dropper:$('greyDropper'),clearGreys:$('clearGreyPicks'),neutralize:$('autoNeutralize'),neutralizeHost:$('autoNeutralizeHost'),inputs:{greys:{box:$('neutralizeGreys'),label:$('neutralizeGreysLabel'),host:$('neutralizeGreysHost')},daylight:{box:$('neutralizeDaylight'),label:$('neutralizeDaylightLabel'),host:$('neutralizeDaylightHost')},tungsten:{box:$('neutralizeTungsten'),label:$('neutralizeTungstenLabel'),host:$('neutralizeTungstenHost')},flash:{box:$('neutralizeFlash'),label:$('neutralizeFlashLabel'),host:$('neutralizeFlashHost')},overcast:{box:$('neutralizeOvercast'),label:$('neutralizeOvercastLabel'),host:$('neutralizeOvercastHost')},charts:{box:$('neutralizeCharts'),label:$('neutralizeChartsLabel'),host:$('neutralizeChartsHost')}},status:$('rollAnalysisStatus')},
  services:{
    requestStatus:()=>api('/api/precalibration/roll-analysis'),
    requestNeutralize:inputs=>api('/api/precalibration/roll-analysis/neutralize',apiModels.serializeNeutralizeRequest(inputs)),
    onRollConversionChanged:()=>rollNegativeFeature?.refresh(),
    onFrameConversionChanged:id=>{const key=String(id);pendingFrameConversionChanges.add(key);return Promise.resolve(rollNegativeFeature?.refresh()).finally(()=>{pendingFrameConversionChanges.delete(key)})},
    requestLight:(captureId,light)=>api('/api/precalibration/roll-analysis/light',apiModels.serializeRollFrameLightRequest({capture_id:captureId,light})),
    requestTestChart:marks=>api('/api/precalibration/test-chart',apiModels.serializeTestChartMarksRequest(marks)),
    // Picked greys, a Neutralize input (user direction, 2026-11-23)
    requestGreyPick:pick=>api('/api/precalibration/grey-picks',apiModels.serializeGreyPickRequest(pick)),
    requestClearGreys:()=>api('/api/precalibration/grey-picks/clear',{}),
    onPickingChanged:enabled=>{precalibrationFeature.setGreyDropper(enabled)},
    onIdentifyChanged:enabled=>{precalibrationFeature.setIdentifyMode(enabled,globalThis.NkcolorRollAnalysisFeature.COPY.identifyHover)},
    // Neutralize sends its curves in density above film base too
    // A result's curves may pass the old top of the range: its bounds come first (2026-11-23)
    applyCurves:(curves,densityCurves,resultBounds)=>{if(densityCurves&&Array.isArray(resultBounds))precalibrationFeature.setDensityBounds(resultBounds);const bounds=currentDensityBounds();precalibrationFeature.applyDensityCurves(densityCurves&&Array.isArray(bounds)?DensityCurves.unitCurves(densityCurves,bounds):curves)},
    onSourcesChanged:sources=>precalibrationFeature.setDensitySources(sources),
    onFramesChanged:()=>{frameLists?.render({sections:['precalibration','edit'],force:true})},
    onError:error=>{setRenderStatus(error.message)},
  },
});
const precalibrationFeature=new PrecalibrationFeature({elements:{panel:$('preCalibrationPanel'),controls:$('preCalibration'),grid:$('preCalibrationGrid'),status:$('preCalibrationWorkspaceStatus'),clientToggle:$('clientPrecalibration'),analysisUnavailable:$('analysisRectangleUnavailable'),analysisViewer:$('analysisRectangleViewer'),analysisImage:$('analysisImage'),analysisOverlay:$('analysisOverlay'),analysisRectangle:$('analysisRectangle'),analysisReadout:$('analysisRectangleReadout'),analysisReset:$('resetAnalysisRectangle'),densityPlot:$('curvePlot'),densityCurveLine:$('curveLine'),densityHistogram:$('histogram'),densityHandles:$('handles'),densityProbe:$('densityPixelProbe'),densitySources:$('densitySources'),densitySourceKey:$('densitySourceKey'),densityChannel:$('curveChannel'),densityAdd:$('addPoint'),densityUndo:$('densityUndo'),densityReset:$('resetCurve'),densityEditor:$('densityCurveEditor'),densityHome:$('densityCurveHome'),densityPopout:$('densityPopout'),matrixHost:$('matrixControls'),shadowRolloff:$('shadowRolloff'),presetSelect:$('preset')},components:{FrameCard,KeyedList,createPrecalModeAdapter,RectangleTool,createAnalysisRectangleAdapter,CurveEditor,evaluateCurve,curveFunctionsEqual:sharedCurveFunctionsEqual,HistogramView,histogramValueAt:sharedHistogramValueAt,RangeControl,ObjectUrlStore},thumbnails:thumbnailPipeline,services:{captureForFrame:frameCapture,clientEdit:clientPrecalEdit,clientEligible:(item,edit,enabled)=>precalibrationClientRenderer.eligible(item,edit,enabled),thumbnailSource:precalThumbnailUrl,renderClientThumbnail:(item,edit,generation,options)=>precalibrationClientRenderer.render(item,edit,generation,options),preloadClient:(item,edit)=>precalibrationClientRenderer.preload(item,edit),frameLight:item=>rollAnalysisFeature?.frameLight(item.id)??null,toggleFrameLight:item=>rollAnalysisFeature?.toggleFrameLight(item.id),identifyFrame:item=>Boolean(testChartIdentifier?.open(item)),selectItem:selectLibraryItem,requestHistogram:()=>{const id=activeCapture();return api(id?`/api/histograms?id=${encodeURIComponent(id)}`:'/api/histograms')},currentCaptureId:activeCapture,currentSelectionVersion:()=>editSelectionSnapshot().version,requestAnalysis:async(captureId,{signal})=>{const response=await api(`/api/analysis-image.jpg?id=${encodeURIComponent(captureId)}&v=${encodeURIComponent(captureId)}`,undefined,{signal});return{captureId:response.headers.get('X-Nkcolor-Capture-Id'),shape:JSON.parse(response.headers.get('X-Nkcolor-Analysis-Shape')||'null'),rect:JSON.parse(response.headers.get('X-Nkcolor-Analysis-Rect')||'null'),blob:await response.blob()}},readAnalysisRect:()=>state.analysis_rect,writeAnalysisRect:rect=>{state.analysis_rect=rect},saveAnalysisRect:()=>savedEditState.saveCurrent(),scheduleSharedState,updateExactMode:()=>editColorFeature?.syncExactStatus(),rebuild:rebuildNikon,onAnalysisEditing:value=>{precalibrationDragActive=value},readDensityCurve:readDensityCurve,writeDensityCurve:writeDensityCurve,readDensityCurves:readDensityCurves,writeDensityCurves:writeDensityCurves,readFilm:()=>rollNegativeFeature?.film()||null,writeFilm:film=>rollNegativeFeature?.setFilm(film),onDensityBoundsChanged:densityBoundsChanged,markDensityCustom,setStatus:setRenderStatus,createSvgNode:svgElement,readMatrix:()=>state.matrix,writeMatrix:value=>{state.matrix=value},readShadowRolloff:()=>state.shadow_rolloff===true,writeShadowRolloff:value=>{state.shadow_rolloff=value===true},commitBatchEdits:()=>savedEditState.commitBatch(),onMatrixDrag:value=>{precalibrationDragActive=value},onDensityDrag:value=>{precalibrationDragActive=value},requestPrecalPoint:payload=>api('/api/precalibration/point',apiModels.serializePrecalPointRequest(payload)),pickGrey:(captureId,point)=>rollAnalysisFeature?.addGreyPick(captureId,point),onDropperEscape:()=>rollAnalysisFeature?.setPicking(false),requestPresetList:()=>api('/api/presets'),serializePreset:apiModels.serializeSavePrecalPresetRequest,requestPresetSave:payload=>api('/api/presets',payload),serializePresetDelete:apiModels.serializeDeletePrecalPresetRequest,requestPresetDelete:payload=>api('/api/presets/delete',payload),onPresetsChanged:presets=>preferencesFeature?.renderPrecalPresets(presets),persistClientEnabled:enabled=>{try{localStorage.setItem('nkcolor-client-precalibration',enabled?'1':'0')}catch{}},clearClientSources:()=>precalibrationClientRenderer.clearSources(),invalidate:()=>frameLists?.invalidate(['scan','edit']),onError:error=>{$('renderStatus').textContent=error.message}},initialClientEnabled:initialClientPrecalibrationEnabled,isEnabled:precalibrationEnabled});
testChartIdentifier=new TestChartIdentifier({
  elements:{dialog:$('testChartDialog'),title:$('testChartTitle'),close:$('testChartClose'),viewer:$('testChartViewer'),stage:$('testChartStage'),frame:$('testChartFrame'),layer:$('testChartLayer'),image:$('testChartImage'),marks:$('testChartMarks'),tools:document.querySelectorAll('#testChartDialog [data-tool]'),reset:$('testChartReset'),hint:$('testChartHint')},
  services:{
    imageUrl:(id,view)=>`/api/precalibration/test-chart/image.jpg?id=${encodeURIComponent(id)}&view=${view==='chart'?'chart':'frame'}&v=${Date.now().toString(36)}`,
    read:id=>rollAnalysisFeature?.testChart(id)??null,
    save:(id,marks)=>rollAnalysisFeature.saveTestChart(id,marks),
    name:id=>libraryItems.find(item=>String(item.id)===String(id))?.name||String(id),
    onError:error=>{setRenderStatus(error.message)},
  },
});
frameLibraryFeature=new FrameLibraryFeature({elements:{editList:$('editFrameList'),editPanel:$('editPanel'),selectionBar:$('editSelectionBar'),selectionCount:$('editSelectionCount'),selectAllButton:$('selectAllEdits'),batchToggle:$('batchEdits'),contextMenu:$('frameContextMenu')},components:{FrameCard,KeyedList,createEditModeAdapter},thumbnails:thumbnailPipeline,readEdit:item=>savedEditState.read(savedEditState.keyFor(item))||{},readServerId:()=>sessionFeature?.serverId||'',readPrecalibration:precalibrationSettings,light:{read:item=>rollAnalysisFeature?.frameLight(item.id)??null,toggle:item=>rollAnalysisFeature?.toggleFrameLight(item.id)},editKey:item=>savedEditState.keyFor(item),media:{create:createFrameMedia,loadFraming:(element,item)=>drawFrameMedia(element,item),release:()=>{}},actions:{activate:item=>selectLibraryItem(item),unavailable:item=>{$('renderStatus').textContent=`Frame ${item.frame} is ${NkcolorFrameStatus.text(item).toLowerCase()}.`},preview:previewFrame,scan:scanOneFrame,remove:deleteFrameScan,selectionChanged:detail=>{savedEditState.setSelection(detail.selected.map(item=>savedEditState.keyFor(item)),detail.batchEdits);frameLists?.invalidate('edit');updateExportSummary()}}});
{const button=$('precalNoNikonBalance');const sync=()=>button.setAttribute('aria-pressed',String(precalNoNikonBalance));sync();button.addEventListener('click',()=>{precalNoNikonBalance=!precalNoNikonBalance;sync();try{localStorage.setItem('nkcolor-precal-no-nikon-balance',precalNoNikonBalance?'1':'0')}catch{}frameLists?.invalidate('precalibration');frameLists?.render({sections:['precalibration'],force:true})})}
function renderEditFrames(force=false){return frameLists?.render({force,sections:['edit']})}
async function autofocusFrame(item){
  try{
    const settings=scanSettings();
    const adjustment=clampFrameAdjustment(item,item.offset);
    $('scannerStatus').textContent=`Focusing frame ${item.frame}…`;
    const job=await api('/api/scanner/focus',apiModels.serializeScanSettings({...settings,
      frame:item.index,frame_number:item.frame,frame_rect:item.rect,
      frame_adjustment:adjustment,quarter_turns:frameQuarterTurns(item)}));
    syncJob(job);
  }catch(error){
    $('scannerStatus').textContent=error.message;
  }
}
async function previewFrame(item){
  try {
    item.state='preview-queued';
    renderFrameLists(true);
    const settings=scanSettings();
    const frameRect=item.rect;
    const adjustment=clampFrameAdjustment(item,item.offset);
    const submittedRect=adjustedFrameRect(item);
    debugEvent('preview.settings.before',{frame:item.frame,detected_rect:item.rect,adjustment,submitted_rect:submittedRect,scanner:settings.ui_scanner});
    const result=await api('/api/scanner/preview',apiModels.serializeScanSettings({...settings,frame:item.index,frame_number:item.frame,scan_index:item.scanIndex,frame_rect:frameRect,frame_adjustment:adjustment,quarter_turns:frameQuarterTurns(item)}));
    // The server gave the preview its frame's edit and current orientation.
    unconfirmedCaptures.add(result.capture_id);
    item.preview=true;
    item.preview_capture_id=result.capture_id;
    item.preview_offset=adjustment;
    libraryItems=result.library||libraryItems;
    publishProjectSection();
    item.version=Date.now();
    item.state='preview';
    renderFrameLists(true);
    scheduleSharedState();
    syncJob(await api('/api/scanner/job'));
    debugEvent('preview.settings.after',{frame:item.frame,scanner:scannerSnapshot()});
  } catch(error) {
    item.state='failed';
    item.error=error.message;
    $('scannerStatus').textContent=error.message;
    renderScannerActivity({state:'failed',error:error.message,items:[]});
    renderFrameLists(true);
  }
}
async function submitScan(selectedFrames=null){const settings=scanSettings(selectedFrames);debugEvent('scan.settings.before',{frames:settings.frame_items});return scanFeature.scan(selectedFrames)}
async function scanOneFrame(item){try{await submitScan([item])}catch(error){$('scannerStatus').textContent=error.message}}
async function deleteFrameScan(item){return scanWorkspace.deleteScan(item)}
// A scan frame's orientation has one owner, the server (set_frame_orientation in
// app.py). The card and the open image turn at once here; the server then turns
// the frame's pending edit, its preview, its scan (also one this page has not
// seen yet) and its card, and a scan in progress takes the value when it lands.
async function setFrameOrientation(model,turns){const envelope=await api('/api/scanner/frames/orientation',{frame:model.frame,quarter_turns:turns});await applySharedState(envelope);for(const id of [model.preview_capture_id,model.scan_capture_id])if(id)frameLibraryFeature?.invalidateCapture(id);frameLists?.invalidate();renderFrameLists(true)}
async function rotateScanFrame(item,delta){const model=scanFrames.find(candidate=>candidate.frame===item.frame)||item,turns=(frameQuarterTurns(model)+delta+4)%4;model.quarterTurns=turns;const activeCaptureId=activeCapture();if(activeCaptureId&&(activeCaptureId===model.preview_capture_id||activeCaptureId===model.scan_capture_id)){state.geometry.quarter_turns=turns;syncEditorControls();settled()}model.version=Date.now();frameLists?.invalidate();renderFrameLists(true);await setFrameOrientation(model,turns)}
// The frame lists show Scan frames only while a scanner is connected: only then
// are they frames the user can scan (user direction, 2026-11-18). The Scan tab
// stays. Without a scanner, Edit and Pre-calibration show the open captures by
// name, with no frame number and no scan state.
function activeScanFrames(){return scannerConnected?scanFrames:[]}
function scanFrameModel(item){return scanFrames.find(candidate=>candidate.frame===item.frame)||item.sourceItem||item}
function scanFrameView(item){const url=scanFrameImageUrl(item),rawIndex=Number(item.scanIndex ?? item.frame),view={key:`frame:${item.index}`,sourceItem:item,contextItem:item,frame:item.frame,scanIndex:!item.queued?'':Number.isFinite(rawIndex)?Math.max(0,Math.trunc(rawIndex)):item.frame,scanIndexDisabled:!item.queued,queued:item.queued,offset:Number(item.offset)||0,status:NkcolorFrameStatus.text(item),interactive:false,focusDisabled:!Array.isArray(item.rect)||item.rect.length!==4};if(url)view.image={source:url,alt:`Frame ${item.frame}`};else if(item.hasThumbnail)view.image={kind:'canvas',alt:`Frame ${item.frame}`,version:`${stripVersionFor(item)}:${item.offset}:${frameQuarterTurns(item)}`};return view}
function handleScanFrameList(type,detail){const model=detail?.model;if(type==='context'){openFrameMenu(detail.event,model);return}if(type==='preview'){previewFrame(model);return}if(type==='autofocus'){autofocusFrame(model);return}if(type==='rotate'){rotateScanFrame(model,detail.delta);return}if(type==='rotation-target'){scanRotationTarget=model;return}if(type==='scan-index-change'){scheduleSharedState();debugEvent('frame.scan-index.change',{frame:detail.frame,index:detail.value});renderFrameLists(true);return}if(type==='control-begin'){debugEvent('scan-control.begin',{kind:detail.kind,frame:detail.frame});if(detail.kind.startsWith('queue')){const controller=scanFrameListFeature.card(`frame:${model?.index??detail.frame-1}`);debugEvent('frame.queue.pointerdown',{frame:detail.frame,model:model?.queued,dom_checked:controller?.element.querySelector('[data-frame-control="queue"]')?.checked})}return}if(type==='control-end'){debugEvent('scan-control.end',{kind:detail.kind,frame:detail.frame,render_pending:detail.renderPending});return}if(type==='render-deferred'){debugEvent('frame-list.defer',{active:detail.active});return}if(type==='queue-change'){scanFeature.renumberFrames();frameLists?.invalidate('edit');renderEditFrames();debugEvent('frame.queue.change',{frame:detail.frame,before:detail.before,after:detail.after,dom_checked:detail.after});return}if(type==='offset-input'){frameLists?.invalidate(['edit','precalibration']);updateFrameOffsetThumbnails(model);debugEvent('frame.offset.input',{frame:detail.frame,display:detail.value,model:model.offset});return}if(type==='offset-commit'){updateFrameOffsetThumbnails(model);frameLists?.invalidate(['edit','precalibration']);frameLists?.render({sections:['edit','precalibration']});scheduleSharedState();debugEvent('frame.offset.commit',{frame:detail.frame,reason:detail.reason,before:detail.before,after:detail.after,display:detail.value,automatic:model.autoOffset,rect:adjustedFrameRect(model),scan_current:captureMatchesFrameOffset(model,'scan'),preview_current:captureMatchesFrameOffset(model,'preview')})}}
scanFrameListFeature=new ScanFrameListFeature({
  elements:{grid:$('scanFrameGrid'),summary:$('scanWorkspaceStatus')},
  components:{FrameCard,KeyedList,createScanModeAdapter,ScrubNumber},
  frames:{list:activeScanFrames,view:scanFrameView,resolve:scanFrameModel,clampOffset:clampFrameAdjustment,formatOffset:formatFrameOffset,parseOffset:parseFrameOffset,offsetDragStep:.05,offsetUnit:'mm'},
  media:{create:createFrameMedia,load:(element,source,item)=>{if(item.image?.kind==='canvas')drawFrameMedia(element,item.sourceItem);else loadThumbnail(element,source)},release:element=>{if(element.localName==='img')releaseThumbnail(element)}},
  notify:handleScanFrameList,
});
frameLists=new FrameListCoordinator({features:{scan:scanFrameListFeature,library:frameLibraryFeature,precalibration:precalibrationFeature},readModel:()=>({scanFrames:activeScanFrames(),libraryItems,activeCaptureId:activeCapture(),editorAvailable:editorIsAvailable(),selection:savedEditState.selection,batchEdits:savedEditState.batchEnabled,exactNikonAvailable:editWorkspace?.exactNikonAvailable||false,analysisRect:state.analysis_rect,selectionActive:editSelectionSnapshot().active,histogramCaptureId:precalibrationFeature.histograms&&activeCapture(),thumbnailEdits:{...precalibrationSettings(),frame_edits:savedEditState.serializeFrameEdits()}}),beforeRender:()=>{mergeFrameSources();publishProjectSection()},recordRender:detail=>debugEvent('frame-list.render',detail),recordPerformance});
function renderFrameLists(force=false){return frameLists?.render({force})}
const exportFeature=new ExportFeature({lookup:$,components:{RangeControl},formats:apiModels.EXPORT_FORMATS,getSelection:()=>({selected:selectedCaptures(),active:libraryItems.find(item=>item.id===activeCapture())||null}),targetState:{saveCurrent:()=>savedEditState.saveCurrent()},flushState:()=>sessionFeature.flush(),serializeRequest:apiModels.serializeExportRequest,request:api});
exportFeature.bind();
const scannerActivityView=new ScannerActivityView({elements:{root:$('scannerActivity'),dot:$('scannerActivityDot'),text:$('scannerActivityText'),progressBar:$('scannerProgressBar'),taskList:$('scannerTaskList')},eta:scanEta});
function renderScannerActivity(job={}){return scannerActivityView.render(job,scannerConnected)}
function createDiscoveredFrames(result,thumbnailVersion){const start=scanIndexValue($('startingIndex')?.value);return result.frames.map((rect,index)=>({index,frame:index+1,scanIndex:start+index,rect,thumbnailBounds:result.thumbnail_bounds,thumbnailFrame:result.thumbnail_frames?.[index]||null,baseDensity:Array.isArray(result.base_density)?result.base_density:null,autoOffset:Number(result.default_offsets?.[index])||0,offset:0,quarterTurns:defaultScanQuarterTurns,queued:true,hasThumbnail:result.thumbnail,state:'queued',version:thumbnailVersion,thumbnailVersion}))}
function updatePreviewJob(item,update){item.state=update.state==='queued'?'preview-queued':update.state==='processing'?'processing':'previewing'}
// A scan frame has one orientation, frame.quarterTurns. A turn of its preview
// or scan in the editor turns the frame, so the next scan and the frame card
// use it (2026-10-28: an editor turn on a preview was lost when the scan came in).
function syncFrameQuarterTurns(turns){const id=activeCapture();if(!id)return false;const model=scanFrames.find(frame=>frame.preview_capture_id===id||frame.scan_capture_id===id);if(!model)return false;const value=((Math.round(Number(turns))%4)+4)%4;if(!Number.isFinite(value)||frameQuarterTurns(model)===value)return false;model.quarterTurns=value;model.version=Date.now();frameLists?.invalidate();renderFrameLists(true);setFrameOrientation(model,value).catch(error=>console.error('frame orientation',error));return true}
function resolveScanJobFrame(frames,update){let item=frames.find(frame=>frame.frame===update.frame);if(!item){const start=scanIndexValue($('startingIndex')?.value);item={index:update.frame-1,frame:update.frame,scanIndex:start+update.frame-1,autoOffset:0,offset:0,quarterTurns:frameQuarterTurns({quarterTurns:update.quarter_turns}),queued:true,hasThumbnail:!!update.thumbnail,preview:!!update.preview,version:0};frames.push(item)}return item}
function applyScanCapture(item,update){unconfirmedCaptures.add(update.capture_id);item.scan_capture_id=update.capture_id;item.scan_offset=Number(update.offset)||0}
function captureLibraryItem(item,update){return{id:update.capture_id,name:`Frame ${update.frame}`,active:false,preview:false,frame:update.frame-1,frame_offset:Number(update.offset)||0,frame_rotation:frameQuarterTurns(item)}}
function resolveScannedCapture(item,library){if(item?.id&&!item.preview)return item;const id=item?.scan_capture_id;return id?library.find(entry=>entry.id===id)||null:null}
function clearScanCapture(frame,captureId){if(frame.scan_capture_id===captureId)delete frame.scan_capture_id}
function syncJob(job){return scanApplicationState.syncJob(job)}
editWorkspace=new EditWorkspaceCoordinator({
  components:{EditFeature,EditLifecycle},
  state,
  savedEdits:savedEditState,
  features:{render:editRenderFeature,pixels:editPixelsFeature,geometry:{saveCurrentDraft:()=>editGeometryFeature.saveCurrentDraft(),hasDraft:()=>editGeometrySnapshot().hasCurrentDraft,clearSelection:()=>editGeometryFeature.clearSelection(),select:context=>editGeometryFeature.select(context),sync:()=>editGeometryFeature.sync(),setCropGeometry:value=>editGeometryFeature.setCropGeometry(value),displayedGeometry:()=>editGeometryFeature.displayedGeometry(),open:()=>editGeometryFeature.open(),finish:()=>editGeometryFeature.finish(),quarterTurn:value=>editGeometryFeature.quarterTurn(value)},preview:editPreviewFeature,viewport:editViewportFeature,precalibration:precalibrationFeature,color:editColorFeature,preferences:{apply:value=>{hotkeysFeature.apply(value);return preferencesFeature.apply(value)}},frameLibrary:frameLibraryFeature,frameLists},
  elements:{window,editPanel:$('editPanel'),levelOverlay:$('levelOverlay'),emptyPreview:$('emptyPreview'),viewLabel:$('viewLabel'),timing:$('timing'),renderStatus:$('renderStatus'),cms:$('cms'),highlightRecovery:$('highlightRecovery')},
  runtime:{readLibrary:()=>workspaceState.getProject().library,writeLibrary:value=>{workspaceState.setLibrary(value);libraryItems=workspaceState.getProject().library}},
  services:{selectImage:async(item,context)=>{const result=await api('/api/library/select',apiModels.serializeCaptureIdRequest({id:item.id,operation_id:context.operationId,...(context.follow?{follow:true}:{})}));noteActiveSerial(result?.active_serial);return result},activateEdit:()=>document.querySelector('.tab[data-tab=edit]').click(),scheduleState:scheduleSharedState,pushState:pushSharedState,readPreferences:()=>preferences,defaultEdit:editDefaults,readDensityBounds:()=>precalibrationFeature.densityBounds,setProcessing:showViewerProcessing,setStatus:setRenderStatus,setCropEditingClass:value=>$('viewer').classList.toggle('crop-editing',value),isPrecalibrationActive:()=>$('mainLayout').classList.contains('precalibration-mode'),isCropOpen:()=>$('geometrySection').open,renderPrecalibration:renderPreCalibrationFrames,updateActiveThumbnail,recordTiming:recordPerformance,createOperationId:version=>{imageOpenOperationId=`${clientId.slice(0,8)}-${version}`;return imageOpenOperationId},report:statusEvent},
});
function scannerFrameRequest(item){return{frame:item.frame,scan_index:scanIndexValue(item.scanIndex,item.frame),rect:item.rect,adjustment:clampFrameAdjustment(item,item.offset),quarter_turns:frameQuarterTurns(item),thumbnail:item.hasThumbnail,preview:!!item.preview_capture_id,replace_scan_capture_id:item.scan_capture_id||null}}
function scannerFrameTableItem(item){const value={frame:item.frame,rect:item.rect};if(Array.isArray(item.baseDensity))value.base_density=item.baseDensity;return value}
async function handleScanFeature(type,detail){
  if(type==='cms-availability'){editColorFeature.setCmsAvailability(detail);if(detail&&state.cms)$('cms').checked=true;return}
  if(type==='capabilities'){bandingFeature.setScanner(detail?.model,detail?.capabilities?.multi_line);const range=detail?.capabilities?.x_dpi_range,maximum=Number(Array.isArray(range)?range[1]:0);if(Number.isFinite(maximum)&&maximum>0){scannerAddressDpi=maximum;renderFrameLists()}return}
  if(type==='activity'){renderScannerActivity(detail);return}
  if(type==='names-renumbered'){renderFrameLists();return}
  // A scanner job can add a frame to the list; number it with the rest.
  if(type==='job'){bandingFeature.jobChanged(detail);scanWorkspace.applyJob(detail);scanFeature.syncFrameNumbers();return}
  if(type==='submitted'){scanWorkspace.markSubmitted(detail.frames);return}
  if(type==='clear-frames'){scanWorkspace.clearFrames();return}
  if(type==='shared-state'){sessionFeature.cancelPendingSave();await applySharedState(detail);return}
  if(type==='media-status'){scanApplicationState.applyMediaStatus(detail);return}
  if(type==='media-error'){scanApplicationState.applyMediaError(detail);return}
  if(type==='status'){scanApplicationState.applyStatus(detail);return}
  if(type==='error'&&['discover','scan','job'].includes(detail.scope))renderScannerActivity({state:'failed',error:detail.message,items:[]});
}
const scanControlIds=[...sharedScannerIds,'exposureRSlider','exposureGSlider','exposureBSlider','scanPreset','saveScanPreset','dustSettings','focusPointControls','focusPositionControl','focusModeHelp','thumbnailButton','scanButton','cancelButton','ejectButton','calibrateButton','scannerStatus','scanWorkspaceStatus','scanLog','nameExample'];
scanFeature=new ScanFeature({
  controls:Object.fromEntries(scanControlIds.map(id=>[id,$(id)])),
  request:api,
  serializers:{settings:apiModels.serializeScanSettings,capabilities:apiModels.serializeScannerCapabilitiesRequest,empty:apiModels.serializeEmptyJsonRequest,savePreset:apiModels.serializeSaveScanPresetRequest},
  frames:{list:()=>scanFrames,requestItem:scannerFrameRequest,tableItem:scannerFrameTableItem},
  notify:handleScanFeature,
  getCms:()=>state.cms,
  getScannerAddressDpi:()=>scannerAddressDpi,
  ScrubNumber,
  normalizeSettings:normalizedScanner,
  scheduleState:scheduleSharedState,
}).bind();
scanWorkspace=new ScanWorkspaceCoordinator({
  runtime:{read:()=>({scanFrames,libraryItems,activeCaptureId:activeCapture(),currentProjectPath}),write:writeApplicationRuntime},
  positioning:{createDiscoveredFrames,updatePreviewJob,resolveScanJobFrame,applyScanCapture,captureLibraryItem,resolveScannedCapture,clearScanCapture},
  edits:{serializeFrameEdits:()=>savedEditState.serializeFrameEdits(),replaceAll:value=>savedEditState.replaceAll(value),keyFor:item=>savedEditState.keyFor(item)},
  requests:{deleteCapture:item=>api('/api/library/delete',apiModels.serializeCaptureIdRequest({id:item.id}))},
  services:{now:()=>Date.now(),publishProject:publishProjectSection,setMediaLoaded:value=>scanFeature.setMediaLoaded(value),clearFramingStrip:()=>{framingStripVersion='';framingStripLoading=false},loadFramingStrip,renderFrames:renderFrameLists,renderActivity:renderScannerActivity,scheduleState:scheduleSharedState,clearEditor:clearEditorState,selectReplacement:selectLibraryItem,scheduleMicrotask:callback=>queueMicrotask(callback)},
  elements:{scannerStatus:$('scannerStatus'),scanWorkspaceStatus:$('scanWorkspaceStatus'),renderStatus:$('renderStatus')},
});
scanApplicationState=new ScanApplicationState({
  runtime:{read:()=>({scanFrames,libraryItems,activeCaptureId:activeCapture(),editorAvailable:editorIsAvailable(),directScanner,scannerConnected,dustDrivers}),write:writeApplicationRuntime},
  elements:{connection:$('connection')},
  services:{publishJob:job=>workspaceState.setScannerJob(job),syncFeatureJob:job=>scanFeature.syncJob(job),setDirectScanner:value=>scanFeature.setDirectScanner(value),clearFramingStrip:()=>{framingStripVersion='';framingStripLoading=false;framingStripImage.removeAttribute('src')},clearEditor:clearEditorState,renderFrames:renderFrameLists,renderActivity:renderScannerActivity},
});
const sessionDocumentSection=new SessionDocumentSection({
  schema:sharedStateSchema,
  savedEdits:savedEditState,
  geometry:{activeContext:()=>({key:savedEditState.activeKey,geometry:state.geometry,sourceQuarterTurns:editWorkspace?.sourceQuarterTurns||0,cropGeometry:currentCropGeometry()}),select:context=>editGeometryFeature?.select(context)},
  scanner:{snapshot:scannerSnapshot,normalize:normalizedScanner,applyControls:value=>{for(const id of sharedScannerIds){const element=$(id),saved=value?.[id];if(!element||saved===undefined)continue;if(element.type==='checkbox')element.checked=!!saved;else if(element.tagName!=='SELECT'||Array.from(element.options).some(option=>!option.disabled&&option.value===String(saved)))element.value=saved}scanFeature.syncExposureControls();scanFeature.syncOverscanControls();scanFeature.syncFilmFormat();scanFeature.syncFullWidthControl();scanFeature.syncNameControls();syncFocusControls()},mergeFrames:mergeSharedFrames,setFrames:value=>{scanFrames=value}},
  frames:{read:()=>scanFrames,render:()=>renderFrameLists()},
  preferences:{read:()=>workspaceState.getPreferences(),normalize:value=>mergedDefaults(preferenceDefaults,value),write:value=>{workspaceState.setPreferences(value);preferences=workspaceState.getPreferences()},apply:value=>{hotkeysFeature?.apply(value);const applied=preferencesFeature?.apply(value);applyPrecalibrationPreference();applyHistogramScale();return applied}},
  precalibration:{clearDensityHistory:()=>precalibrationFeature?.clearDensityHistory(),syncPresetSelection:()=>precalibrationFeature?.syncPresetSelection()},
  editor:{syncControls:syncEditorControls,layout:layoutImage,drawGuides,available:editorIsAvailable,settle:settled},
  publish:publishAppSections,
});
sessionFeature=new SessionFeature({
  request:api,
  serializeUpdate:apiModels.serializeSharedStateUpdate,
  clientId,
  sections:{document:{snapshot:()=>sessionDocumentSection.snapshot(),observe:observeSessionEnvelope,apply:(saved,envelope)=>sessionDocumentSection.apply(saved,envelope)}},
  guards:{hasGeometryDraft:()=>editGeometrySnapshot().hasCurrentDraft,hasPrecalibrationDrag:()=>precalibrationDragActive,hasColorInteraction:()=>Boolean(editColorFeature?.interactionActive),hasScanQueueAction:()=>!!scanFrameListFeature?.active},
  activity:{renderWork:renderWorkActivity,renderServerRender:syncRenderActivity},
  report:(name,detail)=>{if(name==='server.changed'){lastSharedLibrary='';lastSharedJob='';knownActiveSerial=-1;lastServerActiveId=null}debugEvent(name,detail)},
  reportError:error=>{$('connection').textContent=error.message},
});
shellFeature=new ShellFeature({
  document,
  window,
  elements:{body:document.body,root:document.documentElement,mainLayout:$('mainLayout'),tabs:[...document.querySelectorAll('.tab')],panels:{scan:$('scanPanel'),precalibration:$('preCalibrationPanel'),edit:$('editPanel'),export:$('exportPanel')},editRail:$('editRail'),editRailResize:$('editRailResize'),fullscreenViewer:$('fullscreenViewer'),followSession:$('followSession'),workActivityText:$('workActivityText'),workActivityDot:$('workActivityDot'),workProgressBar:$('workProgressBar'),workTaskList:$('workTaskList'),debugLogSection:$('debugLogSection'),debugLog:$('debugLog'),copyDebugLog:$('copyDebugLog'),downloadDebugLog:$('downloadDebugLog'),clearDebugLog:$('clearDebugLog'),preview:$('preview')},
  workspaces:{scan:{setActive:()=>{}},precalibration:{setActive:active=>precalibrationFeature.setActive(active),activate:()=>precalibrationFeature.loadAnalysis()},edit:{setActive:active=>editWorkspace?.setActive(active)},export:{setActive:()=>{}}},
  layout:{relayout:layoutImage},
  isTabAvailable:name=>name!=='precalibration'||precalibrationEnabled(),
  request:api,
  serializeEmpty:apiModels.serializeEmptyJsonRequest,
  initialFollowing:followSession,
  initialViewerOnly:new URLSearchParams(location.search).get('viewer')==='1',
  flushSession:()=>sessionFeature.flushOnPageHide(),
  cleanup:[()=>applicationStartup?.dispose(),()=>scanFeature.dispose(),()=>editWorkspace.dispose(),()=>preferencesFeature.dispose(),()=>hotkeysFeature.dispose(),()=>editRenderFeature.dispose(),()=>editPixelsFeature.dispose(),()=>editViewportFeature.dispose(),()=>bandingFeature.dispose(),()=>rollNegativeFeature.dispose(),()=>precalibrationFeature.dispose(),()=>precalibrationClientRenderer.dispose(),()=>frameLists.dispose(),()=>workspaceState.dispose(),()=>thumbnailPipeline.dispose(),()=>objectUrls.clear()],
  notify:(type,detail)=>{if(type==='following'){followSession=detail.active;if(followSession&&lastServerActiveId&&lastServerActiveId!==activeCapture()&&!editSelectionSnapshot().active){const item=libraryItems.find(entry=>entry.id===lastServerActiveId);if(item)void selectLibraryItem(item,false,{follow:true})}}else if(type==='activate'){renderFrameLists();thumbnailPipeline.checkVisibility();updateExportSummary()}else if(type==='error')$('connection').textContent=detail.error.message},
}).bind();
function applyOpticalDustMlLabel(label){
  const text=typeof label==='string'?label.trim():'';
  if(!text)return;
  for(const id of ['opticalDustModel','dustModeModel']){
    const opt=$(id)?.querySelector?.('option[value="ml"]');
    if(opt)opt.textContent=text;
  }
  const control=$('opticalDustModelControl');
  if(control)control.title=`Choose ${text} optical dust detector (default) or heuristic detector.`;
  dustModeFeature?.setMlLabel?.(text);
}
applicationStartup=new ApplicationStartupController({
  elements:{cms:$('cms'),connection:$('connection'),scanFolder:$('scanFolder'),exportFolder:$('exportFolder'),scannerStatus:$('scannerStatus')},
  sharedControls:sharedScannerIds.map(id=>$(id)).filter(Boolean),
  features:{session:sessionFeature,scan:scanFeature,project:projectFeature,export:exportFeature,color:editColorFeature,edit:editWorkspace,geometry:editGeometryFeature,preferences:{apply:value=>{hotkeysFeature.apply(value);return preferencesFeature.apply(value)}},precalibration:precalibrationFeature,frames:frameLists,shell:shellFeature},
  state:{workspace:workspaceState,savedEdits:savedEditState,readEditState:()=>state,readCropGeometry:currentCropGeometry,readExportFormats:()=>exportFormats,readPreferences:()=>preferences,readDustDrivers:()=>dustDrivers,readLibrary:()=>libraryItems,write:writeApplicationRuntime,applyOpenFolder},
  services:{requestStatus:async()=>{const status=await api('/api/status');noteActiveSerial(status?.active_serial);if(status?.active_capture_id)lastServerActiveId=status.active_capture_id;if(status?.optical_dust_ml_label)applyOpticalDustMlLabel(status.optical_dust_ml_label);return status},sourceQuarterTurns:frameQuarterTurns,scheduleSharedState,publish:publishAppSections,clearEditor:clearEditorState,settle:settled,reportStart:detail=>debugEvent('client.start',detail),recordPerformance},
  client:{build:clientBuild,userAgent:navigator.userAgent,location:location.href},
});
applicationStartup.start().then(()=>precalibrationClientRenderer.benchmarkEnvironment(location.origin)).catch(()=>{});
