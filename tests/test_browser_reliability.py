"""Browser regression tests for client-server handoffs and pipeline races."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"


@pytest.fixture(scope="module")
def browser():
    with running_blank_browser(profile_prefix="nkcolor-browser-reliability-") as page:
        for script in (
            "features/session.js",
            "curve-editor.js",
            "hue-curve.js",
            "browser-resources.js",
            "features/edit-render.js",
            "features/edit-pixels.js",
            "features/precalibration-client.js",
        ):
            page.evaluate(f"(0, eval)({json.dumps((STATIC / script).read_text())})")
        yield page


def test_session_save_during_async_observe_is_deferred_not_dropped(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {SessionFeature} = globalThis.NkcolorSessionFeature;
          let value = {brightness: 0};
          let releaseObserve = null;
          const observeStarted = new Promise(resolve => { releaseObserve = resolve; });
          let finishObserve = null;
          const observeGate = new Promise(resolve => { finishObserve = resolve; });
          const posts = [];

          const session = new SessionFeature({
            clientId: 'win-1',
            saveDelay: 0,
            serializeUpdate: payload => payload,
            reportError: () => {},
            request: async (path, body) => {
              if (!body) {
                return {server_id: 's1', revision: 1, author: 'server', state: {brightness: 0}};
              }
              posts.push(body.state);
              return {server_id: 's1', revision: 2, author: 'win-1', state: body.state};
            },
            sections: {
              doc: {
                snapshot: () => ({...value}),
                apply: saved => { value = {...saved}; },
                observe: async (envelope) => {
                  if (envelope.revision === 99) {
                    releaseObserve();
                    await observeGate;
                  }
                },
              },
            },
          });

          await session.hydrate();
          // User edits value -> dirty = true
          value.brightness = 0.25;
          session.scheduleSave();
          session.cancelPendingSave();

          // A poll arrives and enters async observe() (session.applying === true)
          const pollPromise = session.apply({
            server_id: 's1',
            revision: 99,
            author: 'win-2',
            state: {brightness: 0.9},
          });
          await observeStarted;

          // Save fires WHILE applying === true (during observe)
          const duringObserve = await session.saveNow();
          // Finish observe
          finishObserve();
          const pollOutcome = await pollPromise;

          // Wait one tick for the deferred save to execute
          await new Promise(resolve => setTimeout(resolve, 30));
          return {
            duringObserve,
            pollOutcome,
            dirtyAfter: session.dirty,
            posts,
          };
        })()
        """,
        await_promise=True,
    )
    assert result["duringObserve"] is False
    assert result["pollOutcome"] == "guarded"
    assert result["dirtyAfter"] is False
    assert result["posts"] == [{"brightness": 0.25}]


def test_edit_pixels_base_key_tracks_geometry_when_highlight_recovery_on_and_clear_blocks_stale_base(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {EditPixelsFeature} = globalThis.NkcolorEditPixelsFeature;
          const {ObjectUrlStore} = globalThis.NkcolorBrowserResources;
          const {evaluateCurve, curveFunctionsEqual} = globalThis.NkcolorCurveEditor;
          const {hueCurveIsIdentity} = globalThis.NkcolorHueCurve;
          const liveCanvas = document.createElement('canvas');
          const abortedSignals = [];
          let pendingResolve = null;

          const feature = new EditPixelsFeature({
            elements: {liveCanvas},
            objectUrls: new ObjectUrlStore(),
            curves: {
              evaluate: evaluateCurve,
              curveIsIdentity: pts => curveFunctionsEqual(pts, [[0, 0], [1, 1]]),
              hueCurveIsIdentity,
            },
            services: {
              createBaseImage: () => new Image(),
              basePayload: () => ({
                curves: {red: [[0, 0], [1, 1]], green: [[0, 0], [1, 1]], blue: [[0, 0], [1, 1]]},
                matrix: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                density_bounds: [[0, 1], [0, 1], [0, 1]],
                cms: false,
                highlight_recovery: true,
                geometry: {crop: [0, 0, 0.5, 1]},
              }),
              requestBase: (_payload, options) => new Promise((resolve, reject) => {
                options.signal?.addEventListener('abort', () => {
                  abortedSignals.push(true);
                  const err = new Error('aborted');
                  err.name = 'AbortError';
                  reject(err);
                });
                pendingResolve = resolve;
              }),
              output: () => ({
                curves: {master: [[0, 0], [1, 1]], red: [[0, 0], [1, 1]], green: [[0, 0], [1, 1]], blue: [[0, 0], [1, 1]]},
                balance: [0, 0, 0], temperature: 0, brightness: 0, contrast: 0,
                luminance: 0, saturation: 0, vibrance: 0, hue: 0,
                lch: {lightness: [[0, 0], [1, 1]], chroma: [[0, 0], [1, 1]], hue: [], hue_offset: 0},
                grading: {shadows: [0, 0], midtones: [0, 0], highlights: [0, 0]},
              }),
              geometry: () => ({quarter_turns: 0, flip_horizontal: false, flip_vertical: false, rotation: 0}),
              cropGeometry: () => ({real_crop: [0, 0, 1, 1]}),
              outputSize: (w, h) => [w, h],
              createCanvas: () => document.createElement('canvas'),
              activeId: () => 'cap-1',
              densityBounds: () => null,
              requestProbe: async () => ({capture_id: 'cap-1', density: [0, 0, 0]}),
            },
          });

          const basePayload = {
            curves: {red: [[0, 0], [1, 1]], green: [[0, 0], [1, 1]], blue: [[0, 0], [1, 1]]},
            matrix: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            density_bounds: [[0, 1], [0, 1], [0, 1]],
            cms: false,
          };
          const hrOffA = feature.baseKeyFor({...basePayload, highlight_recovery: false, geometry: {crop: [0, 0, 0.5, 1]}});
          const hrOffB = feature.baseKeyFor({...basePayload, highlight_recovery: false, geometry: {crop: [0.5, 0, 1, 1]}});
          const hrOnA = feature.baseKeyFor({...basePayload, highlight_recovery: true, geometry: {crop: [0, 0, 0.5, 1]}});
          const hrOnB = feature.baseKeyFor({...basePayload, highlight_recovery: true, geometry: {crop: [0.5, 0, 1, 1]}});

          // Start a base request, then clear() before it finishes: signal must abort
          // and a stale client base stamped BEFORE clear() must be rejected.
          const staleStamp = feature.requestStamp();
          const inFlight = feature.ensureBase(false);
          feature.clear();
          const inFlightResult = await inFlight;
          const staleAccepted = feature.acceptClientBase(
            {rgba: new Uint8Array(16).buffer, width: 2, height: 2},
            'old-key',
            {requestedAt: staleStamp, exact: true},
          );
          const freshAccepted = feature.acceptClientBase(
            {rgba: new Uint8Array(16).buffer, width: 2, height: 2},
            'new-key',
            {requestedAt: feature.requestStamp(), exact: true},
          );

          return {
            hrOffSame: hrOffA === hrOffB,
            hrOnSame: hrOnA === hrOnB,
            hrToggleDifferent: hrOffA !== hrOnA,
            abortedCount: abortedSignals.length,
            inFlightResult,
            staleAccepted,
            freshAccepted,
          };
        })()
        """,
        await_promise=True,
    )
    assert result["hrOffSame"] is True
    assert result["hrOnSame"] is True
    assert result["hrToggleDifferent"] is True
    assert result["abortedCount"] == 1
    assert result["inFlightResult"] is False
    assert result["staleAccepted"] is False
    assert result["freshAccepted"] is True


def test_precalibration_client_clear_sources_resets_full_source_and_blocks_stale_fetch(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {PrecalibrationClientRenderer} = globalThis.NkcolorPrecalibrationClient;
          const {WorkerPool} = globalThis.NkcolorBrowserResources;
          let releaseFetch = null;
          const fetchStarted = new Promise(resolve => { releaseFetch = resolve; });
          let finishFetch = null;
          const fetchGate = new Promise(resolve => { finishFetch = resolve; });
          let poolRuns = 0;

          class FakePool {
            constructor() {}
            affinityIndex() { return 0; }
            run() { poolRuns += 1; return Promise.resolve({}); }
            close() {}
          }

          const renderer = new PrecalibrationClientRenderer({
            components: {WorkerPool: FakePool},
            workerCount: 1,
            createWorker: () => ({}),
            request: async () => {
              releaseFetch();
              await fetchGate;
              return {
                headers: {
                  get: name => ({
                    'X-Nkcolor-Shape': '2,2,3',
                    'X-Nkcolor-Native-Bits': '14',
                    'X-Nkcolor-Captured-Exposures': '1,1,1',
                  }[name] || null),
                },
                arrayBuffer: async () => new Uint16Array(12).buffer,
              };
            },
            serializers: {source: x => x, model: x => x, capture: x => x, reference: x => x},
            cleanGeometry: g => g,
            defaultOutput: {},
            factories: {
              createCanvas: () => document.createElement('canvas'),
              createImageData: (d, w, h) => new ImageData(d, w, h),
            },
          });

          const loading = renderer._source('cap-1', 'cap-1:h1:full:raw', {}, 'full', false, 'cap-1');
          await fetchStarted;
          const hadFullSourceBeforeClear = renderer._fullSource !== null;
          renderer.clearSources('reset');
          const fullSourceAfterClear = renderer._fullSource;
          finishFetch();
          let rejected = false;
          try { await loading; } catch (_) { rejected = true; }

          return {
            hadFullSourceBeforeClear,
            fullSourceAfterClear,
            rejected,
            poolRuns,
            cacheSize: renderer.sourceCacheSize,
          };
        })()
        """,
        await_promise=True,
    )
    assert result["hadFullSourceBeforeClear"] is True
    assert result["fullSourceAfterClear"] is None
    assert result["rejected"] is True
    assert result["poolRuns"] == 0
    assert result["cacheSize"] == 0


def test_crop_mode_guards_render_overwrite_and_debug_crop_base_key(browser):
    """Entering Crop & Rotate must ignore stale /api/render display responses and
    must not invalidate the Highlight Recovery base key on debug_crop toggles."""
    result = browser.evaluate(
        """
        (async () => {
          // 1. EditRenderFeature must not publish a cropped display render or
          // clear cropEditing while crop mode is active.
          let published = 0, cropCleared = 0;
          const body = document.createElement('div');
          const liveCanvas = document.createElement('canvas');
          const imageFrame = document.createElement('div');
          imageFrame.classList.add('live');
          const emptyPreview = document.createElement('div');
          const viewLabel = document.createElement('div');
          const timing = document.createElement('div');
          const objectUrls = { set: () => 'blob:x', delete: () => {} };
          let cropActive = false;
          let resolveFetch;
          const render = new NkcolorEditRenderFeature.EditRenderFeature({
            elements: { body, liveCanvas, imageFrame, emptyPreview, viewLabel, timing },
            objectUrls,
            services: {
              isAvailable: () => true,
              activeId: () => 'cap-1',
              clearRaw: () => {},
              payloadFor: () => ({}),
              serializePayload: x => x,
              requestRender: () => new Promise(resolve => { resolveFetch = resolve; }),
              setCropGeometry: () => {},
              publishDisplay: () => { published += 1; },
              setCropEditing: value => { if (!value) cropCleared += 1; },
              isCropEditing: () => cropActive,
              setStatus: () => {},
              recordPerformance: () => {},
              createImage: () => new Image(),
            },
          });
          render.queue('display', false);
          // User opens Crop & Rotate while /api/render is still in flight.
          cropActive = true;
          resolveFetch({
            headers: { get: () => null },
            blob: async () => new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' }),
          });
          await render.whenIdle();

          // 2. EditPixelsFeature._baseRequestKey must ignore debug_crop when
          // highlight_recovery is true.
          const pixels = new NkcolorEditPixelsFeature.EditPixelsFeature({
            elements: { liveCanvas, liveContainer: imageFrame },
            objectUrls,
            curves: { evaluate: () => 0, curveIsIdentity: () => true, hueCurveIsIdentity: () => true },
            services: {
              createBaseImage: () => new Image(),
              basePayload: () => ({}),
              requestBase: async () => ({}),
              output: () => ({}),
              geometry: () => ({}),
              cropGeometry: () => ({}),
              outputSize: (w, h) => [w, h],
              createCanvas: () => document.createElement('canvas'),
              activeId: () => 'cap-1',
              densityBounds: () => null,
              requestProbe: async () => ({}),
            },
          });
          const pFalse = {
            highlight_recovery: true,
            geometry: { crop: [0.1, 0.1, 0.9, 0.9], rotation: 2, debug_crop: false },
          };
          const pTrue = {
            highlight_recovery: true,
            geometry: { crop: [0.1, 0.1, 0.9, 0.9], rotation: 2, debug_crop: true },
          };
          const sameKeyOnDebugToggle = pixels._baseRequestKey(pFalse, false) === pixels._baseRequestKey(pTrue, false);

          return {
            published,
            cropCleared,
            stillLive: imageFrame.classList.contains('live'),
            sameKeyOnDebugToggle,
          };
        })()
        """,
        await_promise=True,
    )
    assert result == {
        "published": 0,
        "cropCleared": 0,
        "stillLive": True,
        "sameKeyOnDebugToggle": True,
    }


def test_session_save_sends_only_changed_frame_edits(browser):
    """POST /api/ui-state must omit unchanged frame_edits entries from both
    base_state and state so large rolls do not upload 100 KB on every edit."""
    result = browser.evaluate(
        """
        (async () => {
          const sent = [];
          let current = {
            edit: {brightness: 0},
            frame_edits: {
              'capture:a': {output: {brightness: 1}},
              'capture:b': {output: {brightness: 2}},
              'capture:c': {output: {brightness: 3}},
            },
          };
          const session = new NkcolorSessionFeature.SessionFeature({
            clientId: 'client-1',
            serializeUpdate: x => x,
            reportError: () => {},
            activity: {renderServerRender: () => {}, renderWork: () => {}},
            request: async (url, body) => {
              if (!body) {
                return {server_id: 'srv-1', revision: 10, author: 'srv', state: current};
              }
              sent.push(body);
              return {server_id: 'srv-1', revision: 11, author: 'client-1', state: current};
            },
            sections: {
              edit: {
                snapshot: () => ({edit: current.edit}),
                observe: () => {},
                apply: s => { if (s.edit) current.edit = s.edit; },
              },
              frame_edits: {
                snapshot: () => ({frame_edits: current.frame_edits}),
                observe: () => {},
                apply: s => { if (s.frame_edits) current.frame_edits = s.frame_edits; },
              },
            },
          });
          await session.hydrate();
          current = {
            ...current,
            frame_edits: {
              ...current.frame_edits,
              'capture:b': {output: {brightness: 99}},
            },
          };
          session.scheduleSave();
          await session.saveNow();
          return {
            baseKeys: Object.keys(sent[0].base_state.frame_edits),
            stateKeys: Object.keys(sent[0].state.frame_edits),
            newBrightness: sent[0].state.frame_edits['capture:b'].output.brightness,
          };
        })()
        """,
        await_promise=True,
    )
    assert result == {
        "baseKeys": ["capture:b"],
        "stateKeys": ["capture:b"],
        "newBrightness": 99,
    }


def test_precal_client_aborts_waiting_area_check_and_deduplicates_benchmark(browser):
    """Safari deadlock regression (2026-12-10): concurrent benchmarkEnvironment
    calls must share one promise, and a render waiting in _areaWaiters must
    reject promptly on AbortSignal instead of blocking EditFeature's selection
    queue forever."""
    result = browser.evaluate(
        """
        (async () => {
          const {PrecalibrationClientRenderer} = globalThis.NkcolorPrecalibrationClient;
          let workerCreates = 0;
          const renderer = new PrecalibrationClientRenderer({
            components: {
              WorkerPool: class FakePool {
                run() { return new Promise(() => {}); }
                close() {}
              },
            },
            workerCount: 2,
            createWorker: () => {
              workerCreates += 1;
              return {
                postMessage(msg) {
                  setTimeout(() => {
                    this.onmessage?.({
                      data: {job: msg.job, backend: msg.backend, elapsedMs: 1, checksum: 166637},
                    });
                  }, 15);
                },
                terminate() {},
              };
            },
            request: async () => ({ok: true, headers: {get: () => null}, arrayBuffer: async () => new ArrayBuffer(0)}),
            serializers: {source: x => x, model: x => x, capture: x => x, reference: x => x},
            cleanGeometry: g => g,
            defaultOutput: {},
            factories: {
              createCanvas: () => document.createElement('canvas'),
              createImageData: (d, w, h) => new ImageData(d, w, h),
            },
          });

          // 1. Concurrent benchmarkEnvironment calls must deduplicate into one run
          const [env1, env2] = await Promise.all([
            renderer.benchmarkEnvironment('http://example.test'),
            renderer.benchmarkEnvironment('http://example.test'),
          ]);
          const benchCalls = workerCreates;

          // 2. While another render holds _checking['editorCms'], aborting a waiting
          // render must reject immediately with AbortError and clean up _areaWaiters.
          renderer._checking.editorCms = true;
          const controller = new AbortController();
          const waiting = renderer._renderRgbaOnce(
            {id: 'cap-1', scan_hash: 'h1', nikon_available: true},
            {cms: true},
            {area: 'editor', quality: 'display', applyGeometry: false, signal: controller.signal},
          );
          await new Promise(r => setTimeout(r, 10));
          const waitersBeforeAbort = renderer._areaWaiters.editorCms.length;
          controller.abort();
          let abortedName = null;
          try { await waiting; } catch (error) { abortedName = error?.name || String(error); }
          const waitersAfterAbort = renderer._areaWaiters.editorCms.length;

          return {
            sameBackend: env1.backend === env2.backend,
            benchCalls,
            waitersBeforeAbort,
            waitersAfterAbort,
            abortedName,
          };
        })()
        """,
        await_promise=True,
    )
    assert result["sameBackend"] is True
    # workerCount=2 => 1 + 2 (cpu) + 1 (gpu) = 4 workers total, NOT 8!
    assert result["benchCalls"] == 4
    assert result["waitersBeforeAbort"] == 1
    assert result["waitersAfterAbort"] == 0
    assert result["abortedName"] == "AbortError"

