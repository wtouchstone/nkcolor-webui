(function (root) {
  'use strict';

  // The roll film base status. The film base is measured by a roll analysis
  // run, never on open, and the slope match is removed (2026-11-04).
  const noAction = () => {};
  const STATES = ['idle', 'queued', 'measuring', 'ready', 'failed'];

  function requireElement(value, name) {
    if (!value || typeof value.addEventListener !== 'function') {
      throw new TypeError(`RollNegativeFeature needs a ${name} element.`);
    }
    return value;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`RollNegativeFeature needs a ${name} service.`);
    }
    return value;
  }

  function normalizedStatus(value = {}) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError('Roll measurement status must be an object.');
    }
    const state = String(value.state || 'idle');
    if (!STATES.includes(state)) throw new RangeError('Roll measurement state is invalid.');
    const frames = Array.isArray(value.base_frames) ? value.base_frames.map(v => Math.max(0, Number(v) || 0)) : [0, 0, 0];
    return {
      available: Boolean(value.available),
      measured: Boolean(value.measured),
      state,
      image_count: Math.max(0, Number(value.image_count) || 0),
      measured_image_count: Math.max(0, Number(value.measured_image_count) || 0),
      base_frames: frames.length === 3 ? frames : [0, 0, 0],
      revision: Math.max(0, Number(value.revision) || 0),
      message: String(value.message || ''),
    };
  }

  class RollNegativeFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      this.statusElement = requireElement(elements.status, 'status');
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'requestStatus'),
        onChanged: typeof services.onChanged === 'function' ? services.onChanged : noAction,
        onError: typeof services.onError === 'function' ? services.onError : noAction,
        schedule: typeof services.schedule === 'function'
          ? services.schedule : ((callback, delay) => root.setTimeout(callback, delay)),
        cancel: typeof services.cancel === 'function'
          ? services.cancel : handle => root.clearTimeout(handle),
      });
      this.value = normalizedStatus();
      this.contextKey = '';
      this.requestVersion = 0;
      this.pollTimer = null;
      this.disposed = false;
      this._draw();
    }

    _busy() {
      return this.value.state === 'queued' || this.value.state === 'measuring';
    }

    _draw() {
      this.statusElement.textContent = this.value.message;
    }

    _stopPolling() {
      if (this.pollTimer !== null) this.services.cancel(this.pollTimer);
      this.pollTimer = null;
    }

    _apply(value, requestVersion = this.requestVersion) {
      if (this.disposed || requestVersion !== this.requestVersion) return false;
      const next = normalizedStatus(value);
      const previousRevision = this.value.revision;
      this.value = next;
      this._draw();
      if (previousRevision && next.revision !== previousRevision) this.services.onChanged(next);
      if (this._busy()) this._schedulePoll(requestVersion);
      else this._stopPolling();
      return true;
    }

    _schedulePoll(requestVersion) {
      this._stopPolling();
      this.pollTimer = this.services.schedule(async () => {
        this.pollTimer = null;
        try {
          this._apply(await this.services.requestStatus(), requestVersion);
        } catch (error) {
          if (!this.disposed && requestVersion === this.requestVersion) {
            this.services.onError(error);
            this._schedulePoll(requestVersion);
          }
        }
      }, 750);
    }

    async refresh() {
      const requestVersion = ++this.requestVersion;
      this._stopPolling();
      try {
        return this._apply(await this.services.requestStatus(), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) this.services.onError(error);
        return false;
      }
    }

    setContext(path, items = []) {
      const project = String(path || '');
      const images = Array.isArray(items) ? items.filter(item => (
        item && !item.preview && item.process === 'negative'
      )).map(item => String(item.id)).sort() : [];
      const contextKey = `${project}\0${images.join('\0')}`;
      if (contextKey === this.contextKey) return false;
      this.contextKey = contextKey;
      this.refresh();
      return true;
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      this.requestVersion += 1;
      this._stopPolling();
    }
  }

  root.NkcolorRollNegativeFeature = Object.freeze({RollNegativeFeature, normalizedStatus});
})(typeof globalThis === 'undefined' ? this : globalThis);
