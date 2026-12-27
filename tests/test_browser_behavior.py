"""Behavior checks that execute the shipped Web UI in real Chrome."""

from __future__ import annotations

import json

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        yield page


def test_scan_job_poll_preserves_user_quarter_turn(browser):
    result = browser.evaluate(
        """
        (() => {
          const item = {frame: 1, quarterTurns: 1, state: 'preview'};
          updatePreviewJob(item, {state: 'processing', quarter_turns: 3});
          const frames = [item];
          const resolved = resolveScanJobFrame(frames, {
            frame: 1, state: 'complete', quarter_turns: 3,
          });
          return {sameItem: resolved === item, quarterTurns: item.quarterTurns};
        })()
        """
    )
    assert result == {"sameItem": True, "quarterTurns": 1}


def test_thumbnail_update_preserves_both_edit_sidebars(browser):
    browser.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": 1280, "height": 900, "deviceScaleFactor": 1, "mobile": False},
    )
    try:
        result = browser.evaluate(
            """
        (() => {
          document.querySelector('.tab[data-tab="edit"]').click();
          libraryItems = Array.from({length: 18}, (_, index) => ({
            id: `item-${index}`,
            name: `Frame ${index + 1}`,
            process: 'ready',
            cache_ready: true,
            thumbnail_version: 1,
            nikon_available: true,
          }));
          workspaceState.setLibrary(libraryItems);
          editWorkspace.hydrate({available:true,activeId:'item-0',libraryItems},{render:false});
          renderFrameLists(true);
          const left = document.getElementById('editRail');
          const right = document.getElementById('editPanel');
          left.style.cssText += ';height:180px;overflow:auto';
          right.style.cssText += ';height:180px;overflow:auto';
          right.querySelector('[data-control-module="output"]').style.minHeight='600px';
          left.scrollTop = Math.min(240, left.scrollHeight - left.clientHeight);
          right.scrollTop = Math.min(180, right.scrollHeight - right.clientHeight);
          const before = {
            left,
            right,
            leftScroll: left.scrollTop,
            rightScroll: right.scrollTop,
            secondCard: document.querySelector('[data-list-key="capture:item-1"]'),
          };
          libraryItems[0].thumbnail_version = 2;
          renderFrameLists(true);
          return {
            sameLeft: before.left === document.getElementById('editRail'),
            sameRight: before.right === document.getElementById('editPanel'),
            sameUnaffectedCard: before.secondCard === document.querySelector('[data-list-key="capture:item-1"]'),
            leftScroll: left.scrollTop,
            rightScroll: right.scrollTop,
            expectedLeft: before.leftScroll,
            expectedRight: before.rightScroll,
          };
        })()
            """
        )
    finally:
        browser.call("Emulation.clearDeviceMetricsOverride")
    assert result == {
        "sameLeft": True,
        "sameRight": True,
        "sameUnaffectedCard": True,
        "leftScroll": result["expectedLeft"],
        "rightScroll": result["expectedRight"],
        "expectedLeft": result["expectedLeft"],
        "expectedRight": result["expectedRight"],
    }
    assert result["expectedLeft"] > 0
    assert result["expectedRight"] > 0


def test_project_poll_during_an_active_edit_does_not_touch_editor_state_or_sidebar(browser):
    result = browser.evaluate(
        """
        (async () => {
          document.querySelector('.tab[data-tab="edit"]').click();
          libraryItems = Array.from({length: 18}, (_, index) => ({
            id: `poll-item-${index}`,
            name: `Frame ${index + 1}`,
            process: 'ready',
            cache_ready: true,
            thumbnail_version: 1,
            nikon_available: true,
          }));
          editWorkspace.hydrate({available:true,activeId:'poll-item-0',libraryItems},{render:false});
          state.output.brightness = .37;
          renderFrameLists(true);
          publishAppSections({state: 'idle', items: [], log: []});
          const panel = document.getElementById('editPanel');
          panel.style.cssText += ';height:180px;overflow:auto';
          panel.querySelector('[data-control-module="output"]').style.minHeight='600px';
          const curve = document.getElementById('toneCurvePlot');
          const input = document.getElementById('brightness');
          panel.scrollTop = Math.min(180, panel.scrollHeight - panel.clientHeight);
          input.focus();
          const before = {
            panel,
            curve,
            scroll: panel.scrollTop,
            editorSnapshot: JSON.stringify(savedEditState.snapshot()),
            projectVersion: workspaceState.store.version('project'),
          };
          const changed = [];
          const stopProject = workspaceState.subscribeProject(() => changed.push('project'));
          const incoming = libraryItems.map(item => ({...item}));
          incoming[1].thumbnail_version = 2;
          await applySharedState({
            server_id: sessionFeature.serverId || 'browser-test',
            revision: sessionFeature.revision,
            author: 'another-client',
            state: null,
            project_path: '/tmp/polled-roll',
            active_capture_id: editWorkspace.activeId,
            library: incoming,
            job: {state: 'idle', kind: '', log: [], items: []},
          });
          stopProject();
          return {
            samePanel: panel === document.getElementById('editPanel'),
            sameCurve: curve === document.getElementById('toneCurvePlot'),
            scroll: panel.scrollTop,
            expectedScroll: before.scroll,
            focused: document.activeElement === input,
            brightness: state.output.brightness,
            changed,
            editorUnchanged: JSON.stringify(savedEditState.snapshot()) === before.editorSnapshot,
            projectVersionAdvanced: workspaceState.store.version('project') > before.projectVersion,
          };
        })()
        """
    )

    assert result == {
        "samePanel": True,
        "sameCurve": True,
        "scroll": result["expectedScroll"],
        "expectedScroll": result["expectedScroll"],
        "focused": True,
        "brightness": 0.37,
        "changed": ["project"],
        "editorUnchanged": True,
        "projectVersionAdvanced": True,
    }
    assert result["expectedScroll"] > 0


def test_curve_drag_keeps_pointer_control_and_sidebar_position(browser):
    setup = browser.evaluate(
        """
        (() => {
          document.querySelector('.tab[data-tab="edit"]').click();
          document.getElementById('colorSection').open = true;
          document.getElementById('toneCurveSection').open = true;
          const panel = document.getElementById('editPanel');
          const plot = document.getElementById('toneCurvePlot');
          plot.scrollIntoView({block: 'center'});
          const box = plot.getBoundingClientRect();
          return {x: box.left + box.width * .5, y: box.top + box.height * .5, scroll: panel.scrollTop};
        })()
        """
    )
    browser.call(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": setup["x"], "y": setup["y"], "button": "left", "buttons": 1, "clickCount": 1},
    )
    captured = browser.evaluate(
        "editColorFeature.toneEditor.drag !== null && editColorFeature.toneEditor.plot.hasPointerCapture(editColorFeature.toneEditor.drag.pointerId)"
    )
    browser.call(
        "Input.dispatchMouseEvent",
        {"type": "mouseMoved", "x": setup["x"] + 120, "y": setup["y"] - 60, "button": "left", "buttons": 1},
    )
    browser.call(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": setup["x"] + 120, "y": setup["y"] - 60, "button": "left", "buttons": 0, "clickCount": 1},
    )
    result = browser.evaluate(
        """
        ({
          captured: %s,
          dragEnded: editColorFeature.toneEditor.drag === null,
          points: state.output.curves.master.length,
          scroll: document.getElementById('editPanel').scrollTop,
        })
        """ % json.dumps(captured)
    )
    assert result["captured"] is True
    assert result["dragEnded"] is True
    assert result["points"] == 3
    assert result["scroll"] == setup["scroll"]


def test_stale_thumbnail_response_cannot_replace_current_image(browser):
    result = browser.evaluate(
        """
        (async () => {
          const image = document.createElement('img');
          image.id = 'stale-response-test';
          document.body.append(image);
          loadThumbnail(image, '/test/slow-red.png');
          loadThumbnail(image, '/test/blue.png');
          await new Promise((resolve, reject) => {
            const deadline = performance.now() + 3000;
            const check = () => image.complete && image.naturalWidth ? resolve() :
              performance.now() > deadline ? reject(new Error('image did not load')) : setTimeout(check, 10);
            check();
          });
          await new Promise(resolve => setTimeout(resolve, 350));
          const canvas = document.createElement('canvas');
          canvas.width = canvas.height = 1;
          const context = canvas.getContext('2d');
          context.drawImage(image, 0, 0, 1, 1);
          const pixel = Array.from(context.getImageData(0, 0, 1, 1).data);
          const selected = image.dataset.thumbnailUrl;
          image.remove();
          return {pixel, selected};
        })()
        """
    )
    assert result["selected"] == "/test/blue.png"
    assert result["pixel"][2] > result["pixel"][0]
    assert result["pixel"][3] == 255


def test_client_precalibration_toggle_and_worker_run_in_browser(browser):
    result = browser.evaluate(
        """
        (async () => {
              const toggle = document.getElementById('clientPrecalibration');
              toggle.checked = false;
              toggle.dispatchEvent(new Event('change', {bubbles: true}));
              toggle.checked = true;
          toggle.dispatchEvent(new Event('change', {bubbles: true}));
          const source = new Uint16Array([0, 257, 1024, 16384, 32768, 65535]);
          const nativeMax = 16383;
          const one = new Uint16Array(nativeMax + 1);
          for (let index = 0; index <= nativeMax; index++) one[index] = Math.round(index * 65535 / nativeMax);
          const tables = new Uint16Array(one.length * 3);
          tables.set(one, 0); tables.set(one, one.length); tables.set(one, one.length * 2);
          const worker = new Worker('/static/precal-worker.js');
          const answer = await new Promise((resolve, reject) => {
            worker.onmessage = event => resolve(event.data);
            worker.onerror = event => reject(new Error(event.message));
            worker.postMessage({
              job: 88,
              sourceBuffer: source.buffer,
              tableBuffer: tables.buffer,
              width: 2,
              height: 1,
              nativeBits: 14,
              capturedExposures: [1, 1, 1],
              selectedExposures: [1, 1, 1],
              finalReference: [0, 0, 0],
              densityBounds: [[0, 1], [0, 1], [0, 1]],
              curves: {red: [[0, 0], [1, 1]], green: [[0, 0], [1, 1]], blue: [[0, 0], [1, 1]]},
              matrix: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            }, [source.buffer, tables.buffer]);
          });
          worker.terminate();
          return {
            enabled: precalibrationFeature.clientEnabled,
            saved: localStorage.getItem('nkcolor-client-precalibration'),
            job: answer.job,
            rgba: Array.from(new Uint8ClampedArray(answer.rgba)),
          };
        })()
        """
    )
    assert result["enabled"] is True
    assert result["saved"] == "1"
    assert result["job"] == 88
    assert result["rgba"] == [0, 1, 4, 255, 64, 127, 255, 255]


def test_browser_selects_exact_faster_cml4_implementation(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const results=[];
          for(const [name,bits] of [['ls5000',14],['ls8000',16]]){
            const [assetsResponse,wasmResponse]=await Promise.all([
              fetch(`/test/cml4-${name}.bin`),fetch('/static/nkcolor-native.wasm'),
            ]);
            const [assetsBuffer,wasmBuffer]=await Promise.all([
              assetsResponse.arrayBuffer(),wasmResponse.arrayBuffer(),
            ]);
            const worker=new Worker('/static/precal-worker.js');
            results.push(await new Promise((resolve,reject)=>{
              worker.onmessage=event=>event.data.error?reject(new Error(event.data.error)):resolve(event.data);
              worker.onerror=event=>reject(new Error(event.message));
              worker.postMessage({job:89,action:'load-cml4-assets',profile:name,nativeBits:bits,
                lengths:[16386,262148,131074,393216,262144,393216,393216,262144,393216],
                assetsBuffer,wasmBuffer},[assetsBuffer,wasmBuffer]);
            }));
            worker.terminate();
          }
          return results;
        })()
        """
    )

    assert [item["profile"] for item in result] == ["ls5000", "ls8000"]
    assert all(item["exact"] for item in result)
    assert all(item["implementation"] == "wasm" for item in result)
    assert all(item["wasmMs"] < item["jsMs"] for item in result)


def test_browser_startup_benchmark_selects_an_exact_available_backend(browser):
    result = browser.evaluate(
        """
        (async()=>{
          const value=await precalibrationClientRenderer.benchmarkEnvironment('browser-test');
          return {backend:value.backend,workers:value.workerCount,
            single:Number.isFinite(value.singleMs),parallel:Number.isFinite(value.parallelMs),
            shader:value.computeShader==='unavailable'||value.computeShader?.exact===true,
            status:document.getElementById('clientProcessingStatus').textContent};
        })()
        """
    )

    assert result["backend"] in ("cpu", "gpu")
    assert result["workers"] >= 1
    assert result["single"] is True
    assert result["parallel"] is True
    assert result["shader"] is True
    assert "selected" in result["status"]


def test_shipped_page_uses_the_client_precalibration_renderer(browser):
    result = browser.evaluate(
        """
        (() => ({
          renderer: precalibrationClientRenderer instanceof NkcolorPrecalibrationClient.PrecalibrationClientRenderer,
          cache: precalibrationClientRenderer.sourceCacheSize,
          workerCount: precalibrationClientRenderer._workerCount,
        }))()
        """
    )

    assert result["renderer"] is True
    assert result["cache"] == 0
    assert 2 <= result["workerCount"] <= 6


def test_shipped_page_gives_analysis_rectangle_to_precalibration_feature(browser):
    result = browser.evaluate(
        """
        (() => ({
          feature: precalibrationFeature instanceof NkcolorPrecalibrationFeature.PrecalibrationFeature,
          tool: precalibrationFeature._analysisTool instanceof NkcolorRectangleTool.RectangleTool,
          overlay: precalibrationFeature._analysisElements.overlay === document.getElementById('analysisOverlay'),
          reset: document.getElementById('resetAnalysisRectangle').onclick !== null,
        }))()
        """
    )

    assert result == {"feature": True, "tool": True, "overlay": True, "reset": True}


def test_shipped_page_gives_density_curve_to_precalibration_feature(browser):
    result = browser.evaluate(
        """
        (() => ({
          curve: precalibrationFeature._densityCurveTool instanceof NkcolorCurveEditor.CurveEditor,
          histogram: precalibrationFeature._densityHistogramView instanceof NkcolorHistogramView.HistogramView,
          plot: precalibrationFeature._densityElements.plot === document.getElementById('curvePlot'),
          add: document.getElementById('addPoint').onclick !== null,
          undo: document.getElementById('densityUndo').onclick !== null,
          popout: document.getElementById('densityPopout').onclick !== null,
        }))()
        """
    )

    assert result == {
        "curve": True,
        "histogram": True,
        "plot": True,
        "add": True,
        "undo": True,
        "popout": True,
    }


def test_shipped_page_gives_matrix_and_presets_to_precalibration_feature(browser):
    result = browser.evaluate(
        """
        (() => ({
          rows: document.getElementById('matrixControls').children.length,
          first: document.getElementById('matrix00').value,
          crosstalkMin: document.getElementById('matrix01').min,
          crosstalkMax: document.getElementById('matrix01').max,
          preset: document.getElementById('preset').onchange !== null,
          legacyCurveSaverRemoved: [
            document.getElementById('presetStock'),
            document.getElementById('presetDevelopment'),
            document.getElementById('savePreset'),
          ].every(value => value === null),
          preferencesPresetSaver: document.getElementById('preferenceSavePreset') !== null,
          owned: precalibrationFeature._matrixHost === document.getElementById('matrixControls'),
        }))()
        """
    )

    assert result == {
        "rows": 9,
        "first": "1",
        "crosstalkMin": "-0.5",
        "crosstalkMax": "0.5",
        "preset": True,
        "legacyCurveSaverRemoved": True,
        "preferencesPresetSaver": False,
        "owned": True,
    }


def test_precalibration_feature_owns_its_object_url_store(browser):
    result = browser.evaluate(
        """
        (() => ({
          owned: precalibrationFeature._objectUrls instanceof ObjectUrlStore,
          size: precalibrationFeature._objectUrls.size,
          appCreateHelper: typeof globalThis.createAnalysisUrl,
          appReleaseHelper: typeof globalThis.revokeAnalysisUrl,
        }))()
        """
    )

    assert result == {
        "owned": True,
        "size": 0,
        "appCreateHelper": "undefined",
        "appReleaseHelper": "undefined",
    }


def test_app_reuses_shared_frame_cards_across_all_three_workspaces(browser):
    result = browser.evaluate(
        """
        (() => {
          libraryItems = [{
            id: 'shared-card-capture', name: 'Ready frame', process: 'ready',
            cache_ready: true, thumbnail_version: 1, nikon_available: true,
          }];
          scanFrames = [{
            index: 0, frame: 1, rect: [0, 0, 100, 100], autoOffset: 0,
            offset: 0, quarterTurns: 1, queued: true, hasThumbnail: false,
            state: 'queued', version: 1,
          }];
          activeCaptureId = 'shared-card-capture';
          // Scan frames show only while a scanner is connected (2026-11-18)
          scannerConnected = true;
          // Pre-calibration is an experimental preference, off by default
          workspaceState.setPreferences({...workspaceState.getPreferences(),experimental:{precalibration:true}});applyPrecalibrationPreference();
          document.querySelector('.tab[data-tab="edit"]').click();
          renderFrameLists(true);
          const edit = frameLibraryFeature.card('capture:shared-card-capture');
          const pending = frameLibraryFeature.card('frame:0');
          const scan = scanFrameListFeature.card('frame:0');
          const scanElement = scan.element;
          document.querySelector('.tab[data-tab="scan"]').click();
          const offset = scanElement.querySelector('[data-frame-control="offset"]');
          offset.focus();
          offset.value = '13';
          renderFrameLists(true);
          const retainedValue = offset.value;
          offset.blur();
          document.querySelector('.tab[data-tab="precalibration"]').click();
          renderPreCalibrationFrames();
          const precal = precalibrationFeature.card('capture:shared-card-capture');
          const answer = {
            constructors: [edit, pending, scan, precal].map(item => item instanceof FrameCard),
            sameScanElement: scanElement === scanFrameListFeature.card('frame:0').element,
            retainedValue,
            pendingSelectorHidden: pending.element.querySelector('[data-frame-action="toggle-selection"]').hidden,
            modes: [edit.element.dataset.frameMode, scan.element.dataset.frameMode, precal.element.dataset.frameMode],
          };
          return answer;
        })()
        """
    )

    assert result == {
        "constructors": [True, True, True, True],
        "sameScanElement": True,
        "retainedValue": "13",
        "pendingSelectorHidden": True,
        "modes": ["edit", "scan", "precal"],
    }


def test_shipped_page_gives_crop_controls_to_the_geometry_feature(browser):
    result = browser.evaluate(
        """
        (() => {
          const panel = document.getElementById('editPanel');
          const section = document.getElementById('geometrySection');
          const rotation = document.getElementById('rotationDown');
          const overlay = document.getElementById('levelOverlay');
          panel.scrollTop = Math.min(120, panel.scrollHeight - panel.clientHeight);
          const before = panel.scrollTop;
          editGeometryFeature.sync();
          return {
            feature: editGeometryFeature instanceof NkcolorEditGeometryFeature.EditGeometryFeature,
            pixels: editPixelsFeature instanceof NkcolorEditPixelsFeature.EditPixelsFeature,
            bound: editGeometryFeature._bound,
            cropTool: editGeometryFeature._cropTool instanceof NkcolorRectangleTool.RectangleTool,
            directRotationHandler: rotation.onclick,
            directSectionHandler: section.ontoggle,
            sameOverlay: editGeometryFeature.elements.overlay === overlay,
            scroll: panel.scrollTop,
            expectedScroll: before,
          };
        })()
        """
    )

    assert result == {
        "feature": True,
        "pixels": True,
        "bound": True,
        "cropTool": True,
        "directRotationHandler": None,
        "directSectionHandler": None,
        "sameOverlay": True,
        "scroll": result["expectedScroll"],
        "expectedScroll": result["expectedScroll"],
    }


def test_shipped_page_gives_viewport_controls_to_the_viewport_feature(browser):
    result = browser.evaluate(
        """
        (() => ({
          feature: editViewportFeature instanceof NkcolorEditViewportFeature.EditViewportFeature,
          viewer: editViewportFeature.elements.viewer === document.getElementById('viewer'),
          zoomIn: document.getElementById('zoomIn').onclick === null,
          background: document.querySelector('[data-background]').onclick === null,
          original: document.getElementById('showOriginal').onpointerdown === null,
          viewport: editPreviewFeature.viewport === editViewportFeature,
        }))()
        """
    )

    assert result == {
        "feature": True,
        "viewer": True,
        "zoomIn": True,
        "background": True,
        "original": True,
        "viewport": True,
    }



def test_pre_calibration_tab_is_hidden_until_the_experimental_preference_is_on(browser):
    """User direction, 2026-11-09: pre-calibration sits under the experimental
    preferences and is off by default; off, its tab and controls are hidden."""
    result = browser.evaluate(
        """
        (async () => {
          const set = on => {
            workspaceState.setPreferences({...workspaceState.getPreferences(), experimental: {precalibration: on}});
            applyPrecalibrationPreference();
          };
          const tab = document.querySelector('.tab[data-tab="precalibration"]');
          set(false);
          const off = {
            tab: tab.classList.contains('hidden'),
            panel: document.getElementById('preCalibrationPanel').classList.contains('hidden'),
            controls: document.getElementById('preCalibration').classList.contains('hidden'),
            curves: precalibrationSettings().curves.red,
            bounds: precalibrationFeature.densityBounds,
          };
          await shellFeature.activate('precalibration');
          const landed = shellFeature.activeTab;
          set(true);
          const shown = !tab.classList.contains('hidden');
          set(false);
          return {off, landed, shown};
        })()
        """
    )

    assert result["off"] == {"tab": True, "panel": True, "controls": True,
                             "curves": [[0, 0], [1, 1]], "bounds": None}
    assert result["landed"] == "edit"
    assert result["shown"] is True
