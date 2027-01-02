(function (root) {
  'use strict';

  const noAction = () => {};
  const falseValue = () => false;

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditFeature needs a ${name} service.`);
    }
    return value;
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function dispatchLifecycleEvent(name, detail) {
    if (typeof root.document?.dispatchEvent !== 'function' || typeof root.CustomEvent !== 'function') {
      return;
    }
    root.document.dispatchEvent(new root.CustomEvent(name, detail === undefined ? undefined : {detail}));
  }

  function normalizedTurns(value) {
    const number = Number(value);
    return Number.isFinite(number) ? ((Math.round(number) % 4) + 4) % 4 : 0;
  }

  function messageFor(item, processing) {
    const preview = Boolean(item.preview);
    if (processing) return preview ? 'Processing preview…' : 'Processing scan…';
    return preview ? 'Opening preview…' : 'Opening scan…';
  }

  function requireLifecycleObject(value, name) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`EditLifecycle needs a ${name} object.`);
    }
    return value;
  }

  function requireLifecycleFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditLifecycle needs a ${name} service.`);
    }
    return value;
  }

  function requireLifecycleMethod(owner, method, name) {
    requireLifecycleObject(owner, name);
    requireLifecycleFunction(owner[method], `${name}.${method}`);
    return owner;
  }

  class EditLifecycle {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('EditLifecycle options must be an object.');
      }
      this.state = requireLifecycleObject(options.state, 'state');
      this.elements = requireLifecycleObject(options.elements, 'elements');
      for (const name of [
        'levelOverlay', 'emptyPreview', 'viewLabel', 'timing',
        'cms', 'highlightRecovery',
      ]) {
        requireLifecycleObject(this.elements[name], `elements.${name}`);
      }
      this.savedEdits = requireLifecycleMethod(options.savedEdits, 'setActive', 'savedEdits');
      for (const method of ['saveCurrent', 'read', 'restore']) {
        requireLifecycleFunction(this.savedEdits[method], `savedEdits.${method}`);
      }
      this.runtime = requireLifecycleMethod(options.runtime, 'write', 'runtime');
      requireLifecycleFunction(this.runtime.readLibrary, 'runtime.readLibrary');
      this.features = requireLifecycleObject(options.features, 'features');
      const featureMethods = {
        render: ['clear'],
        pixels: ['clear', 'invalidateCrop', 'invalidateBase'],
        geometry: ['saveCurrentDraft', 'hasDraft', 'clearSelection', 'select', 'sync'],
        preview: ['clear', 'resetResolution'],
        viewport: ['clear'],
        precalibration: [
          'clearAnalysis', 'clearHistogram', 'syncMatrix', 'drawAnalysis', 'drawDensity',
        ],
        color: ['setCmsAvailability', 'sync'],
        preferences: ['apply'],
      };
      for (const [name, methods] of Object.entries(featureMethods)) {
        const feature = requireLifecycleObject(this.features[name], `features.${name}`);
        for (const method of methods) {
          requireLifecycleFunction(feature[method], `features.${name}.${method}`);
        }
      }
      this.scheduleState = requireLifecycleFunction(options.scheduleState, 'scheduleState');
      this.setProcessing = requireLifecycleFunction(options.setProcessing, 'setProcessing');
      this.readPreferences = requireLifecycleFunction(options.readPreferences, 'readPreferences');
    }

    get savedActiveKey() {
      return this.savedEdits.activeKey;
    }

    clearDisplay(message = 'Opening image…') {
      dispatchLifecycleEvent('nkcolor:selection-begin');
      const {render, pixels, geometry, preview} = this.features;
      render.clear();
      this.runtime.write({cropGeometry: null, activeThumbnailUrl: null});
      pixels.clear();
      geometry.clearSelection();
      preview.clear();
      this.elements.levelOverlay.replaceChildren();
      this.elements.emptyPreview.textContent = message;
      this.elements.emptyPreview.style.display = 'flex';
      this.elements.viewLabel.textContent = message;
      this.elements.timing.textContent = '';
      this.setProcessing(true, message);
    }

    reset() {
      dispatchLifecycleEvent('nkcolor:selection-begin');
      const {render, pixels, geometry, preview, viewport, precalibration, color} = this.features;
      this.runtime.write({editorAvailable: false, activeCaptureId: null});
      this.savedEdits.setActive(null);
      this.runtime.write({
        exactNikonAvailable: false,
        cropGeometry: null,
        activeThumbnailUrl: null,
      });
      render.clear();
      this.runtime.write({cropEditing: false});
      pixels.clear();
      geometry.clearSelection();
      preview.clear();
      viewport.clear();
      precalibration.clearAnalysis();
      precalibration.clearHistogram({clearBounds: true});
      this.elements.levelOverlay.replaceChildren();
      this.elements.emptyPreview.textContent = 'Open a capture or fetch a scanner preview.';
      this.elements.emptyPreview.style.display = 'flex';
      this.elements.viewLabel.textContent = 'No image';
      this.elements.timing.textContent = '';
      if (this.elements.renderStatus) this.elements.renderStatus.textContent = 'No capture is open.';
      this.setProcessing(false, '');
      if (typeof color.setInfraredAvailability === 'function') {
        color.setInfraredAvailability(false);
      }
      if (typeof color.setLs5000BlackAvailability === 'function') {
        color.setLs5000BlackAvailability(false);
      }
      color.sync();
    }

    beginSelection(context = {}) {
      const {geometry, precalibration} = this.features;
      geometry.saveCurrentDraft();
      if (geometry.hasDraft()) this.scheduleState();
      this.runtime.write({editorAvailable: false});
      precalibration.clearHistogram();
      this.clearDisplay(context.message);
    }

    leaveCurrent() {
      this.savedEdits.saveCurrent();
      this.features.precalibration.clearAnalysis();
    }

    acceptSelection(context = {}) {
      const selected = requireLifecycleObject(context.result, 'selection result');
      const libraryItems = selected.library || this.runtime.readLibrary();
      this.runtime.write({
        activeCaptureId: selected.active_capture_id,
        libraryItems,
        editorAvailable: true,
        exactNikonAvailable: Boolean(context.nikonAvailable),
      });
      this.savedEdits.setActive(context.activeItem);
      this.runtime.write({sourceQuarterTurns: context.quarterTurns});
      // A newly opened image starts from the saved window setting. The user
      // keeps their own zoom while they stay on the same image: the viewport
      // applies this mode only when it first shows a different image.
      const openZoomMode = this.readPreferences().openZoom === 'fit' ? 'fit' : 'fit-buffer';
      if (typeof this.features.viewport.setOpenZoomMode === 'function') {
        this.features.viewport.setOpenZoomMode(openZoomMode);
      }
      this.savedEdits.restore(
        this.savedEdits.read(this.savedEdits.activeKey),
        Boolean(context.cmsSupported),
        context.quarterTurns,
      );
      this.runtime.write({cropGeometry: null});
      this.features.pixels.invalidateCrop();
      this.features.geometry.select({
        key: this.savedEdits.activeKey,
        geometry: this.state.geometry,
        sourceQuarterTurns: context.quarterTurns,
        cropGeometry: null,
      });
      this.features.preview.resetResolution();
      this.features.color.setCmsAvailability(Boolean(context.cmsSupported));
      if (typeof this.features.color.setInfraredAvailability === 'function') {
        this.features.color.setInfraredAvailability(Boolean(context.infraredAvailable));
      }
      if (typeof this.features.color.setBandingAvailability === 'function') {
        this.features.color.setBandingAvailability(!context.superFine);
      }
      if (typeof this.features.color.setLs5000BlackAvailability === 'function') {
        this.features.color.setLs5000BlackAvailability(Boolean(context.ls5000BlackAvailable));
      }
      if (!context.cmsSupported) this.state.cms = false;
      this.elements.cms.checked = Boolean(this.state.cms);
      this.elements.highlightRecovery.checked = Boolean(this.state.highlight_recovery);
      this.features.pixels.invalidateBase();
      this.runtime.write({activeThumbnailUrl: null});
    }

    syncControls() {
      this.features.geometry.sync();
      this.elements.cms.checked = Boolean(this.state.cms) && !this.elements.cms.disabled;
      this.elements.highlightRecovery.checked = Boolean(this.state.highlight_recovery);
      this.features.precalibration.syncMatrix();
      this.features.precalibration.drawAnalysis();
      this.features.precalibration.drawDensity();
      this.features.color.sync();
      this.features.preferences.apply(this.readPreferences());
    }
  }

  class EditFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('EditFeature options must be an object.');
      }
      const services = options.services || {};
      this.services = Object.freeze({
        selectImage: requireFunction(services.selectImage, 'selectImage'),
        beginSelection: requireFunction(services.beginSelection, 'beginSelection'),
        leaveCurrent: requireFunction(services.leaveCurrent, 'leaveCurrent'),
        acceptSelection: requireFunction(services.acceptSelection, 'acceptSelection'),
        renderCurrent: requireFunction(services.renderCurrent, 'renderCurrent'),
        activateEdit: optionalFunction(services.activateEdit, 'activateEdit'),
        clearEditor: optionalFunction(services.clearEditor, 'clearEditor'),
        loadHistogram: optionalFunction(services.loadHistogram, 'loadHistogram'),
        syncControls: optionalFunction(services.syncControls, 'syncControls'),
        renderFrames: optionalFunction(services.renderFrames, 'renderFrames'),
        scheduleState: optionalFunction(services.scheduleState, 'scheduleState'),
        loadAnalysis: optionalFunction(services.loadAnalysis, 'loadAnalysis'),
        renderPrecalibration: optionalFunction(
          services.renderPrecalibration,
          'renderPrecalibration',
        ),
        isPrecalibrationActive: optionalFunction(
          services.isPrecalibrationActive,
          'isPrecalibrationActive',
          falseValue,
        ),
        isCropOpen: optionalFunction(services.isCropOpen, 'isCropOpen', falseValue),
        openCropEditor: optionalFunction(services.openCropEditor, 'openCropEditor'),
        setProcessing: optionalFunction(services.setProcessing, 'setProcessing'),
        setStatus: optionalFunction(services.setStatus, 'setStatus'),
        onActiveChange: optionalFunction(services.onActiveChange, 'onActiveChange'),
        onBackgroundError: optionalFunction(
          services.onBackgroundError,
          'onBackgroundError',
        ),
        revealSelection: optionalFunction(services.revealSelection, 'revealSelection'),
        createOperationId: optionalFunction(
          services.createOperationId,
          'createOperationId',
          version => String(version),
        ),
        report: optionalFunction(services.report, 'report'),
        recordTiming: optionalFunction(services.recordTiming, 'recordTiming'),
        now: optionalFunction(
          services.now,
          'now',
          () => (root.performance ? root.performance.now() : Date.now()),
        ),
      });
      this.active = false;
      this.available = false;
      this.activeId = null;
      this._renderedId = null;
      this.libraryItems = [];
      this.pendingRebuild = false;
      this.selectionVersion = 0;
      this.selectionActive = false;
      this.selectionPending = null;
      this.selectionTargetId = null;
      this.disposed = false;
    }

    get model() {
      return {
        available: this.available,
        activeId: this.activeId,
        libraryItems: this.libraryItems.slice(),
      };
    }

    selectionSnapshot() {
      return Object.freeze({
        version: this.selectionVersion,
        active: this.selectionActive,
        pending: Boolean(this.selectionPending),
        targetId: this.selectionTargetId,
      });
    }

    update(model = {}, options = {}) {
      if (this.disposed) return false;
      if (!model || typeof model !== 'object' || Array.isArray(model)) {
        throw new TypeError('EditFeature model must be an object.');
      }
      if (Object.prototype.hasOwnProperty.call(model, 'available')) {
        this.available = Boolean(model.available);
      }
      if (Object.prototype.hasOwnProperty.call(model, 'activeId')) {
        this.activeId = model.activeId === undefined ? null : model.activeId;
      }
      if (Object.prototype.hasOwnProperty.call(model, 'libraryItems')) {
        if (!Array.isArray(model.libraryItems)) {
          throw new TypeError('EditFeature libraryItems must be an array.');
        }
        this.libraryItems = model.libraryItems.slice();
      }
      if (Object.prototype.hasOwnProperty.call(model, 'pendingRebuild')) {
        this.pendingRebuild = Boolean(model.pendingRebuild);
      }
      if (this.active && options.render !== false) {
        this.services.renderFrames(this._context('update'));
      }
      return true;
    }

    async setActive(value) {
      if (this.disposed) return false;
      const active = Boolean(value);
      if (active === this.active) return false;
      this.active = active;
      this.services.onActiveChange(active, this._context('tab'));
      if (!active) return true;
      this.services.renderFrames(this._context('tab'));
      if (this.activeId) {
        this.services.revealSelection({id: this.activeId});
      }
      if (
        this.available
        && this.activeId
        && (this.pendingRebuild || this._renderedId !== this.activeId)
      ) {
        this.pendingRebuild = false;
        const context = this._context('tab');
        const rendered = this.services.isCropOpen()
          ? await this.services.openCropEditor(context)
          : await this._renderCurrent('pending-rebuild');
        if (rendered !== false && this.activeId) {
          this._renderedId = this.activeId;
        }
      }
      return true;
    }

    requestRebuild() {
      if (this.disposed) return Promise.resolve(false);
      this.pendingRebuild = true;
      if (!this.active || !this.available) return Promise.resolve(false);
      this.pendingRebuild = false;
      return Promise.resolve(this._renderCurrent('rebuild')).then(rendered => {
        if (rendered !== false && this.activeId) this._renderedId = this.activeId;
        return true;
      });
    }

    select(item, showEditor = true, options = {}) {
      if (this.disposed) return Promise.resolve(false);
      if (!item || typeof item !== 'object' || item.id === undefined || item.id === null) {
        return Promise.reject(new TypeError('EditFeature selection needs an image id.'));
      }
      const version = ++this.selectionVersion;
      const operationId = this.services.createOperationId(version, item);
      this.selectionTargetId = item.id;
      const needsSelection = item.id !== this.activeId || !this.available;
      if (needsSelection) {
        this.available = false;
        this.services.beginSelection({
          item,
          version,
          message: messageFor(item, false),
          previousId: this.activeId,
        });
      }
      return new Promise(resolve => {
        if (this.selectionPending) this.selectionPending.resolve(false);
        this.selectionPending = {
          item,
          showEditor: Boolean(showEditor),
          follow: Boolean(options && options.follow),
          version,
          operationId,
          needsSelection,
          resolve,
        };
        this.services.report('image.open.browser', {
          stage: 'queued',
          operation_id: operationId,
          capture_id: item.id,
          needs_selection: needsSelection,
        });
        this._runSelectionQueue();
      });
    }

    moveSelection(items, delta, showEditor = true) {
      if (this.disposed || !Array.isArray(items) || !items.length) return false;
      // Count from the image the user last chose, even while it opens.
      // Counting from the open image sent fast arrow presses to the wrong
      // image (user report, 2026-10-30: edits dropped on changing images).
      const currentId = this.selectionPending?.item?.id ?? this.selectionTargetId ?? this.activeId;
      const current = items.findIndex(item => item.id === currentId);
      const index = Math.max(0, Math.min(items.length - 1, (current < 0 ? 0 : current) + Number(delta)));
      if (items[index].id === currentId) return false;
      this.services.revealSelection(items[index]);
      this.select(items[index], showEditor);
      return true;
    }

    clear() {
      if (this.disposed) return false;
      this.selectionVersion += 1;
      this.selectionTargetId = null;
      if (this.selectionPending) {
        this.selectionPending.resolve(false);
        this.selectionPending = null;
      }
      this.available = false;
      this.activeId = null;
      this._renderedId = null;
      this.libraryItems = [];
      this.pendingRebuild = false;
      this.services.clearEditor(this._context('clear'));
      this.services.renderFrames(this._context('clear'));
      return true;
    }

    dispose() {
      if (this.disposed) return;
      this.selectionVersion += 1;
      this.selectionTargetId = null;
      if (this.selectionPending) {
        this.selectionPending.resolve(false);
        this.selectionPending = null;
      }
      this.available = false;
      this.activeId = null;
      this._renderedId = null;
      this.libraryItems = [];
      this.pendingRebuild = false;
      this.services.clearEditor(this._context('dispose'));
      this.disposed = true;
    }

    async _runSelectionQueue() {
      if (this.selectionActive || this.disposed) return;
      this.selectionActive = true;
      try {
        while (this.selectionPending && !this.disposed) {
          const request = this.selectionPending;
          this.selectionPending = null;
          request.resolve(await this._performSelection(request));
        }
      } finally {
        this.selectionActive = false;
        if (this.selectionPending && !this.disposed) this._runSelectionQueue();
        else this.selectionTargetId = null;
      }
    }

    async _performSelection(request) {
      const {item, showEditor, follow, version, operationId, needsSelection} = request;
      const started = this.services.now();
      let stage = 'begin';
      try {
        if (showEditor) this.services.activateEdit();
        this.services.setProcessing(true, messageFor(item, true));
        this.services.setStatus(messageFor(item, false));
        if (needsSelection) {
          stage = 'select-request';
          this.services.report('image.open.browser', {
            stage,
            operation_id: operationId,
            capture_id: item.id,
          });
          this.services.leaveCurrent(this._context('leave', {item, version}));
          const result = await this.services.selectImage(item, {operationId, follow: Boolean(follow)});
          this.services.report('image.open.browser', {
            stage: 'select-response',
            operation_id: operationId,
            capture_id: item.id,
            elapsed_ms: Math.round((this.services.now() - started) * 10) / 10,
          });
          if (!this._current(version)) return false;
          this.activeId = result.active_capture_id;
          this._renderedId = null;
          if (Array.isArray(result.library)) this.libraryItems = result.library.slice();
          this.available = true;
          const activeItem = this.libraryItems.find(entry => entry.id === this.activeId) || item;
          const context = this._context('selection', {
            item,
            activeItem,
            result,
            version,
            quarterTurns: normalizedTurns(activeItem.frame_rotation),
            cmsSupported: Boolean(result.cms_supported),
            nikonAvailable: Boolean(result.nikon_available),
            infraredAvailable: Boolean(activeItem.infrared_available),
            superFine: Boolean(activeItem.super_fine),
            ls5000BlackAvailable: Boolean(result.ls5000_black_available),
          });
          this.services.acceptSelection(context);
          this._startBackground(
            () => this.services.loadHistogram(context),
            'histogram',
          );
          if (!this._current(version)) return false;
          this.services.syncControls(context);
          if (this.services.isPrecalibrationActive()) this.services.loadAnalysis(context);
          this.services.renderFrames(context);
          if (this.active && this.activeId) {
            this.services.revealSelection({id: this.activeId});
          }
          this.services.scheduleState(context);
        }
        if (!this._current(version)) return false;
        const context = this._context('selection', {item, version});
        if (!showEditor && this.services.isPrecalibrationActive()) {
          this.pendingRebuild = true;
          this.services.setProcessing(false, '');
          await this.services.renderPrecalibration(context);
          return true;
        }
        this.pendingRebuild = false;
        stage = 'preview';
        const rendered = this.services.isCropOpen()
          ? await this.services.openCropEditor(context)
          : await this._renderCurrent('selection');
        const current = this._current(version) && rendered !== false;
        if (current && this.activeId) {
          this._renderedId = this.activeId;
        }
        this.services.report('image.open.browser', {
          stage: current ? 'ready' : (this._current(version) ? 'preview-failed' : 'stale'),
          operation_id: operationId,
          capture_id: item.id,
          elapsed_ms: Math.round((this.services.now() - started) * 10) / 10,
        });
        if (this._current(version)) {
          dispatchLifecycleEvent('nkcolor:preview-ready', {captureId: this.activeId});
        }
        return current;
      } catch (error) {
        this.services.report('image.open.browser', {
          stage: 'failed',
          failed_stage: stage,
          operation_id: operationId,
          capture_id: item.id,
          elapsed_ms: Math.round((this.services.now() - started) * 10) / 10,
          error: error instanceof Error ? error.message : String(error),
        });
        if (this._current(version)) {
          this.services.setStatus(error instanceof Error ? error.message : String(error));
          this.services.setProcessing(false, '');
          dispatchLifecycleEvent('nkcolor:preview-ready', {captureId: this.activeId});
        }
        return false;
      } finally {
        this.services.recordTiming('open image total', this.services.now() - started);
      }
    }

    _renderCurrent(reason) {
      return this.services.renderCurrent(this._context(reason));
    }

    _startBackground(start, name) {
      let operation;
      try {
        operation = start();
      } catch (error) {
        this.services.onBackgroundError(error, name);
        return;
      }
      Promise.resolve(operation).catch(error => this.services.onBackgroundError(error, name));
    }

    _current(version) {
      return !this.disposed && version === this.selectionVersion;
    }

    _context(reason, extra = {}) {
      return {
        reason,
        available: this.available,
        activeId: this.activeId,
        libraryItems: this.libraryItems,
        selectionVersion: this.selectionVersion,
        ...extra,
      };
    }
  }

  root.NkcolorEditFeature = Object.freeze({EditFeature, EditLifecycle});
})(typeof globalThis === 'undefined' ? this : globalThis);
