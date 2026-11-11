(function (root) {
  'use strict';

  // The Edit tab "Lens correction" (user request, 2026-11-11). It holds the
  // color fringe correction: one check box, saved in each frame's edit as
  // `fringe_correction` (off by default). The server measures the picture
  // in the background and corrects it after Nikon's inversion and CMS and
  // before the output edits (nkcolor_webui/lens_correction.py). A render
  // request sends `fringe_correction: true` only when the box is on, so the
  // render keys of every other frame stay as they were.
  //
  // The server reports each frame's measurement in the library: the
  // `fringe_state` ('measuring', 'ready' or 'failed') and a `fringe_version`
  // that goes up when a new measurement is ready. When the open frame's
  // version changes, the picture is fetched again with the same view.

  const FIELD = 'fringe_correction';
  const STATUS = Object.freeze({
    measuring: 'The server is measuring the color fringes. The picture changes when the measurement is ready.',
    failed: 'The color fringe measurement failed. The picture shows without the correction.',
  });

  function requireFunction(value, name) {
    if (typeof value !== 'function') throw new TypeError(`LensCorrectionFeature needs ${name}.`);
    return value;
  }

  function enabled(edit) {
    return edit?.[FIELD] === true;
  }

  // The payload part of a render request: the field only when it is on.
  function payloadPart(edit, original = false) {
    return !original && enabled(edit) ? {[FIELD]: true} : {};
  }

  class LensCorrectionFeature {
    constructor(options = {}) {
      this.state = options.state;
      if (!this.state || typeof this.state !== 'object') {
        throw new TypeError('LensCorrectionFeature needs the edit state.');
      }
      const elements = options.elements || {};
      this.checkbox = elements.checkbox || null;
      this.status = elements.status || null;
      const services = options.services || {};
      this.services = {
        commitBatch: requireFunction(services.commitBatch, 'commitBatch'),
        scheduleState: requireFunction(services.scheduleState, 'scheduleState'),
        invalidateBase: requireFunction(services.invalidateBase, 'invalidateBase'),
        clearClientSources: requireFunction(services.clearClientSources, 'clearClientSources'),
        loadSettledPreview: requireFunction(services.loadSettledPreview, 'loadSettledPreview'),
        activeItem: requireFunction(services.activeItem, 'activeItem'),
      };
      this._seen = new Map();
      this._disposed = false;
    }

    bind() {
      if (!this.checkbox) return this;
      this._onChange = () => {
        if (this._disposed) return;
        this.state[FIELD] = Boolean(this.checkbox.checked);
        this.services.commitBatch();
        this.services.scheduleState();
        // The browser cannot build the corrected picture itself.
        this.services.clearClientSources('color fringe correction changed');
        this.services.invalidateBase();
        this.syncStatus();
        void this.services.loadSettledPreview();
      };
      this.checkbox.addEventListener('change', this._onChange);
      return this;
    }

    sync() {
      if (this.checkbox) this.checkbox.checked = enabled(this.state);
      this.syncStatus();
    }

    syncStatus(item = this.services.activeItem()) {
      if (!this.status) return;
      const message = enabled(this.state) ? STATUS[item?.fringe_state] || '' : '';
      this.status.textContent = message;
      this.status.classList.toggle('hidden', !message);
    }

    // Called with every library update. A new measurement of the open
    // frame, with the correction on, fetches the picture again.
    observeLibrary(items, activeId) {
      if (this._disposed || !Array.isArray(items)) return false;
      let refresh = false;
      for (const item of items) {
        if (!item?.id) continue;
        const version = Number(item.fringe_version) || 0;
        const previous = this._seen.get(item.id);
        this._seen.set(item.id, version);
        if (item.id === activeId && previous !== undefined && previous !== version && enabled(this.state)) {
          refresh = true;
        }
      }
      this.syncStatus(items.find(item => item?.id === activeId));
      if (refresh) {
        this.services.invalidateBase();
        void this.services.loadSettledPreview();
      }
      return refresh;
    }

    dispose() {
      this._disposed = true;
      if (this.checkbox && this._onChange) this.checkbox.removeEventListener('change', this._onChange);
    }
  }

  root.NkcolorEditLensCorrection = Object.freeze({FIELD, STATUS, enabled, payloadPart, LensCorrectionFeature});
})(typeof globalThis === 'undefined' ? this : globalThis);
