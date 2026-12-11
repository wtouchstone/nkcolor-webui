"""Real-browser behavior checks for the Scan feature controller."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


SCAN_FEATURE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "features"
    / "scan.js"
)
API_MODELS = SCAN_FEATURE.parents[1] / "api-models.js"

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    source = API_MODELS.read_text() + "\n" + SCAN_FEATURE.read_text()
    with running_browser() as page:
        page.evaluate(f"(0, eval)({json.dumps(source)})")
        page.evaluate(
            """
            (() => {
              globalThis.makeScanFeatureControls = () => {
                const input = (type, value = '') => {
                  const element = document.createElement('input');
                  element.type = type;
                  if (type === 'range') {
                    element.min = '0';
                    element.max = '1000';
                  }
                  if (type === 'checkbox') element.checked = Boolean(value);
                  else element.value = String(value);
                  return element;
                };
                const select = (values, value) => {
                  const element = document.createElement('select');
                  for (const item of values) {
                    const option = document.createElement('option');
                    option.value = item;
                    option.textContent = item;
                    element.append(option);
                  }
                  element.value = value;
                  return element;
                };
                return {
                  device: select(['usb:one'], 'usb:one'),
                  scanFolder: input('text', '/roll'),
                  namePrefix: input('text', 'Scan ('),
                  startingIndex: input('number', '1'),
                  nameDigits: input('number', '3'),
                  nameSuffix: input('text', ')'),
                  nameExample: document.createElement('p'),
                  film: select(['negative', 'mono'], 'negative'),
                  format: input('text', ''),
                  dpi: input('number', '4000'),
                  previewDpi: input('number', '500'),
                  overscan: input('number', '0'),
                  fullWidth: (() => {
                    const label = document.createElement('label');
                    const box = input('checkbox', false);
                    label.append(box);
                    return box;
                  })(),
                  samples: select(['1', '2', '4', '8', '16'], '1'),
                  superfine: input('checkbox', false),
                  irDustRemoval: select(['during_scan', 'after_scan', 'none'], 'during_scan'),
                  dustSettings: document.createElement('div'),
                  dustQuality: select(['normal', 'fine'], 'normal'),
                  whiteBalance: select(['default', 'unlocked', 'locked'], 'default'),
                  lockAe: input('checkbox', false),
                  meter: input('checkbox', true),
                  nikonMeter: input('checkbox', true),
                  focusMode: select(['default', 'point', 'position'], 'default'),
                  focusPointControls: document.createElement('div'),
                  focusPositionControl: document.createElement('label'),
                  focusModeHelp: document.createElement('p'),
                  focusX: input('number', '0.5'),
                  focusY: input('number', '0.5'),
                  focusPosition: input('number', '0'),
                  forceAutofocus: input('checkbox', true),
                  exposureR: input('number', '101'),
                  exposureG: input('number', '202'),
                  exposureB: input('number', '303'),
                  exposureRSlider: input('range', '500'),
                  exposureGSlider: input('range', '500'),
                  exposureBSlider: input('range', '500'),
                  scanPreset: select([], ''),
                  saveScanPreset: document.createElement('button'),
                  lockPipeline: input('checkbox', true),
                  saveThumbnail: input('checkbox', false),
                  ejectAfterScan: input('checkbox', false),
                  thumbnailButton: document.createElement('button'),
                  scanButton: document.createElement('button'),
                  cancelButton: document.createElement('button'),
                  ejectButton: document.createElement('button'),
                  scannerStatus: document.createElement('p'),
                  scanWorkspaceStatus: document.createElement('p'),
                  scanLog: document.createElement('pre'),
                };
              };
            })()
            """
        )
        yield page


def test_settings_use_only_injected_frame_request_builders(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const frames = [
            {frame: 2, queued: true, opaque: 'two'},
            {frame: 5, queued: false, opaque: 'five'},
          ];
          const requested = [], tabled = [];
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {
              list: () => frames,
              requestItem: item => { requested.push(item.opaque); return {frame: item.frame, token: item.opaque}; },
              tableItem: item => { tabled.push(item.opaque); return {
                frame: item.frame, table: item.opaque, rect: [item.frame, 0, item.frame + 1, 1],
              }; },
            },
            getCms: () => true,
          });
          const queued = controller.settings();
          const explicit = controller.settings([frames[1]]);
          controls.exposureB.value = '';
          const automaticExposure = controller.settings([frames[0]]);
          return {
            queued: {
              device: queued.device,
              folder: queued.scan_folder,
              film: queued.film,
              frameItems: queued.frame_items,
              tableItems: queued.frame_table_items,
              dpi: queued.dpi,
              previewDpi: queued.preview_dpi,
              overscan: queued.overscan,
              samples: queued.samples,
              focus: queued.focus,
              exposures: queued.exposures,
              nikonPipeline: queued.nikon_pipeline,
              noEject: queued.no_eject,
              cms: queued.cms,
              snapshotDevice: queued.ui_scanner.device,
              snapshotIrDustRemoval: queued.ui_scanner.irDustRemoval,
            },
            explicitFrames: explicit.frame_items,
            automaticExposure: automaticExposure.exposures,
            requested,
            tabled,
          };
        })()
        """
    )

    assert result == {
        "queued": {
            "device": "usb:one",
            "folder": "/roll",
            "film": "negative",
            "frameItems": [{"frame": 2, "token": "two"}],
            "tableItems": [
                {"frame": 2, "table": "two", "rect": [2, 0, 3, 1]},
                {"frame": 5, "table": "five", "rect": [5, 0, 6, 1]},
            ],
            "dpi": 4000,
            "previewDpi": 500,
            "overscan": 0,
            "samples": 1,
            "focus": [0.5, 0.5],
            "exposures": [101, 202, 303],
            "nikonPipeline": True,
            "noEject": True,
            "cms": True,
            "snapshotDevice": "usb:one",
            "snapshotIrDustRemoval": "during_scan",
        },
        "explicitFrames": [{"frame": 5, "token": "five"}],
        "automaticExposure": None,
        "requested": ["two", "five", "two"],
        "tabled": ["two", "five", "two", "five", "two", "five"],
    }


def test_scan_naming_is_sent_and_collision_can_be_confirmed(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const frames = [{frame: 1, scanIndex: 11, queued: true}];
          let calls = 0;
          let overwrite = null;
          const controller = new ScanFeature({
            controls,
            request: async (_path, payload) => {
              calls += 1;
              overwrite = payload.overwrite_existing;
              if (calls === 1) {
                const error = new Error('collision');
                error.status = 409;
                error.payload = {collisions: ['Scan (011).tiff']};
                throw error;
              }
              return {state: 'queued', items: []};
            },
            confirmOverwrite: () => true,
            frames: {
              list: () => frames,
              requestItem: item => ({frame: item.frame, scan_index: item.scanIndex}),
              tableItem: item => ({frame: item.frame, rect: [0, 0, 1, 1]}),
            },
            getCms: () => false,
          });
          const settings = controller.settings();
          const job = await controller.scan();
          return {
            names: [settings.name_prefix, settings.name_digits, settings.name_suffix, settings.starting_index],
            frame: settings.frame_items[0],
            calls,
            overwrite,
            job: job.state,
          };
        })()
        """
    )
    assert result == {
        "names": ["Scan (", 3, ")", 1],
        "frame": {"frame": 1, "scan_index": 11},
        "calls": 2,
        "overwrite": True,
        "job": "queued",
    }


def test_zero_starting_index_renumbers_frames_and_is_kept_in_the_request(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const frames = [{frame: 1, queued: true}, {frame: 2, queued: true}];
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {
              list: () => frames,
              requestItem: item => ({frame: item.frame, scan_index: item.scanIndex}),
              tableItem: () => null,
            },
          }).bind();
          controls.startingIndex.value = '0';
          controls.startingIndex.dispatchEvent(new Event('input'));
          const result = {snapshot: controller.snapshot(), settings: controller.settings(), frames};
          controller.dispose();
          return result;
        })()
        """
    )

    assert result["frames"][0]["scanIndex"] == 0
    assert result["frames"][1]["scanIndex"] == 1
    assert result["settings"]["starting_index"] == 0
    assert result["settings"]["frame_items"][0]["scan_index"] == 0
    assert result["snapshot"]["namePrefix"] == "Scan ("
    assert result["snapshot"]["startingIndex"] == "0"


def test_unchecked_frames_take_no_index_and_checked_frames_number_on(browser):
    """User direction 2026-10-30: - - + + - + with starting index 0 gives
    x x 0 1 x 2. Unchecked frames get numbers after the checked ones, so a
    single scan of one cannot take a checked frame's name."""
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature, sequenceScanIndexes} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const frames = [false, false, true, true, false, true].map((queued, index) => (
            {frame: index + 1, queued, scanIndex: index + 1}));
          const notices = [];
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {list: () => frames, requestItem: item => ({frame: item.frame, scan_index: item.scanIndex}),
              tableItem: () => null},
            notify: type => notices.push(type),
          }).bind();
          controls.startingIndex.value = '0';
          controls.startingIndex.dispatchEvent(new Event('input'));
          const first = frames.map(item => item.scanIndex);
          frames[0].queued = true;
          controller.renumberFrames();
          const checked = frames.map(item => item.scanIndex);
          const requests = controller.settings().frame_items.map(item => item.scan_index);
          const again = controller.renumberFrames().map(item => item.scanIndex);
          controller.dispose();
          return {first, checked, requests, again, notices,
            pure: sequenceScanIndexes([false, true, false, true], 5)};
        })()
        """
    )

    assert result["first"][2:4] + result["first"][5:] == [0, 1, 2]
    assert sorted(result["first"][i] for i in (0, 1, 4)) == [3, 4, 5]
    assert result["checked"] == [0, 4, 1, 2, 5, 3]
    assert result["requests"] == [0, 1, 2, 3]
    assert result["again"] == result["checked"]
    assert result["notices"].count("names-renumbered") == 2
    assert result["pure"] == [7, 5, 8, 6]


def test_new_thumbnails_continue_the_series_after_a_hand_entered_index(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const frames = [{frame: 1, queued: true}, {frame: 2, queued: true}];
          const requests = [];
          const controller = new ScanFeature({
            controls,
            request: async path => {
              requests.push(path);
              if (path === '/api/scanner/job') return {state: 'complete', kind: 'thumbnail', items: [], log: []};
              if (path === '/api/scanner/name-suggestion') return {starting_index: 7, example: '', matches: []};
              return {};
            },
            frames: {
              list: () => frames,
              requestItem: item => ({frame: item.frame, scan_index: item.scanIndex}),
              tableItem: () => null,
            },
            schedule: () => 0,
            cancelSchedule: () => {},
          }).bind();
          controls.startingIndex.value = '1';
          controls.startingIndex.dispatchEvent(new Event('input'));
          await controller.pollJob();
          await new Promise(resolve => setTimeout(resolve, 0));
          const value = {index: controls.startingIndex.value, frames: frames.map(item => item.scanIndex), requests};
          controller.dispose();
          return value;
        })()
        """
    )

    assert result["index"] == "7"
    assert result["frames"] == [7, 8]
    assert "/api/scanner/name-suggestion" in result["requests"]


def test_a_finished_scan_does_not_change_a_hand_entered_index(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const requests = [];
          const controller = new ScanFeature({
            controls,
            request: async path => {
              requests.push(path);
              if (path === '/api/scanner/job') return {state: 'complete', kind: 'scan', items: [], log: []};
              return {};
            },
            frames: {list: () => [], requestItem: item => item, tableItem: () => null},
            schedule: () => 0,
            cancelSchedule: () => {},
          }).bind();
          controls.startingIndex.value = '4';
          controls.startingIndex.dispatchEvent(new Event('input'));
          await controller.pollJob();
          await new Promise(resolve => setTimeout(resolve, 0));
          const value = {index: controls.startingIndex.value, requests};
          controller.dispose();
          return value;
        })()
        """
    )

    assert result["index"] == "4"
    assert "/api/scanner/name-suggestion" not in result["requests"]


def test_settings_omit_frame_table_items_without_detected_rectangles(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const frames = [
            {frame: 1, queued: false},
            {frame: 2, queued: true, rect: [10, 0, 20, 30]},
          ];
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {
              list: () => frames,
              requestItem: item => ({frame: item.frame, rect: item.rect}),
              tableItem: item => ({frame: item.frame, rect: item.rect}),
            },
          });
          return NkcolorApiModels.serializeScanSettings(controller.settings()).frame_table_items;
        })()
        """
    )

    assert result == [{"frame": 2, "rect": [10, 0, 20, 30]}]


def test_ls50_samples_follow_the_readings_nkscan_reports(browser):
    # nkscan 0.18 multi-samples on the LS-50 and reports max_samples 16. An
    # older nkscan reports 1, and the control then keeps one reading.
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const read = async maxSamples => {
            const controls = makeScanFeatureControls();
            controls.samples.value = '8';
            const controller = new ScanFeature({
              controls,
              request: async () => ({
                product: 'LS-50 ED', framing: 'perforation', optical_dpi: 4000,
                x_dpi_range: [200, 4000], max_samples: maxSamples, multi_line: false,
                eject: true, autofocus: true, focus_range: [0, 65535],
                exposure_range: [10, 100000], exact_nikon: true,
                nikon_cms: true, nikon_negative_meter: true, nkscan_dust: true,
              }),
              serializers: {capabilities: value => value},
              frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            });
            await controller.loadCapabilities();
            const offered = [...controls.samples.options]
              .filter(option => !option.disabled).map(option => option.value);
            return [offered, controls.samples.value, controller.settings().samples];
          };
          return {current: await read(16), older: await read(1)};
        })()
        """
    )

    assert result["current"] == [["1", "2", "4", "8", "16"], "8", 8]
    assert result["older"] == [["1"], "1", 1]


def test_capabilities_update_supported_controls_and_report_state(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          controls.dpi.value = '9000';
          controls.previewDpi.value = '100';
          controls.samples.value = '7';
          const calls = [], notices = [];
          const controller = new ScanFeature({
            controls,
            request: async (path, body) => {
              calls.push([path, body]);
              return {
                product: 'LS-8000 ED', framing: 'holder', optical_dpi: 4000,
                x_dpi_range: [200, 4000], max_samples: 4, multi_line: false,
                eject: false, autofocus: false, focus_range: [120, 65000],
                exposure_range: [10, 100000], exact_nikon: false,
                nikon_cms: false, nikon_negative_meter: false, nkscan_dust: false,
              };
            },
            serializers: {capabilities: value => ({capabilityRequest: value})},
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            notify: (type, detail) => notices.push([type, detail]),
          });
          const capabilities = await controller.loadCapabilities();
          return {
            capabilities,
            calls,
            model: controller.model,
            exact: controls.lockPipeline.disabled,
            exactChecked: controls.lockPipeline.checked,
            meter: controls.nikonMeter.disabled,
            meterChecked: controls.nikonMeter.checked,
            dust: controls.irDustRemoval.value,
            dustOptionDisabled: [...controls.irDustRemoval.options]
              .find(option => option.value === 'during_scan').disabled,
            dpi: [controls.dpi.min, controls.dpi.max, controls.dpi.value],
            previewDpi: [controls.previewDpi.min, controls.previewDpi.max, controls.previewDpi.value],
            samples: [[...controls.samples.options].filter(option => !option.disabled)
              .map(option => option.value), controls.samples.value],
            superfineDisabled: controls.superfine.disabled,
            ejectDisabled: controls.ejectButton.disabled,
            focusMode: controls.focusMode.value,
            focusPosition: [controls.focusPosition.min, controls.focusPosition.max,
              controls.focusPosition.value],
            focusHelp: controls.focusModeHelp.textContent,
            focusPointHidden: controls.focusPointControls.classList.contains('hidden'),
            focusPositionHidden: controls.focusPositionControl.classList.contains('hidden'),
            forceAutofocus: [controls.forceAutofocus.disabled, controls.forceAutofocus.checked],
            exposureRange: controller.exposureRange,
            status: controls.scannerStatus.textContent,
            notices: notices.map(([type, detail]) => [type, detail.model ?? detail]),
          };
        })()
        """
    )

    assert result["calls"] == [
        ["/api/scanner/capabilities", {"capabilityRequest": {"device": "usb:one"}}]
    ]
    assert result["model"] == "LS-8000 ED"
    assert result["exact"] is True
    assert result["exactChecked"] is False
    assert result["meter"] is True
    assert result["meterChecked"] is False
    assert result["dust"] == "after_scan"
    assert result["dustOptionDisabled"] is True
    assert result["dpi"] == ["200", "4000", "4000"]
    assert result["previewDpi"] == ["200", "4000", "500"]
    assert result["samples"] == [["1", "2", "4"], "1"]
    assert result["superfineDisabled"] is True
    assert result["ejectDisabled"] is True
    # A capability read must not rewrite the saved focus mode. It says why
    # the autofocus choices are unavailable and leaves the setting alone.
    assert result["focusMode"] == "default"
    assert result["focusPosition"] == ["120", "65000", "120"]
    assert result["focusHelp"] == (
        "This scanner reports no autofocus, so this scan cannot run. "
        "Choose Lens position, or reconnect the scanner."
    )
    assert result["focusPointHidden"] is True
    assert result["focusPositionHidden"] is True
    assert result["forceAutofocus"] == [False, True]
    assert result["exposureRange"] == [10, 100000]
    assert result["status"] == "LS-8000 ED · holder framing · 4000 dpi · pixel-only conversion"
    assert result["notices"] == [
        ["cms-availability", False],
        ["capabilities", "LS-8000 ED"],
    ]


def test_perforation_framing_disables_and_resets_overscan(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          controls.film.value = 'positive';
          controls.overscan.value = '1.2';
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          controller.bind();
          controller.applyCapabilities({product: 'LS-50 ED', framing: 'holder'});
          const positiveHolder = [controls.overscan.disabled, controls.overscan.value];
          controls.film.value = 'negative';
          controls.film.dispatchEvent(new Event('change'));
          const negativeHolder = [controls.overscan.disabled, controls.overscan.value];
          controls.overscan.value = '1.2';
          const raw = controller.settings().overscan;
          controller.applyCapabilities({product: 'LS-50 ED', framing: 'perforation'});
          const perforation = [controls.overscan.disabled, controls.overscan.value];
          controller.dispose();
          return {positiveHolder, negativeHolder, perforation, raw};
        })()
        """
    )
    assert result == {
        "positiveHolder": [True, "0"],
        "negativeHolder": [False, "0"],
        "perforation": [True, "0"],
        "raw": 189,
    }


def test_scan_cancel_and_eject_keep_payload_building_behind_adapters(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const frames = [
            {frame: 1, queued: true, token: 'one'},
            {frame: 8, queued: false, token: 'eight'},
          ];
          const calls = [], notices = [], scheduled = [], cancelled = [];
          const controller = new ScanFeature({
            controls,
            request: async (path, body) => {
              calls.push([path, body]);
              if (path === '/api/scanner/scan') return {kind: 'scan', state: 'queued', items: []};
              if (path === '/api/scanner/eject') return {message: 'Film ejected', state: {revision: 4}};
              return {cancelled: true};
            },
            serializers: {
              settings: value => ({serializedFrames: value.frame_items, device: value.device}),
              empty: value => ({empty: Object.keys(value).length}),
            },
            frames: {
              list: () => frames,
              requestItem: item => ({frame: item.frame, token: item.token}),
              tableItem: item => ({frame: item.frame}),
            },
            notify: (type, detail) => notices.push([type, detail]),
            schedule: (callback, delay) => { scheduled.push([callback, delay]); return scheduled.length; },
            cancelSchedule: id => cancelled.push(id),
          });
          const job = await controller.scan([frames[1]]);
          const cancelledResult = await controller.cancel();
          const ejectResult = await controller.eject();
          controller.dispose();
          return {
            calls,
            job,
            cancelledResult,
            ejectResult,
            noticeTypes: notices.map(item => item[0]),
            submitted: notices.find(item => item[0] === 'submitted')[1],
            shared: notices.find(item => item[0] === 'shared-state')[1],
            status: controls.scannerStatus.textContent,
            schedules: scheduled.map(item => item[1]),
            cancelled,
          };
        })()
        """
    )

    assert result["calls"] == [
        ["/api/scanner/scan", {"serializedFrames": [{"frame": 8, "token": "eight"}], "device": "usb:one"}],
        ["/api/scanner/cancel", {"empty": 0}],
        ["/api/scanner/eject", {"serializedFrames": [{"frame": 1, "token": "one"}], "device": "usb:one"}],
    ]
    assert result["noticeTypes"] == ["submitted", "job", "shared-state"]
    assert result["submitted"] == {"frames": [8], "job": result["job"]}
    assert result["shared"] == result["ejectResult"]
    assert result["status"] == "Film ejected"
    assert result["schedules"] == [0]
    assert result["cancelled"] == [1]


def test_job_poll_schedules_active_work_and_finishes_scan_once(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          controls.ejectAfterScan.checked = true;
          const jobs = [
            {kind: 'scan', state: 'scanning', log: ['scan'], items: [
              {frame: 4, state: 'scanning', phase: 'scan', progress: 0.25, eta_seconds: 61},
            ]},
            {kind: 'scan', state: 'complete', log: ['scan', 'done'], items: []},
          ];
          const calls = [], notices = [], scheduled = [];
          const controller = new ScanFeature({
            controls,
            request: async path => {
              calls.push(path);
              if (path === '/api/scanner/job') return jobs.shift();
              if (path === '/api/status') return {library: [{id: 'capture-4'}]};
              throw new Error(`Unexpected ${path}`);
            },
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            notify: (type, detail) => notices.push([type, detail]),
            schedule: (callback, delay) => { scheduled.push([callback, delay]); return scheduled.length; },
            cancelSchedule: () => {},
          });
          await controller.pollJob();
          const activeStatus = controls.scannerStatus.textContent;
          const activeLog = controls.scanLog.textContent;
          const next = scheduled.shift();
          await next[0]();
          return {
            calls,
            activeStatus,
            activeLog,
            delay: next[1],
            finalStatus: controls.scannerStatus.textContent,
            finalLog: controls.scanLog.textContent,
            noticeTypes: notices.map(item => item[0]),
            statusNotice: notices.find(item => item[0] === 'status')[1],
            clearCount: notices.filter(item => item[0] === 'clear-frames').length,
          };
        })()
        """
    )

    assert result == {
        "calls": ["/api/scanner/job", "/api/scanner/job", "/api/status"],
        "activeStatus": "Frame 4 · scan · 1m 1s",
        "activeLog": "scan",
        "delay": 800,
        "finalStatus": "done",
        "finalLog": "scan\ndone",
        "noticeTypes": ["job", "job", "status", "clear-frames"],
        "statusNotice": {"library": [{"id": "capture-4"}]},
        "clearCount": 1,
    }


def test_job_update_without_log_keeps_the_visible_nkscan_log(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          controller.syncJob({state: 'scanning', log: ['first', 'second'], items: []});
          controller.syncJob({state: 'scanning', items: []});
          const preserved = controls.scanLog.textContent;
          controller.syncJob({state: 'idle', log: [], items: []});
          return {preserved, cleared: controls.scanLog.textContent};
        })()
        """
    )

    assert result == {"preserved": "first\nsecond", "cleared": ""}


def test_empty_scan_is_rejected_before_the_request(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          let requests = 0;
          const controller = new ScanFeature({
            controls,
            request: async () => { requests += 1; },
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          try {
            await controller.scan();
          } catch (error) {
            return {name: error.name, message: error.message, requests};
          }
          return null;
        })()
        """
    )

    assert result == {
        "name": "Error",
        "message": "Select at least one frame.",
        "requests": 0,
    }


def test_exposure_controls_keep_log_mapping_scrub_and_bind_cleanup(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const scrubs = [];
          class FakeScrubNumber {
            constructor(element, options) {
              this.element = element;
              this.options = options;
              this.destroyed = false;
              scrubs.push(this);
            }
            destroy() { this.destroyed = true; }
          }
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            ScrubNumber: FakeScrubNumber,
          });
          controller.setExposureRange([10, 100000]);
          controller.bind();
          controller.bind();
          controls.exposureRSlider.value = '500';
          controls.exposureRSlider.dispatchEvent(new Event('input'));
          const sliderToInput = controls.exposureR.value;
          controls.exposureG.value = '10000';
          controls.exposureG.dispatchEvent(new Event('input'));
          const inputToSlider = controls.exposureGSlider.value;
          const scrub = scrubs[2];
          const scrubStart = scrub.options.get();
          const doubled = scrub.options.valueAt(100, 120);
          const clampedLow = scrub.options.valueAt(100, -10000);
          const clampedHigh = scrub.options.valueAt(100, 10000);
          scrub.options.set(400);
          const scrubSet = [controls.exposureB.value, controls.exposureBSlider.value];
          controller.dispose();
          const destroyed = scrubs.map(item => item.destroyed);
          controls.exposureRSlider.value = '0';
          controls.exposureRSlider.dispatchEvent(new Event('input'));
          return {
            scrubCount: scrubs.length,
            sliderToInput,
            inputToSlider,
            scrubStart,
            doubled,
            clampedLow,
            clampedHigh,
            scrubSet,
            destroyed,
            valueAfterDispose: controls.exposureR.value,
          };
        })()
        """
    )

    assert result == {
        "scrubCount": 3,
        "sliderToInput": "1000",
        "inputToSlider": "750",
        "scrubStart": 303,
        "doubled": 200,
        "clampedLow": 10,
        "clampedHigh": 100000,
        "scrubSet": ["400", "401"],
        "destroyed": [True, True, True],
        "valueAfterDispose": "1000",
    }


def test_sync_exposure_controls_updates_nonempty_inputs_without_events(browser):
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          controller.setExposureRange([10, 100000]);
          controls.exposureR.value = '1000';
          controls.exposureG.value = '';
          controls.exposureB.value = '100000';
          controls.exposureRSlider.value = '111';
          controls.exposureGSlider.value = '222';
          controls.exposureBSlider.value = '333';
          let emitted = 0;
          for (const name of ['R', 'G', 'B']) {
            const input = controls[`exposure${name}`];
            const slider = controls[`exposure${name}Slider`];
            input.addEventListener('input', () => { emitted += 1; });
            input.addEventListener('change', () => { emitted += 1; });
            slider.addEventListener('input', () => { emitted += 1; });
            slider.addEventListener('change', () => { emitted += 1; });
          }
          const returned = controller.syncExposureControls();
          return {
            returnedIsController: returned === controller,
            inputs: [controls.exposureR.value, controls.exposureG.value, controls.exposureB.value],
            sliders: [
              controls.exposureRSlider.value,
              controls.exposureGSlider.value,
              controls.exposureBSlider.value,
            ],
            emitted,
          };
        })()
        """
    )

    assert result == {
        "returnedIsController": True,
        "inputs": ["1000", "", "100000"],
        "sliders": ["500", "222", "1000"],
        "emitted": 0,
    }


def test_exposure_value_is_numeric_and_double_click_restores_auto(browser):
    result = browser.evaluate(
        """
        (()=>{
          const controls=makeScanFeatureControls();let saves=0;
          const controller=new NkcolorScanFeature.ScanFeature({
            controls,request:async()=>({}),
            frames:{list:()=>[],requestItem:()=>({}),tableItem:()=>({})},
            scheduleState:()=>{saves++},
          });
          const label=document.createElement('label');controls.exposureRSlider.id='exposureRSliderTest';
          label.htmlFor='exposureRSliderTest';document.body.append(label,controls.exposureRSlider);
          controller.setExposureRange([10,100000]);controller.bind();
          controls.exposureR.value='999999';
          controls.exposureR.dispatchEvent(new Event('change',{bubbles:true}));
          const clamped={value:controls.exposureR.value,slider:controls.exposureRSlider.value};
          const event=new MouseEvent('dblclick',{bubbles:true,cancelable:true});
          controls.exposureRSlider.dispatchEvent(event);
          const reset={value:controls.exposureR.value,slider:controls.exposureRSlider.value,
            saves,prevented:event.defaultPrevented};
          // 2026-10-29: a double-click on the label resets it too.
          controls.exposureR.value='5000';controls.exposureR.dispatchEvent(new Event('change',{bubbles:true}));
          label.dispatchEvent(new MouseEvent('dblclick',{bubbles:true,cancelable:true}));
          const labelReset={value:controls.exposureR.value,slider:controls.exposureRSlider.value,saves};
          controller.dispose();label.remove();controls.exposureRSlider.remove();
          return{clamped,reset,labelReset};
        })()
        """
    )

    assert result == {
        "clamped": {"value": "100000", "slider": "1000"},
        "reset": {"value": "", "slider": "500", "saves": 1, "prevented": True},
        "labelReset": {"value": "", "slider": "500", "saves": 2},
    }


def test_scan_presets_load_apply_save_and_preserve_live_targets(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          controls.device.append(new Option('usb:two', 'usb:two'));
          controls.scanFolder.value = '/live';
          controls.ejectAfterScan.checked = true;
          const calls = [], normalized = [], scheduled = [], serialized = [], capabilityObserved = [];
          let emitted = 0;
          for (const control of Object.values(controls)) {
            control.addEventListener('input', () => { emitted += 1; });
            control.addEventListener('change', () => { emitted += 1; });
          }
          let getCount = 0;
          const controller = new ScanFeature({
            controls,
            request: async (path, body) => {
              calls.push([path, body === undefined ? null : body]);
              if (path === '/api/scan-presets' && body === undefined) {
                getCount += 1;
                const presets = [
                  {id: 'warm', name: 'Warm', settings: {
                    device: 'usb:two', scanFolder: '/wrong', ejectAfterScan: false,
                    film: 'mono', exposureR: '1000', exposureG: '2000', exposureB: '4000',
                  }},
                  {id: 'fine', name: 'Fine', settings: {samples: '4'}},
                ];
                if (getCount > 1) presets.push({id: 'saved-id', name: 'My scan', settings: {}});
                return {presets};
              }
              if (path === '/api/scanner/capabilities') {
                capabilityObserved.push([controls.film.value, controls.exposureR.value]);
                return {
                  product: 'LS-50 ED', framing: 'perforation', optical_dpi: 4000,
                  x_dpi_range: [200, 4000], max_samples: 16, multi_line: true,
                  eject: true, autofocus: true, focus_range: [0, 65535],
                  exposure_range: [10, 100000], exact_nikon: true,
                  nikon_cms: true, nikon_negative_meter: true, nkscan_dust: true,
                };
              }
              if (path === '/api/scan-presets') return {id: 'saved-id', name: body.savedName};
              throw new Error(`Unexpected ${path}`);
            },
            serializers: {
              capabilities: value => ({capabilities: value}),
              savePreset: value => { serialized.push(value); return {savedName: value.name, savedSettings: value.settings}; },
            },
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            normalizeSettings: value => { normalized.push(value); return {...value, samples: String(value.samples)}; },
            scheduleState: () => scheduled.push('state'),
            promptName: () => 'My scan',
          });
          await controller.loadPresets('fine');
          const options = [...controls.scanPreset.options].map(option => [option.value, option.textContent]);
          const selectedAfterLoad = controls.scanPreset.value;
          await controller.applyPreset('warm');
          const applied = {
            device: controls.device.value,
            scanFolder: controls.scanFolder.value,
            ejectAfterScan: controls.ejectAfterScan.checked,
            film: controls.film.value,
            exposures: [controls.exposureR.value, controls.exposureG.value, controls.exposureB.value],
            sliders: [controls.exposureRSlider.value, controls.exposureGSlider.value, controls.exposureBSlider.value],
            status: controls.scannerStatus.textContent,
          };
          const saved = await controller.savePreset();
          return {
            options,
            selectedAfterLoad,
            normalized: normalized[0],
            applied,
            scheduled,
            serialized,
            saved,
            selectedAfterSave: controls.scanPreset.value,
            getCount,
            calls,
            capabilityObserved,
            emitted,
          };
        })()
        """
    )

    assert result["options"] == [
        ["", "Saved scan settings"],
        ["warm", "Warm"],
        ["fine", "Fine"],
    ]
    assert result["selectedAfterLoad"] == "fine"
    assert result["normalized"]["device"] == "usb:one"
    assert result["normalized"]["scanFolder"] == "/live"
    assert result["normalized"]["ejectAfterScan"] is True
    assert result["applied"] == {
        "device": "usb:one",
        "scanFolder": "/live",
        "ejectAfterScan": True,
        "film": "mono",
        "exposures": ["1000", "2000", "4000"],
        "sliders": ["500", "575", "651"],
        "status": "Loaded Warm.",
    }
    assert result["scheduled"] == ["state"]
    assert result["capabilityObserved"] == [["mono", "1000"]]
    assert result["emitted"] == 0
    assert len(result["serialized"]) == 1
    settings = result["serialized"][0]["settings"]
    assert "device" not in settings
    assert "scanFolder" not in settings
    assert "ejectAfterScan" not in settings
    assert settings["film"] == "mono"
    assert result["saved"] == {"id": "saved-id", "name": "My scan"}
    assert result["selectedAfterSave"] == "saved-id"
    assert result["getCount"] == 2


def test_scan_preset_bind_is_idempotent_and_dispose_removes_handlers(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          let prompts = 0, requests = 0;
          const controller = new ScanFeature({
            controls,
            request: async path => {
              requests += 1;
              if (path === '/api/scan-presets') return {id: 'x', name: 'X', presets: []};
              return {};
            },
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            promptName: () => { prompts += 1; return ''; },
          });
          controller.bind();
          controller.bind();
          controls.saveScanPreset.click();
          await Promise.resolve();
          const beforeDispose = {prompts, requests};
          controller.dispose();
          controls.saveScanPreset.click();
          await Promise.resolve();
          return {beforeDispose, afterDispose: {prompts, requests}};
        })()
        """
    )

    assert result == {
        "beforeDispose": {"prompts": 1, "requests": 0},
        "afterDispose": {"prompts": 1, "requests": 0},
    }


def test_scan_preset_button_reports_request_failure(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const notices = [];
          const controller = new ScanFeature({
            controls,
            request: async () => { throw new Error('preset failed'); },
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            promptName: () => 'Broken',
            notify: (type, detail) => notices.push([type, detail.scope, detail.message]),
          }).bind();
          controls.saveScanPreset.click();
          await new Promise(resolve => setTimeout(resolve, 0));
          return {status: controls.scannerStatus.textContent, notices};
        })()
        """
    )

    assert result == {
        "status": "preset failed",
        "notices": [["error", "scan-preset", "preset failed"]],
    }


def test_media_poll_coalesces_and_reports_job_before_transition(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const requests = [], notices = [], scheduled = [];
          const controller = new ScanFeature({
            controls,
            request: path => new Promise(resolve => requests.push({path, resolve})),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            notify: (type, detail) => notices.push([type, detail]),
            schedule: (callback, delay) => {
              scheduled.push({callback, delay, id: scheduled.length + 1});
              return scheduled.length;
            },
            cancelSchedule: () => {},
          });
          controller.setDirectScanner(true);
          controller.setMediaLoaded(false);
          const firstStart = controller.startMediaPolling();
          const secondStart = controller.startMediaPolling();
          const first = controller.pollMediaStatus();
          const second = controller.pollMediaStatus();
          requests[0].resolve({media_loaded:true,job:{state:'scanning',log:['meter'],items:[]}});
          const response = await first;
          await second;
          return {firstStart,secondStart,samePromise:first===second,response,
            requests:requests.map(item=>item.path),noticeTypes:notices.map(item=>item[0]),
            media:notices.at(-1)[1],status:controls.scannerStatus.textContent,
            schedules:scheduled.map(item=>item.delay)};
        })()
        """
    )

    assert result == {
        "firstStart": True,
        "secondStart": False,
        "samePromise": True,
        "response": {
            "media_loaded": True,
            "job": {"state": "scanning", "log": ["meter"], "items": []},
        },
        "requests": ["/api/scanner/status?device=usb%3Aone"],
        "noticeTypes": ["job", "media-status"],
        "media": {
            "result": {
                "media_loaded": True,
                "job": {"state": "scanning", "log": ["meter"], "items": []},
            },
            "previous": False,
            "current": True,
        },
        "status": "Film is loaded. Get thumbnails to find frames.",
        "schedules": [1000],
    }


def test_media_poll_reports_each_result_but_messages_only_on_transitions(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const results = [
            {media_loaded:false,library:[{id:'kept'}]},
            {media_loaded:false,library:[{id:'new'}]},
          ];
          const notices = [];
          const controller = new ScanFeature({
            controls,
            request: async () => results.shift(),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            notify: (type, detail) => notices.push([type, detail]),
          });
          controller.setDirectScanner(true);
          controller.setMediaLoaded(true);
          await controller.pollMediaStatus();
          const firstStatus = controls.scannerStatus.textContent;
          controls.scannerStatus.textContent = 'unchanged';
          await controller.pollMediaStatus();
          return {firstStatus,secondStatus:controls.scannerStatus.textContent,
            notices,mediaLoaded:controller.mediaLoaded};
        })()
        """
    )

    assert result["firstStatus"] == "No film is loaded."
    assert result["secondStatus"] == "unchanged"
    assert result["mediaLoaded"] is False
    assert [item[0] for item in result["notices"]] == ["media-status", "media-status"]
    assert result["notices"][0][1]["previous"] is True
    assert result["notices"][1][1]["previous"] is False


def test_media_poll_skips_inactive_suppresses_busy_and_stops_cleanly(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const scheduled = [], cancelled = [], notices = [], requests = [];
          let failure = 'busy';
          const controller = new ScanFeature({
            controls,
            request: async path => {
              requests.push(path);
              if (path === '/api/scanner/discover') return {state:'queued',items:[],log:[]};
              throw new Error(failure);
            },
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            notify: (type, detail) => notices.push([type, detail.message || '']),
            schedule: (callback, delay) => {
              const task={callback,delay,id:scheduled.length+1};scheduled.push(task);return task.id;
            },
            cancelSchedule: id => cancelled.push(id),
          });
          controller.startMediaPolling();
          await controller.pollMediaStatus();
          const afterInactive={requests:[...requests],delays:scheduled.map(item=>item.delay)};
          controller.setDirectScanner(true);
          controls.device.value='';
          await scheduled.at(-1).callback();
          const afterNoDevice={requests:[...requests],delays:scheduled.map(item=>item.delay)};
          controls.device.value='usb:one';
          await scheduled.at(-1).callback();
          const afterBusy={requests:[...requests],notices:[...notices],delays:scheduled.map(item=>item.delay)};
          failure='cable disconnected';
          await scheduled.at(-1).callback();
          const afterFailure={notices:[...notices],delays:scheduled.map(item=>item.delay)};
          await controller.discover();
          controller.stopMediaPolling();
          const afterStop={cancelled:[...cancelled],requests:[...requests]};
          await scheduled.at(-2).callback();
          controller.dispose();
          return {afterInactive,afterNoDevice,afterBusy,afterFailure,afterStop,
            final:{cancelled,requests,notices}};
        })()
        """
    )

    assert result["afterInactive"] == {"requests": [], "delays": [1000]}
    assert result["afterNoDevice"] == {
        "requests": ["/api/scanner/status?device="],
        "delays": [1000, 1000],
    }
    assert result["afterBusy"]["requests"] == [
        "/api/scanner/status?device=",
        "/api/scanner/status?device=usb%3Aone",
    ]
    assert result["afterBusy"]["notices"] == []
    assert result["afterBusy"]["delays"] == [1000, 1000, 1000]
    assert result["afterFailure"]["notices"] == [
        ["media-error", "cable disconnected"]
    ]
    assert result["afterFailure"]["delays"] == [1000, 1000, 1000, 1000]
    assert result["afterStop"]["cancelled"] == [4]
    assert result["final"]["requests"] == [
        "/api/scanner/status?device=",
        "/api/scanner/status?device=usb%3Aone",
        "/api/scanner/status?device=usb%3Aone",
        "/api/scanner/discover",
    ]
    assert result["final"]["cancelled"] == [4, 5]


def test_media_poll_recovers_a_scanner_that_appears_after_startup(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const requests = [];
          let polls = 0;
          const controller = new ScanFeature({
            controls,
            request: async (path, payload) => {
              requests.push([path, payload || null]);
              if (path === '/api/scanner/capabilities') return {
                product:'LS-8000 ED',model:'LS-8000 ED',framing:'holder',
                exact_nikon:true,nikon_cms:true,nikon_negative_meter:true,
                nkscan_dust:true,x_dpi_range:[50,4000],optical_dpi:4000,
                max_samples:16,multi_line:true,eject:true,autofocus:true,
                focus_range:[0,255],exposure_range:[1,1000000],
              };
              polls += 1;
              return polls === 1
                ? {media_loaded:null,busy:false,devices:[],job:{state:'idle',items:[]}}
                : {media_loaded:true,busy:false,
                    devices:[{name:'LS-8000 ED',location:'usb:reconnected'}],
                    job:{state:'idle',items:[]}};
            },
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            serializers: {capabilities: value => ({selected: value.device})},
            schedule: () => 1,
            cancelSchedule: () => {},
          });
          controller.setDirectScanner(true);
          controller.populateDevices([]);
          controller.startMediaPolling();
          await controller.pollMediaStatus();
          const missing={device:controls.device.value,connected:controller._connected};
          await controller.pollMediaStatus();
          const recovered={device:controls.device.value,connected:controller._connected,
            status:controls.scannerStatus.textContent};
          controller.dispose();
          return {missing,recovered,requests};
        })()
        """
    )

    assert result["missing"] == {"device": "", "connected": False}
    assert result["recovered"]["device"] == "usb:reconnected"
    assert result["recovered"]["connected"] is True
    assert result["recovered"]["status"].startswith("LS-8000 ED · holder framing")
    assert [call[0] for call in result["requests"]] == [
        "/api/scanner/status?device=",
        "/api/scanner/status?device=",
        "/api/scanner/capabilities",
    ]
    assert result["requests"][-1][1] == {"selected": "usb:reconnected"}


def test_stopped_media_request_cannot_publish_or_disrupt_a_restart(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const requests = [], notices = [], scheduled = [], cancelled = [];
          const controller = new ScanFeature({
            controls,
            request: path => new Promise(resolve => requests.push({path, resolve})),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            notify: (type, detail) => notices.push([type, detail.current]),
            schedule: (callback, delay) => {
              const task={callback,delay,id:scheduled.length+1};scheduled.push(task);return task.id;
            },
            cancelSchedule: id => cancelled.push(id),
          });
          controller.setDirectScanner(true);
          controller.setMediaLoaded(true);
          controller.startMediaPolling();
          const stale = controller.pollMediaStatus();
          controller.stopMediaPolling();
          controller.startMediaPolling();
          const current = controller.pollMediaStatus();
          requests[1].resolve({media_loaded:true});
          await current;
          requests[0].resolve({media_loaded:false});
          await stale;
          const beforeDispose={notices:[...notices],mediaLoaded:controller.mediaLoaded,
            schedules:scheduled.map(item=>item.delay)};
          controller.dispose();
          return {beforeDispose,cancelled};
        })()
        """
    )

    assert result == {
        "beforeDispose": {
            "notices": [["media-status", True]],
            "mediaLoaded": True,
            "schedules": [1000],
        },
        "cancelled": [1],
    }


def test_application_state_publishes_job_before_feature_sync(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {ScanApplicationState}=globalThis.NkcolorScanFeature;
          const events=[],job={state:'scanning',items:[{frame:1}]};
          const controller=new ScanApplicationState({
            runtime:{read:()=>({}),write:()=>{}},
            elements:{connection:document.createElement('span')},
            services:{publishJob:value=>events.push(['publish',value]),
              syncFeatureJob:value=>{events.push(['sync',value]);return 'synced'},
              setDirectScanner:()=>{},clearFramingStrip:()=>{},clearEditor:()=>{},
              renderFrames:()=>{},renderActivity:()=>{}},
          });
          return{result:controller.syncJob(job),events};
        })()
        """
    )

    assert result == {
        "result": "synced",
        "events": [
            ["publish", {"state": "scanning", "items": [{"frame": 1}]}],
            ["sync", {"state": "scanning", "items": [{"frame": 1}]}],
        ],
    }


def test_application_state_clears_removed_media_in_exact_order(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {ScanApplicationState}=globalThis.NkcolorScanFeature;
          const events=[];
          const runtime={scanFrames:[{frame:1}],libraryItems:[{id:'preview',preview:true},{id:'scan'}],
            activeCaptureId:'preview',editorAvailable:true,directScanner:true,
            scannerConnected:true,dustDrivers:{old:true}};
          const controller=new ScanApplicationState({
            runtime:{read:()=>runtime,write:patch=>{events.push(['write',JSON.parse(JSON.stringify(patch))]);
              Object.assign(runtime,patch)}},elements:{connection:document.createElement('span')},
            services:{publishJob:()=>{},syncFeatureJob:()=>{},setDirectScanner:()=>{},
              clearFramingStrip:()=>events.push('clear-strip'),clearEditor:()=>events.push('clear-editor'),
              renderFrames:force=>events.push(['render',force]),renderActivity:()=>{}},
          });
          const first=controller.applyMediaStatus({result:{media_loaded:false,library:[],editor:false},previous:true});
          const firstState=JSON.parse(JSON.stringify(runtime)),firstEvents=[...events];
          events.length=0;
          const repeated=controller.applyMediaStatus({result:{media_loaded:false,editor:false},previous:false});
          const repeatedEvents=[...events];events.length=0;
          const loaded=controller.applyMediaStatus({result:{media_loaded:true},previous:false});
          return{first,repeated,loaded,firstState,firstEvents,repeatedEvents,loadedEvents:events};
        })()
        """
    )

    assert result == {
        "first": True,
        "repeated": True,
        "loaded": False,
        "firstState": {
            "scanFrames": [],
            "libraryItems": [],
            "activeCaptureId": None,
            "editorAvailable": False,
            "directScanner": True,
            "scannerConnected": True,
            "dustDrivers": {"old": True},
        },
        "firstEvents": [
            ["write", {"scanFrames": []}],
            "clear-strip",
            ["write", {"libraryItems": [], "activeCaptureId": None, "editorAvailable": False}],
            "clear-editor",
            ["render", True],
        ],
        "repeatedEvents": [
            ["write", {"scanFrames": []}],
            "clear-strip",
            [
                "write",
                {"libraryItems": [], "activeCaptureId": None, "editorAvailable": False},
            ],
            "clear-editor",
        ],
        "loadedEvents": [],
    }


def test_application_state_applies_status_and_media_error_without_replacing_equal_library(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {ScanApplicationState}=globalThis.NkcolorScanFeature;
          const events=[],connection=document.createElement('span');
          const originalLibrary=[{id:'same'}];
          const runtime={scanFrames:[],libraryItems:originalLibrary,activeCaptureId:null,
            editorAvailable:false,directScanner:false,scannerConnected:false,dustDrivers:{old:true}};
          const controller=new ScanApplicationState({
            runtime:{read:()=>runtime,write:patch=>{events.push(['write',JSON.parse(JSON.stringify(patch))]);
              Object.assign(runtime,patch)}},elements:{connection},
            services:{publishJob:()=>{},syncFeatureJob:()=>{},
              setDirectScanner:value=>events.push(['direct',value]),clearFramingStrip:()=>{},
              clearEditor:()=>{},renderFrames:force=>events.push(['render',force]),
              renderActivity:job=>events.push(['activity',job.state||'none'])},
          });
          controller.applyStatus({direct_scanner:1,devices:[{location:'usb:one'}],
            library:[{id:'same'}],job:{state:'queued'}});
          const equal={events:[...events],sameLibrary:runtime.libraryItems===originalLibrary,
            runtime:JSON.parse(JSON.stringify(runtime))};
          events.length=0;
          controller.applyStatus({direct_scanner:0,devices:[],dust_drivers:{nkscan:{available:false}},
            library:[{id:'new'}]});
          controller.applyMediaError({message:'cable disconnected'});
          return{equal,changed:{events,runtime,connection:connection.textContent}};
        })()
        """
    )

    assert result["equal"] == {
        "events": [
            ["write", {"directScanner": True}],
            ["direct", True],
            ["write", {"scannerConnected": True, "dustDrivers": {"old": True}}],
            ["activity", "queued"],
            # The Scan tab shows frames only while a scanner is attached (user
            # direction, 2026-11-18), so a scanner that appears redraws them
            ["render", True],
        ],
        "sameLibrary": True,
        "runtime": {
            "scanFrames": [],
            "libraryItems": [{"id": "same"}],
            "activeCaptureId": None,
            "editorAvailable": False,
            "directScanner": True,
            "scannerConnected": True,
            "dustDrivers": {"old": True},
        },
    }
    assert result["changed"] == {
        "events": [
            ["write", {"directScanner": False}],
            ["direct", False],
            [
                "write",
                {
                    "scannerConnected": False,
                    "dustDrivers": {"nkscan": {"available": False}},
                },
            ],
            ["activity", "none"],
            ["write", {"libraryItems": [{"id": "new"}]}],
            ["render", True],
        ],
        "runtime": {
            "scanFrames": [],
            "libraryItems": [{"id": "new"}],
            "activeCaptureId": None,
            "editorAvailable": False,
            "directScanner": False,
            "scannerConnected": False,
            "dustDrivers": {"nkscan": {"available": False}},
        },
        "connection": "cable disconnected",
    }


def test_successful_media_poll_clears_only_the_scanner_connection_error(browser):
    result = browser.evaluate(
        """
        (()=>{
          const {ScanApplicationState}=globalThis.NkcolorScanFeature;
          const connection=document.createElement('span');
          const runtime={scanFrames:[],libraryItems:[],activeCaptureId:null,
            editorAvailable:false};
          const controller=new ScanApplicationState({
            runtime:{read:()=>runtime,write:patch=>Object.assign(runtime,patch)},
            elements:{connection},
            services:{publishJob:()=>{},syncFeatureJob:()=>{},setDirectScanner:()=>{},
              clearFramingStrip:()=>{},clearEditor:()=>{},renderFrames:()=>{},renderActivity:()=>{}},
          });
          controller.applyMediaError({message:'io error: request aborted'});
          controller.applyMediaStatus({result:{media_loaded:null,error:'io error: request aborted'},previous:null});
          const samePoll=connection.textContent;
          controller.applyMediaStatus({result:{media_loaded:true},previous:false});
          const cleared=connection.textContent;
          controller.applyMediaError({message:'second scanner error'});
          connection.textContent='project item name must be a string';
          controller.applyMediaStatus({result:{media_loaded:true},previous:true});
          return{samePoll,cleared,preserved:connection.textContent};
        })()
        """
    )

    assert result == {
        "samePoll": "io error: request aborted",
        "cleared": "",
        "preserved": "project item name must be a string",
    }


def test_typing_a_starting_index_does_not_reload_every_frame_thumbnail(browser):
    """Reported defect: the Scan page stopped while a number was typed."""
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const frames = [
            {frame: 1, queued: true, scanIndex: 1, version: 'v1'},
            {frame: 2, queued: true, scanIndex: 2, version: 'v2'},
          ];
          const notices = [];
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {list: () => frames, requestItem: item => ({frame: item.frame}),
              tableItem: () => null},
            notify: (type, detail) => {
              if (type === 'names-renumbered') notices.push(detail.startingIndex);
            },
          }).bind();
          const type = value => {
            controls.startingIndex.value = value;
            controls.startingIndex.dispatchEvent(new Event('input'));
          };
          type('1');
          type('12');
          type('12');
          const result = {notices, versions: frames.map(item => item.version),
            indexes: frames.map(item => item.scanIndex),
            example: controls.nameExample ? controls.nameExample.textContent : ''};
          controller.dispose();
          return result;
        })()
        """
    )

    # The first keystroke keeps the numbering, so only the change notifies.
    assert result["notices"] == [12]
    assert result["versions"] == ["v1", "v2"]
    assert result["indexes"] == [12, 13]


def test_a_scanner_without_autofocus_keeps_the_saved_focus_mode(browser):
    """Reported defect: blurry scans. A silent switch to a fixed lens hides it."""
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          controls.focusMode.value = 'default';
          controls.focusPosition.value = '0';
          const controller = new ScanFeature({
            controls,
            request: async () => ({
              product: 'LS-8000 ED', framing: 'holder', optical_dpi: 4000,
              x_dpi_range: [200, 4000], max_samples: 4,
              autofocus: false, focus_range: [120, 65000],
              exposure_range: [10, 100000],
            }),
            frames: {list: () => [], requestItem: item => item, tableItem: () => null},
          }).bind();
          await controller.loadCapabilities();
          const withoutFocus = {
            mode: controls.focusMode.value,
            position: controls.focusPosition.value,
            help: controls.focusModeHelp.textContent,
            optionsDisabled: [...controls.focusMode.options].map(o => o.disabled),
          };
          controls.focusMode.value = 'position';
          controller.syncFocusControls();
          const positioned = {
            help: controls.focusModeHelp.textContent,
            hidden: controls.focusModeHelp.classList.contains('hidden'),
          };
          const settings = controller.settings([]);
          controller.dispose();
          return {withoutFocus, positioned,
            sent: [settings.focus_mode, settings.focus_position]};
        })()
        """
    )

    # The saved mode survives the capability read.
    assert result["withoutFocus"]["mode"] == "default"
    # A lens position of zero is outside this unit's range. Clamp it.
    assert result["withoutFocus"]["position"] == "120"
    assert "cannot run" in result["withoutFocus"]["help"]
    assert result["withoutFocus"]["optionsDisabled"] == [True, True, False]
    assert "drives the lens to the position below" in result["positioned"]["help"]
    assert result["positioned"]["hidden"] is False
    assert result["sent"] == ["position", 120]


def test_a_scanner_with_autofocus_shows_no_focus_notice(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const controller = new ScanFeature({
            controls,
            request: async () => ({
              product: 'LS-8000 ED', framing: 'holder', optical_dpi: 4000,
              x_dpi_range: [200, 4000], max_samples: 4,
              autofocus: true, focus_range: [0, 255],
              exposure_range: [10, 100000],
            }),
            frames: {list: () => [], requestItem: item => item, tableItem: () => null},
          }).bind();
          await controller.loadCapabilities();
          const settings = controller.settings([]);
          const answer = {
            mode: controls.focusMode.value,
            help: controls.focusModeHelp.textContent,
            hidden: controls.focusModeHelp.classList.contains('hidden'),
            optionsDisabled: [...controls.focusMode.options].map(o => o.disabled),
            sent: settings.focus_mode,
          };
          controller.dispose();
          return answer;
        })()
        """
    )

    assert result["mode"] == "default"
    assert result["help"] == ""
    assert result["hidden"] is True
    assert result["optionsDisabled"] == [False, False, False]
    assert result["sent"] == "default"


def test_white_balance_is_greyed_out_while_the_nikon_negative_meter_runs(browser):
    """User request: the meter ignores white balance, so the control must say so."""
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const controller = new ScanFeature({
            controls,
            request: async () => ({
              product: 'LS-8000 ED', framing: 'holder', optical_dpi: 4000,
              x_dpi_range: [200, 4000], max_samples: 4, multi_line: false,
              eject: false, autofocus: true, focus_range: [0, 65000],
              exposure_range: [10, 100000], exact_nikon: true,
              nikon_cms: true, nikon_negative_meter: true, nkscan_dust: false,
            }),
            serializers: {capabilities: value => value},
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          controller.bind();
          await controller.loadCapabilities();
          const state = () => [controls.whiteBalance.disabled, controls.whiteBalance.title !== ''];
          const steps = {metered: state()};
          controls.nikonMeter.checked = false;
          controls.nikonMeter.dispatchEvent(new Event('change'));
          steps.meterOff = state();
          controls.nikonMeter.checked = true;
          controls.nikonMeter.dispatchEvent(new Event('change'));
          controls.film.value = 'mono';
          controls.film.dispatchEvent(new Event('change'));
          steps.mono = state();
          controller.dispose();
          return steps;
        })()
        """
    )

    assert result == {"metered": [True, True], "meterOff": [False, True], "mono": [False, True]}


def test_white_balance_is_greyed_out_for_a_nikon_metered_black_and_white_negative(browser):
    """User request, 2026-11-09: "implement black and white". The LS-50 and
    LS-5000 meter a B&W negative with Nikon's rule, which ignores white balance."""
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const controller = new ScanFeature({
            controls,
            request: async () => ({
              product: 'LS-50 ED', framing: 'holder', optical_dpi: 4000,
              x_dpi_range: [200, 4000], max_samples: 4, multi_line: false,
              eject: false, autofocus: true, focus_range: [0, 65000],
              exposure_range: [10, 100000], exact_nikon: true,
              nikon_cms: true, nikon_negative_meter: true, nkscan_dust: false,
              nikon_monochrome_meter: true,
            }),
            serializers: {capabilities: value => value},
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          controller.bind();
          await controller.loadCapabilities();
          const state = () => controls.whiteBalance.disabled;
          controls.film.value = 'mono';
          controls.film.dispatchEvent(new Event('change'));
          const mono = state();
          controls.film.value = 'positive';
          controls.film.dispatchEvent(new Event('change'));
          const positive = state();
          controller.dispose();
          return {mono, positive};
        })()
        """
    )

    assert result == {"mono": True, "positive": False}


def test_a_black_and_white_negative_keeps_infrared_dust_removal(browser):
    """User request, 2026-12-05: "i have a roll of xp2 super that should be
    scanned as b&w but it won't let me use ice ... allow it"."""
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const controller = new ScanFeature({
            controls,
            request: async () => ({
              product: 'LS-50 ED', framing: 'holder', optical_dpi: 4000,
              x_dpi_range: [200, 4000], max_samples: 4, multi_line: false,
              eject: false, autofocus: true, focus_range: [0, 65000],
              exposure_range: [10, 100000], exact_nikon: true,
              nikon_cms: true, nikon_negative_meter: true, nkscan_dust: true,
              nikon_monochrome_meter: true,
            }),
            serializers: {capabilities: value => value},
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          controller.bind();
          await controller.loadCapabilities();
          controls.irDustRemoval.value = 'during_scan';
          controls.film.value = 'mono';
          controls.film.dispatchEvent(new Event('change'));
          const state = {
            disabled: controls.irDustRemoval.disabled,
            mode: controls.irDustRemoval.value,
            settingsShown: !controls.dustSettings.classList.contains('hidden'),
          };
          controller.dispose();
          return state;
        })()
        """
    )

    assert result == {"disabled": False, "mode": "during_scan", "settingsShown": True}


def test_a_poll_requested_during_a_poll_runs_after_it(browser):
    # User report, 2026-10-30: banding calibration stayed on "Calibrating…".
    # A poll in flight returned the old finished job and polling stopped.
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const jobs = [{state: 'complete', kind: 'thumbnail', items: [], log: []},
            {state: 'scanning', kind: 'banding-calibration', items: [], log: []},
            {state: 'complete', kind: 'banding-calibration', items: [], log: []}];
          const seen = [];let release;const gate = new Promise(resolve => {release = resolve});
          let first = true;
          const timers = [];
          const controller = new ScanFeature({
            controls,
            request: async path => {
              if (path !== '/api/scanner/job') return {};
              if (first) {first = false;await gate;}
              return jobs.shift() || {state: 'idle', items: []};
            },
            frames: {list: () => [], requestItem: item => item, tableItem: () => null},
            schedule: (action) => {timers.push(action);return timers.length},
            cancelSchedule: () => {},
          }).bind();
          controller.onNotify = null;
          const old = controller.pollJob();
          controller.followJob({state: 'queued', kind: 'thumbnail', items: []});
          timers.shift()();
          release();await old;
          for (let i = 0; i < 6 && timers.length; i++) { await timers.shift()(); }
          controller.dispose();
          return {left: jobs.length};
        })()
        """
    )

    assert result["left"] == 0


def test_full_width_needs_a_wider_sensor_and_a_120_format(browser):
    """User: "implement this ... have it be a toggle (scan 120 with film border)" (2026-11-04)."""
    result = browser.evaluate(
        """
        (() => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          controls.fullWidth.checked = true;
          const controller = new ScanFeature({
            controls,
            request: async () => ({}),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          controller.bind();
          const state = () => [controls.fullWidth.disabled, controller.settings().full_width,
            controls.fullWidth.closest('label').title];
          const before = state();
          controller.applyCapabilities({product: 'LS-50 ED', framing: 'perforation', full_width: 0, x_boundary: 3946});
          const narrow = state();
          controller.applyCapabilities({product: 'LS-8000 ED', framing: 'thumbnail', full_width: 9996, x_boundary: 8964});
          const wide = state();
          controls.format.value = '135';
          controls.format.dispatchEvent(new Event('change'));
          const small = state();
          controls.format.value = '67';
          controls.format.dispatchEvent(new Event('change'));
          const medium = state();
          controller.dispose();
          return {before, narrow, wide, small, medium};
        })()
        """
    )
    unavailable = "This scanner cannot read past the holder opening."
    assert result == {
        "before": [True, False, unavailable],
        "narrow": [True, False, unavailable],
        "wide": [False, True, ""],
        "small": [True, False, "Choose a 120 format, or From holder."],
        "medium": [False, True, ""],
    }


def test_format_list_offers_only_what_the_holder_accepts(browser):
    """User, 2026-12-04: "we should report only those to the user. if there is
    only one format (sa-21, fh-835), we should overwrite whatever is selected
    to that. there is no point offering a format the holder doesn't support"."""
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const controls = makeScanFeatureControls();
          const select = document.createElement('select');
          for (const value of ['', '135', '645', '66', '67', '68', '69']) {
            const option = document.createElement('option');
            option.value = value;
            option.textContent = value || 'From holder';
            select.append(option);
          }
          select.value = '67';
          controls.format = select;
          let saves = 0;
          const statuses = [];
          const controller = new ScanFeature({
            controls,
            scheduleState: () => { saves += 1; },
            request: async url => url.startsWith('/api/scanner/status')
              ? statuses.shift()
              : ({}),
            frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
          });
          controller.bind();
          controller._directScanner = true;
          const state = () => ({
            options: Array.from(select.options).map(option => option.textContent),
            value: controller.settings().format,
            disabled: select.disabled,
          });
          controller.applyCapabilities({product: 'LS-50 ED', framing: 'perforation',
            holder_formats: {fixed: '135', choices: [], used: true}});
          const sa21 = state();
          const savesAfterFix = saves;
          statuses.push({media_loaded: true, busy: false, job: {state: 'idle'},
            holder_formats: {fixed: null, choices: ['645', '66', '67', '68', '69'], used: true}});
          await controller._pollMediaStatusOnce(controller._mediaPollGeneration);
          const brownie = state();
          select.value = '68';
          select.value = 'IX240';
          controller.syncFilmFormat();
          const restored = state();
          select.value = '68';
          controller.applyHolderFormats({fixed: null, choices: ['645', '66', '67', '68', '69'], used: true});
          const kept = state();
          controller.applyHolderFormats({fixed: '135', choices: [], used: false});
          const ma21 = state();
          controller.applyHolderFormats({fixed: null, choices: [], used: false});
          const unused = state();
          controller.applyHolderFormats(null);
          const unreported = state();
          controller.dispose();
          return {sa21, savesAfterFix, brownie, restored, kept, ma21, unused, unreported};
        })()
        """
    )
    assert result["sa21"] == {"options": ["135"], "value": "135", "disabled": True}
    assert result["savesAfterFix"] >= 1
    assert result["brownie"] == {
        "options": ["645", "66", "67", "68", "69"], "value": "645", "disabled": False,
    }
    assert result["restored"]["value"] == "645"
    assert result["kept"]["value"] == "68"
    # The MA-21 holds one slide, so nkscan measures no frames, but it is 135
    # (user report, 2026-12-04: "it says from holder ... it should say 135").
    assert result["ma21"] == {"options": ["135"], "value": "135", "disabled": True}
    assert result["unused"] == {"options": ["From holder"], "value": "", "disabled": True}
    assert result["unreported"] == result["unused"]


def test_samples_offer_nikon_scan_reading_counts_and_reset_other_values(browser):
    # Nikon Scan offers 1, 2, 4, 8 and 16 readings (user, 2026-11-11: a
    # dropdown, not a text box). A saved count the list does not offer, or
    # one above the unit's limit, falls back to one reading.
    result = browser.evaluate(
        """
        (async () => {
          const {ScanFeature} = globalThis.NkcolorScanFeature;
          const read = async (saved, maxSamples) => {
            const controls = makeScanFeatureControls();
            controls.samples.value = saved;
            const controller = new ScanFeature({
              controls,
              request: async () => ({
                product: 'LS-50 ED', framing: 'perforation', optical_dpi: 4000,
                x_dpi_range: [200, 4000], max_samples: maxSamples, multi_line: false,
                eject: true, autofocus: true, focus_range: [0, 65535],
                exposure_range: [10, 100000], exact_nikon: true,
                nikon_cms: true, nikon_negative_meter: true, nkscan_dust: true,
              }),
              serializers: {capabilities: value => value},
              frames: {list: () => [], requestItem: () => ({}), tableItem: () => ({})},
            });
            await controller.loadCapabilities();
            return [controls.samples.tagName, controls.samples.value, controller.settings().samples];
          };
          return {
            three: await read('3', 16),
            sixteenOnFour: await read('16', 4),
            four: await read('4', 16),
          };
        })()
        """
    )

    assert result["three"] == ["SELECT", "1", 1]
    assert result["sixteenOnFour"] == ["SELECT", "1", 1]
    assert result["four"] == ["SELECT", "4", 4]


def test_the_page_offers_samples_as_a_list_of_reading_counts():
    html = (Path(__file__).resolve().parents[1] / "src/nkcolor_webui/static/index.html").read_text()
    start = html.index('<select id="samples">')
    block = html[start:html.index("</select>", start)]
    values = [part.split('"')[0] for part in block.split('value="')[1:]]
    assert values == ["1", "2", "4", "8", "16"]
