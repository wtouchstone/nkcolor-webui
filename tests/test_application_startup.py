"""Real-browser checks for application startup and initial status hydration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "application-startup.js"


@pytest.fixture(scope="module")
def browser():
    with running_browser(wait_for_app=False) as page:
        page.call("Page.navigate", {"url": "about:blank"})
        page.wait_for("document.readyState === 'complete'")
        page.evaluate(f"(0, eval)({json.dumps(MODULE.read_text())})")
        page.evaluate(
            """
            globalThis.startupDeferred=()=>{
              let resolve,reject;
              const promise=new Promise((yes,no)=>{resolve=yes;reject=no});
              return{promise,resolve,reject};
            };
            globalThis.startupStatus=()=>({
              editor:true,
              active_capture_id:'capture-a',
              library:[{id:'capture-a',name:'Frame A'}],
              nikon_available:true,
              cms_supported:true,
              direct_scanner:true,
              devices:[{location:'usb:1',name:'LS-50 ED'}],
              project_path:'/roll',
              nkscan_version:'nkscan test',
              export_formats:{tiff:true,png:false,jxl:true},
              dust_drivers:{off:{available:true},nkscan:{available:true}},
              job:{state:'idle',items:[],log:[]},
            });
            globalThis.makeStartup=(overrides={})=>{
              const events=[];
              const controls=[document.createElement('input'),document.createElement('select')];
              const elements={
                cms:document.createElement('input'),connection:document.createElement('span'),
                scanFolder:document.createElement('input'),exportFolder:document.createElement('input'),
                scannerStatus:document.createElement('span'),
              };
              elements.cms.type='checkbox';
              const runtime={
                editState:{cms:true,geometry:{rotation:0}},cropGeometry:{real_crop:[0,0,1,1]},
                exportFormats:{tiff:true,png:true,jxl:false},preferences:{memoryLimitMb:1024},
                dustDrivers:{off:{available:true},nkscan:{available:true}},
              };
              const deferred=overrides.deferred||{};
              const features={
                session:{
                  hydrate:()=>{events.push('session.hydrate');return deferred.hydrate?.promise||true},
                  startPolling:()=>{events.push('session.startPolling');return true},
                  stopPolling:()=>{events.push('session.stopPolling');return true},
                },
                scan:{
                  setDirectScanner:value=>events.push(['scan.direct',value]),
                  populateDevices:value=>events.push(['scan.devices',value]),
                  syncJob:value=>events.push(['scan.job',value]),
                  loadCapabilities:()=>{events.push('scan.capabilities');return deferred.capabilities?.promise||true},
                  loadPresets:()=>{events.push('scan.presets');return deferred.scanPresets?.promise||true},
                  startMediaPolling:()=>{events.push('scan.startMediaPolling');return true},
                  stopMediaPolling:()=>{events.push('scan.stopMediaPolling');return true},
                },
                project:{setProject:(path,library)=>events.push(['project.set',path,library])},
                export:{setFormats:value=>events.push(['export.formats',value])},
                color:{
                  setCmsAvailability:value=>events.push(['color.cms',value]),
                  syncExactStatus:()=>events.push('color.exact'),
                  sync:()=>events.push('color.sync'),
                },
                edit:{
                  selectionVersion:7,
                  update:(value,options)=>events.push(['edit.update',value,options]),
                  syncControls:()=>events.push('edit.syncControls'),
                },
                geometry:{select:value=>events.push(['geometry.select',value])},
                preferences:{apply:value=>events.push(['preferences.apply',value])},
                precalibration:{
                  drawDensity:()=>events.push('precalibration.drawDensity'),
                  loadPresets:()=>{events.push('precalibration.presets');return deferred.precalPresets?.promise||true},
                  loadHistogram:(id,version)=>{events.push(['precalibration.histogram',id,version]);return deferred.histogram?.promise||true},
                },
                frames:{render:()=>events.push('frames.render')},
                shell:{refreshDebugLog:()=>{events.push('shell.debug');return deferred.debug?.promise||true}},
              };
              const savedEdits={activeKey:'capture:capture-a',activate:(item,cms,turns)=>{events.push(['saved.activate',item,cms,turns]);return Boolean(overrides.switched)}};
              const workspace={setScannerJob:job=>events.push(['workspace.job',job])};
              let clock=20;
              const services={
                requestStatus:()=>{events.push('status.request');if(overrides.statusError)return Promise.reject(new Error(overrides.statusError));return deferred.status?.promise||startupStatus()},
                sourceQuarterTurns:item=>{events.push(['source.turns',item]);return 3},
                scheduleSharedState:()=>events.push('state.schedule'),
                publish:job=>events.push(['publish',job]),
                clearEditor:()=>events.push('editor.clear'),
                settle:()=>{events.push('editor.settle');return deferred.settle?.promise||true},
                reportStart:value=>events.push(['client.start',value]),
                recordPerformance:(name,value)=>events.push(['performance',name,value]),
                now:()=>clock++,
              };
              const state={
                workspace,savedEdits,
                readEditState:()=>runtime.editState,
                readCropGeometry:()=>runtime.cropGeometry,
                readExportFormats:()=>runtime.exportFormats,
                readPreferences:()=>runtime.preferences,
                readDustDrivers:()=>runtime.dustDrivers,
                readLibrary:()=>runtime.libraryItems,
                write:patch=>{events.push(['runtime.write',Object.keys(patch)]);Object.assign(runtime,patch)},
                applyOpenFolder:(path,generation)=>{events.push(['open-folder',path,generation]);
                  runtime.currentProjectPath=path;features.project.setProject(path,runtime.libraryItems||[])},
              };
              const controller=new NkcolorApplicationStartup.ApplicationStartupController({
                elements,sharedControls:controls,features,state,services,
                client:{build:'build-1',userAgent:'Browser Test',location:'http://test/'},
              });
              return{controller,events,controls,elements,features,state,runtime,deferred,savedEdits,workspace};
            };
            """
        )
        yield page


def test_start_waits_for_session_before_status_and_starts_polling_last(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const hydrate=startupDeferred(),status=startupDeferred();
          const made=makeStartup({deferred:{hydrate,status}});
          const first=made.controller.start(),second=made.controller.start();
          made.controls[0].dispatchEvent(new Event('input'));
          const before=made.events.slice();
          hydrate.resolve(true);await Promise.resolve();await Promise.resolve();
          const during=made.events.slice();
          status.resolve({...startupStatus(),editor:false,direct_scanner:false,devices:[]});
          await first;
          const answer={same:first===second,before,during,after:made.events.slice()};
          made.controller.dispose();return answer;
        })()
        """
    )

    assert result["same"] is True
    assert result["before"] == [
        ["preferences.apply", {"memoryLimitMb": 1024}],
        "precalibration.drawDensity",
        "color.sync",
        ["client.start", {"build": "build-1", "user_agent": "Browser Test", "location": "http://test/"}],
        "shell.debug",
        "session.hydrate",
        "state.schedule",
    ]
    assert "status.request" in result["during"]
    assert result["during"].index("session.hydrate") < result["during"].index("status.request")
    assert result["after"][-2:] == ["session.startPolling", "scan.startMediaPolling"]


def test_editor_status_maps_state_and_preserves_reference_identity(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeStartup(),status=startupStatus();
          const returned=await made.controller.applyStatus(status);
          const active=status.library[0];
          const editCall=made.events.find(item=>Array.isArray(item)&&item[0]==='edit.update');
          const projectCall=made.events.find(item=>Array.isArray(item)&&item[0]==='project.set');
          const geometryCall=made.events.find(item=>Array.isArray(item)&&item[0]==='geometry.select');
          const answer={sameStatus:returned===status,sameRuntimeLibrary:made.runtime.libraryItems===status.library,
            sameEditLibrary:editCall[1].libraryItems===status.library,
            sameProjectLibrary:projectCall[2]===status.library,
            sameActive:made.events.find(item=>Array.isArray(item)&&item[0]==='saved.activate')[1]===active,
            runtime:{editorAvailable:made.runtime.editorAvailable,activeCaptureId:made.runtime.activeCaptureId,
              exactNikonAvailable:made.runtime.exactNikonAvailable,directScanner:made.runtime.directScanner,
              scannerConnected:made.runtime.scannerConnected,currentProjectPath:made.runtime.currentProjectPath,
              sourceQuarterTurns:made.runtime.sourceQuarterTurns,exportFormats:made.runtime.exportFormats,
              dustDrivers:made.runtime.dustDrivers},
            geometry:geometryCall[1],elements:{cms:made.elements.cms.checked,
              connection:made.elements.connection.textContent,scan:made.elements.scanFolder.value,
              export:made.elements.exportFolder.value,scanner:made.elements.scannerStatus.textContent},
            eventNames:made.events.map(item=>Array.isArray(item)?item[0]:item)};
          made.controller.dispose();return answer;
        })()
        """
    )

    assert result["sameStatus"] is True
    assert result["sameRuntimeLibrary"] is True
    assert result["sameEditLibrary"] is True
    assert result["sameProjectLibrary"] is True
    assert result["sameActive"] is True
    assert result["runtime"] == {
        "editorAvailable": True,
        "activeCaptureId": "capture-a",
        "exactNikonAvailable": True,
        "directScanner": True,
        "scannerConnected": True,
        "currentProjectPath": "/roll",
        "sourceQuarterTurns": 3,
        "exportFormats": {"tiff": True, "png": False, "jxl": True},
        "dustDrivers": {"off": {"available": True}, "nkscan": {"available": True}},
    }
    assert result["geometry"] == {
        "key": "capture:capture-a",
        "geometry": {"rotation": 0},
        "sourceQuarterTurns": 3,
        "cropGeometry": {"real_crop": [0, 0, 1, 1]},
    }
    assert result["elements"] == {
        "cms": True,
        "connection": "nkscan test",
        "scan": "/roll",
        "export": "/roll/exports",
        "scanner": "Scanner preview is ready.",
    }
    assert result["eventNames"] == [
        "runtime.write", "source.turns", "saved.activate", "runtime.write",
        "geometry.select", "edit.update", "runtime.write", "scan.direct",
        "runtime.write", "export.formats", "color.cms", "open-folder",
        "project.set", "runtime.write", "scan.devices", "workspace.job",
        "scan.job", "color.exact", "scan.capabilities", "precalibration.presets",
        "scan.presets", "publish", "precalibration.histogram", "editor.settle",
    ]


def test_presets_and_histogram_are_awaited_but_capabilities_and_settle_are_not(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const capabilities=startupDeferred(),precalPresets=startupDeferred(),
            scanPresets=startupDeferred(),histogram=startupDeferred(),settle=startupDeferred();
          const made=makeStartup({deferred:{capabilities,precalPresets,scanPresets,histogram,settle}});
          let finished=false;const operation=made.controller.applyStatus(startupStatus()).then(()=>{finished=true});
          await Promise.resolve();const atPresets={finished,events:made.events.map(item=>Array.isArray(item)?item[0]:item)};
          precalPresets.resolve(true);await Promise.resolve();const onePreset=finished;
          scanPresets.resolve(true);await Promise.resolve();await Promise.resolve();
          const atHistogram={finished,events:made.events.map(item=>Array.isArray(item)?item[0]:item)};
          histogram.resolve(true);await operation;
          const answer={atPresets,onePreset,atHistogram,finished,capabilityPending:true,
            settleStarted:made.events.includes('editor.settle')};
          made.controller.dispose();capabilities.resolve(true);settle.resolve(true);return answer;
        })()
        """
    )

    assert result["atPresets"]["finished"] is False
    assert "scan.capabilities" in result["atPresets"]["events"]
    assert result["onePreset"] is False
    assert result["atHistogram"]["finished"] is False
    assert "precalibration.histogram" in result["atHistogram"]["events"]
    assert result["finished"] is True
    assert result["settleStarted"] is True


def test_no_editor_clears_editor_and_renders_frames_without_histogram(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeStartup();
          await made.controller.applyStatus({...startupStatus(),editor:false,active_capture_id:null,
            nikon_available:false,direct_scanner:false,devices:[]});
          const names=made.events.map(item=>Array.isArray(item)?item[0]:item);
          const answer={names,scanner:made.elements.scannerStatus.textContent};
          made.controller.dispose();return answer;
        })()
        """
    )

    assert result["names"][-2:] == ["editor.clear", "frames.render"]
    assert "precalibration.histogram" not in result["names"]
    assert "editor.settle" not in result["names"]
    assert "scan.capabilities" not in result["names"]
    assert result["scanner"] == "Install the nkscan Python package under Python 3.13 for live thumbnails."


def test_existing_folder_values_and_fallback_formats_survive_status(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeStartup();
          made.elements.scanFolder.value='/chosen-scan';made.elements.exportFolder.value='/chosen-export';
          const status=startupStatus();delete status.export_formats;delete status.dust_drivers;
          await made.controller.applyStatus(status);
          const answer={scan:made.elements.scanFolder.value,export:made.elements.exportFolder.value,
            formats:made.runtime.exportFormats,dustDrivers:made.runtime.dustDrivers};
          made.controller.dispose();return answer;
        })()
        """
    )

    assert result == {
        "scan": "/chosen-scan",
        "export": "/chosen-export",
        "formats": {"tiff": True, "png": True, "jxl": False},
        "dustDrivers": {"off": {"available": True}, "nkscan": {"available": True}},
    }


def test_status_failure_reports_time_and_start_continues_to_poll(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const made=makeStartup({statusError:'status unavailable'});
          const status=await made.controller.start();
          const answer={status,connection:made.elements.connection.textContent,
            events:made.events.map(item=>Array.isArray(item)?item[0]:item)};
          made.controller.dispose();return answer;
        })()
        """
    )

    assert result["status"] is None
    assert result["connection"] == "status unavailable"
    assert result["events"][-3:] == ["performance", "session.startPolling", "scan.startMediaPolling"]


def test_dispose_removes_listeners_stops_polling_and_rejects_late_start(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const hydrate=startupDeferred(),made=makeStartup({deferred:{hydrate}});
          const operation=made.controller.start();
          made.controller.dispose();made.controller.dispose();
          made.controls[0].dispatchEvent(new Event('change'));
          hydrate.resolve(true);const status=await operation;
          return{status,disposed:made.controller.disposed,
            events:made.events.map(item=>Array.isArray(item)?item[0]:item)};
        })()
        """
    )

    assert result["status"] is None
    assert result["disposed"] is True
    assert result["events"].count("session.stopPolling") == 1
    assert result["events"].count("scan.stopMediaPolling") == 1
    assert "state.schedule" not in result["events"]
    assert "status.request" not in result["events"]
    assert "session.startPolling" not in result["events"]
    assert "scan.startMediaPolling" not in result["events"]


def test_capability_failure_updates_scanner_status_without_failing_hydration(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const capabilities=startupDeferred(),made=makeStartup({deferred:{capabilities}});
          const status=await made.controller.applyStatus(startupStatus());
          capabilities.reject(new Error('capability failed'));
          await Promise.resolve();await Promise.resolve();
          const answer={same:status.active_capture_id==='capture-a',scanner:made.elements.scannerStatus.textContent};
          made.controller.dispose();return answer;
        })()
        """
    )

    assert result == {"same": True, "scanner": "capability failed"}


def test_module_has_no_locked_positioning_drawing_or_scan_request_names():
    source = MODULE.read_text()
    for forbidden in [
        "frameAdjustmentLimits",
        "clampFrameAdjustment",
        "adjustedFrameRect",
        "drawFramingThumbnail",
        "scannerFrameRequest",
        "scannerFrameTableItem",
    ]:
        assert forbidden not in source


def test_a_status_answer_older_than_the_page_library_keeps_the_library_and_editor(browser):
    """2026-10-28: the startup status answer came back after a preview.

    It held the library from before the preview. It replaced the library, so
    the frame lost its link to the preview and the preview's rotation.
    """
    result = browser.evaluate(
        """
        (async()=>{
          const status=startupDeferred();
          const made=makeStartup({deferred:{status}});
          made.runtime.libraryItems=[];
          const operation=made.controller.refreshStatus();
          const preview=[{id:'preview-1',preview:true}];
          made.runtime.libraryItems=preview;
          status.resolve({...startupStatus(),library:[],editor:false,active_capture_id:null});
          await operation;
          const names=made.events.map(item=>Array.isArray(item)?item[0]:item);
          const answer={same:made.runtime.libraryItems===preview,
            edit:names.includes('edit.update'),cleared:names.includes('editor.clear'),
            rendered:names.includes('frames.render'),open:names.includes('open-folder')};
          made.controller.dispose();return answer;
        })()
        """
    )

    assert result == {"same": True, "edit": False, "cleared": False, "rendered": True, "open": True}


def test_a_status_that_opens_another_frame_swaps_the_live_edits(browser):
    """User report 2026-10-30: the status set the open frame without its
    saved edits, so the next save wrote the old live edits over it."""
    result = browser.evaluate(
        """
        (async()=>{
          const same=makeStartup();
          await same.controller.applyStatus({...startupStatus(),cms_supported:false});
          const switched=makeStartup({switched:true});
          const status={...startupStatus(),library:[{id:'capture-a',name:'Frame A',frame_rotation:-1}]};
          await switched.controller.applyStatus(status);
          const names=made=>made.events.map(item=>Array.isArray(item)?item[0]:item);
          const answer={
            activate:switched.events.find(item=>Array.isArray(item)&&item[0]==='saved.activate').slice(1),
            sameActivate:same.events.find(item=>Array.isArray(item)&&item[0]==='saved.activate').slice(2),
            syncedSame:names(same).includes('edit.syncControls'),
            syncedAfterUpdate:names(switched).indexOf('edit.syncControls')>names(switched).indexOf('edit.update'),
          };
          same.controller.dispose();switched.controller.dispose();return answer;
        })()
        """
    )

    assert result == {
        "activate": [{"id": "capture-a", "name": "Frame A", "frame_rotation": -1}, True, 3],
        "sameActivate": [False, 0],
        "syncedSame": False,
        "syncedAfterUpdate": True,
    }


def test_a_status_requested_before_an_image_selection_does_not_change_the_open_image(browser):
    """User report 2026-10-30: edits landed on an image the user had left.

    A status answer that left the server before the page selected another
    image names the old image. It must not swap the live edits to it.
    """
    result = browser.evaluate(
        """
        (async()=>{
          const status=startupDeferred();
          const made=makeStartup({deferred:{status},switched:true});
          made.runtime.libraryItems=[];
          const operation=made.controller.refreshStatus();
          made.features.edit.selectionVersion=8;
          status.resolve(startupStatus());
          await operation;
          const names=made.events.map(item=>Array.isArray(item)?item[0]:item);
          const answer={activate:names.includes('saved.activate'),geometry:names.includes('geometry.select'),
            edit:names.includes('edit.update'),rendered:names.includes('frames.render')};
          made.controller.dispose();return answer;
        })()
        """
    )

    assert result == {"activate": False, "geometry": False, "edit": False, "rendered": True}
