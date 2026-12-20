(function (root) {
  'use strict';

  /** The edit's 0 to 1 curves over ``bounds`` (``static/density-curves.js``). */
  function curvesFor(edit, bounds) {
    return root.NkcolorDensityCurves ? root.NkcolorDensityCurves.curvesFor(edit, bounds) : edit.curves;
  }

  /** The server's density bounds for a model, and the edit's curves over them. */
  function curvesAndBounds(edit, response) {
    const densityBounds = JSON.parse(response.headers.get('X-Nkcolor-Density-Bounds') || 'null');
    return {densityBounds, curves: curvesFor(edit, densityBounds)};
  }

  const BENCHMARK_CHECKSUM = 166637;

  function requireFunction(value, name) {
    if (typeof value !== 'function') throw new TypeError(`PrecalibrationClientRenderer needs ${name}.`);
    return value;
  }

  function requireComponent(value, name) {
    if (typeof value !== 'function') throw new TypeError(`PrecalibrationClientRenderer needs the ${name} component.`);
    return value;
  }

  function parseNumbers(response, name) {
    return (response.headers.get(name) || '').split(',').filter(Boolean).map(Number);
  }

  function abortError() {
    const error = new Error('The render was cancelled.');
    error.name = 'AbortError';
    return error;
  }

  function buffersEqual(first, second) {
    if (first.byteLength !== second.byteLength) return false;
    const a = new Uint8Array(first), b = new Uint8Array(second);
    for (let index = 0; index < a.length; index += 1) if (a[index] !== b[index]) return false;
    return true;
  }

  function identityGeometry() {
    return {
      quarter_turns: 0,
      flip_horizontal: false,
      flip_vertical: false,
      rotation: 0,
      crop: [0, 0, 1, 1],
      crop_modified: false,
      autocrop: false,
      autocrop_buffer: 0,
    };
  }

  function now() {
    return root.performance ? root.performance.now() : Date.now();
  }

  // Server compute time from `Server-Timing: compute;dur=12.3`, or NaN.
  function serverComputeMs(response) {
    const header = response?.headers?.get?.('Server-Timing') || '';
    const match = /(?:^|,)\s*compute;dur=([0-9.]+)/.exec(header);
    return match ? Number(match[1]) : Number.NaN;
  }

  class PrecalibrationClientRenderer {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('PrecalibrationClientRenderer options must be an object.');
      }
      const components = options.components || {};
      this._WorkerPool = requireComponent(components.WorkerPool, 'WorkerPool');
      this._workerCount = Math.max(1, Number(options.workerCount) || 1);
      this._selectedWorkerCount = this._workerCount;
      this._createWorker = requireFunction(options.createWorker, 'createWorker');
      this._workerSupported = options.workerSupported === undefined
        ? typeof root.Worker === 'function'
        : Boolean(options.workerSupported);
      this._request = requireFunction(options.request, 'request');
      const serializers = options.serializers || {};
      this._serializeSource = requireFunction(serializers.source, 'the source serializer');
      this._serializeModel = requireFunction(serializers.model, 'the model serializer');
      this._serializeCapture = typeof serializers.capture === 'function'
        ? serializers.capture
        : null;
      this._serializeReference = typeof serializers.reference === 'function'
        ? serializers.reference
        : null;
      this._cleanGeometry = requireFunction(options.cleanGeometry, 'cleanGeometry');
      // True when the frame's roll conversion (test chart grey line or film
      // process correction) changes the raw negative: the server renders it.
      this._requiresServer = typeof options.requiresServer === 'function'
        ? options.requiresServer : () => false;
      if (!options.defaultOutput || typeof options.defaultOutput !== 'object') {
        throw new TypeError('PrecalibrationClientRenderer needs the default output.');
      }
      this._defaultOutput = JSON.stringify(options.defaultOutput);
      // The Edit output controls on a rendered image (the Edit preview's own
      // pixel math), so a thumbnail with edits renders here too.
      this._applyOutput = typeof options.applyOutput === 'function' ? options.applyOutput : null;
      // The one whole-scan source kept for the Full detail preview.
      this._fullSource = null;
      const factories = options.factories || {};
      this._createCanvas = requireFunction(factories.createCanvas, 'the canvas factory');
      this._createImageData = requireFunction(factories.createImageData, 'the ImageData factory');
      this._storage = options.storage || null;
      this._clientBuild = String(options.clientBuild || 'development');
      this._status = typeof options.status === 'function' ? options.status : () => {};
      this._report = typeof options.report === 'function' ? options.report : () => {};
      this._forceClient = Boolean(options.forceClient);
      // Client hardware acceleration (a function, so a preference change
      // applies to the next render).
      this._hardwareAcceleration = typeof options.hardwareAcceleration === 'function'
        ? options.hardwareAcceleration
        : () => options.hardwareAcceleration !== false;
      this._sourceCache = new Map();
      this._sourceTimings = new Map();
      this._contextCache = new Map();
      this._assetCache = new Map();
      this._loadedAssets = new Set();
      this._cml4AssetCache = new Map();
      this._cml4Wasm = null;
      this._loadedCml4Assets = new Set();
      this._lightCache = new Map();
      this._loadedLight = new Set();
      this._sourceCacheBytes = 0;
      this._contextCacheBytes = 0;
      this._sourceGeneration = 0;
      this._pool = null;
      this._disposed = false;
      this._environment = null;
      this._areaDecisions = {precal: null, editor: null, precalCms: null, editorCms: null};
      this._areaWaiters = {precal: [], editor: [], precalCms: [], editorCms: []};
      // The area whose browser test runs now. One test runs per area; other
      // renders wait for its decision (2026-11-21: 15 Pre-cal cards each
      // ran the test, a server render and a browser render each).
      this._checking = {precal: false, editor: false, precalCms: false, editorCms: false};
      // A result that differs once is tested again before "server" is saved:
      // the saved decision lasts, and one unexplained mismatch (a race) must
      // not send the area to the server for good (2026-11-21).
      this._mismatches = {precal: 0, editor: 0, precalCms: 0, editorCms: 0};
      this._decisionKey = '';
      this._preloadTail = Promise.resolve();
    }

    get sourceCacheSize() { return this._sourceCache.size; }
    get sourceCacheBytes() { return this._sourceCacheBytes; }
    get contextCacheBytes() { return this._contextCacheBytes; }
    get decision() { return this._areaDecisions.editor; }
    get forceClient() { return this._forceClient; }

    // One row per area for the Preferences readout. Times in ms, sizes in bytes.
    performance() {
      const environment = this._environment || {};
      return ['precal', 'precalCms', 'editor', 'editorCms'].map(area => ({
        area,
        measured: typeof environment[`${area}ServerMs`] === 'number',
        exact: environment[`${area}Exact`] ?? null,
        inUse: this._effectiveDecision(area),
        server: {
          totalMs: environment[`${area}ServerMs`] ?? null,
          computeMs: environment[`${area}ServerComputeMs`] ?? null,
          transferMs: environment[`${area}ServerTransferMs`] ?? null,
          bytes: environment[`${area}ServerBytes`] ?? null,
        },
        device: {
          totalMs: environment[`${area}BrowserMs`] ?? null,
          computeMs: environment[`${area}BrowserComputeMs`] ?? null,
          downloadMs: environment[`${area}DownloadMs`] ?? null,
          downloadBytes: environment[`${area}DownloadBytes`] ?? null,
        },
      }));
    }

    _effectiveDecision(key) {
      const automatic = this._areaDecisions[key] ?? null;
      if (this._forceClient && automatic === 'server' && this._environment?.[`${key}Exact`] === true) {
        return 'client';
      }
      return automatic;
    }

    decisionFor(area, cms = false) {
      return this._effectiveDecision(cms ? `${area}Cms` : area);
    }

    setForceClient(value) {
      this._forceClient = Boolean(value);
      this._showDecision('override');
      return this._forceClient;
    }

    eligible(item, edit, enabled) {
      return Boolean(
        enabled
        && this._workerSupported
        && item?.nikon_available
        // Highlight recovery, the manual colour balance, the LS-8000 clip, the
        // shadow roll-off and the film process correction render here from
        // the server's model (_needsServerModel).
        // The browser cannot build the color fringe correction; it renders on the server.
        && !this._serverOnlySteps(edit)
        // The server rotates the source (as the browser test's reference
        // does); the Edit output controls run on the rendered image.
        && (JSON.stringify(edit?.output) === this._defaultOutput || Boolean(this._applyOutput))
        && this.decisionFor('precal', Boolean(edit?.cms)) !== 'server',
      );
    }

    // The steps the browser cannot run: the colour fringe correction,
    // Digital GEM, ROC, DEE and infrared dust removal. The server's
    // thumbnails apply them too, so a thumbnail with one of them renders on
    // the server.
    _serverOnlySteps(edit) {
      const enhancement = edit?.enhancement || {};
      const dee = enhancement.dee || {};
      return Boolean(
        edit?.fringe_correction === true
        || Number(enhancement.gem || 0)
        || Number(enhancement.roc || 0)
        || dee.enabled
        || (edit?.infrared_dust && edit.infrared_dust !== 'off')
        || edit?.optical_dust_detect === true
        || (Array.isArray(edit?.dust_strokes) && edit.dust_strokes.length > 0),
      );
    }

    editorEligible(item, edit) {
      return Boolean(
        this._serializeCapture
        && this._workerSupported
        && item?.nikon_available
        // The server's model brings the steps of _needsServerModel.
        && !this._serverOnlySteps(edit)
        // Full detail renders the whole scan here, strip by strip.
        && this.decisionFor('editor', Boolean(edit?.cms)) !== 'server',
      );
    }

    // A frame whose Nikon frame setup the browser cannot build: the server
    // builds it (and the highlight white point) and the browser runs every
    // pixel step (user direction, 2026-11-18: "i have the setting to do it on
    // the client. it should do it on the client").
    _needsServerModel(item, edit) {
      return Boolean(
        edit?.highlight_recovery
        || edit?.inversion_balance?.nikon === false
        // A saved frame edit does not tell the scanner; the clip has no
        // effect off the LS-8000.
        || edit?.ls5000_black?.clip === true
        || edit?.shadow_rolloff === true
        || this._requiresServer(item),
      );
    }

    async benchmarkEnvironment(namespace = '') {
      if (this._disposed || !this._workerSupported) {
        this._environment = {backend: 'server', workerCount: 0};
        this._status('Client processing: unavailable. The server will process images.');
        return this._environment;
      }
      const decisionKey = [
        // v6 (2026-11-21): drops decisions saved by tests that raced a restart or a
        // roll change.
        'nkcolor-client-processing-v6',
        this._clientBuild,
        String(namespace),
        String(root.navigator?.userAgent || ''),
      ].join(':');
      if (this._environment && this._decisionKey === decisionKey) return this._environment;
      if (this._benchmarkPromise && this._benchmarkKey === decisionKey) return this._benchmarkPromise;
      this._decisionKey = decisionKey;
      this._benchmarkKey = decisionKey;
      const run = (async () => {
      try {
        const saved = JSON.parse(this._storage?.getItem(this._decisionKey) || 'null');
        if (['cpu', 'gpu'].includes(saved?.backend) && Number.isInteger(saved.workerCount)) {
          this._environment = saved;
          this._selectedWorkerCount = Math.max(1, Math.min(this._workerCount, saved.workerCount));
          this._areaDecisions = {
            precal: saved.areaDecisions?.precal || null,
            editor: saved.areaDecisions?.editor || null,
            precalCms: saved.areaDecisions?.precalCms || null,
            editorCms: saved.areaDecisions?.editorCms || null,
          };
          this._showDecision('cached');
          return this._environment;
        }
      } catch {}
      this._status('Client processing: testing browser CPU and compute shader…');
      const jobs = Math.max(2, this._workerCount);
      const cpuCandidates = [];
      for (let workers = 1; workers <= this._workerCount; workers += 1) {
        cpuCandidates.push(await this._temporaryBenchmark(workers, jobs, 'cpu'));
      }
      const single = cpuCandidates[0];
      if (single.checksum !== BENCHMARK_CHECKSUM) {
        this._environment = {backend: 'server', workerCount: 0, exact: false};
        this._areaDecisions = {precal: 'server', editor: 'server', precalCms: 'server', editorCms: 'server'};
        this._saveDecision();
        this._showDecision('measured');
        return this._environment;
      }
      if (cpuCandidates.some(candidate => candidate.checksum !== single.checksum)) {
        this._environment = {backend: 'server', workerCount: 0, exact: false};
        this._areaDecisions = {precal: 'server', editor: 'server', precalCms: 'server', editorCms: 'server'};
        this._saveDecision();
        this._showDecision('measured');
        return this._environment;
      }
      const fastestCpu = cpuCandidates.reduce(
        (best, candidate) => candidate.elapsedMs < best.elapsedMs ? candidate : best,
      );
      let gpu = null;
      try {
        gpu = await this._temporaryBenchmark(1, jobs, 'gpu');
        if (gpu.checksum !== single.checksum) gpu = null;
      } catch {}
      const backend = gpu && gpu.elapsedMs < fastestCpu.elapsedMs ? 'gpu' : 'cpu';
      this._selectedWorkerCount = backend === 'gpu' ? 1 : fastestCpu.workerCount;
      this._environment = {
        backend,
        workerCount: this._selectedWorkerCount,
        singleMs: single.elapsedMs,
        parallelMs: fastestCpu.elapsedMs,
        workerTimings: cpuCandidates.map(candidate => ({
          workers: candidate.workerCount,
          elapsedMs: candidate.elapsedMs,
        })),
        computeShader: gpu ? {elapsedMs: gpu.elapsedMs, exact: true} : 'unavailable',
      };
      this._saveDecision();
      this._showDecision('measured');
      return this._environment;
      })();
      this._benchmarkPromise = run;
      try {
        return await run;
      } finally {
        if (this._benchmarkPromise === run) this._benchmarkPromise = null;
      }
    }

    async render(item, edit, _generation, options = {}) {
      if (this._disposed) throw new Error('Precalibration client renderer is disposed.');
      if (!this._serializeCapture) return this._legacyRender(item, edit, options);
      const started = root.performance ? root.performance.now() : Date.now();
      const result = await this._renderRgba(item, edit, {
        signal: options?.signal,
        geometry: edit.geometry,
        quality: 'display',
        applyGeometry: true,
        area: 'precal',
        serverSource: options.serverSource,
        onPreview: typeof options.onPreview === 'function' ? preview => {
          this._thumbnailBlob(this._edited(preview.rgba, edit), preview.width, preview.height, 480).then(blob => {
            if (blob) options.onPreview(blob);
          }, () => {});
        } : null,
      });
      if (result.pendingDecision && this._effectiveDecision(result.decisionArea) !== 'client') {
        const server = await result.serverResult;
        const serverBlob = await this._thumbnailBlob(this._edited(server.rgba, edit), server.width, server.height, 480);
        if (!serverBlob) throw new Error('The client preview could not be encoded.');
        return serverBlob;
      }
      const blob = await this._thumbnailBlob(this._edited(result.rgba, edit), result.width, result.height, 480);
      if (!blob) throw new Error('The client preview could not be encoded.');
      return blob;
    }

    async renderEditor(item, edit, options = {}) {
      if (!this.editorEligible(item, edit)) return null;
      const pixels = Number(edit.edit_preview_pixels) || 1800;
      const full = String(edit.preview_resolution || 'fast') === 'full';
      const quality = full ? 'full' : pixels <= 280 ? 'draft' : 'display';
      // The browser test compares with a server render of the same size. A
      // whole scan is too large for that, so the test runs on the preview
      // size first.
      if (full && this._effectiveDecision(edit.cms ? 'editorCms' : 'editor') === null) {
        await this.renderEditor(item, {...edit, preview_resolution: 'fast'}, {signal: options.signal});
        if (!this.editorEligible(item, edit)) return null;
      }
      const started = root.performance ? root.performance.now() : Date.now();
      let result;
      try {
        result = await this._renderRgba(item, edit, {
          signal: options.signal,
          geometry: identityGeometry(),
          quality,
          applyGeometry: false,
          area: 'editor',
          unclippedHighlight: Boolean(edit.highlight_recovery),
          onPreview: !full && typeof options.onPreview === 'function' && this.decisionFor('editor', Boolean(edit.cms)) === 'client'
            ? options.onPreview
            : null,
        });
      } catch (error) {
        if (error?.name === 'AbortError') throw error;
        this._renderFailed(edit.cms ? 'editorCms' : 'editor');
        return null;
      }
      if (result.pendingDecision && this._effectiveDecision(result.decisionArea) !== 'client') {
        return {...(await result.serverResult), serverFallback: true};
      }
      // A test that decided nothing already holds the server's picture
      if (result.serverFallback) return result;
      if (this.decisionFor('editor', Boolean(edit.cms)) !== 'client') return null;
      return result;
    }

    preload(item, edit) {
      if (this._disposed || !this.editorEligible(item, {...edit, preview_resolution: 'fast'})) {
        return Promise.resolve(false);
      }
      const operation = () => this._prepareFrame(item, {
        geometry: edit.geometry,
        quality: 'display',
        applyGeometry: true,
      }, edit).then(() => true);
      const decisionArea = edit.cms ? 'precalCms' : 'precal';
      const afterDecision = () => this._effectiveDecision(decisionArea) === null
        ? new Promise(resolve => this._areaWaiters[decisionArea].push(resolve))
        : Promise.resolve(this._effectiveDecision(decisionArea));
      this._preloadTail = this._preloadTail.catch(() => false).then(afterDecision).then(
        decision => decision === 'client' ? operation() : false,
      );
      return this._preloadTail;
    }

    clearSources(reason = 'client pixel cache cleared') {
      this._sourceGeneration += 1;
      if (this._pool) this._pool.close(reason);
      this._pool = null;
      this._fullSource = null;
      this._sourceCache.clear();
      this._sourceTimings.clear();
      this._contextCache.clear();
      this._loadedAssets.clear();
      this._loadedCml4Assets.clear();
      this._loadedLight.clear();
      this._sourceCacheBytes = 0;
      this._contextCacheBytes = 0;
      this._preloadTail = Promise.resolve();
    }

    setMemoryLimit() {
      return Number.POSITIVE_INFINITY;
    }

    dispose() {
      if (this._disposed) return;
      this.clearSources('renderer disposed');
      this._assetCache.clear();
      this._lightCache.clear();
      this._cml4AssetCache.clear();
      this._disposed = true;
    }

    _workerPool() {
      if (!this._pool) {
        this._pool = new this._WorkerPool({
          size: this._selectedWorkerCount,
          createWorker: this._createWorker,
        });
      }
      return this._pool;
    }

    _affinity(captureId) {
      // The frame's own key: a worker count chosen after the pool started
      // must not send a frame's render to a worker that never loaded it
      // (2026-11-19: "The client frame is not loaded").
      return String(captureId);
    }

    async _temporaryBenchmark(workerCount, totalJobs, backend) {
      const workers = Array.from({length: workerCount}, () => this._createWorker());
      const started = root.performance ? root.performance.now() : Date.now();
      try {
        const results = await Promise.all(workers.map((worker, index) => new Promise((resolve, reject) => {
          const job = index + 1;
          const repeats = Math.floor(totalJobs / workerCount) + (index < totalJobs % workerCount ? 1 : 0);
          worker.onmessage = event => event.data?.error
            ? reject(new Error(String(event.data.error)))
            : resolve(event.data);
          worker.onerror = event => reject(new Error(event.message || 'browser worker failed'));
          worker.postMessage({job, action: 'benchmark', backend, pixels: 262144, repeats});
        })));
        const checksum = results[0]?.checksum;
        if (results.some(result => result.backend !== backend || result.checksum !== checksum)) {
          throw new Error('Browser workers did not return the same result.');
        }
        return {workerCount, elapsedMs: (root.performance ? root.performance.now() : Date.now()) - started, checksum};
      } finally {
        for (const worker of workers) worker.terminate();
      }
    }

    _saveDecision() {
      if (!this._decisionKey || !this._storage || !this._environment) return;
      try {
        this._storage.setItem(this._decisionKey, JSON.stringify({
          ...this._environment,
          areaDecisions: this._areaDecisions,
        }));
      } catch {}
    }

    _showDecision(source) {
      const environment = this._environment;
      if (!environment) return;
      this._report(this.performance());
      if (environment.backend === 'server') {
        this._status(`Client processing: reference check failed (${source}). The server is selected.`);
        return;
      }
      const mode = environment.workerCount > 1
        ? `${environment.workerCount} browser workers`
        : 'one browser worker';
      const backend = environment.backend === 'gpu' ? 'compute shader' : mode;
      const wasmTime = typeof this._environment.cml4WasmMs === 'number'
        ? this._environment.cml4WasmMs
        : Number.NaN;
      const cml4 = this._environment.cml4Implementation
        ? ` CML4: ${this._environment.cml4Implementation} `
          + `(${Number.isFinite(wasmTime) ? `${wasmTime.toFixed(1)} ms WebAssembly` : 'WebAssembly unavailable'}, `
          + `${Number(this._environment.cml4JavascriptMs).toFixed(1)} ms JavaScript).`
        : '';
      this._status(`Client processing: ${backend} selected (${source}).${cml4}`);
    }

    // A cache clear (a roll film change, the client switch) can land while a
    // render runs; its worker then no longer holds the frame. The render
    // loads the frame again and runs once more.
    async _renderRgba(item, edit, options) {
      try {
        return await this._renderRgbaOnce(item, edit, options);
      } catch (error) {
        if (error?.name === 'AbortError' || !/client frame is not loaded/.test(String(error?.message))) throw error;
        return this._renderRgbaOnce(item, edit, options);
      }
    }

    async _renderRgbaOnce(item, edit, options) {
      if (!this._environment) await this.benchmarkEnvironment(root.location?.origin || '');
      const area = options.area || 'precal';
      const decisionArea = edit.cms ? `${area}Cms` : area;
      if (this._effectiveDecision(decisionArea) === 'server') {
        const message = `The browser ${area === 'precal' ? 'Pre-cal' : 'Edit'} render does not match the server, so the server renders this image.`;
        console.error(message, {area, decisionArea, image: item?.image});
        throw new Error(message);
      }
      let pendingDecision = this._effectiveDecision(decisionArea) === null;
      while (pendingDecision && this._checking[decisionArea]) {
        await new Promise((resolve, reject) => {
          const signal = options.signal;
          if (signal?.aborted) {
            reject(abortError());
            return;
          }
          const waiters = this._areaWaiters[decisionArea];
          let onAbort = null;
          const finish = value => {
            if (onAbort && signal) signal.removeEventListener('abort', onAbort);
            resolve(value);
          };
          if (signal) {
            onAbort = () => {
              const index = waiters.indexOf(finish);
              if (index >= 0) waiters.splice(index, 1);
              reject(abortError());
            };
            signal.addEventListener('abort', onAbort, {once: true});
          }
          waiters.push(finish);
        });
        if (options.signal?.aborted) throw abortError();
        if (this._effectiveDecision(decisionArea) === 'server') {
          throw new Error(`The browser ${area === 'precal' ? 'Pre-cal' : 'Edit'} render does not match the server, so the server renders this image.`);
        }
        pendingDecision = this._effectiveDecision(decisionArea) === null;
      }
      if (pendingDecision) this._checking[decisionArea] = true;
      const serverResult = pendingDecision
        ? this._measureServer(item, edit, options).then(
          server => ({server}),
          error => ({error}),
        )
        : null;
      let prepared;
      try {
        const preparePromise = this._prepareFrame(item, options, edit);
        const signal = options.signal;
        if (signal) {
          prepared = await new Promise((resolve, reject) => {
            if (signal.aborted) {
              reject(abortError());
              return;
            }
            const onAbort = () => reject(abortError());
            signal.addEventListener('abort', onAbort, {once: true});
            preparePromise.then(
              value => { signal.removeEventListener('abort', onAbort); resolve(value); },
              error => { signal.removeEventListener('abort', onAbort); reject(error); },
            );
          });
        } else {
          prepared = await preparePromise;
        }
      } catch (error) {
        if (pendingDecision) this._checkEnded(decisionArea);
        throw error;
      }
      const serverModel = this._needsServerModel(item, edit);
      if (pendingDecision) {
        return this._measureBuilder(item, edit, prepared, options.signal, serverResult, decisionArea, serverModel);
      }
      if (serverModel) return this._runServerModel(item, edit, prepared.sourceKey, options.signal, null, null, false, Boolean(options.unclippedHighlight));
      if (this._effectiveDecision(decisionArea) === 'client') {
        return this._runLocal(item.id, prepared.sourceKey, edit, options.signal, false, options.onPreview || null);
      }
      return this._runServerModel(item, edit, prepared.sourceKey, options.signal);
    }

    // The browser test: the same render in the browser and on the server.
    // It decides the area here, so a caller that stops early cannot leave
    // the other renders waiting.
    async _measureBuilder(item, edit, prepared, signal, serverResult, decisionArea, serverModel = false) {
      let local;
      let server;
      const localStarted = now();
      try {
        const localPromise = (serverModel
          ? this._runServerModel(item, edit, prepared.sourceKey, signal, null, null, true)
          : this._runLocal(item.id, prepared.sourceKey, edit, signal, true))
          .then(result => ({...result, computeMs: now() - localStarted}));
        const [localResult, measured] = await Promise.all([localPromise, serverResult]);
        if (measured.error) throw measured.error;
        local = localResult;
        server = measured.server;
      } catch (error) {
        this._renderFailed(decisionArea);
        throw error;
      }
      // The server's frame setup and its reference came from different
      // roll states (a light or film change landed between them): the test
      // says nothing, so the next render runs it again.
      if (local.revision !== undefined && (
        local.revision !== server.revision || local.revision === 'changing'
      )) {
        this._renderFailed(decisionArea);
        return {...server, pendingDecision: false, serverFallback: true};
      }
      const exact = buffersEqual(local.tables, server.tables)
        && buffersEqual(local.rgba, server.rgba);
      if (!exact && this._mismatches[decisionArea] < 1) {
        this._mismatches[decisionArea] += 1;
        this._checkEnded(decisionArea);
        return {...server, pendingDecision: false, serverFallback: true};
      }
      const result = {
        ...local,
        exact,
        pendingDecision: true,
        decisionArea,
        download: this._sourceTimings.get(prepared.sourceKey) || null,
        serverResult: Promise.resolve(server),
      };
      this._finishAreaDecision(decisionArea, exact, now() - localStarted, server.elapsedMs, result, server);
      return result;
    }

    async _measureServer(item, edit, options) {
      const started = root.performance ? root.performance.now() : Date.now();
      if (!this._serializeReference) {
        throw new Error('The browser/server performance test is unavailable.');
      }
      const response = await this._request(
        '/api/library/precal-reference.bin',
        this._serializeReference({
          id: item.id,
          edit,
          quality: options.quality,
          apply_geometry: options.applyGeometry,
        }),
        {signal: options.signal},
      );
      const shape = parseNumbers(response, 'X-Nkcolor-Shape');
      const tableBytes = Number(response.headers.get('X-Nkcolor-Table-Bytes'));
      const body = await response.arrayBuffer();
      if (shape.length !== 3 || shape[2] !== 4 || !Number.isInteger(tableBytes)) {
        throw new Error('The server client-processing reference is invalid.');
      }
      const elapsedMs = (root.performance ? root.performance.now() : Date.now()) - started;
      const computeMs = serverComputeMs(response);
      return {
        revision: response.headers.get('X-Nkcolor-Render-Revision') ?? undefined,
        tables: body.slice(0, tableBytes),
        rgba: body.slice(tableBytes),
        width: shape[1],
        height: shape[0],
        elapsedMs,
        computeMs,
        transferMs: Number.isFinite(computeMs) ? Math.max(0, elapsedMs - computeMs) : Number.NaN,
        bytes: body.byteLength - tableBytes,
      };
    }

    _finishAreaDecision(area, exact, localMs, serverMs, local = {}, server = {}) {
      // The browser renders whenever its result is exact (user direction,
      // 2026-11-19: "we need to be moving this to client"). The speeds are
      // kept for the readout; a server that answers from its cache is no
      // reason to load it.
      this._areaDecisions[area] = exact ? 'client' : 'server';
      this._checking[area] = false;
      const download = local.download || {};
      this._environment = {
        ...this._environment,
        [`${area}Exact`]: exact,
        [`${area}BrowserMs`]: localMs,
        [`${area}ServerMs`]: serverMs,
        [`${area}BrowserComputeMs`]: local.computeMs ?? null,
        [`${area}DownloadMs`]: download.totalMs ?? null,
        [`${area}DownloadBytes`]: download.bytes ?? null,
        [`${area}ServerComputeMs`]: Number.isFinite(server.computeMs) ? server.computeMs : null,
        [`${area}ServerTransferMs`]: Number.isFinite(server.transferMs) ? server.transferMs : null,
        [`${area}ServerBytes`]: server.bytes ?? null,
      };
      for (const resolve of this._areaWaiters[area].splice(0)) {
        resolve(this._effectiveDecision(area));
      }
      this._saveDecision();
      this._showDecision('measured');
    }

    // One failed browser render (for example, the pixel cache was cleared
    // during it) falls back to the server for that render only. Only a
    // result that differs from the server's marks the tab "server"
    // (_finishAreaDecision). Before 2026-11-19 one failure marked the whole
    // tab "server" until the decision was cleared.
    _renderFailed(area) {
      this._checkEnded(area);
    }

    // The running test stopped without a decision: the waiting renders try
    // again, and the first of them runs the test.
    _checkEnded(area) {
      this._checking[area] = false;
      for (const resolve of this._areaWaiters[area].splice(0)) resolve(null);
    }

    _backend() {
      const backend = this._environment?.backend || 'cpu';
      return backend === 'gpu' && !this._hardwareAcceleration() ? 'cpu' : backend;
    }

    _runLocal(captureKey, sourceKey, edit, signal, returnTables = false, onPreview = null) {
      const progressive = Boolean(onPreview) && this._hardwareAcceleration();
      return this._workerPool().run({
        action: 'render',
        captureKey,
        sourceKey,
        // Curves saved in density above film base become 0 to 1 over these bounds
        curves: curvesFor(edit, edit.density_bounds),
        matrix: edit.matrix,
        densityBounds: edit.density_bounds || null,
        analysisRect: edit.analysis_rect || null,
        cms: Boolean(edit.cms),
        returnTables,
        progressive,
        backend: this._backend(),
      }, {affinity: this._affinity(captureKey), signal, onProgress: progressive ? onPreview : null});
    }

    async _runServerModel(item, edit, sourceKey, signal, suppliedResponse = null, suppliedBuffer = null, returnTables = false, unclippedHighlight = false) {
      const response = suppliedResponse || await this._request(
        '/api/library/precal-model.bin',
        this._serializeModel({
          id: item.id,
          edit,
          ...(unclippedHighlight ? {unclipped_highlight: true} : {}),
        }),
        {signal},
      );
      const tableBuffer = suppliedBuffer || await response.arrayBuffer();
      const revision = response.headers.get('X-Nkcolor-Render-Revision');
      const lightKey = response.headers.get('X-Nkcolor-Light-Key') || '';
      if (lightKey) await this._light(item.id, lightKey, this._affinity(item.id));
      const span = parseNumbers(response, 'X-Nkcolor-Span');
      const rolloff = parseNumbers(response, 'X-Nkcolor-Rolloff');
      return this._workerPool().run({
        action: 'render-model',
        captureKey: item.id,
        sourceKey,
        tableBuffer,
        tableBytes: Number(response.headers.get('X-Nkcolor-Table-Bytes')) || tableBuffer.byteLength,
        selectedExposures: parseNumbers(response, 'X-Nkcolor-Selected-Exposures'),
        finalReference: parseNumbers(response, 'X-Nkcolor-Final-Reference'),
        span: span.length === 3 ? span : null,
        exposureBits: Number(response.headers.get('X-Nkcolor-Exposure-Bits')) || null,
        rolloff: rolloff.length ? rolloff : null,
        lightKey,
        headroom: Number(response.headers.get('X-Nkcolor-Highlight-Headroom')) || 1,
        unclippedHighlight,
        ...curvesAndBounds(edit, response),
        matrix: edit.matrix,
        cms: Boolean(edit.cms),
        returnTables,
        backend: this._backend(),
      }, {
        affinity: this._affinity(item.id),
        transfer: [tableBuffer],
        signal,
      }).then(result => (revision === null ? result : {...result, revision}));
    }

    async _prepareFrame(item, options, edit) {
      const geometry = this._cleanGeometry(options.geometry || identityGeometry());
      // A rescan writes the same file and keeps the frame's ID: the pixels'
      // hash keys the cached pixels too (user, 2026-12-02: "every scan is
      // showing me the same image")
      const pixels = String(item.scan_hash || '');
      const sourceKey = `${item.id}:${pixels}:${options.quality}:${options.applyGeometry ? JSON.stringify(geometry) : 'raw'}`;
      const affinity = this._affinity(item.id);
      const [context] = await Promise.all([
        this._context(item.id, affinity, pixels),
        this._source(item.id, sourceKey, geometry, options.quality, options.applyGeometry, affinity),
      ]);
      await this._assets(item.id, context.profile, affinity);
      // A black and white negative and the LS-4000 have no Nikon CMS; the
      // worker renders them with CMS off, as the server does.
      if (edit?.cms && context.cmsSupported) await this._cml4Assets(item.id, context.profile, context.nativeBits, affinity);
      return {sourceKey, context};
    }

    _context(captureKey, affinity, pixels = '') {
      const cacheKey = `${captureKey}:${pixels}`;
      const cached = this._contextCache.get(cacheKey);
      if (cached) return cached;
      const generation = this._sourceGeneration;
      const loading = (async () => {
        const response = await this._request(
          '/api/library/precal-context.bin',
          this._serializeCapture({id: captureKey}),
        );
        const shape = parseNumbers(response, 'X-Nkcolor-Shape');
        const contextBuffer = await response.arrayBuffer();
        if (this._disposed || generation !== this._sourceGeneration) {
          throw new Error('The client frame is not loaded.');
        }
        if (shape.length !== 3 || shape[2] !== 3) throw new Error('The client Nikon meter has an invalid shape.');
        const context = {
          profile: response.headers.get('X-Nkcolor-Profile') || '',
          variant: Number(response.headers.get('X-Nkcolor-Variant')),
          nativeBits: Number(response.headers.get('X-Nkcolor-Native-Bits')),
          width: shape[1],
          height: shape[0],
          analysisRect: parseNumbers(response, 'X-Nkcolor-Analysis-Rect'),
          startupExposures: parseNumbers(response, 'X-Nkcolor-Startup-Exposures'),
          meterExposures: parseNumbers(response, 'X-Nkcolor-Meter-Exposures'),
          exposureBits: Number(response.headers.get('X-Nkcolor-Exposure-Bits')),
          reference: parseNumbers(response, 'X-Nkcolor-Reference'),
          span: parseNumbers(response, 'X-Nkcolor-Span'),
          monochrome: response.headers.get('X-Nkcolor-Monochrome') === '1',
          cmsSupported: response.headers.get('X-Nkcolor-Cms-Supported') !== '0',
        };
        const bytes = contextBuffer.byteLength;
        await this._workerPool().run(
          {action: 'load-context', captureKey, context, contextBuffer},
          {affinity, transfer: [contextBuffer]},
        );
        if (generation === this._sourceGeneration) this._contextCacheBytes += bytes;
        return context;
      })();
      this._contextCache.set(cacheKey, loading);
      loading.catch(() => {
        if (this._contextCache.get(cacheKey) === loading) this._contextCache.delete(cacheKey);
      });
      return loading;
    }

    // One frame's film process tables, loaded once into the frame's worker.
    _light(captureKey, lightKey, affinity) {
      const generation = this._sourceGeneration;
      const slot = this._workerPool().affinityIndex?.(affinity) ?? 0;
      const loadedKey = `${lightKey}:${slot}`;
      if (this._loadedLight.has(loadedKey)) return Promise.resolve(true);
      let loading = this._lightCache.get(lightKey);
      if (!loading) {
        loading = (async () => {
          const response = await this._request(
            '/api/library/precal-light.bin',
            this._serializeCapture({id: captureKey}),
          );
          if ((response.headers.get('X-Nkcolor-Light-Key') || '') !== lightKey) {
            throw new Error('The film process tables changed while they loaded.');
          }
          return response.arrayBuffer();
        })();
        this._lightCache.set(lightKey, loading);
        loading.catch(() => this._lightCache.delete(lightKey));
      }
      return loading.then(async buffer => {
        if (this._disposed || generation !== this._sourceGeneration) {
          throw new Error('The client frame is not loaded.');
        }
        if (this._loadedLight.has(loadedKey)) return true;
        await this._workerPool().run(
          {action: 'load-light', captureKey, lightKey, tablesBuffer: buffer.slice(0)},
          {affinity},
        );
        if (generation === this._sourceGeneration) this._loadedLight.add(loadedKey);
        return true;
      });
    }

    _assets(captureKey, profile, affinity) {
      const generation = this._sourceGeneration;
      const slot = this._workerPool().affinityIndex?.(affinity) ?? 0;
      const loadedKey = `${profile}:${slot}`;
      if (this._loadedAssets.has(loadedKey)) return Promise.resolve(true);
      let loading = this._assetCache.get(profile);
      if (!loading) {
        loading = (async () => {
          const response = await this._request(
            '/api/library/precal-assets.bin',
            this._serializeCapture({id: captureKey}),
          );
          const returnedProfile = response.headers.get('X-Nkcolor-Profile') || '';
          if (returnedProfile !== profile) throw new Error('The client Nikon asset profile does not match the frame.');
          return {
            profile,
            lengths: parseNumbers(response, 'X-Nkcolor-Part-Lengths'),
            buffer: await response.arrayBuffer(),
          };
        })();
        this._assetCache.set(profile, loading);
        loading.catch(() => this._assetCache.delete(profile));
      }
      return loading.then(async assets => {
        if (this._disposed || generation !== this._sourceGeneration) {
          throw new Error('The client frame is not loaded.');
        }
        if (this._loadedAssets.has(loadedKey)) return true;
        await this._workerPool().run({
          action: 'load-assets',
          profile,
          lengths: assets.lengths,
          assetsBuffer: assets.buffer,
        }, {affinity});
        if (generation === this._sourceGeneration) this._loadedAssets.add(loadedKey);
        return true;
      });
    }

    _cml4Assets(captureKey, profile, nativeBits, affinity) {
      const generation = this._sourceGeneration;
      const slot = this._workerPool().affinityIndex?.(affinity) ?? 0;
      const loadedKey = `${profile}:${slot}`;
      if (this._loadedCml4Assets.has(loadedKey)) return Promise.resolve(true);
      let loading = this._cml4AssetCache.get(profile);
      if (!loading) {
        loading = (async () => {
          if (!this._cml4Wasm) {
            this._cml4Wasm = this._request('/static/nkcolor-native.wasm').then(response => response.arrayBuffer());
            this._cml4Wasm.catch(() => { this._cml4Wasm = null; });
          }
          const [response, wasmBuffer] = await Promise.all([
            this._request('/api/library/cml4-assets.bin', this._serializeCapture({id: captureKey})),
            this._cml4Wasm.catch(() => null),
          ]);
          const returnedProfile = response.headers.get('X-Nkcolor-Profile') || '';
          if (returnedProfile !== profile) throw new Error('The client CML4 profile does not match the frame.');
          return {
            profile,
            lengths: parseNumbers(response, 'X-Nkcolor-Part-Lengths'),
            buffer: await response.arrayBuffer(),
            wasmBuffer,
          };
        })();
        this._cml4AssetCache.set(profile, loading);
        loading.catch(() => this._cml4AssetCache.delete(profile));
      }
      return loading.then(async assets => {
        if (this._disposed || generation !== this._sourceGeneration) {
          throw new Error('The client frame is not loaded.');
        }
        if (this._loadedCml4Assets.has(loadedKey)) return true;
        const result = await this._workerPool().run({
          action: 'load-cml4-assets',
          profile,
          nativeBits,
          lengths: assets.lengths,
          assetsBuffer: assets.buffer,
          wasmBuffer: assets.wasmBuffer,
        }, {affinity});
        if (generation === this._sourceGeneration) this._loadedCml4Assets.add(loadedKey);
        if (result?.implementation) {
          this._environment = {
            ...this._environment,
            cml4Implementation: result.implementation === 'wasm' ? 'WebAssembly' : 'JavaScript',
            cml4JavascriptMs: result.jsMs,
            cml4WasmMs: result.wasmMs,
            cml4Exact: result.exact,
          };
          this._saveDecision();
          this._showDecision('measured');
        }
        return true;
      });
    }

    _source(captureKey, sourceKey, geometry, quality, applyGeometry, affinity) {
      const cached = this._sourceCache.get(sourceKey);
      if (cached) return cached;
      const generation = this._sourceGeneration;
      // A whole scan is hundreds of megabytes: the workers keep one.
      if (quality === 'full') {
        const previous = this._fullSource;
        if (previous && previous.sourceKey !== sourceKey) {
          this._sourceCache.delete(previous.sourceKey);
          this._workerPool().run(
            {action: 'drop-source', captureKey: previous.captureKey, sourceKey: previous.sourceKey},
            {affinity: this._affinity(previous.captureKey)},
          ).catch(() => {});
        }
        this._fullSource = {captureKey, sourceKey};
      }
      const loading = (async () => {
        const started = now();
        const response = await this._request(
          '/api/library/precal-source.bin',
          this._serializeSource({
            id: captureKey,
            geometry,
            quality,
            apply_geometry: applyGeometry,
          }),
        );
        const shape = parseNumbers(response, 'X-Nkcolor-Shape');
        const sourceBuffer = await response.arrayBuffer();
        if (this._disposed || generation !== this._sourceGeneration) {
          throw new Error('The client frame is not loaded.');
        }
        if (shape.length !== 3 || shape[2] !== 3) throw new Error('The client preview source has an invalid shape.');
        const bytes = sourceBuffer.byteLength;
        const totalMs = now() - started;
        const computeMs = serverComputeMs(response);
        this._sourceTimings.set(sourceKey, {
          bytes,
          totalMs,
          serverComputeMs: computeMs,
          transferMs: Number.isFinite(computeMs) ? Math.max(0, totalMs - computeMs) : totalMs,
        });
        const source = {
          width: shape[1],
          height: shape[0],
          nativeBits: Number(response.headers.get('X-Nkcolor-Native-Bits')),
          capturedExposures: parseNumbers(response, 'X-Nkcolor-Captured-Exposures'),
        };
        await this._workerPool().run({
          action: 'load-source',
          captureKey,
          sourceKey,
          sourceBuffer,
          ...source,
        }, {affinity, transfer: [sourceBuffer]});
        if (generation === this._sourceGeneration) this._sourceCacheBytes += bytes;
        return source;
      })();
      this._sourceCache.set(sourceKey, loading);
      loading.catch(() => {
        if (this._sourceCache.get(sourceKey) === loading) this._sourceCache.delete(sourceKey);
      });
      return loading;
    }

    async _legacyRender(item, edit, options) {
      const signal = options?.signal;
      const sourcePromise = this._legacySource(item, edit);
      const modelPromise = this._request(
        '/api/library/precal-model.bin',
        this._serializeModel({id: item.id, edit}),
        {signal},
      );
      const [source, response] = await Promise.all([sourcePromise, modelPromise]);
      const tableBuffer = await response.arrayBuffer();
      const data = {
        sourceBuffer: source.buffer,
        tableBuffer,
        width: source.width,
        height: source.height,
        nativeBits: source.nativeBits,
        capturedExposures: source.capturedExposures,
        selectedExposures: parseNumbers(response, 'X-Nkcolor-Selected-Exposures'),
        finalReference: parseNumbers(response, 'X-Nkcolor-Final-Reference'),
        ...curvesAndBounds(edit, response),
        matrix: edit.matrix,
      };
      const rendered = await this._workerPool().run(data, {transfer: [data.tableBuffer], signal});
      const blob = await this._thumbnailBlob(rendered.rgba, rendered.width, rendered.height, 480);
      if (!blob) throw new Error('The client preview could not be encoded.');
      return blob;
    }

    async _legacySource(item, edit) {
      const geometry = this._cleanGeometry(edit.geometry);
      const key = `${item.id}:${JSON.stringify(geometry)}`;
      const cached = this._sourceCache.get(key);
      if (cached) return cached;
      const loading = (async () => {
        const response = await this._request(
          '/api/library/precal-source.bin',
          this._serializeSource({id: item.id, geometry}),
        );
        const shape = parseNumbers(response, 'X-Nkcolor-Shape');
        const buffer = await response.arrayBuffer();
        if (shape.length !== 3 || shape[2] !== 3) throw new Error('The client preview source has an invalid shape.');
        this._sourceCacheBytes += buffer.byteLength;
        return {
          buffer,
          width: shape[1],
          height: shape[0],
          nativeBits: Number(response.headers.get('X-Nkcolor-Native-Bits')),
          capturedExposures: parseNumbers(response, 'X-Nkcolor-Captured-Exposures'),
        };
      })();
      this._sourceCache.set(key, loading);
      loading.catch(() => this._sourceCache.delete(key));
      return loading;
    }

    // The Edit output controls on rendered pixels, when the edit has any.
    _edited(rgba, edit) {
      if (!this._applyOutput || JSON.stringify(edit?.output) === this._defaultOutput) return rgba;
      return this._applyOutput(new Uint8ClampedArray(rgba), edit.output);
    }

    _thumbnailBlob(rgba, width, height, longestSide) {
      return new Promise(resolve => {
        const source = this._createCanvas();
        source.width = width;
        source.height = height;
        source.getContext('2d').putImageData(
          this._createImageData(new Uint8ClampedArray(rgba), width, height),
          0,
          0,
        );
        const scale = Math.min(1, longestSide / Math.max(width, height));
        const canvas = this._createCanvas();
        canvas.width = Math.max(1, Math.round(width * scale));
        canvas.height = Math.max(1, Math.round(height * scale));
        canvas.getContext('2d').drawImage(source, 0, 0, canvas.width, canvas.height);
        canvas.toBlob(resolve, 'image/jpeg', .86);
      });
    }
  }

  root.NkcolorPrecalibrationClient = Object.freeze({PrecalibrationClientRenderer});
})(typeof globalThis === 'undefined' ? this : globalThis);
