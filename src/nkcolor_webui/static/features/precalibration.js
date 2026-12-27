(function (root) {
  'use strict';

  const glyphs = root.NkcolorGlyphs;

  const noAction = () => {};
  const evidence = root.NkcolorNikonEvidence;
  const ANALYSIS_UNAVAILABLE = 'Open a scan with complete Nikon capture data.';
  const DENSITY_CHANNELS = Object.freeze(['red', 'green', 'blue']);
  const DENSITY_COLORS = Object.freeze({
    red: '#ed6666',
    green: '#67d391',
    blue: '#65a8ef',
  });
  // Where each stretch of a density curve comes from (user direction,
  // 2026-11-18: "you can see where the info is coming from and what the
  // potential issue is"): test chart greys, the roll's frames, or nothing
  // (the curve is extended there).
  // The key under the curve names each colour (user request, 2026-11-18).
  // Picked greys (user direction, 2026-11-23: "make roll frames orange on
  // the pre-cal backdrop and roll picked greys yellow"); the label waits for
  // the user's approval.
  const DENSITY_SOURCE_LABELS = Object.freeze({
    charts: 'Test chart greys',
    greys: 'Picked greys',
    roll: 'Roll frames',
    none: 'No data (extended)',
  });
  const densityX = value => 18 + 268 * value;
  const densityY = value => 202 - 184 * value;
  const clamp01 = value => Math.max(0, Math.min(1, value));
  const identityCurve = () => [[0, 0], [1, 1]];
  const cloneCurve = points => points.map(point => [point[0], point[1]]);
  const MATRIX_FIELDS = Object.freeze([
    Object.freeze(['Red contrast', 0, 0, 0.7, 1.3]),
    Object.freeze(['Green contrast', 1, 1, 0.7, 1.3]),
    Object.freeze(['Blue contrast', 2, 2, 0.7, 1.3]),
    Object.freeze(['Green into red', 0, 1, -0.5, 0.5]),
    Object.freeze(['Blue into red', 0, 2, -0.5, 0.5]),
    Object.freeze(['Red into green', 1, 0, -0.5, 0.5]),
    Object.freeze(['Blue into green', 1, 2, -0.5, 0.5]),
    Object.freeze(['Red into blue', 2, 0, -0.5, 0.5]),
    Object.freeze(['Green into blue', 2, 1, -0.5, 0.5]),
  ]);

  function requireElement(value, name) {
    if (!value || typeof value.append !== 'function') {
      throw new TypeError(`PrecalibrationFeature needs a ${name} element.`);
    }
    return value;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`PrecalibrationFeature needs a ${name} service.`);
    }
    return value;
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function optionalBoundFunction(owner, name, fallback = noAction) {
    const value = owner?.[name];
    if (value === undefined) return fallback;
    return requireFunction(value, name).bind(owner);
  }

  function normalizedModel(model = {}) {
    if (!model || typeof model !== 'object' || Array.isArray(model)) {
      throw new TypeError('PrecalibrationFeature model must be an object.');
    }
    return {
      ...model,
      scanFrames: Array.isArray(model.scanFrames) ? model.scanFrames : [],
      libraryItems: Array.isArray(model.libraryItems) ? model.libraryItems : [],
      activeCaptureId: model.activeCaptureId ?? null,
      editorAvailable: Boolean(model.editorAvailable),
      exactNikonAvailable: Boolean(model.exactNikonAvailable),
      analysisRect: Array.isArray(model.analysisRect) ? [...model.analysisRect] : null,
      selectionActive: Boolean(model.selectionActive),
    };
  }

  function ready(item) {
    return item.process !== 'pending'
      && item.process !== 'unreadable'
      && Boolean(item.cache_ready);
  }

  function emptyCard(document) {
    const empty = document.createElement('div');
    empty.className = 'precalibration-empty';
    empty.dataset.listKey = 'empty';
    empty.dataset.renderKey = 'empty';
    empty.textContent = 'Open a folder or scan frames to compare the roll.';
    return empty;
  }

  function frameState(frame) {
    return root.NkcolorFrameStatus.text(frame);
  }

  // A short, stable key of a card's edit (FNV-1a of its JSON).
  function editHash(value) {
    const text = JSON.stringify(value === undefined ? null : value);
    let hash = 2166136261;
    for (let index = 0; index < text.length; index += 1) {
      hash ^= text.charCodeAt(index);
      hash = Math.imul(hash, 16777619);
    }
    return (hash >>> 0).toString(36);
  }

  function frameKey(item, logical) {
    if (Number.isInteger(logical?.index)) return `frame:${logical.index}`;
    if (logical?.frame !== undefined && logical?.frame !== null) {
      return `frame:${logical.frame}`;
    }
    return `capture:${item.id}`;
  }

  function densityCurvePath(points, evaluateCurve) {
    let path = '';
    for (let index = 0; index <= 160; index += 1) {
      const x = index / 160;
      path += `${index ? 'L' : 'M'}${densityX(x)} ${densityY(evaluateCurve(points, x))}`;
    }
    return path;
  }

  //: How long the pointer rests on a card before its pixel is read.
  const CARD_PROBE_REST_MS = 120;
  function curvePointRadius(plot, pixels) {
    const box = plot.getBoundingClientRect();
    const view = plot.viewBox.baseVal;
    const scale = Math.min(
      box.width / Math.max(1, view.width),
      box.height / Math.max(1, view.height),
    );
    return scale > 0 ? pixels / scale : pixels;
  }

  class PrecalibrationFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object') {
        throw new TypeError('PrecalibrationFeature options must be an object.');
      }
      const elements = options.elements || {};
      this.panel = requireElement(elements.panel, 'panel');
      this.controls = requireElement(elements.controls, 'controls');
      this.grid = requireElement(elements.grid, 'grid');
      this.status = requireElement(elements.status, 'status');
      this.clientToggle = requireElement(elements.clientToggle, 'client toggle');

      const services = options.services || {};
      const components = options.components || {};
      // Pre-calibration is an experimental preference, off by default (user
      // direction, 2026-11-09). Off, this feature requests and renders nothing.
      this._isEnabled = typeof options.isEnabled === 'function' ? options.isEnabled : () => true;
      const analysisElements = {
        unavailable: elements.analysisUnavailable,
        viewer: elements.analysisViewer,
        image: elements.analysisImage,
        overlay: elements.analysisOverlay,
        rectangle: elements.analysisRectangle,
        readout: elements.analysisReadout,
        reset: elements.analysisReset,
      };
      const analysisEnabled = Object.values(analysisElements).some(Boolean);
      if (analysisEnabled) {
        for (const [name, element] of Object.entries(analysisElements)) {
          requireElement(element, `analysis ${name}`);
        }
        requireFunction(components.RectangleTool, 'RectangleTool');
        requireFunction(
          components.createAnalysisRectangleAdapter,
          'createAnalysisRectangleAdapter',
        );
      }
      const densityElements = {
        plot: elements.densityPlot,
        line: elements.densityCurveLine,
        histogram: elements.densityHistogram,
        handles: elements.densityHandles,
        probe: elements.densityProbe,
        channel: elements.densityChannel,
        add: elements.densityAdd,
        undo: elements.densityUndo,
        reset: elements.densityReset,
        editor: elements.densityEditor,
        home: elements.densityHome,
        popout: elements.densityPopout,
      };
      const densityEnabled = Object.values(densityElements).some(Boolean);
      if (densityEnabled) {
        for (const [name, element] of Object.entries(densityElements)) {
          requireElement(element, `density ${name}`);
        }
        // Optional: the background that shows each curve stretch's source, and its key
        densityElements.sources = elements.densitySources || null;
        densityElements.sourceKey = elements.densitySourceKey || null;
        for (const name of [
          'CurveEditor',
          'evaluateCurve',
          'curveFunctionsEqual',
          'HistogramView',
          'histogramValueAt',
        ]) requireFunction(components[name], name);
      }
      const matrixEnabled = Boolean(elements.matrixHost);
      if (matrixEnabled) requireFunction(components.RangeControl, 'RangeControl');
      const presetElements = {
        select: elements.presetSelect || null,
        stock: elements.presetStock || null,
        development: elements.presetDevelopment || null,
        save: elements.presetSave || null,
      };
      const presetEnabled = Object.values(presetElements).some(Boolean);
      if (presetEnabled) {
        requireElement(presetElements.select, 'preset select');
        for (const name of ['stock', 'development', 'save']) {
          if (presetElements[name]) requireElement(presetElements[name], `preset ${name}`);
        }
      }
      const matrixStateEnabled = matrixEnabled || presetEnabled;
      const curveStateEnabled = densityEnabled || presetEnabled;
      this._FrameCard = requireFunction(components.FrameCard, 'FrameCard');
      const KeyedList = requireFunction(components.KeyedList, 'KeyedList');
      const createPrecalModeAdapter = requireFunction(
        components.createPrecalModeAdapter,
        'createPrecalModeAdapter',
      );
      const ownsHistogramData = services.requestHistogram !== undefined;
      const ObjectUrlStore = components.ObjectUrlStore === undefined
        ? null
        : requireFunction(components.ObjectUrlStore, 'ObjectUrlStore');
      this._objectUrls = ObjectUrlStore ? new ObjectUrlStore() : null;
      this.services = Object.freeze({
        captureForFrame: requireFunction(services.captureForFrame, 'captureForFrame'),
        selectItem: requireFunction(services.selectItem, 'selectItem'),
        loadHistogram: ownsHistogramData
          ? optionalFunction(
            services.loadHistogram,
            'loadHistogram',
            captureId => this.loadHistogram(captureId, this.services.currentSelectionVersion()),
          )
          : requireFunction(services.loadHistogram, 'loadHistogram'),
        requestHistogram: ownsHistogramData
          ? requireFunction(services.requestHistogram, 'requestHistogram')
          : optionalFunction(services.requestHistogram, 'requestHistogram'),
        currentCaptureId: ownsHistogramData
          ? requireFunction(services.currentCaptureId, 'currentCaptureId')
          : optionalFunction(
            services.currentCaptureId,
            'currentCaptureId',
            () => this.model.activeCaptureId,
          ),
        currentSelectionVersion: ownsHistogramData
          ? requireFunction(services.currentSelectionVersion, 'currentSelectionVersion')
          : optionalFunction(services.currentSelectionVersion, 'currentSelectionVersion', () => 0),
        scheduleRetry: optionalFunction(
          services.scheduleRetry,
          'scheduleRetry',
          (callback, delay) => root.setTimeout(callback, delay),
        ),
        cancelRetry: optionalFunction(
          services.cancelRetry,
          'cancelRetry',
          handle => root.clearTimeout(handle),
        ),
        clientEdit: requireFunction(services.clientEdit, 'clientEdit'),
        clientEligible: requireFunction(services.clientEligible, 'clientEligible'),
        thumbnailSource: requireFunction(services.thumbnailSource, 'thumbnailSource'),
        renderClientThumbnail: requireFunction(
          services.renderClientThumbnail,
          'renderClientThumbnail',
        ),
        preloadClient: optionalFunction(services.preloadClient, 'preloadClient'),
        // The roll analysis owns each frame's light; the grid only shows it.
        frameLight: optionalFunction(services.frameLight, 'frameLight', () => null),
        toggleFrameLight: optionalFunction(services.toggleFrameLight, 'toggleFrameLight'),
        // "Identify test charts" mode: a click opens the frame for marking
        identifyFrame: optionalFunction(services.identifyFrame, 'identifyFrame', () => false),
        requestAnalysis: analysisEnabled
          ? requireFunction(services.requestAnalysis, 'requestAnalysis')
          : optionalFunction(services.requestAnalysis, 'requestAnalysis'),
        readAnalysisRect: analysisEnabled
          ? requireFunction(services.readAnalysisRect, 'readAnalysisRect')
          : optionalFunction(services.readAnalysisRect, 'readAnalysisRect', model => model.analysisRect),
        writeAnalysisRect: analysisEnabled
          ? requireFunction(services.writeAnalysisRect, 'writeAnalysisRect')
          : optionalFunction(services.writeAnalysisRect, 'writeAnalysisRect'),
        saveAnalysisRect: optionalFunction(services.saveAnalysisRect, 'saveAnalysisRect'),
        scheduleSharedState: optionalFunction(
          services.scheduleSharedState,
          'scheduleSharedState',
        ),
        updateExactMode: optionalFunction(services.updateExactMode, 'updateExactMode'),
        rebuild: optionalFunction(services.rebuild, 'rebuild'),
        createAnalysisUrl: analysisEnabled && !this._objectUrls
          ? requireFunction(services.createAnalysisUrl, 'createAnalysisUrl')
          : optionalFunction(services.createAnalysisUrl, 'createAnalysisUrl'),
        releaseAnalysisUrl: analysisEnabled && !this._objectUrls
          ? requireFunction(services.releaseAnalysisUrl, 'releaseAnalysisUrl')
          : optionalFunction(services.releaseAnalysisUrl, 'releaseAnalysisUrl'),
        onAnalysisEditing: optionalFunction(
          services.onAnalysisEditing,
          'onAnalysisEditing',
        ),
        readDensityCurve: curveStateEnabled
          ? requireFunction(services.readDensityCurve, 'readDensityCurve')
          : optionalFunction(services.readDensityCurve, 'readDensityCurve', identityCurve),
        writeDensityCurve: curveStateEnabled
          ? requireFunction(services.writeDensityCurve, 'writeDensityCurve')
          : optionalFunction(services.writeDensityCurve, 'writeDensityCurve'),
        readDensityHistograms: densityEnabled
          ? (ownsHistogramData
            ? optionalFunction(
              services.readDensityHistograms,
              'readDensityHistograms',
              () => this.histograms,
            )
            : requireFunction(services.readDensityHistograms, 'readDensityHistograms'))
          : optionalFunction(services.readDensityHistograms, 'readDensityHistograms', () => null),
        readDensityProbe: densityEnabled
          ? (ownsHistogramData
            ? optionalFunction(
              services.readDensityProbe,
              'readDensityProbe',
              () => this.densityProbe,
            )
            : requireFunction(services.readDensityProbe, 'readDensityProbe'))
          : optionalFunction(services.readDensityProbe, 'readDensityProbe', () => null),
        writeDensityBounds: densityEnabled
          ? (ownsHistogramData
            ? optionalFunction(
              services.writeDensityBounds,
              'writeDensityBounds',
              value => { this._densityBounds = value; },
            )
            : requireFunction(services.writeDensityBounds, 'writeDensityBounds'))
          : optionalFunction(services.writeDensityBounds, 'writeDensityBounds'),
        // The saved curves stay at their densities when the bounds change (2026-11-18)
        onDensityBoundsChanged: optionalFunction(services.onDensityBoundsChanged, 'onDensityBoundsChanged'),
        markDensityCustom: densityEnabled || matrixEnabled
          ? requireFunction(services.markDensityCustom, 'markDensityCustom')
          : optionalFunction(services.markDensityCustom, 'markDensityCustom'),
        setStatus: optionalFunction(services.setStatus, 'setStatus'),
        createSvgNode: densityEnabled
          ? requireFunction(services.createSvgNode, 'createSvgNode')
          : optionalFunction(services.createSvgNode, 'createSvgNode'),
        openPopup: optionalFunction(
          services.openPopup,
          'openPopup',
          (...arguments_) => root.open(...arguments_),
        ),
        readMatrix: matrixStateEnabled
          ? requireFunction(services.readMatrix, 'readMatrix')
          : optionalFunction(services.readMatrix, 'readMatrix', () => (
            [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
          )),
        writeMatrix: matrixStateEnabled
          ? requireFunction(services.writeMatrix, 'writeMatrix')
          : optionalFunction(services.writeMatrix, 'writeMatrix'),
        readShadowRolloff: elements.shadowRolloff
          ? requireFunction(services.readShadowRolloff, 'readShadowRolloff')
          : optionalFunction(services.readShadowRolloff, 'readShadowRolloff', () => false),
        writeShadowRolloff: elements.shadowRolloff
          ? requireFunction(services.writeShadowRolloff, 'writeShadowRolloff')
          : optionalFunction(services.writeShadowRolloff, 'writeShadowRolloff'),
        clearDensityHistory: optionalFunction(
          services.clearDensityHistory,
          'clearDensityHistory',
          () => this.clearDensityHistory(),
        ),
        drawDensity: optionalFunction(
          services.drawDensity,
          'drawDensity',
          () => this.drawDensity(),
        ),
        commitBatchEdits: optionalFunction(services.commitBatchEdits, 'commitBatchEdits'),
        onMatrixDrag: optionalFunction(services.onMatrixDrag, 'onMatrixDrag'),
        onDensityDrag: optionalFunction(services.onDensityDrag, 'onDensityDrag'),
        // One point of a card, read by the server after the frame's light
        // and film process correction: {capture_id, point, density_bounds,
        // grey} -> {density, grey} (user request, 2026-11-23)
        requestPrecalPoint: optionalFunction(services.requestPrecalPoint, 'requestPrecalPoint', null),
        // With the grey dropper on, a card click marks that spot grey: the
        // roll keeps it as a Neutralize input (user direction, 2026-11-23)
        pickGrey: optionalFunction(services.pickGrey, 'pickGrey', null),
        // Escape turns the dropper off where its switch lives
        onDropperEscape: optionalFunction(services.onDropperEscape, 'onDropperEscape', () => this.setGreyDropper(false)),
        readDensityCurves: optionalFunction(
          services.readDensityCurves,
          'readDensityCurves',
          () => null,
        ),
        writeDensityCurves: optionalFunction(
          services.writeDensityCurves,
          'writeDensityCurves',
          null,
        ),
        readFilm: optionalFunction(services.readFilm, 'readFilm', () => null),
        writeFilm: optionalFunction(services.writeFilm, 'writeFilm', null),
        requestPresetList: presetEnabled
          ? requireFunction(services.requestPresetList, 'requestPresetList')
          : optionalFunction(services.requestPresetList, 'requestPresetList'),
        serializePreset: presetEnabled
          ? requireFunction(services.serializePreset, 'serializePreset')
          : optionalFunction(services.serializePreset, 'serializePreset', value => value),
        requestPresetSave: presetEnabled
          ? requireFunction(services.requestPresetSave, 'requestPresetSave')
          : optionalFunction(services.requestPresetSave, 'requestPresetSave'),
        serializePresetDelete: optionalFunction(
          services.serializePresetDelete,
          'serializePresetDelete',
          value => value,
        ),
        requestPresetDelete: optionalFunction(
          services.requestPresetDelete,
          'requestPresetDelete',
          null,
        ),
        onPresetsChanged: optionalFunction(
          services.onPresetsChanged,
          'onPresetsChanged',
        ),
        hasHistogram: optionalFunction(
          services.hasHistogram,
          'hasHistogram',
          ownsHistogramData
            ? captureId => (
              this._histogramCaptureId === captureId
              || this._histogramChainKey === this._histogramKey(
                captureId,
                this.services.currentSelectionVersion(),
              )
            )
            : (captureId, model) => (
              model.histogramCaptureId === captureId
              || Boolean(model.histograms) && model.activeCaptureId === captureId
            ),
        ),
        persistClientEnabled: optionalFunction(
          services.persistClientEnabled,
          'persistClientEnabled',
        ),
        clearClientSources: optionalFunction(services.clearClientSources, 'clearClientSources'),
        invalidate: optionalFunction(services.invalidate, 'invalidate'),
        onError: optionalFunction(services.onError, 'onError'),
        schedule: optionalFunction(
          services.schedule,
          'schedule',
          callback => root.queueMicrotask(callback),
        ),
      });

      this.model = normalizedModel();
      this._controllers = new Map();
      this._clientRequests = new WeakMap();
      this._clientImages = new Set();
      this._clientUrlKeys = new WeakMap();
      this._objectUrlSequence = 0;
      // The request time of the image on each card, and whether it is exact.
      this._cardShown = new WeakMap();
      this._lastStamp = -Infinity;
      this._requestSequence = 0;
      this._analysisEnabled = analysisEnabled;
      this._analysisElements = analysisElements;
      this._analysisRequest = null;
      this._analysisVersion = 0;
      this._analysisEditing = false;
      this.analysisCaptureId = null;
      this.analysisDefaultRect = null;
      this.analysisShape = null;
      this.analysisImageUrl = null;
      this._densityEnabled = densityEnabled;
      this._densityElements = densityElements;
      // Per channel, the stretches of the curve each Neutralize input decided
      this._densitySources = null;
      this._ownsHistogramData = ownsHistogramData;
      this._histograms = null;
      this._densityBounds = null;
      this._densityProbeValue = null;
      this._histogramCaptureId = null;
      this._histogramGeneration = 0;
      this._histogramChainKey = null;
      this._histogramRequestPromise = null;
      this._histogramRetryTimer = null;
      this._densityHistory = Object.fromEntries(
        DENSITY_CHANNELS.map(channel => [channel, []]),
      );
      this.densityPopup = null;
      this.densityPopupWatch = 0;
      this._matrixEnabled = matrixEnabled;
      this._matrixHost = elements.matrixHost || null;
      this._matrixControls = [];
      this._matrixDragging = false;
      this._shadowRolloff = elements.shadowRolloff || null;
      this._presetEnabled = presetEnabled;
      this._presetElements = presetElements;
      this._presetValues = [];
      this._presetRequestVersion = 0;
      this.active = false;
      this.clientEnabled = Boolean(options.initialClientEnabled);
      this.generation = 0;
      // Per-frame redraws: a light change touches one frame (2026-11-21).
      this._captureVersions = new Map();
      this.disposed = false;
      this._ensureScheduled = false;
      this._sourceRequest = null;
      this._histogramRequests = new Map();
      this._clientChange = () => this.setClientProcessing(this.clientToggle.checked);

      const thumbnails = options.thumbnails || {};
      this._loadThumbnail = optionalBoundFunction(thumbnails, 'load');
      this._releaseThumbnail = optionalBoundFunction(thumbnails, 'release');
      this._whenVisible = optionalBoundFunction(
        thumbnails,
        'whenVisible',
        (_image, action) => { action(); return noAction; },
      );
      const clientImages = options.clientImages || {};
      this._createClientUrl = optionalBoundFunction(
        clientImages,
        'createUrl',
        value => root.URL.createObjectURL(value),
      );
      this._revokeClientUrl = optionalBoundFunction(
        clientImages,
        'revokeUrl',
        value => root.URL.revokeObjectURL(value),
      );
      this._adapter = createPrecalModeAdapter({
        loadImage: (image, source, item) => this._loadCardImage(image, source, item),
        releaseImage: image => this._releaseCardImage(image),
        action: (name, item, _value, event) => {
          if (name === 'activate' && item.sourceItem) {
            if (this._identifying && this.services.identifyFrame(item.captureItem)) return;
            if (this._greyDropper && event) {
              const spot = this._cardPoint(event);
              if (spot) this.services.pickGrey(spot.captureId, spot.point);
              return;
            }
            this.services.selectItem(item.sourceItem, false);
          } else if (name === 'toggle-light' && item.captureItem) {
            this.services.toggleFrameLight(item.captureItem);
          }
        },
      });
      this._list = new KeyedList(this.grid, {
        key: view => view.key,
        create: view => this._createCard(view),
        update: (_node, view) => this._updateCard(view),
        dispose: (_node, _view, key) => this._disposeCard(key),
        scrollContainers: () => [this.grid, this.grid.parentElement, this.panel].filter(Boolean),
      });
      // Hover a card: its pixel on the density curve; the grey dropper
      // (user request, 2026-11-23)
      this._greyDropper = false;
      this._pointSequence = 0;
      this._pointPending = null;
      this._pointActive = false;
      this._pointTimer = 0;
      this._cardProbeShown = false;
      this._cardMove = event => this._hoverCard(event);
      this._cardLeave = () => this._clearCardProbe();
      this._dropperKey = event => {
        if (event.key === 'Escape' && this._greyDropper) this.services.onDropperEscape();
      };
      if (densityEnabled && this.services.requestPrecalPoint) {
        this.grid.addEventListener('pointermove', this._cardMove);
        this.grid.addEventListener('pointerleave', this._cardLeave);
        this.grid.ownerDocument?.addEventListener('keydown', this._dropperKey);
      }

      if (analysisEnabled) {
        const adapter = components.createAnalysisRectangleAdapter({
          shape: () => this.analysisShape,
        });
        this._analysisTool = new components.RectangleTool({
          surface: analysisElements.overlay,
          adapter,
          read: () => ({rect: [...(this._activeAnalysisRect() || [0, 0, 1, 1])]}),
          write: value => this._writeAnalysisRect(value.rect),
          start: () => this._setAnalysisEditing(true),
          end: () => this._setAnalysisEditing(false),
          apply: () => this._completeAnalysisEdit(),
        });
        analysisElements.reset.onclick = () => this.resetAnalysis();
      }
      this._densityCurvesEqual = typeof components.curveFunctionsEqual === 'function'
        ? components.curveFunctionsEqual
        : null;
      if (densityEnabled) {
        this._evaluateCurve = components.evaluateCurve;
        this._histogramValueAt = components.histogramValueAt;
        this._densityHistogramView = new components.HistogramView({
          mode: 'density-svg',
          target: densityElements.histogram,
          probeTarget: densityElements.probe,
        });
        this._densityCurveTool = new components.CurveEditor({
          mode: 'density',
          plot: densityElements.plot,
          selection: () => {
            const key = this._densityChannel();
            return {key, points: this.services.readDensityCurve(key, this.model)};
          },
          draw: () => this.drawDensity(),
          commit: detail => this._commitDensity(detail),
          // A shared state from the server waits until the drag ends
          dragging: value => this.services.onDensityDrag(value),
        });
        densityElements.add.onclick = () => this._densityCurveTool.addAtLargestGap();
        densityElements.undo.onclick = () => this._undoDensity();
        densityElements.reset.onclick = () => this._resetDensity();
        densityElements.channel.onchange = () => this.drawDensity();
        densityElements.popout.onclick = () => {
          if (this.densityPopup && !this.densityPopup.closed) this.densityPopup.close();
          else this._openDensityPopup();
        };
        const ResizeObserverClass = components.ResizeObserver || root.ResizeObserver;
        if (typeof ResizeObserverClass === 'function') {
          this._densityResizeObserver = new ResizeObserverClass(() => this.drawDensity());
          this._densityResizeObserver.observe(densityElements.plot);
        }
      }
      if (matrixEnabled) this._createMatrixControls(components.RangeControl);
      if (this._shadowRolloff) this._shadowRolloff.onchange = () => this._writeShadowRolloff();
      if (presetEnabled) {
        presetElements.select.onchange = () => this._applySelectedPreset();
        if (presetElements.save) presetElements.save.onclick = () => this._savePreset();
      }

      if (this.controls.parentNode !== this.panel) this.panel.append(this.controls);
      this.clientToggle.checked = this.clientEnabled;
      this.clientToggle.addEventListener('change', this._clientChange);
      this.panel.classList.remove('active');
    }

    get sourcePending() {
      return this._sourceRequest !== null;
    }

    get size() {
      return this._controllers.size;
    }

    card(key) {
      return this._controllers.get(String(key)) || null;
    }

    update(model) {
      if (this.disposed) return false;
      const previousCaptureId = this.model.activeCaptureId;
      this.model = normalizedModel(model);
      if (!this._isEnabled()) return false;
      if (this._analysisEnabled) {
        if (!this._analysisAvailable()) {
          this.clearAnalysis();
        } else if (
          previousCaptureId !== null
          && previousCaptureId !== this.model.activeCaptureId
        ) {
          this.clearAnalysis();
        } else if (this.analysisCaptureId === this.model.activeCaptureId) {
          this.drawAnalysis();
        }
      }
      if (!this.active) return false;
      this.refresh();
      return true;
    }

    _analysisAvailable() {
      // Ask the selected image, not a flag about whichever image the Edit tab
      // opened last. Selecting another image here must give its own answer.
      return Boolean(
        this._analysisEnabled
        && this.model.editorAvailable
        && evidence.captureHasExactNikon(
          this.model.libraryItems,
          this.model.activeCaptureId,
        ),
      );
    }

    _activeAnalysisRect() {
      const saved = this.services.readAnalysisRect(this.model);
      return Array.isArray(saved) ? saved : this.analysisDefaultRect;
    }

    _setAnalysisEditing(value) {
      this._analysisEditing = Boolean(value);
      this.services.onAnalysisEditing(this._analysisEditing);
    }

    _writeAnalysisRect(rect) {
      const value = Array.isArray(rect) ? rect.map(Number) : null;
      this.model = {...this.model, analysisRect: value ? [...value] : null};
      this.services.writeAnalysisRect(value ? [...value] : null, this.model);
      this.drawAnalysis();
      this.services.updateExactMode(this.model);
      return value;
    }

    _completeAnalysisEdit() {
      this.services.saveAnalysisRect(this._activeAnalysisRect(), this.model);
      this.services.updateExactMode(this.model);
      this.services.scheduleSharedState(this.model);
      this._rebuild();
    }

    _cancelAnalysisRequest() {
      const request = this._analysisRequest;
      if (!request) return false;
      request.cancelled = true;
      request.cancel?.();
      request.abort?.abort();
      this._analysisRequest = null;
      return true;
    }

    _replaceAnalysisImageUrl(blob, loaded) {
      if (this._objectUrls) return this._objectUrls.set('analysis-image', blob);
      const nextUrl = this.services.createAnalysisUrl(blob, loaded);
      if (this.analysisImageUrl) this.services.releaseAnalysisUrl(this.analysisImageUrl);
      return nextUrl;
    }

    _releaseAnalysisImageUrl() {
      if (this._objectUrls) return this._objectUrls.delete('analysis-image');
      if (!this.analysisImageUrl) return false;
      return this.services.releaseAnalysisUrl(this.analysisImageUrl);
    }

    clearAnalysis(message = ANALYSIS_UNAVAILABLE) {
      if (!this._analysisEnabled) return false;
      this._analysisVersion += 1;
      this._cancelAnalysisRequest();
      const wasEditing = this._analysisEditing;
      this._analysisTool.abort();
      if (!wasEditing) this._setAnalysisEditing(false);
      this._releaseAnalysisImageUrl();
      this.analysisImageUrl = null;
      this.analysisCaptureId = null;
      this.analysisDefaultRect = null;
      this.analysisShape = null;
      this._analysisElements.image.removeAttribute('src');
      this._analysisElements.viewer.classList.add('hidden');
      this._analysisElements.unavailable.classList.remove('hidden');
      this._analysisElements.unavailable.textContent = message || ANALYSIS_UNAVAILABLE;
      this._analysisElements.rectangle.style.display = 'none';
      this._analysisElements.readout.textContent = '';
      this._analysisElements.reset.disabled = true;
      return true;
    }

    drawAnalysis() {
      if (!this._analysisEnabled) return false;
      const rect = this._activeAnalysisRect();
      const valid = Array.isArray(rect)
        && rect.length === 4
        && Array.isArray(this.analysisShape)
        && this.analysisShape.length >= 2
        && this.analysisCaptureId === this.model.activeCaptureId;
      if (!valid) {
        this._analysisElements.rectangle.style.display = 'none';
        this._analysisElements.reset.disabled = true;
        return false;
      }
      const box = this._analysisElements.rectangle;
      box.style.display = 'block';
      box.style.left = `${rect[0] * 100}%`;
      box.style.top = `${rect[1] * 100}%`;
      box.style.width = `${(rect[2] - rect[0]) * 100}%`;
      box.style.height = `${(rect[3] - rect[1]) * 100}%`;
      const [height, width] = this.analysisShape;
      const left = Math.floor(rect[0] * width);
      const top = Math.floor(rect[1] * height);
      const right = Math.max(left, Math.ceil(rect[2] * width) - 1);
      const bottom = Math.max(top, Math.ceil(rect[3] * height) - 1);
      this._analysisElements.readout.textContent = (
        `${right - left + 1} × ${bottom - top + 1} px · ${left}, ${top}`
      );
      this._analysisElements.reset.disabled = !Array.isArray(
        this.services.readAnalysisRect(this.model),
      );
      return true;
    }

    async loadAnalysis(force = false) {
      if (!this._analysisEnabled || this.disposed || !this._isEnabled()) return false;
      if (!this._analysisAvailable()) {
        this.clearAnalysis();
        return false;
      }
      const captureId = this.model.activeCaptureId;
      if (!force && this.analysisCaptureId === captureId && this.analysisImageUrl) {
        this.drawAnalysis();
        return true;
      }
      this._cancelAnalysisRequest();
      const version = ++this._analysisVersion;
      const abort = typeof root.AbortController === 'function' ? new root.AbortController() : null;
      let operation;
      try {
        operation = this.services.requestAnalysis(captureId, {
          force: Boolean(force),
          signal: abort?.signal,
        });
      } catch (error) {
        this.services.onError(error, 'analysis-image');
        this.clearAnalysis(error.message);
        return false;
      }
      const request = {
        captureId,
        version,
        abort,
        cancel: typeof operation?.cancel === 'function' ? () => operation.cancel() : null,
        cancelled: false,
      };
      this._analysisRequest = request;
      const promise = operation?.promise === undefined ? Promise.resolve(operation) : operation.promise;
      try {
        const loaded = await promise;
        const responseCaptureId = loaded?.captureId ?? loaded?.responseCapture;
        const current = (
          !request.cancelled
          && !this.disposed
          && this._analysisRequest === request
          && version === this._analysisVersion
          && captureId === this.model.activeCaptureId
          && responseCaptureId === captureId
          && this._analysisAvailable()
        );
        if (!current) return false;
        const nextUrl = this._replaceAnalysisImageUrl(loaded.blob, loaded);
        this.analysisImageUrl = nextUrl;
        this.analysisCaptureId = captureId;
        this.analysisShape = Array.isArray(loaded.shape) ? [...loaded.shape] : null;
        this.analysisDefaultRect = Array.isArray(loaded.rect) ? [...loaded.rect] : null;
        this._analysisElements.image.src = nextUrl;
        this._analysisElements.unavailable.classList.add('hidden');
        this._analysisElements.viewer.classList.remove('hidden');
        this.drawAnalysis();
        return true;
      } catch (error) {
        if (request.cancelled || this._analysisRequest !== request || this.disposed) return false;
        this.services.onError(error, 'analysis-image');
        this.clearAnalysis(error.message);
        return false;
      } finally {
        if (this._analysisRequest === request) this._analysisRequest = null;
      }
    }

    resetAnalysis() {
      if (!this._analysisEnabled || !Array.isArray(this.services.readAnalysisRect(this.model))) {
        return false;
      }
      this._writeAnalysisRect(null);
      this._completeAnalysisEdit();
      return true;
    }

    get histograms() {
      return this._histograms;
    }

    get densityBounds() {
      return this._isEnabled() ? this._densityBounds : null;
    }

    get densityProbe() {
      return this._densityProbeValue;
    }

    _histogramKey(captureId, selectionVersion) {
      return `${String(captureId)}:${Number(selectionVersion) || 0}`;
    }

    _currentHistogramSelection(captureId, selectionVersion) {
      return captureId === this.services.currentCaptureId()
        && selectionVersion === this.services.currentSelectionVersion();
    }

    clearHistogram(options = {}) {
      if (this._histogramRetryTimer !== null) {
        this.services.cancelRetry(this._histogramRetryTimer);
        this._histogramRetryTimer = null;
      }
      this._histogramGeneration += 1;
      this._histogramChainKey = null;
      this._histogramRequestPromise = null;
      this._histograms = null;
      this._histogramCaptureId = null;
      if (options.clearBounds) this._densityBounds = null;
      if (this._densityEnabled && !this.disposed) this.drawDensity();
      return true;
    }

    setDensityProbe(value) {
      this._densityProbeValue = Array.isArray(value) ? [...value] : null;
      if (this._densityEnabled && !this.disposed) this.drawDensity();
      return this._densityProbeValue;
    }

    loadHistogram(captureId, selectionVersion) {
      if (!this._ownsHistogramData || this.disposed || !this._isEnabled()) return Promise.resolve(false);
      if (!this._currentHistogramSelection(captureId, selectionVersion)) {
        return Promise.resolve(false);
      }
      const key = this._histogramKey(captureId, selectionVersion);
      if (this._histogramChainKey === key) {
        return this._histogramRequestPromise || Promise.resolve(false);
      }
      this.clearHistogram();
      this._histogramChainKey = key;
      const generation = this._histogramGeneration;
      return this._requestHistogram(captureId, selectionVersion, generation, key);
    }

    async _requestHistogram(captureId, selectionVersion, generation, key) {
      if (
        this.disposed
        || generation !== this._histogramGeneration
        || key !== this._histogramChainKey
        || !this._currentHistogramSelection(captureId, selectionVersion)
      ) return false;
      let operation;
      try {
        operation = this.services.requestHistogram(captureId);
      } catch (error) {
        if (
          generation === this._histogramGeneration
          && key === this._histogramChainKey
        ) this._histogramChainKey = null;
        return Promise.reject(error);
      }
      const promise = Promise.resolve(operation);
      this._histogramRequestPromise = promise;
      let result;
      try {
        result = await promise;
      } catch (error) {
        if (
          generation === this._histogramGeneration
          && key === this._histogramChainKey
        ) this._histogramChainKey = null;
        throw error;
      } finally {
        if (this._histogramRequestPromise === promise) this._histogramRequestPromise = null;
      }
      if (
        this.disposed
        || generation !== this._histogramGeneration
        || key !== this._histogramChainKey
        || !this._currentHistogramSelection(captureId, selectionVersion)
        || result.capture_id !== this.services.currentCaptureId()
      ) {
        if (generation === this._histogramGeneration) this._histogramChainKey = null;
        return false;
      }
      if (result.pending) {
        if (this._histogramRetryTimer !== null) {
          this.services.cancelRetry(this._histogramRetryTimer);
        }
        this._histogramRetryTimer = this.services.scheduleRetry(() => {
          this._histogramRetryTimer = null;
          this._requestHistogram(captureId, selectionVersion, generation, key)
            .catch(error => this.services.onError(error, 'histogram'));
        }, 500);
        return false;
      }
      this._histogramChainKey = null;
      this._histograms = result;
      this._histogramCaptureId = captureId;
      if (result.bounds) {
        const changed = JSON.stringify(result.bounds) !== JSON.stringify(this._densityBounds);
        this._densityBounds = result.bounds;
        if (changed) this.services.onDensityBoundsChanged(result.bounds, this.model);
      }
      this.drawDensity();
      return true;
    }

    _densityChannel() {
      const channel = this._densityElements.channel.value;
      return DENSITY_CHANNELS.includes(channel) ? channel : DENSITY_CHANNELS[0];
    }

    // The hovered pixel on the curve (user request, 2026-11-23: "hover a spot
    // in the clouds, see where those clouds are on the curves tool"): a line
    // across the plot at its density, a dot where the curve sends it, and
    // the densities in and out, above film base.
    _densityProbe(histograms, channel, points) {
      const probe = this.services.readDensityProbe(this.model);
      if (!Array.isArray(probe) || !Array.isArray(points)) return null;
      const index = DENSITY_CHANNELS.indexOf(channel);
      const raw = Number(probe[index]);
      if (!Number.isFinite(raw)) return null;
      const x = clamp01(raw);
      const y = clamp01(this._evaluateCurve(points, x));
      const bounds = this._densityBounds?.[index];
      const color = DENSITY_COLORS[channel];
      const result = {
        cx: densityX(x),
        cy: densityY(y),
        radius: 4,
        color,
        line: [densityX(x), densityY(1), densityX(x), densityY(0)],
        title: `Hovered pixel: ${Math.round(x * 1000) / 10}% of the density range`,
      };
      if (Array.isArray(bounds) && bounds[1] > bounds[0]) {
        const span = bounds[1] - bounds[0];
        const input = (bounds[0] + x * span).toFixed(2);
        const output = (bounds[0] + y * span).toFixed(2);
        result.title = `${input} → ${output}`;
        result.label = {
          x: x > 0.6 ? densityX(x) - 5 : densityX(x) + 5,
          y: densityY(1) + 12,
          anchor: x > 0.6 ? 'end' : 'start',
          text: `${input} → ${output}`,
        };
      }
      return result;
    }

    _updateDensityUndo() {
      if (!this._densityEnabled) return;
      this._densityElements.undo.disabled = !this._densityHistory[this._densityChannel()].length;
    }

    _rememberDensity(channel, points) {
      const history = this._densityHistory[channel];
      history.push(cloneCurve(points));
      if (history.length > 100) history.shift();
      this._updateDensityUndo();
    }

    drawDensity() {
      if (!this._densityEnabled || this.disposed || !this._isEnabled()) return false;
      const channel = this._densityChannel();
      // During a drag, the dragged points: the saved curve is read as a copy
      // and changes only when the drag ends (user report, 2026-11-23: the
      // point did not follow the pointer until the images had rendered)
      const live = this._densityCurveTool?.liveSelection();
      const points = (live?.key === channel ? live.points : null)
        || this.services.readDensityCurve(channel, this.model) || identityCurve();
      const histograms = this.services.readDensityHistograms(this.model);
      if (histograms?.bounds) this.services.writeDensityBounds(histograms.bounds, this.model);
      this._densityElements.line.setAttribute(
        'd',
        densityCurvePath(points, this._evaluateCurve),
      );
      this._densityElements.line.style.stroke = DENSITY_COLORS[channel];
      this._drawDensitySources(channel);
      // The shared curve tool draws the reference lines. The black and white
      // points of a density curve are its first and last points.
      this._densityCurveTool.drawReferences({
        black: points[0],
        white: points[points.length - 1],
        before: this._densityElements.line,
      });
      if (histograms) {
        this._densityHistogramView.draw({
          channel,
          histograms,
          probe: this._densityProbe(histograms, channel, points),
        });
      } else {
        this._densityHistogramView.clear();
      }
      const visibleRadius = curvePointRadius(this._densityElements.plot, 3);
      const hitRadius = curvePointRadius(this._densityElements.plot, 9);
      const handles = [];
      points.forEach((point, index) => {
        const hit = this.services.createSvgNode('circle', {
          cx: densityX(point[0]),
          cy: densityY(point[1]),
          r: hitRadius,
          class: 'handle curve-handle-hit',
        });
        hit.dataset.curveIndex = index;
        const dot = this.services.createSvgNode('circle', {
          cx: densityX(point[0]),
          cy: densityY(point[1]),
          r: visibleRadius,
          fill: DENSITY_COLORS[channel],
          class: 'curve-handle-dot',
        });
        handles.push(hit, dot);
      });
      this._densityElements.handles.replaceChildren(...handles);
      this._updateDensityUndo();
      return true;
    }

    /** Show where each stretch of the density curves comes from, or nothing for null. */
    setDensitySources(sources) {
      this._densitySources = sources && typeof sources === 'object' ? sources : null;
      if (this._densityEnabled && !this.disposed) this.drawDensity();
      return true;
    }

    _drawDensitySources(channel) {
      const target = this._densityElements.sources;
      if (!target) return;
      // A stretch with its densities is placed on the current bounds (2026-11-18)
      const bounds = this._densityBounds?.[DENSITY_CHANNELS.indexOf(channel)];
      const stretches = this._densitySources?.[channel]?.map(item => (
        Array.isArray(item.density) && Array.isArray(bounds) && bounds[1] > bounds[0]
          ? {...item, range: item.density.map(value => (value - bounds[0]) / (bounds[1] - bounds[0]))}
          : item));
      this._drawDensitySourceKey(Array.isArray(stretches));
      if (!Array.isArray(stretches)) {
        target.replaceChildren();
        return;
      }
      // Stretches no input decided are extended: fill them as "none"
      const parts = [];
      let at = 0;
      for (const item of [...stretches].sort((a, b) => a.range[0] - b.range[0])) {
        const [start, end] = item.range.map(clamp01);
        if (start > at) parts.push({source: 'none', start: at, end: start});
        if (end > Math.max(start, at)) parts.push({source: item.source, start: Math.max(start, at), end});
        at = Math.max(at, end);
      }
      if (at < 1) parts.push({source: 'none', start: at, end: 1});
      target.replaceChildren(...parts.map(part => this.services.createSvgNode('rect', {
        x: densityX(part.start),
        y: densityY(1),
        width: Math.max(0, densityX(part.end) - densityX(part.start)),
        height: densityY(0) - densityY(1),
        class: `density-source density-source-${part.source}`,
      })));
    }

    _drawDensitySourceKey(shown) {
      const key = this._densityElements.sourceKey;
      if (!key) return;
      key.hidden = !shown;
      if (!shown || key.childElementCount) return;
      const doc = key.ownerDocument;
      key.replaceChildren(...Object.entries(DENSITY_SOURCE_LABELS).map(([source, label]) => {
        const item = doc.createElement('span');
        item.className = 'density-source-key-item';
        item.dataset.source = source;
        const swatch = doc.createElement('span');
        swatch.className = `density-source-swatch density-source-${source}`;
        item.append(swatch, label);
        return item;
      }));
    }

    _commitDensity({before, points, selection}) {
      this._rememberDensity(selection.key, before);
      this.services.writeDensityCurve(selection.key, points, this.model);
      this.services.markDensityCustom(this.model);
      // The curve shows its new points now; the images follow when they render
      this.drawDensity();
      if (!this._densityCurvesEqual(before, points)) this._rebuild();
    }

    _undoDensity() {
      const channel = this._densityChannel();
      const previous = this._densityHistory[channel].pop();
      if (!previous) return false;
      const current = cloneCurve(this.services.readDensityCurve(channel, this.model));
      this.services.writeDensityCurve(channel, cloneCurve(previous), this.model);
      this.services.markDensityCustom(this.model);
      this.drawDensity();
      if (!this._densityCurvesEqual(current, previous)) this._rebuild();
      return true;
    }

    _resetDensity() {
      const channel = this._densityChannel();
      const before = cloneCurve(this.services.readDensityCurve(channel, this.model));
      const reset = identityCurve();
      if (JSON.stringify(before) === JSON.stringify(reset)) return false;
      this._rememberDensity(channel, before);
      this.services.writeDensityCurve(channel, reset, this.model);
      this.services.markDensityCustom(this.model);
      this.drawDensity();
      if (!this._densityCurvesEqual(before, reset)) this._rebuild();
      return true;
    }

    // Replace the density curves of the channels in ``curves`` (red, green,
    // blue point lists) as one edit. Each channel can be undone on its own.
    // The roll grey-scale analysis supplies these (2026-10-29).
    /** The grey dropper (user request, 2026-11-23: "add a grey dropper";
     * "treat grey points as an input to neutralization"). While it is on, a
     * click on a card marks that spot grey (``pickGrey``); the roll keeps
     * the pick for the next Neutralize. The switch lives with "Identify test
     * charts". */
    setGreyDropper(enabled) {
      this._greyDropper = Boolean(enabled) && Boolean(this.services.pickGrey);
      this.grid.classList.toggle('grey-dropper', this._greyDropper);
      return this._greyDropper;
    }

    // Where a pointer event falls on a card's picture, as 0 to 1 of the
    // picture (the card shows the frame with its crop and turns, fitted
    // inside the card), or null outside it.
    _cardPoint(event) {
      const card = event?.target?.closest?.('[data-list-key]');
      if (!card || !this.grid.contains(card)) return null;
      const view = this._controllers.get(card.dataset.listKey)?.item;
      const image = card.querySelector('img');
      if (!view || view.captureId === undefined || view.captureId === null || !image) return null;
      const naturalWidth = image.naturalWidth, naturalHeight = image.naturalHeight;
      if (!(naturalWidth > 0) || !(naturalHeight > 0)) return null;
      const box = image.getBoundingClientRect();
      const scale = Math.min(box.width / naturalWidth, box.height / naturalHeight);
      if (!(scale > 0)) return null;
      const width = naturalWidth * scale, height = naturalHeight * scale;
      const x = (event.clientX - (box.left + (box.width - width) / 2)) / width;
      const y = (event.clientY - (box.top + (box.height - height) / 2)) / height;
      if (!(x >= 0 && x <= 1 && y >= 0 && y <= 1)) return null;
      return {captureId: String(view.captureId), point: [x, y]};
    }

    _hoverCard(event) {
      if (this.disposed || !this._densityEnabled || !this._isEnabled()) return;
      const spot = this._cardPoint(event);
      if (!spot || !this._densityBounds) {
        this._clearCardProbe();
        return;
      }
      // Read the spot once the pointer rests, so a pass over the roll does
      // not open every frame on the server
      root.clearTimeout(this._pointTimer);
      const sequence = ++this._pointSequence;
      this._pointTimer = root.setTimeout(() => {
        this._pointTimer = 0;
        this._pointPending = {...spot, bounds: this._densityBounds, sequence};
        this._runPoint();
      }, CARD_PROBE_REST_MS);
    }

    async _runPoint() {
      if (this._pointActive || !this._pointPending || this.disposed) return;
      const request = this._pointPending;
      this._pointPending = null;
      this._pointActive = true;
      try {
        const result = await this.services.requestPrecalPoint({
          capture_id: request.captureId, point: request.point, density_bounds: request.bounds,
        });
        if (!this.disposed && request.sequence === this._pointSequence && Array.isArray(result?.density)) {
          this._cardProbeShown = true;
          this.setDensityProbe(result.density);
        }
      } catch (_) {
        // A hover readout must not interrupt the work
      } finally {
        this._pointActive = false;
        if (this._pointPending) this._runPoint();
      }
    }

    _clearCardProbe() {
      this._pointSequence += 1;
      this._pointPending = null;
      root.clearTimeout(this._pointTimer);
      this._pointTimer = 0;
      if (this._cardProbeShown) {
        this._cardProbeShown = false;
        this.setDensityProbe(null);
      }
    }

    /**
     * The "Identify test charts" mode (user direction, 2026-10-30): hovering a
     * card shows ``label``; a click goes to ``identifyFrame``.
     */
    setIdentifyMode(enabled, label = '') {
      this._identifying = Boolean(enabled);
      this.grid.classList.toggle('identify-charts', this._identifying);
      this.grid.style.setProperty('--identify-label', JSON.stringify(String(label)));
      return this._identifying;
    }

    /** Take new density bounds before curves drawn over them arrive (a
     * Neutralize result whose curves pass the old top, 2026-11-23). */
    setDensityBounds(bounds) {
      if (!Array.isArray(bounds) || bounds.length !== 3) return false;
      this._densityBounds = bounds.map(pair => [Number(pair[0]), Number(pair[1])]);
      return true;
    }

    applyDensityCurves(curves = {}) {
      if (!this._densityEnabled || !curves || typeof curves !== 'object') return false;
      let changed = false;
      for (const channel of DENSITY_CHANNELS) {
        if (!Array.isArray(curves[channel])) continue;
        const before = cloneCurve(this.services.readDensityCurve(channel, this.model));
        const next = cloneCurve(curves[channel]);
        if (JSON.stringify(before) === JSON.stringify(next)) continue;
        this._rememberDensity(channel, before);
        this.services.writeDensityCurve(channel, next, this.model);
        changed = true;
      }
      if (!changed) return false;
      this.services.markDensityCustom(this.model);
      this.drawDensity();
      this._rebuild();
      return true;
    }

    clearDensityHistory() {
      if (!this._densityEnabled) return false;
      for (const channel of DENSITY_CHANNELS) this._densityHistory[channel].length = 0;
      this._updateDensityUndo();
      return true;
    }

    _recreateDensityChannelSelect(targetDocument) {
      const current = this._densityElements.channel;
      if (!current || !current.parentNode || !targetDocument?.createElement) return;
      const replacement = targetDocument.createElement('select');
      for (const attr of Array.from(current.attributes || [])) {
        replacement.setAttribute(attr.name, attr.value);
      }
      replacement.disabled = Boolean(current.disabled);
      for (const option of Array.from(current.options || [])) {
        const nextOption = targetDocument.createElement('option');
        nextOption.value = option.value;
        nextOption.textContent = option.textContent;
        nextOption.disabled = Boolean(option.disabled);
        replacement.append(nextOption);
      }
      replacement.value = current.value;
      replacement.onchange = () => this.drawDensity();
      current.onchange = null;
      current.replaceWith(replacement);
      this._densityElements.channel = replacement;
    }

    _restoreDensityEditor(redraw = true) {
      if (!this._densityEnabled) return;
      if (this.densityPopupWatch) root.clearInterval(this.densityPopupWatch);
      this.densityPopupWatch = 0;
      const {editor, home, popout} = this._densityElements;
      if (editor.parentElement !== home) {
        home.append(editor);
        this._recreateDensityChannelSelect(home.ownerDocument);
      }
      this.densityPopup = null;
      popout.textContent = 'Pop out';
      popout.title = 'Open a large density editor';
      popout.setAttribute('aria-label', popout.title);
      if (redraw && !this.disposed) this.drawDensity();
    }

    _openDensityPopup() {
      if (!this._densityEnabled || this.disposed) return false;
      if (this.densityPopup && !this.densityPopup.closed) {
        this.densityPopup.focus();
        return true;
      }
      const popup = this.services.openPopup(
        '',
        'nkcolor-density-curve',
        'popup=yes,width=960,height=760,resizable=yes,scrollbars=no',
      );
      if (!popup) {
        this.services.setStatus('Allow pop-up windows to open the density editor.');
        return false;
      }
      this.densityPopup = popup;
      popup.document.title = 'nkcolor — Density curve';
      const stylesheet = popup.document.createElement('link');
      stylesheet.rel = 'stylesheet';
      try {
        stylesheet.href = new root.URL('/static/styles/index.css', root.location.href).href;
      } catch (_error) {
        stylesheet.href = '/static/styles/index.css';
      }
      popup.document.head.replaceChildren(stylesheet);
      popup.document.body.className = 'density-popup-body';
      const host = popup.document.createElement('main');
      host.className = 'density-curve-popup-body';
      popup.document.body.replaceChildren(host);
      host.append(this._densityElements.editor);
      this._recreateDensityChannelSelect(popup.document);
      const button = this._densityElements.popout;
      button.textContent = 'Return';
      button.title = 'Return the density editor to the main window';
      button.setAttribute('aria-label', button.title);
      popup.addEventListener('beforeunload', () => this._restoreDensityEditor(), {once: true});
      this.densityPopupWatch = root.setInterval(() => {
        if (!this.densityPopup || this.densityPopup.closed) this._restoreDensityEditor();
      }, 250);
      popup.focus();
      this.drawDensity();
      return true;
    }

    _matrixSnapshot() {
      return this.services.readMatrix(this.model).map(row => row.map(Number));
    }

    _setMatrixDrag(value) {
      this._matrixDragging = Boolean(value);
      this.services.onMatrixDrag(this._matrixDragging);
    }

    _writeMatrixValue(entry, value) {
      if (entry.startValue === null) {
        entry.startValue = Number(this.services.readMatrix(this.model)[entry.row][entry.column]);
      }
      const matrix = this._matrixSnapshot();
      matrix[entry.row][entry.column] = Number(value);
      this.services.writeMatrix(matrix, this.model);
      this.services.updateExactMode(this.model);
    }

    _beginMatrix(entry) {
      if (entry.startValue === null) {
        entry.startValue = Number(this.services.readMatrix(this.model)[entry.row][entry.column]);
      }
      entry.dragging = true;
      this._setMatrixDrag(true);
    }

    _finishMatrix(entry) {
      if (entry.dragging) {
        entry.dragging = false;
        this._setMatrixDrag(false);
      }
      if (entry.startValue === null) return false;
      const before = entry.startValue;
      entry.startValue = null;
      const after = Number(this.services.readMatrix(this.model)[entry.row][entry.column]);
      if (Object.is(before, after)) return false;
      this.services.markDensityCustom(this.model);
      this._rebuild();
      return true;
    }

    _createMatrixControls(RangeControl) {
      const document = this._matrixHost.ownerDocument || root.document;
      this._matrixHost.replaceChildren();
      for (const [name, row, column, minimum, maximum] of MATRIX_FIELDS) {
        // The shared single-line slider row (range-control.js).
        const {row: sliderRow, input, output} = RangeControl.createRow(document, {
          id: `matrix${row}${column}`, label: name, min: minimum, max: maximum, step: '.002',
          value: row === column ? 1 : 0,
        });
        output.id = `matrixValue${row}${column}`;
        const entry = {row, column, input, output, control: null, startValue: null, dragging: false};
        entry.control = new RangeControl({
          input,
          output,
          read: () => this.services.readMatrix(this.model)[row][column],
          write: value => this._writeMatrixValue(entry, value),
          preview: noAction,
          commit: () => this._finishMatrix(entry),
          start: () => this._beginMatrix(entry),
          end: () => this._finishMatrix(entry),
          format: value => value.toFixed(3),
          reset: row === column ? 1 : 0,
        });
        this._matrixHost.append(sliderRow);
        this._matrixControls.push(entry);
      }
    }

    syncMatrix() {
      if (this.disposed) return false;
      if (this._shadowRolloff) {
        this._shadowRolloff.checked = this.services.readShadowRolloff(this.model) === true;
      }
      if (!this._matrixEnabled) return false;
      for (const entry of this._matrixControls) entry.control.sync();
      return true;
    }

    // The shadow colour roll-off is shared by the roll, like the matrix.
    _writeShadowRolloff() {
      if (this.disposed) return false;
      const value = this._shadowRolloff.checked === true;
      if (value === (this.services.readShadowRolloff(this.model) === true)) return false;
      this.services.writeShadowRolloff(value, this.model);
      this.services.updateExactMode(this.model);
      this.services.markDensityCustom(this.model);
      this._rebuild();
      return true;
    }

    get presets() {
      return [...this._presetValues];
    }

    _curvesMatch(first, second) {
      if (typeof this._densityCurvesEqual === 'function') {
        return this._densityCurvesEqual(first, second);
      }
      if (!Array.isArray(first) || !Array.isArray(second) || first.length !== second.length) {
        return false;
      }
      return first.every((point, index) => (
        Math.abs(Number(point[0]) - Number(second[index][0])) <= 1e-4
        && Math.abs(Number(point[1]) - Number(second[index][1])) <= 1e-4
      ));
    }

    _matchesPreset(preset) {
      if (!preset) return false;
      const rollFilm = this.services.readFilm(this.model);
      if (preset.film && rollFilm) {
        const norm = f => (
          f.align_base !== undefined || f.slopes !== undefined || f.light_balance !== undefined
            ? {
                align_base: Boolean(f.align_base),
                anchor_black: Boolean(f.anchor_black),
                slopes: String(f.slopes || 'nikon_c41'),
                light_balance: String(f.light_balance || 'off'),
              }
            : {
                align_base: String(f.type || 'c41') === 'ecn2' || Boolean(f.ecn2_development),
                anchor_black: false,
                slopes: String(f.type || 'c41') === 'ecn2' ? 'ecn2' : 'nikon_c41',
                light_balance: (String(f.type || 'c41') === 'ecn2' || Boolean(f.ecn2_development) || String(f.balance || 'daylight') !== 'daylight')
                  ? String(f.balance || 'daylight') : 'off',
              }
        );
        const a = norm(rollFilm), b = norm(preset.film);
        if (
          a.align_base !== b.align_base
          || a.anchor_black !== b.anchor_black
          || a.slopes !== b.slopes
          || a.light_balance !== b.light_balance
        ) {
          return false;
        }
      }
      const rollShadow = Boolean(this.services.readShadowRolloff(this.model));
      const presetShadow = Boolean(preset.shadow_rolloff);
      if (rollShadow !== presetShadow) return false;
      const matrix = this._matrixSnapshot();
      const targetMatrix = Array.isArray(preset.matrix) ? preset.matrix : identityMatrix();
      for (let r = 0; r < 3; r += 1) {
        for (let c = 0; c < 3; c += 1) {
          if (Math.abs(Number(matrix[r]?.[c] ?? 0) - Number(targetMatrix[r]?.[c] ?? 0)) > 1e-4) {
            return false;
          }
        }
      }
      const rollDensityCurves = this.services.readDensityCurves(this.model);
      for (const channel of DENSITY_CHANNELS) {
        if (
          Array.isArray(preset.density_curves?.[channel])
          && Array.isArray(rollDensityCurves?.[channel])
        ) {
          const current = cloneCurve(rollDensityCurves[channel]);
          const target = preset.density_curves[channel].map(
            point => [Number(point[0]), Number(point[1])],
          );
          if (!this._curvesMatch(current, target)) return false;
          continue;
        }
        const current = cloneCurve(this.services.readDensityCurve(channel, this.model));
        const target = (preset.curves?.[channel] || identityCurve()).map(
          point => [Number(point[0]), Number(point[1])],
        );
        if (!this._curvesMatch(current, target)) return false;
      }
      return true;
    }

    syncPresetSelection() {
      if (!this._presetEnabled || this.disposed) return 'custom';
      const matched = this._presetValues.find(preset => this._matchesPreset(preset));
      const next = matched ? String(matched.id) : 'custom';
      if (this._presetElements.select.value !== next) {
        this._presetElements.select.value = next;
      }
      return next;
    }

    async loadPresets(selected = null) {
      if (!this._presetEnabled || this.disposed || !this._isEnabled()) return [];
      const version = ++this._presetRequestVersion;
      try {
        const data = await this.services.requestPresetList();
        if (this.disposed || version !== this._presetRequestVersion) return [];
        this._presetValues = Array.isArray(data?.presets) ? data.presets : [];
        const document = this._presetElements.select.ownerDocument || root.document;
        const custom = document.createElement('option');
        custom.value = 'custom';
        custom.textContent = 'Custom';
        const options = [custom];
        for (const preset of this._presetValues) {
          const option = document.createElement('option');
          option.value = preset.id;
          option.textContent = `${preset.stock} / ${preset.development}`;
          options.push(option);
        }
        this._presetElements.select.replaceChildren(...options);
        if (selected !== null && selected !== undefined) {
          this._presetElements.select.value = selected;
        } else {
          this.syncPresetSelection();
        }
        this.services.onPresetsChanged([...this._presetValues]);
        return [...this._presetValues];
      } catch (error) {
        if (!this.disposed && version === this._presetRequestVersion) {
          this.services.setStatus(error.message);
        }
        return [];
      }
    }

    applyPreset(presetId) {
      if (!this._presetEnabled || this.disposed) return false;
      const preset = this._presetValues.find(
        candidate => String(candidate.id) === String(presetId),
      );
      if (!preset) return false;
      this._presetElements.select.value = String(preset.id);
      const hasDensityCurves = Boolean(
        preset.density_curves
        && typeof preset.density_curves === 'object'
        && DENSITY_CHANNELS.some(channel => Array.isArray(preset.density_curves[channel])),
      );
      if (hasDensityCurves && this.services.writeDensityCurves) {
        const nextDensity = Object.fromEntries(
          DENSITY_CHANNELS
            .filter(channel => Array.isArray(preset.density_curves[channel]))
            .map(channel => [
              channel,
              preset.density_curves[channel].map(point => [Number(point[0]), Number(point[1])]),
            ]),
        );
        const fallbackCurves = Object.fromEntries(
          DENSITY_CHANNELS.map(channel => [
            channel,
            (preset.curves?.[channel] || identityCurve()).map(
              point => [Number(point[0]), Number(point[1])],
            ),
          ]),
        );
        this.services.writeDensityCurves(nextDensity, fallbackCurves, this.model);
      } else {
        if (this.services.writeDensityCurves) {
          this.services.writeDensityCurves(null, null, this.model);
        }
        for (const channel of DENSITY_CHANNELS) {
          const points = (preset.curves?.[channel] || identityCurve()).map(
            point => [Number(point[0]), Number(point[1])],
          );
          this.services.writeDensityCurve(channel, points, this.model);
        }
      }
      this.services.clearDensityHistory();
      this.setDensitySources(null);
      const matrix = Array.isArray(preset.matrix)
        ? preset.matrix.map(row => row.map(Number))
        : identityMatrix();
      this.services.writeMatrix(matrix, this.model);
      this.services.writeShadowRolloff(Boolean(preset.shadow_rolloff), this.model);
      if (preset.film && this.services.writeFilm) {
        Promise.resolve(this.services.writeFilm(preset.film, this.model)).catch(error => {
          if (!this.disposed) this.services.setStatus(error.message || String(error));
        });
      }
      if (this._presetElements.stock) {
        this._presetElements.stock.value = preset.stock === 'Any stock' ? '' : preset.stock;
      }
      if (this._presetElements.development) {
        this._presetElements.development.value = (
          preset.development === 'No pre-calibration' ? '' : preset.development
        );
      }
      this.syncMatrix();
      this.services.drawDensity();
      this.services.commitBatchEdits(this.model);
      this.services.scheduleSharedState(this.model);
      this._rebuild();
      return true;
    }

    _applySelectedPreset() {
      if (!this._presetEnabled || this.disposed) return false;
      return this.applyPreset(this._presetElements.select.value);
    }

    _presetSnapshot(stockOverride = null, developmentOverride = null) {
      const snapshot = {
        stock: stockOverride === null
          ? (this._presetElements.stock?.value || '')
          : String(stockOverride),
        development: (
          developmentOverride === null
            ? (this._presetElements.development?.value || '')
            : String(developmentOverride)
        ),
        curves: Object.fromEntries(DENSITY_CHANNELS.map(channel => [
          channel,
          cloneCurve(this.services.readDensityCurve(channel, this.model)),
        ])),
        matrix: this._matrixSnapshot(),
        shadow_rolloff: Boolean(this.services.readShadowRolloff(this.model)),
      };
      const densityCurves = this.services.readDensityCurves(this.model);
      if (densityCurves && typeof densityCurves === 'object') {
        const cloned = Object.fromEntries(
          DENSITY_CHANNELS
            .filter(channel => Array.isArray(densityCurves[channel]))
            .map(channel => [channel, cloneCurve(densityCurves[channel])]),
        );
        if (Object.keys(cloned).length) snapshot.density_curves = cloned;
      }
      const film = this.services.readFilm(this.model);
      if (film && typeof film === 'object') {
        snapshot.film = {
          align_base: Boolean(film.align_base),
          anchor_black: Boolean(film.anchor_black),
          slopes: String(film.slopes || 'nikon_c41'),
          light_balance: String(film.light_balance || 'off'),
        };
      }
      return snapshot;
    }

    async saveNamedPreset(stock, development) {
      if (!this._presetEnabled || this.disposed) return null;
      const payload = this.services.serializePreset(this._presetSnapshot(stock, development));
      const saved = await this.services.requestPresetSave(payload);
      if (this.disposed) return null;
      await this.loadPresets(saved.id);
      if (this.disposed) return null;
      this.services.setStatus(`Saved ${saved.stock} / ${saved.development}.`);
      return saved;
    }

    async deletePreset(presetId) {
      if (!this._presetEnabled || this.disposed || !this.services.requestPresetDelete) return false;
      const payload = this.services.serializePresetDelete({id: String(presetId)});
      const data = await this.services.requestPresetDelete(payload);
      if (this.disposed) return false;
      if (Array.isArray(data?.presets)) {
        this._presetValues = data.presets;
      }
      await this.loadPresets();
      return true;
    }

    async _savePreset() {
      if (!this._presetEnabled || this.disposed) return false;
      try {
        const saved = await this.saveNamedPreset(
          this._presetElements.stock.value,
          this._presetElements.development.value,
        );
        return Boolean(saved);
      } catch (error) {
        if (!this.disposed) this.services.setStatus(error.message);
        return false;
      }
    }

    setActive(value) {
      if (this.disposed) return false;
      const active = Boolean(value) && this._isEnabled();
      if (active === this.active) return false;
      this.active = active;
      this.panel.classList.toggle('active', active);
      if (active) this.refresh();
      return true;
    }

    setClientProcessing(value) {
      if (this.disposed) return false;
      const enabled = Boolean(value);
      this.clientToggle.checked = enabled;
      if (enabled === this.clientEnabled) return false;
      this.clientEnabled = enabled;
      this.services.persistClientEnabled(enabled);
      if (!enabled) this.services.clearClientSources();
      this.invalidate();
      return true;
    }

    // Redraw one frame's card: its light changed, which changes only its own
    // conversion (2026-11-21: a light click redrew every card of the roll).
    invalidateCapture(captureId) {
      if (this.disposed) return 0;
      const key = String(captureId);
      const version = (this._captureVersions.get(key) || 0) + 1;
      this._captureVersions.set(key, version);
      if (this.active) this.refresh();
      return version;
    }

    invalidate() {
      if (this.disposed) return this.generation;
      this.generation += 1;
      this.services.invalidate({
        clientEnabled: this.clientEnabled,
        generation: this.generation,
      });
      if (this.active) this.refresh();
      return this.generation;
    }

    entries() {
      const result = [];
      const shown = new Set();
      for (const frame of this.model.scanFrames) {
        const item = this.services.captureForFrame(frame, this.model);
        if (!item || item.id === undefined || item.id === null) continue;
        const id = String(item.id);
        if (shown.has(id)) continue;
        shown.add(id);
        result.push([item, frame]);
      }
      for (const item of this.model.libraryItems) {
        if (!item || item.id === undefined || item.id === null) continue;
        const id = String(item.id);
        if (shown.has(id)) continue;
        shown.add(id);
        result.push([item, null]);
      }
      return result;
    }

    _cardView(item, logical, context) {
      const unreadable = item.process === 'unreadable';
      const preparing = !unreadable && (item.process === 'pending' || !item.cache_ready);
      const problem = evidence.captureProblem(item).text;
      // A scanned frame on the current strip shows its strip number, then its
      // file name (user direction, 2026-12-04: "put (1) at the beginning then
      // the full name"). A preview has no file of its own yet.
      const name = logical
        ? (item.preview ? `Frame ${logical.frame}` : `(${logical.frame}) ${item.name}`)
        : item.name;
      const interactive = !preparing && !unreadable;
      const view = {
        key: frameKey(item, logical),
        captureId: item.id,
        sourceItem: item,
        captureItem: item,
        contextItem: logical || item,
        frame: logical?.frame,
        active: item.id === this.model.activeCaptureId,
        interactive,
        preparing,
        unreadable,
        warning: problem && item.process !== 'pending' ? problem : '',
        title: problem || '',
        light: this.services.frameLight(item),
        caption: logical
          ? `${name} · ${frameState(logical)}`
          : preparing
            ? `${name} · Preparing`
            : unreadable
              ? `${name} · ${item.warning || 'Could not open'}`
              : item.cache_error
                ? `${name} · Preview fallback`
                : name,
      };
      if (preparing || unreadable) {
        view.placeholder = {
          text: glyphs.text(preparing ? 'pending' : 'warning'),
          className: `precalibration-placeholder ${preparing ? 'preparing' : 'unreadable'}`,
        };
        return view;
      }
      const clientEdit = this.services.clientEdit(item, this.model);
      const serverSource = this.services.thumbnailSource(item, this.model);
      if (!serverSource.startsWith('data:') && this.services.clientEligible(item, clientEdit, context.clientEnabled, this.model)) {
        const captureVersion = this._captureVersions.get(String(item.id)) || 0;
        // The edit is part of the key: a curve, matrix or frame edit change
        // draws the card again. Before, the card kept its first render until
        // a roll or light change, so it differed from the Edit thumbnail
        // (user report, 2026-11-25, 500T London roll).
        const editKey = editHash(clientEdit);
        // A rescan keeps the frame's ID; its pixels' hash changes (2026-12-02)
        const pixels = String(item.scan_hash || '');
        view.image = {
          source: `client-precal:${item.id}:${pixels}:${context.generation}:${captureVersion}:${editKey}`,
          alt: name,
          version: `${item.id}:${pixels}:${context.generation}:${captureVersion}:${editKey}`,
        };
        view.clientEdit = clientEdit;
        view.clientGeneration = context.generation;
        view.serverSource = serverSource;
      } else {
        view.image = {source: serverSource, alt: name};
      }
      return view;
    }

    _cancelClientRequest(image) {
      const request = this._clientRequests.get(image);
      if (!request) return;
      request.cancelled = true;
      request.cancelVisibility?.();
      request.abort?.abort();
      this._clientRequests.delete(image);
    }

    _releaseClientUrl(image) {
      const source = image.dataset.clientPrecalSource;
      const key = this._clientUrlKeys.get(image);
      if (key && this._objectUrls) this._objectUrls.delete(key);
      else if (source && image.dataset.clientPrecalOwned === '1') this._revokeClientUrl(source);
      this._clientUrlKeys.delete(image);
      delete image.dataset.clientPrecalSource;
      delete image.dataset.clientPrecalOwned;
    }

    _releaseCardImage(image) {
      this._cancelClientRequest(image);
      this._releaseClientUrl(image);
      this._releaseThumbnail(image);
      this._clientImages.delete(image);
    }

    // A strictly rising request time in milliseconds.
    _requestStamp() {
      const now = root.performance ? root.performance.now() : Date.now();
      this._lastStamp = Math.max(now, this._lastStamp + 1e-3);
      return this._lastStamp;
    }

    _clientSource(value, image) {
      if (typeof value === 'string') return {source: value, owned: false};
      if (value && typeof value === 'object' && typeof value.source === 'string') {
        return {source: value.source, owned: Boolean(value.owned)};
      }
      if (this._objectUrls) {
        const key = `precal-card:${++this._objectUrlSequence}`;
        const source = this._objectUrls.set(key, value);
        this._clientUrlKeys.set(image, key);
        return {source, owned: true, key};
      }
      return {source: this._createClientUrl(value), owned: true};
    }

    _releaseResolvedClientUrl(image, resolved) {
      if (resolved.key && this._objectUrls) {
        this._objectUrls.delete(resolved.key);
        if (this._clientUrlKeys.get(image) === resolved.key) this._clientUrlKeys.delete(image);
      } else if (resolved.owned) {
        this._revokeClientUrl(resolved.source);
      }
    }

    _loadCardImage(image, source, item) {
      this._cancelClientRequest(image);
      if (!item.clientEdit) {
        this._releaseClientUrl(image);
        this._clientImages.delete(image);
        this._loadThumbnail(image, source);
        return;
      }
      this._releaseThumbnail(image);
      this._clientImages.add(image);
      const abort = typeof root.AbortController === 'function' ? new root.AbortController() : null;
      const request = {
        id: ++this._requestSequence,
        generation: item.clientGeneration,
        cancelled: false,
        abort,
        cancelVisibility: null,
      };
      this._clientRequests.set(image, request);
      const current = () => (
        !request.cancelled
        && this._clientRequests.get(image) === request
        && request.generation === this.generation
        && image.isConnected
      );
      // A fast GPU image may come first; the exact image replaces it. The
      // request's time stamp decides (user direction, 2026-11-03): a GPU
      // image shows only when its request is newer than the image on the
      // card; an exact image from the same or a later request always shows.
      // The preview is encoded on its own, so it can finish after the exact
      // image of the same request.
      let shown = null;
      let priorUrl = image.dataset.clientPrecalSource
        ? {
          source: image.dataset.clientPrecalSource,
          owned: image.dataset.clientPrecalOwned === '1',
          key: this._clientUrlKeys.get(image) || null,
        }
        : null;
      const requestedAt = this._requestStamp();
      const show = (value, exact) => {
        if (!current()) return;
        const previous = this._cardShown.get(image) || {stamp: -Infinity, exact: true};
        if (exact ? requestedAt < previous.stamp : requestedAt <= previous.stamp) return;
        this._cardShown.set(image, {stamp: requestedAt, exact});
        const resolved = this._clientSource(value, image);
        if (!current()) {
          this._releaseResolvedClientUrl(image, resolved);
          return;
        }
        image.dataset.clientPrecalSource = resolved.source;
        image.dataset.clientPrecalOwned = resolved.owned ? '1' : '0';
        image.src = resolved.source;
        if (shown) this._releaseResolvedClientUrl(image, shown);
        if (priorUrl) {
          this._releaseResolvedClientUrl(image, priorUrl);
          priorUrl = null;
        }
        shown = resolved;
        if (resolved.key) this._clientUrlKeys.set(image, resolved.key);
      };
      request.cancelVisibility = this._whenVisible(image, () => {
        request.cancelVisibility = null;
        Promise.resolve(this.services.renderClientThumbnail(
          item.sourceItem,
          item.clientEdit,
          item.clientGeneration,
          {signal: abort?.signal, onPreview: value => show(value, false)},
        )).then(value => show(value, true)).catch(error => {
          if (!current()) return;
          this.services.onError(error, 'client-thumbnail');
          this._loadThumbnail(image, item.serverSource);
        });
      });
    }

    _createCard(view) {
      if (view.empty) return emptyCard(this.grid.ownerDocument || root.document);
      const controller = new this._FrameCard(this._adapter, view);
      this._controllers.set(view.key, controller);
      return controller.element;
    }

    _updateCard(view) {
      if (view.empty) return this.grid.querySelector('[data-list-key="empty"]');
      const controller = this._controllers.get(view.key);
      if (!controller) throw new Error(`PrecalibrationFeature lost card ${view.key}.`);
      controller.update(view);
      return controller.element;
    }

    _disposeCard(key) {
      const controller = this._controllers.get(String(key));
      if (!controller) return;
      this._controllers.delete(String(key));
      controller.dispose();
    }

    // Render again with the changed settings: the open image, then the
    // cards, whose keys hold their edit.
    _rebuild() {
      this.services.rebuild(this.model);
      this.refresh();
    }

    refresh() {
      if (this.disposed || !this.active || !this._isEnabled()) return [];
      const entries = this.entries();
      const context = Object.freeze({
        mode: 'precal',
        clientEnabled: this.clientEnabled,
        generation: this.generation,
      });
      const views = entries.map(([item, logical]) => this._cardView(item, logical, context));
      this._list.set(views.length ? views : [{key: 'empty', empty: true}]);
      if (this.clientEnabled) {
        root.setTimeout(() => {
          if (this.disposed || context.generation !== this.generation) return;
          entries.forEach(([item], index) => {
            if (views[index]?.clientEdit) {
              Promise.resolve(this.services.preloadClient(item, views[index].clientEdit)).catch(
                error => this.services.onError(error, 'client-preload'),
              );
            }
          });
        }, 0);
      }
      const readyCount = entries.reduce(
        (count, [item]) => count + (ready(item) ? 1 : 0),
        0,
      );
      let fallbackCount = 0;
      if (this.clientEnabled) {
        entries.forEach(([item], index) => {
          if (ready(item) && !views[index]?.clientEdit) fallbackCount += 1;
        });
      }
      if (!entries.length) {
        this.status.textContent = 'No images are ready.';
      } else if (this.clientEnabled) {
        this.status.textContent = `${readyCount} of ${entries.length} images ready · this device${
          fallbackCount ? ` · ${fallbackCount} server fallback` : ''
        }`;
      } else {
        this.status.textContent = `${readyCount} of ${entries.length} images ready · server previews`;
      }
      this._scheduleSource();
      return views;
    }

    ensureSource() {
      if (this.disposed || !this.active || !this._isEnabled()) return null;
      const captureId = this.model.activeCaptureId;
      if (this.model.editorAvailable && captureId !== null) {
        if (!this.services.hasHistogram(captureId, this.model)) {
          this._loadHistogram(captureId);
        }
        return captureId;
      }
      if (this._sourceRequest || this.model.selectionActive) return null;
      const entry = this.entries().find(([item]) => ready(item));
      if (!entry) return null;
      const item = entry[0];
      let operation;
      try {
        operation = this.services.selectItem(item, false);
      } catch (error) {
        this.services.onError(error, 'select');
        return null;
      }
      const promise = operation?.promise === undefined ? Promise.resolve(operation) : operation.promise;
      const request = {
        promise,
        cancel: typeof operation?.cancel === 'function' ? () => operation.cancel() : null,
      };
      this._sourceRequest = request;
      Promise.resolve(promise).catch(error => {
        this.services.onError(error, 'select');
      }).finally(() => {
        if (this._sourceRequest === request) this._sourceRequest = null;
      });
      return item.id;
    }

    _scheduleSource() {
      if (this._ensureScheduled) return;
      this._ensureScheduled = true;
      this.services.schedule(() => {
        this._ensureScheduled = false;
        this.ensureSource();
      });
    }

    _loadHistogram(captureId) {
      const key = String(captureId);
      if (this._histogramRequests.has(key)) return;
      for (const [oldKey, oldRequest] of this._histogramRequests) {
        this._histogramRequests.delete(oldKey);
        oldRequest.cancel?.();
      }
      let operation;
      try {
        operation = this.services.loadHistogram(captureId);
      } catch (error) {
        this.services.onError(error, 'histogram');
        return;
      }
      const promise = operation?.promise === undefined ? Promise.resolve(operation) : operation.promise;
      const request = {
        promise,
        cancel: typeof operation?.cancel === 'function' ? () => operation.cancel() : null,
      };
      this._histogramRequests.set(key, request);
      Promise.resolve(promise).catch(error => {
        this.services.onError(error, 'histogram');
      }).finally(() => {
        if (this._histogramRequests.get(key) === request) this._histogramRequests.delete(key);
      });
    }

    dispose() {
      if (this.disposed) return;
      if (this._histogramRetryTimer !== null) {
        this.services.cancelRetry(this._histogramRetryTimer);
        this._histogramRetryTimer = null;
      }
      this._histogramGeneration += 1;
      this._histogramChainKey = null;
      this._histogramRequestPromise = null;
      if (this._analysisEnabled) {
        this.clearAnalysis();
        this._analysisTool.destroy();
        this._analysisElements.reset.onclick = null;
      }
      if (this._densityEnabled) {
        const popup = this.densityPopup;
        if (popup && !popup.closed) popup.close();
        this._restoreDensityEditor(false);
        this._densityResizeObserver?.disconnect();
        this._densityCurveTool.destroy();
        this._densityElements.add.onclick = null;
        this._densityElements.undo.onclick = null;
        this._densityElements.reset.onclick = null;
        this._densityElements.channel.onchange = null;
        this._densityElements.popout.onclick = null;
        this.grid.removeEventListener('pointermove', this._cardMove);
        this.grid.removeEventListener('pointerleave', this._cardLeave);
        this.grid.ownerDocument?.removeEventListener('keydown', this._dropperKey);
        root.clearTimeout(this._pointTimer);
        this.clearDensityHistory();
      }
      if (this._matrixEnabled) {
        for (const entry of this._matrixControls) {
          entry.dragging = false;
          entry.control.destroy();
          entry.input.onpointerdown = null;
          entry.input.onpointerup = null;
          entry.input.onpointercancel = null;
          entry.input.onlostpointercapture = null;
        }
        this._matrixControls.length = 0;
        this._matrixHost.replaceChildren();
        this._setMatrixDrag(false);
      }
      if (this._presetEnabled) {
        this._presetRequestVersion += 1;
        this._presetElements.select.onchange = null;
        if (this._presetElements.save) this._presetElements.save.onclick = null;
        this._presetValues = [];
      }
      if (this._shadowRolloff) this._shadowRolloff.onchange = null;
      this.disposed = true;
      this.active = false;
      this.panel.classList.remove('active');
      this.clientToggle.removeEventListener('change', this._clientChange);
      if (this._sourceRequest?.cancel) this._sourceRequest.cancel();
      this._sourceRequest = null;
      for (const request of this._histogramRequests.values()) request.cancel?.();
      this._histogramRequests.clear();
      this._list?.clear();
      for (const image of Array.from(this._clientImages)) this._releaseCardImage(image);
      this._clientImages.clear();
      this._controllers.clear();
      this._objectUrls?.clear();
    }
  }

  root.NkcolorPrecalibrationFeature = Object.freeze({PrecalibrationFeature});
})(typeof globalThis === 'undefined' ? this : globalThis);
