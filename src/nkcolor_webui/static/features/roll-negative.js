(function (root) {
  'use strict';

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

  function factorTriple(value) {
    if (!Array.isArray(value) || value.length !== 3) return null;
    const numbers = value.map(Number);
    return numbers.every(Number.isFinite) ? numbers : null;
  }

  function normalizedStatus(value = {}) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError('Roll measurement status must be an object.');
    }
    const state = String(value.state || 'idle');
    if (!STATES.includes(state)) throw new RangeError('Roll measurement state is invalid.');
    const mode = value.mode === 'roll' ? 'roll' : 'off';
    const factors = value.factors && typeof value.factors === 'object' ? {
      tungsten: factorTriple(value.factors.tungsten),
      sunlight: factorTriple(value.factors.sunlight),
    } : null;
    const frames = Array.isArray(value.base_frames) ? value.base_frames.map(v => Math.max(0, Number(v) || 0)) : [0, 0, 0];
    return {
      available: Boolean(value.available),
      mode,
      measured: Boolean(value.measured),
      state,
      image_count: Math.max(0, Number(value.image_count) || 0),
      measured_image_count: Math.max(0, Number(value.measured_image_count) || 0),
      base_frames: frames.length === 3 ? frames : [0, 0, 0],
      factors,
      revision: Math.max(0, Number(value.revision) || 0),
      message: String(value.message || ''),
    };
  }

  function factorText(factors) {
    if (!factors) return 'Factors: not measured.';
    const line = (name, values) => values
      ? `${name}: red x${values[0].toFixed(2)}, green x${values[1].toFixed(2)}, blue x${values[2].toFixed(2)}`
      : `${name}: not measured`;
    return `Factors (density above film base). ${line('Tungsten', factors.tungsten)}. ${line('Sunlight', factors.sunlight)}.`;
  }

  class RollNegativeFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      // 2026-10-29: the roll grey-scale analysis replaced the slope match, so
      // the page has no mode, measure, or factor controls. They stay optional
      // here; the roll film base is still measured and shown in the status.
      this.modeSelect = elements.mode ? requireElement(elements.mode, 'mode select') : null;
      this.measureButton = elements.measure ? requireElement(elements.measure, 'measure button') : null;
      this.statusElement = requireElement(elements.status, 'status');
      this.factorsElement = elements.factors ? requireElement(elements.factors, 'factors') : null;
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'requestStatus'),
        requestMeasure: this.measureButton
          ? requireFunction(services.requestMeasure, 'requestMeasure') : noAction,
        requestMode: this.modeSelect ? requireFunction(services.requestMode, 'requestMode') : noAction,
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
      this._modeChange = () => this._setMode(this.modeSelect.value);
      this._measureClick = () => this.measure();
      this.modeSelect?.addEventListener('change', this._modeChange);
      this.measureButton?.addEventListener('click', this._measureClick);
      this._draw();
    }

    slopeActive() {
      return this.value.mode === 'roll' && this.value.measured;
    }

    _busy() {
      return this.value.state === 'queued' || this.value.state === 'measuring';
    }

    _draw() {
      if (this.modeSelect) {
        this.modeSelect.value = this.value.mode;
        this.modeSelect.disabled = !this.value.available || !this.value.measured || this._busy();
      }
      if (this.measureButton) {
        this.measureButton.disabled = !this.value.available || this.value.image_count < 1 || this._busy();
        this.measureButton.textContent = this._busy() ? 'Measuring…' : 'Measure roll';
      }
      if (this.factorsElement) this.factorsElement.textContent = factorText(this.value.factors);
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

    async _setMode(mode) {
      if (!this.modeSelect) return false;
      const before = this.value;
      const requestVersion = ++this.requestVersion;
      this.modeSelect.disabled = true;
      try {
        return this._apply(await this.services.requestMode(mode === 'roll' ? 'roll' : 'off'), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) {
          this.value = before;
          this._draw();
          this.services.onError(error);
        }
        return false;
      }
    }

    async measure() {
      if (this.disposed || !this.measureButton || this.measureButton.disabled) return false;
      const requestVersion = ++this.requestVersion;
      this.measureButton.disabled = true;
      try {
        return this._apply(await this.services.requestMeasure(), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) {
          this._draw();
          this.services.onError(error);
        }
        return false;
      }
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      this.requestVersion += 1;
      this._stopPolling();
      this.modeSelect?.removeEventListener('change', this._modeChange);
      this.measureButton?.removeEventListener('click', this._measureClick);
    }
  }

  root.NkcolorRollNegativeFeature = Object.freeze({RollNegativeFeature, normalizedStatus, factorText});
})(typeof globalThis === 'undefined' ? this : globalThis);
