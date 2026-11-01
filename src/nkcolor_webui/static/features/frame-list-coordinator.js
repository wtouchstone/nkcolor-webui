(function (root) {
  'use strict';

  const SECTIONS = Object.freeze(['scan', 'edit', 'precalibration']);
  const SECTION_SET = new Set(SECTIONS);
  const noAction = () => {};

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`FrameListCoordinator ${name} must be a function.`);
    }
    return value;
  }

  function requireObject(value, name) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`FrameListCoordinator ${name} must be an object.`);
    }
    return value;
  }

  function requestedSections(value) {
    const values = value === undefined || value === 'all'
      ? SECTIONS
      : Array.isArray(value) ? value : [value];
    const requested = new Set();
    for (const section of values) {
      if (!SECTION_SET.has(section)) {
        throw new RangeError(`Unknown FrameListCoordinator section: ${String(section)}`);
      }
      requested.add(section);
    }
    return SECTIONS.filter(section => requested.has(section));
  }

  function resultState() {
    return {scan: false, edit: false, precalibration: false};
  }

  function selectionValues(value) {
    if (value instanceof Set || Array.isArray(value)) return Array.from(value).sort();
    if (value === undefined || value === null) return [];
    throw new TypeError('FrameListCoordinator selection must be a Set or an array.');
  }

  function frameSignature(frame) {
    return {
      index: frame?.index,
      frame: frame?.frame,
      scanIndex: frame?.scanIndex,
      rect: frame?.rect,
      thumbnailBounds: frame?.thumbnailBounds,
      thumbnailFrame: frame?.thumbnailFrame,
      baseDensity: frame?.baseDensity,
      autoOffset: frame?.autoOffset,
      offset: frame?.offset,
      quarterTurns: frame?.quarterTurns,
      queued: frame?.queued,
      hasThumbnail: frame?.hasThumbnail,
      preview_capture_id: frame?.preview_capture_id,
      preview_offset: frame?.preview_offset,
      scan_capture_id: frame?.scan_capture_id,
      scan_offset: frame?.scan_offset,
      state: frame?.state,
      version: frame?.version,
      thumbnailVersion: frame?.thumbnailVersion,
    };
  }

  function normalizedModel(value) {
    const model = requireObject(value, 'model');
    if (!Array.isArray(model.scanFrames)) {
      throw new TypeError('FrameListCoordinator scanFrames must be an array.');
    }
    if (!Array.isArray(model.libraryItems)) {
      throw new TypeError('FrameListCoordinator libraryItems must be an array.');
    }
    selectionValues(model.selection);
    return model;
  }

  function signatures(model) {
    const shared = {
      scanFrames: model.scanFrames.map(frameSignature),
      libraryItems: model.libraryItems,
      thumbnailEdits: model.thumbnailEdits || null,
    };
    return {
      scan: JSON.stringify(shared),
      edit: JSON.stringify({
        ...shared,
        activeCaptureId: model.activeCaptureId ?? null,
        editorAvailable: Boolean(model.editorAvailable),
        selection: selectionValues(model.selection),
        batchEdits: Boolean(model.batchEdits),
      }),
      precalibration: JSON.stringify({
        ...shared,
        activeCaptureId: model.activeCaptureId ?? null,
        editorAvailable: Boolean(model.editorAvailable),
        exactNikonAvailable: Boolean(model.exactNikonAvailable),
        analysisRect: model.analysisRect || null,
        selectionActive: Boolean(model.selectionActive),
        histogramCaptureId: model.histogramCaptureId || null,
      }),
    };
  }

  class FrameListCoordinator {
    constructor(options = {}) {
      const config = requireObject(options, 'options');
      const features = requireObject(config.features, 'features');
      const scan = requireObject(features.scan, 'scan feature');
      const library = requireObject(features.library, 'library feature');
      const precalibration = requireObject(features.precalibration, 'Pre-calibration feature');
      requireFunction(scan.render, 'scan feature render');
      requireFunction(library.update, 'library feature update');
      requireFunction(precalibration.update, 'Pre-calibration feature update');

      this._features = {scan, library, precalibration};
      this._readModel = requireFunction(config.readModel, 'model reader');
      this._beforeRender = config.beforeRender === undefined
        ? noAction
        : requireFunction(config.beforeRender, 'beforeRender');
      this._recordRender = config.recordRender === undefined
        ? noAction
        : requireFunction(config.recordRender, 'recordRender');
      this._recordPerformance = config.recordPerformance === undefined
        ? noAction
        : requireFunction(config.recordPerformance, 'recordPerformance');
      this._now = config.now === undefined ? (() => root.performance.now()) : requireFunction(config.now, 'now');
      this._signatures = {scan: null, edit: null, precalibration: null};
      this._dirty = new Set(SECTIONS);
      this.disposed = false;
    }

    invalidate(section = 'all') {
      if (this.disposed) return false;
      for (const name of requestedSections(section)) this._dirty.add(name);
      return true;
    }

    render(options = {}) {
      if (this.disposed) return Object.freeze(resultState());
      const config = requireObject(options, 'render options');
      const sections = requestedSections(config.sections);
      const force = Boolean(config.force);
      this._beforeRender();
      const model = normalizedModel(this._readModel());
      const current = signatures(model);
      const rendered = resultState();
      const started = this._now();

      for (const section of sections) {
        if (!force && !this._dirty.has(section) && current[section] === this._signatures[section]) {
          continue;
        }
        if (section === 'scan') {
          this._features.scan.render({force});
        } else if (section === 'edit') {
          this._features.library.update({
            scanFrames: model.scanFrames,
            libraryItems: model.libraryItems,
            activeCaptureId: model.activeCaptureId ?? null,
            editorAvailable: Boolean(model.editorAvailable),
            selection: model.selection,
            batchEdits: Boolean(model.batchEdits),
          }, {force});
        } else {
          this._features.precalibration.update({
            scanFrames: model.scanFrames,
            libraryItems: model.libraryItems,
            activeCaptureId: model.activeCaptureId ?? null,
            editorAvailable: Boolean(model.editorAvailable),
            exactNikonAvailable: Boolean(model.exactNikonAvailable),
            analysisRect: model.analysisRect || null,
            selectionActive: Boolean(model.selectionActive),
            histogramCaptureId: model.histogramCaptureId || null,
          });
        }
        this._signatures[section] = current[section];
        this._dirty.delete(section);
        rendered[section] = true;
      }

      const changed = SECTIONS.filter(section => rendered[section]);
      if (changed.length) {
        this._recordRender(Object.freeze({
          force,
          sections: Object.freeze(changed),
          frame_count: model.scanFrames.length,
          queued_count: model.scanFrames.filter(frame => frame?.queued).length,
          library_count: model.libraryItems.length,
        }));
        this._recordPerformance('frame list render', this._now() - started);
      }
      return Object.freeze(rendered);
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      this._dirty.clear();
      this._signatures = {scan: null, edit: null, precalibration: null};
    }
  }

  root.NkcolorFrameListCoordinator = Object.freeze({FrameListCoordinator, SECTIONS});
})(typeof globalThis === 'undefined' ? this : globalThis);
