(function (root) {
  'use strict';

  const noAction = () => {};

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditPreviewFeature needs a ${name} service.`);
    }
    return value;
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function requireElement(value, name) {
    if (!value || typeof value.addEventListener !== 'function') {
      throw new TypeError(`EditPreviewFeature needs the ${name} element.`);
    }
    return value;
  }

  function requireMethod(value, method, name) {
    if (!value || typeof value[method] !== 'function') {
      throw new TypeError(`EditPreviewFeature needs a ${name}.`);
    }
    return value;
  }

  class EditPreviewFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('EditPreviewFeature options must be an object.');
      }
      const elements = options.elements || {};
      this.image = requireElement(elements.image, 'image');
      this.fullDetail = requireElement(elements.fullDetail, 'full detail button');
      this.rawNegative = requireElement(elements.rawNegative, 'raw negative button');
      this.viewport = requireMethod(options.viewport, 'setSource', 'viewport');
      this.objectUrls = requireMethod(options.objectUrls, 'set', 'object URL store');
      requireMethod(options.objectUrls, 'delete', 'object URL store');

      const services = options.services || {};
      this.services = Object.freeze({
        isAvailable: requireFunction(services.isAvailable, 'isAvailable'),
        activeId: requireFunction(services.activeId, 'activeId'),
        loadPreview: requireFunction(services.loadPreview, 'loadPreview'),
        loadRaw: requireFunction(services.loadRaw, 'loadRaw'),
        sourceFor: requireFunction(services.sourceFor, 'sourceFor'),
        acceptGeometry: optionalFunction(services.acceptGeometry, 'acceptGeometry'),
        invalidateBase: optionalFunction(services.invalidateBase, 'invalidateBase'),
        updateThumbnail: optionalFunction(services.updateThumbnail, 'updateThumbnail'),
        renderFrames: optionalFunction(services.renderFrames, 'renderFrames'),
        queueHistogram: optionalFunction(services.queueHistogram, 'queueHistogram'),
        setBusy: optionalFunction(services.setBusy, 'setBusy'),
        setProcessing: optionalFunction(services.setProcessing, 'setProcessing'),
        setStatus: optionalFunction(services.setStatus, 'setStatus'),
        setLabel: optionalFunction(services.setLabel, 'setLabel'),
        setTiming: optionalFunction(services.setTiming, 'setTiming'),
        setLive: optionalFunction(services.setLive, 'setLive'),
        scheduleState: optionalFunction(services.scheduleState, 'scheduleState'),
        recordTiming: optionalFunction(services.recordTiming, 'recordTiming'),
        operationId: optionalFunction(services.operationId, 'operationId', () => ''),
        report: optionalFunction(services.report, 'report'),
        now: optionalFunction(
          services.now,
          'now',
          () => (root.performance ? root.performance.now() : Date.now()),
        ),
      });
      this.resolution = options.resolution === 'full' ? 'full' : 'fast';
      this.sourceMode = 'rendered';
      this.rawActive = false;
      this.currentUrl = null;
      this.rawUrl = null;
      // What the image element holds: 'none', 'edited', 'original' or 'raw'.
      // The browser-built preview draws into the live canvas and leaves the
      // image element as it was, so the element can still hold the raw
      // negative or the original after the view changes.
      this.imageContent = 'none';
      this.bound = false;
      this.disposed = false;
      this._previewGeneration = 0;
      this._rawGeneration = 0;
      this._previewController = null;
      this._rawController = null;
      this._detailClick = () => this.toggleDetail();
      this._rawClick = () => this.toggleRaw();
      this._syncDetailButton();
      this._syncRawButton();
    }

    bind() {
      if (this.disposed || this.bound) return false;
      this.bound = true;
      this.fullDetail.addEventListener('click', this._detailClick);
      this.rawNegative.addEventListener('click', this._rawClick);
      return true;
    }

    viewSnapshot() {
      return Object.freeze({
        resolution: this.resolution,
        sourceMode: this.sourceMode,
        rawActive: this.rawActive,
      });
    }

    async toggleDetail() {
      if (this.disposed) return false;
      this.resolution = this.resolution === 'full' ? 'fast' : 'full';
      this._syncDetailButton();
      this.services.invalidateBase();
      const operation = this.load({preserveView: true});
      this.services.scheduleState();
      return operation;
    }

    async load(options = {}) {
      if (this.disposed || !this.services.isAvailable()) return false;
      const original = Boolean(options.original);
      const preserveView = options.preserveView === undefined ? true : Boolean(options.preserveView);
      const rebuilding = Boolean(options.rebuilding);
      this._clearRaw();
      const generation = ++this._previewGeneration;
      if (this._previewController) this._previewController.abort();
      const controller = new root.AbortController();
      this._previewController = controller;
      const captureId = this.services.activeId();
      const operationId = this.services.operationId();
      const started = this.services.now();
      const busyMessage = rebuilding ? 'Rebuilding Nikon tables…' : 'Processing image…';
      const status = rebuilding
        ? busyMessage
        : this.resolution === 'full' ? 'Rendering full detail…' : 'Rendering editor preview…';
      this.services.setBusy(true);
      this.services.setProcessing(true, busyMessage);
      this.services.setStatus(status);
      this.services.report('image.preview.browser', {
        stage: 'start', operation_id: operationId, capture_id: captureId,
        resolution: this.resolution, original,
      });
      try {
        const result = await this.services.loadPreview({
          original,
          resolution: this.resolution,
          signal: controller.signal,
        });
        if (!this._previewCurrent(generation, captureId)) return false;
        if (result?.captureId && captureId && result.captureId !== captureId) return false;
        this.services.report('image.preview.browser', {
          stage: 'source-ready', operation_id: operationId, capture_id: captureId,
          path: result.client ? 'browser' : 'server',
        });
        if (result.client) {
          this.objectUrls.delete('editor-current');
          this.currentUrl = null;
          this.services.acceptGeometry(result.geometry);
          this.sourceMode = 'client';
          this.services.setLive(true);
          this.services.updateThumbnail();
          this.services.renderFrames();
          this.services.setLabel(original ? 'Original Nikon output' : 'Edited Nikon output');
          this.services.setTiming('browser preview');
          const source = this.services.sourceFor({
            result,
            image: this.image,
            sourceMode: this.sourceMode,
          });
          this.viewport.setSource(source, {preserveView});
          this.services.setStatus('Ready.');
          this.services.queueHistogram({original, captureId, path: 'browser'});
          this.services.report('image.preview.browser', {
            stage: 'ready', operation_id: operationId, capture_id: captureId,
            path: 'browser',
            elapsed_ms: Math.round((this.services.now() - started) * 10) / 10,
          });
          return true;
        }
        this.currentUrl = this.objectUrls.set('editor-current', result.blob);
        this.services.acceptGeometry(result.geometry);
        this.sourceMode = 'raw';
        this.services.setLive(false);
        this.image.src = this.currentUrl;
        this.imageContent = original ? 'original' : 'edited';
        this.services.report('image.preview.browser', {
          stage: 'decode-start', operation_id: operationId, capture_id: captureId,
          bytes: result.blob.size,
        });
        await this.image.decode();
        this.services.report('image.preview.browser', {
          stage: 'decode-done', operation_id: operationId, capture_id: captureId,
        });
        if (!this._previewCurrent(generation, captureId)) return false;
        this.services.updateThumbnail();
        this.services.renderFrames();
        this.services.setLabel(original ? 'Original Nikon output' : 'Edited Nikon output');
        const detail = this.resolution === 'full' ? 'full detail' : 'editor preview';
        // The raw Server-Timing header stays out of the toolbar (UI audit, 2026-11-13)
        this.services.setTiming(`${detail} · ${result.renderMs} ms`);
        const source = this.services.sourceFor({
          result,
          image: this.image,
          sourceMode: this.sourceMode,
        });
        this.viewport.setSource(source, {preserveView});
        this.services.setStatus('Ready.');
        this.services.queueHistogram({original, captureId, path: 'server'});
        this.services.report('image.preview.browser', {
          stage: 'ready', operation_id: operationId, capture_id: captureId,
          path: 'server',
          elapsed_ms: Math.round((this.services.now() - started) * 10) / 10,
        });
        return true;
      } catch (error) {
        this.services.report('image.preview.browser', {
          stage: controller.signal.aborted ? 'aborted' : 'failed',
          operation_id: operationId, capture_id: captureId,
          elapsed_ms: Math.round((this.services.now() - started) * 10) / 10,
          error: error instanceof Error ? error.message : String(error),
        });
        if (this._previewCurrent(generation, captureId)) {
          this.services.setStatus(error instanceof Error ? error.message : String(error));
        }
        return false;
      } finally {
        this.services.recordTiming('editor preview total', this.services.now() - started);
        if (generation === this._previewGeneration) {
          this._previewController = null;
          this.services.setBusy(false);
          this.services.setProcessing(false, '');
        }
      }
    }

    async toggleRaw() {
      if (this.disposed || !this.services.isAvailable()) return false;
      if (this.rawActive) return this.load({preserveView: true});
      ++this._previewGeneration;
      if (this._previewController) this._previewController.abort();
      this._previewController = null;
      const generation = ++this._rawGeneration;
      if (this._rawController) this._rawController.abort();
      const controller = new root.AbortController();
      this._rawController = controller;
      const captureId = this.services.activeId();
      this.rawNegative.disabled = true;
      try {
        const result = await this.services.loadRaw({captureId, signal: controller.signal});
        if (!this._rawCurrent(generation, captureId) || result.captureId !== captureId) return false;
        this.rawUrl = this.objectUrls.set('raw-negative', result.blob);
        this.rawActive = true;
        this._syncRawButton();
        this.services.setLive(false);
        this.image.src = this.rawUrl;
        this.imageContent = 'raw';
        await this.image.decode();
        if (!this._rawCurrent(generation, captureId)) return false;
        this.sourceMode = 'raw';
        this.services.setLabel('Raw negative scan');
        const source = this.services.sourceFor({
          result,
          image: this.image,
          sourceMode: this.sourceMode,
        });
        this.viewport.setSource(source, {preserveView: true});
        return true;
      } catch (error) {
        if (this._rawCurrent(generation, captureId)) {
          this.services.setStatus(error instanceof Error ? error.message : String(error));
        }
        return false;
      } finally {
        if (generation === this._rawGeneration) {
          this._rawController = null;
          this.rawNegative.disabled = false;
        }
      }
    }

    publishRendered(blob, options = {}) {
      if (this.disposed) return false;
      this.currentUrl = this.objectUrls.set('editor-current', blob);
      this.sourceMode = 'rendered';
      this.image.src = this.currentUrl;
      this.imageContent = options.original ? 'original' : 'edited';
      return this.currentUrl;
    }

    // True when the image element holds the edited render. The frame list
    // thumbnail is drawn from the edited render only.
    imageShowsEdit() {
      return !this.disposed && this.imageContent === 'edited';
    }

    resetResolution() {
      if (this.disposed) return false;
      this.resolution = 'fast';
      this._syncDetailButton();
      return true;
    }

    clearRaw() {
      if (this.disposed) return false;
      this._clearRaw();
      return true;
    }

    clear() {
      if (this.disposed) return false;
      ++this._previewGeneration;
      if (this._previewController) this._previewController.abort();
      this._previewController = null;
      this._clearRaw();
      this.objectUrls.delete('editor-current');
      this.currentUrl = null;
      this.sourceMode = 'rendered';
      this.image.removeAttribute('src');
      this.imageContent = 'none';
      this.services.setBusy(false);
      this.services.setProcessing(false, '');
      return true;
    }

    dispose() {
      if (this.disposed) return;
      if (this.bound) {
        this.fullDetail.removeEventListener('click', this._detailClick);
        this.rawNegative.removeEventListener('click', this._rawClick);
        this.bound = false;
      }
      this.clear();
      this.disposed = true;
    }

    _clearRaw() {
      ++this._rawGeneration;
      if (this._rawController) this._rawController.abort();
      this._rawController = null;
      this.rawActive = false;
      this.rawUrl = null;
      this._syncRawButton();
      this.objectUrls.delete('raw-negative');
    }

    _syncDetailButton() {
      const full = this.resolution === 'full';
      this.fullDetail.classList.toggle('active', full);
      this.fullDetail.textContent = full ? 'Fast preview' : 'Full detail';
    }

    _syncRawButton() {
      this.rawNegative.classList.toggle('active', this.rawActive);
      this.rawNegative.setAttribute('aria-pressed', this.rawActive ? 'true' : 'false');
      if (!this.rawActive && !this._rawController) this.rawNegative.disabled = false;
    }

    _previewCurrent(generation, captureId) {
      return !this.disposed
        && generation === this._previewGeneration
        && captureId === this.services.activeId();
    }

    _rawCurrent(generation, captureId) {
      return !this.disposed
        && generation === this._rawGeneration
        && captureId === this.services.activeId();
    }
  }

  root.NkcolorEditPreviewFeature = Object.freeze({EditPreviewFeature});
})(typeof globalThis === 'undefined' ? this : globalThis);
