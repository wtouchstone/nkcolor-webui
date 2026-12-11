(function (root) {
  'use strict';

  const noAction = () => {};

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditRenderFeature needs a ${name} service.`);
    }
    return value;
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function requireElement(value, name) {
    if (!value || !value.classList) {
      throw new TypeError(`EditRenderFeature needs the ${name} element.`);
    }
    return value;
  }

  function requireObjectUrlStore(value) {
    if (!value || typeof value.set !== 'function' || typeof value.delete !== 'function') {
      throw new TypeError('EditRenderFeature needs an object URL store.');
    }
    return value;
  }

  function errorMessage(error) {
    return error instanceof Error ? error.message : String(error);
  }

  class EditRenderFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('EditRenderFeature options must be an object.');
      }
      const elements = options.elements || {};
      this.body = requireElement(elements.body, 'body');
      this.liveCanvas = requireElement(elements.liveCanvas, 'live preview canvas');
      this.imageFrame = requireElement(elements.imageFrame, 'image frame');
      this.emptyPreview = requireElement(elements.emptyPreview, 'empty preview');
      this.viewLabel = requireElement(elements.viewLabel, 'view label');
      this.timing = requireElement(elements.timing, 'timing');
      this.objectUrls = requireObjectUrlStore(options.objectUrls);

      const services = options.services || {};
      this.services = Object.freeze({
        isAvailable: requireFunction(services.isAvailable, 'isAvailable'),
        activeId: requireFunction(services.activeId, 'activeId'),
        clearRaw: optionalFunction(services.clearRaw, 'clearRaw'),
        payloadFor: requireFunction(services.payloadFor, 'payloadFor'),
        serializePayload: requireFunction(services.serializePayload, 'serializePayload'),
        requestRender: requireFunction(services.requestRender, 'requestRender'),
        setCropGeometry: optionalFunction(services.setCropGeometry, 'setCropGeometry'),
        publishDisplay: requireFunction(services.publishDisplay, 'publishDisplay'),
        setCropEditing: optionalFunction(services.setCropEditing, 'setCropEditing'),
        isCropEditing: optionalFunction(services.isCropEditing, 'isCropEditing', () => false),
        setStatus: optionalFunction(services.setStatus, 'setStatus'),
        recordPerformance: optionalFunction(services.recordPerformance, 'recordPerformance'),
        createImage: optionalFunction(services.createImage, 'createImage', () => new root.Image()),
        now: optionalFunction(
          services.now,
          'now',
          () => (root.performance ? root.performance.now() : Date.now()),
        ),
      });

      this.pending = null;
      this.active = false;
      this.disposed = false;
      this._generation = 0;
      this._urlSequence = 0;
      this._idleWaiters = [];
      this._requestController = null;
    }

    queue(quality = 'draft', original = false) {
      if (this.disposed || !this.services.isAvailable()) return false;
      this.services.clearRaw();
      if (this.pending && this.pending.quality === 'display' && quality === 'draft') {
        return false;
      }
      this.pending = {quality, original: Boolean(original)};
      if (this.active) {
        this._generation += 1;
        this._abortActiveRequest();
      } else {
        this._startNext();
      }
      return true;
    }

    whenIdle() {
      if (!this.active && !this.pending) return Promise.resolve(true);
      return new Promise(resolve => this._idleWaiters.push(resolve));
    }

    clear() {
      if (this.disposed) return false;
      this.pending = null;
      this._generation += 1;
      this._abortActiveRequest();
      if (!this.active) this._resolveIdle();
      return true;
    }

    dispose() {
      if (this.disposed) return;
      this.pending = null;
      this._generation += 1;
      this.disposed = true;
      this._abortActiveRequest();
      if (!this.active) this._resolveIdle();
    }

    _startNext() {
      if (this.active || this.disposed || !this.pending) {
        if (!this.active && !this.pending) this._resolveIdle();
        return;
      }
      const next = this.pending;
      const generation = this._generation;
      const controller = new root.AbortController();
      this.pending = null;
      this.active = true;
      this._requestController = controller;
      this.body.classList.add('busy');
      this._run(next, generation, controller.signal).finally(() => {
        if (this._requestController === controller) this._requestController = null;
        this.active = false;
        this.body.classList.remove('busy');
        if (this.pending && !this.disposed) this._startNext();
        else this._resolveIdle();
      });
    }

    async _run(next, generation, signal) {
      const started = this.services.now();
      const captureId = this.services.activeId();
      try {
        this.services.setStatus(
          next.quality === 'draft' ? 'Rebuilding Nikon inversion…' : 'Rendering image…',
        );
        const payload = this.services.payloadFor(next.quality, next.original);
        if (next.quality === 'draft') payload.client_geometry = true;
        const response = await this.services.requestRender(
          this.services.serializePayload(payload),
          {signal},
        );
        if (!this._isCurrent(generation, captureId)) return false;
        const responseCaptureId = response?.headers?.get?.('X-Nkcolor-Capture-Id');
        if (responseCaptureId && captureId && responseCaptureId !== captureId) return false;

        const cropHeader = response.headers.get('X-Nkcolor-Crop');
        const cropGeometry = cropHeader ? JSON.parse(cropHeader) : null;
        const bodyStarted = this.services.now();
        const blob = await response.blob();
        this.services.recordPerformance(
          'draft render body',
          this.services.now() - bodyStarted,
          blob.size,
        );
        if (!this._isCurrent(generation, captureId)) return false;
        this.services.setCropGeometry(cropGeometry);

        if (next.quality === 'draft') {
          if (!await this._publishDraft(blob, generation, captureId)) return false;
        } else {
          // Never overwrite an active crop session with a cropped /api/render
          // image or clear cropEditing out from under Crop & Rotate mode.
          if (this.services.isCropEditing()) return false;
          this.services.publishDisplay(blob, {original: next.original});
          this.services.setCropEditing(false);
          this.imageFrame.classList.remove('live');
        }
        if (!this._isCurrent(generation, captureId)) return false;

        this.emptyPreview.style.display = 'none';
        this.viewLabel.textContent = next.original ? 'Original Nikon output' : 'Edited Nikon output';
        this.timing.textContent = `${response.headers.get('X-Nkcolor-Quality')} · ${response.headers.get('X-Nkcolor-Render-Ms')} ms · exposure ${response.headers.get('X-Nkcolor-Exposures')}`;
        this.services.setStatus(
          next.quality === 'draft' ? 'Nikon inversion preview is ready.' : 'Ready.',
        );
        return true;
      } catch (error) {
        if (this._isCurrent(generation, captureId)) {
          this.services.setStatus(errorMessage(error));
        }
        return false;
      } finally {
        this.services.recordPerformance(
          `render ${next.quality} total`,
          this.services.now() - started,
        );
      }
    }

    async _publishDraft(blob, generation, captureId) {
      const key = `draft-render:${++this._urlSequence}`;
      const url = this.objectUrls.set(key, blob);
      const image = this.services.createImage();
      try {
        image.src = url;
        await image.decode();
        if (!this._isCurrent(generation, captureId)) return false;
        const context = this.liveCanvas.getContext('2d');
        this.liveCanvas.width = image.naturalWidth;
        this.liveCanvas.height = image.naturalHeight;
        context.clearRect(0, 0, this.liveCanvas.width, this.liveCanvas.height);
        context.drawImage(image, 0, 0);
        this.imageFrame.classList.add('live');
        return true;
      } finally {
        this.objectUrls.delete(key);
      }
    }

    _isCurrent(generation, captureId) {
      return !this.disposed
        && generation === this._generation
        && this.services.isAvailable()
        && captureId === this.services.activeId();
    }

    _abortActiveRequest() {
      const controller = this._requestController;
      if (!controller || controller.signal.aborted) return false;
      controller.abort();
      return true;
    }

    _resolveIdle() {
      const waiters = this._idleWaiters.splice(0);
      for (const resolve of waiters) resolve(true);
    }
  }

  root.NkcolorEditRenderFeature = Object.freeze({EditRenderFeature});
})(typeof globalThis === 'undefined' ? this : globalThis);
