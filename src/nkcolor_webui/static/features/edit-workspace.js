(function (root) {
  'use strict';

  const own = (value, key) => Object.prototype.hasOwnProperty.call(value, key);

  function requireObject(value, name) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`EditWorkspaceCoordinator needs ${name}.`);
    }
    return value;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditWorkspaceCoordinator needs ${name}.`);
    }
    return value;
  }

  function requireMethod(owner, method, name) {
    requireObject(owner, name);
    requireFunction(owner[method], `${name}.${method}`);
    return owner;
  }

  function cloneValue(value) {
    if (value === null || typeof value !== 'object') return value;
    if (Array.isArray(value)) return value.map(cloneValue);
    const result = {};
    for (const [key, item] of Object.entries(value)) result[key] = cloneValue(item);
    return result;
  }

  function equalValue(first, second) {
    if (first === second) return true;
    if (typeof first !== typeof second || first === null || second === null) return false;
    if (Array.isArray(first)) {
      return Array.isArray(second)
        && first.length === second.length
        && first.every((item, index) => equalValue(item, second[index]));
    }
    if (typeof first !== 'object' || Array.isArray(second)) return false;
    const firstKeys = Object.keys(first);
    const secondKeys = Object.keys(second);
    return firstKeys.length === secondKeys.length
      && firstKeys.every(key => own(second, key) && equalValue(first[key], second[key]));
  }

  class EditWorkspaceCoordinator {
    constructor(options = {}) {
      requireObject(options, 'options');
      const components = requireObject(options.components, 'components');
      const EditFeature = requireFunction(components.EditFeature, 'components.EditFeature');
      const EditLifecycle = requireFunction(components.EditLifecycle, 'components.EditLifecycle');
      this.state = requireObject(options.state, 'state');
      this.savedEdits = requireMethod(options.savedEdits, 'commitGeometries', 'savedEdits');
      requireFunction(this.savedEdits.geometry, 'savedEdits.geometry');

      const features = requireObject(options.features, 'features');
      const methodGroups = {
        render: ['clear', 'queue'],
        pixels: ['clear', 'invalidateCrop', 'invalidateBase', 'queueHistograms'],
        geometry: [
          'saveCurrentDraft', 'hasDraft', 'clearSelection', 'select', 'sync',
          'setCropGeometry', 'displayedGeometry', 'open', 'finish', 'quarterTurn',
        ],
        preview: ['clear', 'resetResolution', 'load', 'viewSnapshot'],
        viewport: ['clear', 'relayout'],
        precalibration: [
          'clearAnalysis', 'clearHistogram', 'syncMatrix', 'drawAnalysis', 'drawDensity',
          'loadHistogram', 'invalidate',
        ],
        color: ['setCmsAvailability', 'sync'],
        preferences: ['apply'],
        frameLibrary: ['selectableCaptures', 'invalidateCapture', 'revealCapture'],
        frameLists: ['invalidate', 'render'],
      };
      this.features = {};
      for (const [name, methods] of Object.entries(methodGroups)) {
        const feature = requireObject(features[name], `features.${name}`);
        for (const method of methods) requireFunction(feature[method], `features.${name}.${method}`);
        this.features[name] = feature;
      }
      this.features = Object.freeze(this.features);

      const elements = requireObject(options.elements, 'elements');
      for (const name of [
        'window', 'editPanel', 'levelOverlay', 'emptyPreview', 'viewLabel', 'timing',
        'renderStatus', 'cms', 'highlightRecovery',
      ]) requireObject(elements[name], `elements.${name}`);
      requireFunction(elements.window.addEventListener, 'elements.window.addEventListener');
      requireFunction(elements.window.removeEventListener, 'elements.window.removeEventListener');
      requireFunction(elements.editPanel.contains, 'elements.editPanel.contains');
      this.elements = elements;

      const runtime = requireObject(options.runtime, 'runtime');
      this.runtime = Object.freeze({
        readLibrary: requireFunction(runtime.readLibrary, 'runtime.readLibrary'),
        writeLibrary: requireFunction(runtime.writeLibrary, 'runtime.writeLibrary'),
      });

      const services = requireObject(options.services, 'services');
      this.services = Object.freeze({
        selectImage: requireFunction(services.selectImage, 'services.selectImage'),
        activateEdit: requireFunction(services.activateEdit, 'services.activateEdit'),
        scheduleState: requireFunction(services.scheduleState, 'services.scheduleState'),
        pushState: requireFunction(services.pushState, 'services.pushState'),
        readPreferences: requireFunction(services.readPreferences, 'services.readPreferences'),
        defaultEdit: requireFunction(services.defaultEdit, 'services.defaultEdit'),
        readDensityBounds: requireFunction(
          services.readDensityBounds,
          'services.readDensityBounds',
        ),
        setProcessing: requireFunction(services.setProcessing, 'services.setProcessing'),
        setStatus: requireFunction(services.setStatus, 'services.setStatus'),
        setCropEditingClass: requireFunction(
          services.setCropEditingClass,
          'services.setCropEditingClass',
        ),
        isPrecalibrationActive: requireFunction(
          services.isPrecalibrationActive,
          'services.isPrecalibrationActive',
        ),
        isCropOpen: requireFunction(services.isCropOpen, 'services.isCropOpen'),
        renderPrecalibration: requireFunction(
          services.renderPrecalibration,
          'services.renderPrecalibration',
        ),
        updateActiveThumbnail: requireFunction(
          services.updateActiveThumbnail,
          'services.updateActiveThumbnail',
        ),
        recordTiming: requireFunction(services.recordTiming, 'services.recordTiming'),
        createOperationId: services.createOperationId === undefined
          ? (version => String(version))
          : requireFunction(services.createOperationId, 'services.createOperationId'),
        report: services.report === undefined
          ? (() => {})
          : requireFunction(services.report, 'services.report'),
        now: services.now === undefined
          ? (() => root.performance.now())
          : requireFunction(services.now, 'services.now'),
      });

      this._runtime = {
        available: false,
        activeId: null,
        exactNikonAvailable: false,
        sourceQuarterTurns: 0,
        cropGeometry: null,
        cropEditing: false,
        pendingNikonRebuild: false,
      };
      this.disposed = false;

      this.lifecycle = new EditLifecycle({
        state: this.state,
        savedEdits: this.savedEdits,
        elements: {
          levelOverlay: elements.levelOverlay,
          emptyPreview: elements.emptyPreview,
          viewLabel: elements.viewLabel,
          timing: elements.timing,
          renderStatus: elements.renderStatus,
          cms: elements.cms,
          highlightRecovery: elements.highlightRecovery,
        },
        runtime: {
          readLibrary: () => this._readLibrary(),
          write: patch => this._writeRuntime(patch),
        },
        features: {
          render: this.features.render,
          pixels: this.features.pixels,
          geometry: this.features.geometry,
          preview: this.features.preview,
          viewport: this.features.viewport,
          precalibration: this.features.precalibration,
          color: this.features.color,
          preferences: this.features.preferences,
        },
        scheduleState: this.services.scheduleState,
        setProcessing: this.services.setProcessing,
        readPreferences: this.services.readPreferences,
      });

      this.edit = new EditFeature({services: {
        selectImage: this.services.selectImage,
        beginSelection: context => this.lifecycle.beginSelection(context),
        leaveCurrent: context => this.lifecycle.leaveCurrent(context),
        acceptSelection: context => this.lifecycle.acceptSelection(context),
        renderCurrent: () => this.settle(),
        activateEdit: this.services.activateEdit,
        clearEditor: () => this.lifecycle.reset(),
        loadHistogram: context => this.features.precalibration.loadHistogram(
          context.activeId,
          context.version,
        ),
        syncControls: () => this.lifecycle.syncControls(),
        renderFrames: () => this.features.frameLists.render({force: true}),
        scheduleState: this.services.scheduleState,
        loadAnalysis: force => this.features.precalibration.loadAnalysis?.(force),
        renderPrecalibration: this.services.renderPrecalibration,
        isPrecalibrationActive: this.services.isPrecalibrationActive,
        isCropOpen: this.services.isCropOpen,
        openCropEditor: () => this.features.geometry.open(),
        setProcessing: this.services.setProcessing,
        setStatus: this.services.setStatus,
        recordTiming: this.services.recordTiming,
        createOperationId: this.services.createOperationId,
        report: this.services.report,
        now: this.services.now,
        revealSelection: item => this.features.frameLibrary.revealCapture(item.id),
      }});

      this._keyListener = event => this._handleKeydown(event);
      elements.window.addEventListener('keydown', this._keyListener);
    }

    get model() {
      return Object.freeze({
        available: this.available,
        activeId: this.activeId,
        exactNikonAvailable: this.exactNikonAvailable,
        sourceQuarterTurns: this.sourceQuarterTurns,
        cropGeometry: cloneValue(this.cropGeometry),
        cropEditing: this.cropEditing,
        libraryItems: cloneValue(this._readLibrary()),
      });
    }

    get available() { return this._runtime.available; }
    get activeId() { return this._runtime.activeId; }
    get exactNikonAvailable() { return this._runtime.exactNikonAvailable; }
    get sourceQuarterTurns() { return this._runtime.sourceQuarterTurns; }
    get cropGeometry() { return this._runtime.cropGeometry; }
    get cropEditing() { return this._runtime.cropEditing; }
    get selectionVersion() { return this.edit.selectionVersion; }
    get selectionActive() { return this.edit.selectionActive; }

    selectionSnapshot() {
      return this.edit.selectionSnapshot();
    }

    _readLibrary() {
      const library = this.runtime.readLibrary();
      if (!Array.isArray(library)) throw new TypeError('Edit workspace library must be an array.');
      return library;
    }

    _writeRuntime(patch = {}) {
      if (!patch || typeof patch !== 'object' || Array.isArray(patch)) {
        throw new TypeError('Edit workspace runtime patch must be an object.');
      }
      if (own(patch, 'editorAvailable')) this._runtime.available = Boolean(patch.editorAvailable);
      if (own(patch, 'available')) this._runtime.available = Boolean(patch.available);
      if (own(patch, 'activeCaptureId')) this._runtime.activeId = patch.activeCaptureId ?? null;
      if (own(patch, 'activeId')) this._runtime.activeId = patch.activeId ?? null;
      if (own(patch, 'exactNikonAvailable')) {
        this._runtime.exactNikonAvailable = Boolean(patch.exactNikonAvailable);
      }
      if (own(patch, 'sourceQuarterTurns')) {
        this._runtime.sourceQuarterTurns = Number(patch.sourceQuarterTurns) || 0;
      }
      if (own(patch, 'cropGeometry')) this._runtime.cropGeometry = patch.cropGeometry;
      if (own(patch, 'cropEditing')) this._runtime.cropEditing = Boolean(patch.cropEditing);
      if (own(patch, 'libraryItems')) {
        if (!Array.isArray(patch.libraryItems)) {
          throw new TypeError('Edit workspace libraryItems must be an array.');
        }
        this.runtime.writeLibrary(cloneValue(patch.libraryItems));
      }
    }

    hydrate(model = {}, options = {}) {
      if (this.disposed) return false;
      if (!model || typeof model !== 'object' || Array.isArray(model)) {
        throw new TypeError('Edit workspace model must be an object.');
      }
      const before = this.model;
      this._writeRuntime(model);
      const libraryItems = this._readLibrary();
      this.edit.update({
        available: this.available,
        activeId: this.activeId,
        libraryItems,
        ...(own(model, 'pendingRebuild') ? {pendingRebuild: model.pendingRebuild} : {}),
      }, {render: options.render !== false});
      return !equalValue(before, this.model);
    }

    update(model = {}, options = {}) {
      return this.hydrate(model, options);
    }

    setActive(active) {
      return this.edit.setActive(active);
    }

    select(item, showEditor = true, options = {}) {
      this.edit.update({
        available: this.available,
        activeId: this.activeId,
        libraryItems: this._readLibrary(),
      }, {render: false});
      return this.edit.select(item, showEditor, options);
    }

    moveSelection(delta, showEditor = true) {
      return this.edit.moveSelection(
        this.features.frameLibrary.selectableCaptures(),
        delta,
        showEditor,
      );
    }

    clear(message) {
      if (this.disposed) return false;
      const cleared = this.edit.clear();
      this.edit.update({libraryItems: this._readLibrary()}, {render: false});
      if (message) this.lifecycle.clearDisplay(message);
      return cleared;
    }

    syncControls() {
      return this.lifecycle.syncControls();
    }

    // The LS-5000 black setting as a render sends it: null when it is off or
    // the open image is not an LS-8000 scan, so other scans keep their
    // browser rendering and their cache keys.
    _ls5000BlackPayload() {
      const color = this.features.color;
      return typeof color.ls5000BlackPayload === 'function' ? color.ls5000BlackPayload() : null;
    }

    payload(quality = 'display', original = false) {
      const defaults = requireObject(this.services.defaultEdit(), 'default edit');
      const preferences = requireObject(this.services.readPreferences(), 'preferences');
      // Pre-calibration is an experimental preference, off by default (user
      // direction, 2026-11-09): off, its curves and matrix stay out of renders.
      const precalibration = preferences.experimental?.precalibration === true;
      return {
        curves: original || !precalibration ? defaults.curves : this.state.curves,
        // The saved form: the server renders it over its own density bounds.
        // Only when known: a request holds JSON values only.
        ...(original || !precalibration || !this.state.density_curves
          ? {} : {density_curves: this.state.density_curves}),
        matrix: original || !precalibration ? defaults.matrix : this.state.matrix,
        shadow_rolloff: !original && precalibration && this.state.shadow_rolloff === true,
        analysis_rect: original ? null : this.state.analysis_rect,
        density_bounds: precalibration ? this.services.readDensityBounds() : null,
        output: original ? defaults.output : this.state.output,
        cms: this.state.cms,
        highlight_recovery: original ? false : this.state.highlight_recovery,
        ...(!original && this.state.highlight_recovery && Number.isFinite(Number(this.state.highlight_recovery_knee)) && Math.abs(Number(this.state.highlight_recovery_knee) - 0.90) > 1e-6
          ? {highlight_recovery_knee: Math.max(0.50, Math.min(0.95, Number(this.state.highlight_recovery_knee)))}
          : {}),
        enhancement: original ? defaults.enhancement : this.state.enhancement,
        // A scan with no infrared layer shows the control as off, and the
        // server refuses dust removal for it: send what the control shows
        // (failed "Render current full preview" items, user report 2026-12-04).
        infrared_dust: original || this.features.color?.infraredAvailable === false
          ? 'off' : this.state.infrared_dust,
        ...(original || this.state.optical_dust_detect !== true ? {} : {optical_dust_detect: true}),
        ...(original || !this.state.optical_dust_model || this.state.optical_dust_model === 'ml'
          ? {} : {optical_dust_model: this.state.optical_dust_model}),
        ...(original || !Array.isArray(this.state.dust_strokes) || !this.state.dust_strokes.length
          ? {} : {dust_strokes: this.state.dust_strokes}),
        inversion_balance: original ? null : (this.state.inversion_balance ?? null),
        ls5000_black: original ? null : this._ls5000BlackPayload(),
        // The color fringe correction (Lens correction tab) only when it is on.
        ...(original || this.state.fringe_correction !== true ? {} : {fringe_correction: true}),
        preview_resolution: this.features.preview.viewSnapshot().resolution || 'fast',
        edit_preview_pixels: preferences.editPreviewPixels,
        quality,
        geometry: this.state.geometry,
      };
    }

    queueRender(quality = 'draft', original = false) {
      return this.features.render.queue(quality, original);
    }

    loadFullPreview(original = false, preserveView = true) {
      const rebuilding = this._runtime.pendingNikonRebuild;
      this._runtime.pendingNikonRebuild = false;
      // Whether the view is kept is the viewport's decision: it centres a newly
      // shown image once and keeps the view for every later render of it.
      return this.features.preview.load({original, preserveView, rebuilding});
    }

    settle() {
      return this.loadFullPreview(false);
    }

    markNikonRebuild() {
      if (this.disposed) return false;
      this._runtime.pendingNikonRebuild = true;
      return true;
    }

    async requestNikonRebuild() {
      if (this.disposed) return false;
      this.markNikonRebuild();
      if (this.services.isPrecalibrationActive()) {
        await this.services.pushState();
        this.features.precalibration.invalidate();
        return true;
      }
      return this.edit.requestRebuild();
    }

    displayedGeometry() {
      return this.features.geometry.displayedGeometry() || this.state.geometry;
    }

    committedGeometry(key) {
      return this.savedEdits.geometry(key);
    }

    setCropEditing(value) {
      this._runtime.cropEditing = Boolean(value);
      this.services.setCropEditingClass(this._runtime.cropEditing);
      return this._runtime.cropEditing;
    }

    acceptPreviewGeometry(geometry) {
      this._runtime.cropGeometry = geometry;
      this.features.geometry.setCropGeometry(geometry);
      this.features.pixels.invalidateCrop();
    }

    acceptEditedGeometry(geometry) {
      this._runtime.cropGeometry = geometry;
      this.features.pixels.invalidateCrop();
      // A crop or geometry edit may change the image's size on screen.
      this.features.viewport.relayout({resize: true});
      if (this.state.highlight_recovery) this.features.pixels.queueLive?.();
      this.features.pixels.queueHistograms();
      this.services.updateActiveThumbnail();
      return this.features.frameLists.render({sections: ['edit']});
    }

    async commitGeometryChanges({changes} = {}) {
      const changedKeys = this.savedEdits.commitGeometries(changes);
      if (!Array.isArray(changedKeys)) {
        throw new TypeError('Saved geometry commit must return an array.');
      }
      if (changedKeys.length) this.features.pixels.invalidateCrop();
      for (const key of changedKeys) {
        const id = String(key).startsWith('capture:') ? String(key).slice(8) : null;
        if (id) this.features.frameLibrary.invalidateCapture(id);
      }
      if (!changedKeys.length) return false;
      this.features.frameLists.invalidate();
      this.services.scheduleState();
      await this.services.pushState();
      this.features.frameLists.render({force: true});
      await this.features.precalibration.loadHistogram(this.activeId, this.selectionVersion);
      this.features.pixels.invalidateBase();
      this.markNikonRebuild();
      if (this.available) await this.settle();
      return true;
    }

    openCropEditor() {
      return this.features.geometry.open();
    }

    finishGeometryEdits() {
      return this.features.geometry.finish();
    }

    quarterTurnGeometry(kind) {
      return this.features.geometry.quarterTurn(kind);
    }

    _handleKeydown(event) {
      if (this.disposed || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) {
        return;
      }
      const target = event.target;
      if (target?.closest?.('input,select,textarea,[contenteditable="true"]')) return;
      let delta = 0;
      if (event.key === 'ArrowLeft') delta = -1;
      else if (event.key === 'ArrowRight') delta = 1;
      else if (this.elements.editPanel.contains(target) && event.key === 'ArrowUp') delta = -1;
      else if (this.elements.editPanel.contains(target) && event.key === 'ArrowDown') delta = 1;
      if (!delta) return;
      event.preventDefault();
      this.moveSelection(delta);
    }

    dispose() {
      if (this.disposed) return;
      this.elements.window.removeEventListener('keydown', this._keyListener);
      this.edit.dispose();
      this.disposed = true;
    }
  }

  root.NkcolorEditWorkspace = Object.freeze({EditWorkspaceCoordinator});
}(globalThis));
