(function (root) {
  'use strict';

  // Roll film base measurement and outcome-based pre-calibration settings.
  const noAction = () => {};
  const STATES = ['idle', 'queued', 'measuring', 'ready', 'failed'];
  const SLOPE_MODES = ['nikon_c41', 'ecn2', 'measured'];
  const LIGHT_BALANCES = ['off', 'daylight', 'tungsten'];
  const FRAME_LIGHTS = ['daylight', 'tungsten', 'flash', 'overcast'];
  const DEFAULT_FILM = Object.freeze({
    align_base: false,
    anchor_black: false,
    slopes: 'nikon_c41',
    light_balance: 'off',
  });

  function normalizedFilm(value) {
    const film = value && typeof value === 'object' && !Array.isArray(value) ? value : DEFAULT_FILM;
    if (
      film.align_base !== undefined
      || film.anchor_black !== undefined
      || film.slopes !== undefined
      || film.light_balance !== undefined
    ) {
      const slopes = SLOPE_MODES.includes(film.slopes) ? film.slopes : DEFAULT_FILM.slopes;
      const light_balance = LIGHT_BALANCES.includes(film.light_balance)
        ? film.light_balance : DEFAULT_FILM.light_balance;
      return {
        align_base: Boolean(film.align_base),
        anchor_black: Boolean(film.anchor_black),
        slopes,
        light_balance,
      };
    }
    const type = film.type === 'ecn2' ? 'ecn2' : 'c41';
    const ecn2Dev = type === 'c41' && Boolean(film.ecn2_development);
    const balance = film.balance === 'tungsten' ? 'tungsten' : 'daylight';
    return {
      align_base: type === 'ecn2' || ecn2Dev,
      anchor_black: false,
      slopes: type === 'ecn2' ? 'ecn2' : 'nikon_c41',
      light_balance: (type === 'ecn2' || ecn2Dev || balance !== 'daylight') ? balance : 'off',
    };
  }

  /** True when this frame's renders carry the film process correction. */
  function filmCorrects(film, frameLight) {
    const value = normalizedFilm(film);
    if (value.align_base || value.anchor_black || value.slopes === 'ecn2') return true;
    return (
      value.light_balance !== 'off'
      && FRAME_LIGHTS.includes(frameLight)
      && frameLight !== value.light_balance
    );
  }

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
    const frames = Array.isArray(value.base_frames)
      ? value.base_frames.map(v => Math.max(0, Number(v) || 0))
      : [0, 0, 0];
    return {
      available: Boolean(value.available),
      measured: Boolean(value.measured),
      state,
      image_count: Math.max(0, Number(value.image_count) || 0),
      measured_image_count: Math.max(0, Number(value.measured_image_count) || 0),
      base_frames: frames.length === 3 ? frames : [0, 0, 0],
      revision: Math.max(0, Number(value.revision) || 0),
      message: String(value.message || ''),
      film: normalizedFilm(value.film),
    };
  }

  class RollNegativeFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      this.statusElement = requireElement(elements.status, 'status');
      this.alignBase = elements.alignBase ? requireElement(elements.alignBase, 'align base') : null;
      this.anchorBlack = elements.anchorBlack ? requireElement(elements.anchorBlack, 'anchor black') : null;
      this.slopes = elements.slopes ? requireElement(elements.slopes, 'channel slopes') : null;
      this.lightBalance = elements.lightBalance ? requireElement(elements.lightBalance, 'light balance') : null;
      this.remeasureButton = elements.remeasureButton ? requireElement(elements.remeasureButton, 'remeasure button') : null;
      this.clearButton = elements.clearButton ? requireElement(elements.clearButton, 'clear button') : null;
      this.neutralizeSection = elements.neutralizeSection || null;
      this.helpButton = elements.helpButton || null;
      this.helpDialog = elements.helpDialog || null;
      this.helpCloseButton = elements.helpCloseButton || null;
      const hasFilmControls = Boolean(this.alignBase || this.anchorBlack || this.slopes || this.lightBalance);
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'requestStatus'),
        requestFilm: hasFilmControls ? requireFunction(services.requestFilm, 'requestFilm') : noAction,
        requestRemeasure: this.remeasureButton ? requireFunction(services.requestRemeasure, 'requestRemeasure') : noAction,
        requestClear: this.clearButton ? requireFunction(services.requestClear, 'requestClear') : noAction,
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
      this._filmChange = () => this.setFilm({
        align_base: Boolean(this.alignBase?.checked),
        anchor_black: Boolean(this.anchorBlack?.checked),
        slopes: this.slopes?.value || DEFAULT_FILM.slopes,
        light_balance: this.lightBalance?.value || DEFAULT_FILM.light_balance,
      });
      for (const element of this._filmElements()) {
        element?.addEventListener('change', this._filmChange);
      }
      this._onRemeasure = () => this.remeasureBase();
      this._onClear = () => this.clearBase();
      this.remeasureButton?.addEventListener('click', this._onRemeasure);
      this.clearButton?.addEventListener('click', this._onClear);
      this._onHelpOpen = event => {
        event.preventDefault();
        event.stopPropagation();
        if (this.helpDialog && typeof this.helpDialog.showModal === 'function') {
          if (!this.helpDialog.open) this.helpDialog.showModal();
        }
      };
      this._onHelpClose = () => {
        if (this.helpDialog && this.helpDialog.open) this.helpDialog.close();
      };
      this._onHelpBackdrop = event => {
        if (event.target === this.helpDialog && this.helpDialog.open) this.helpDialog.close();
      };
      if (this.helpButton && root.NkcolorGlyphs) {
        root.NkcolorGlyphs.render(this.helpButton, 'help');
      }
      if (this.helpCloseButton && root.NkcolorGlyphs) {
        root.NkcolorGlyphs.render(this.helpCloseButton, 'close');
      }
      this.helpButton?.addEventListener('click', this._onHelpOpen);
      this.helpCloseButton?.addEventListener('click', this._onHelpClose);
      this.helpDialog?.addEventListener('click', this._onHelpBackdrop);
      this._draw();
    }

    _filmElements() {
      return [this.alignBase, this.anchorBlack, this.slopes, this.lightBalance];
    }

    /** The roll's pre-calibration settings. */
    film() {
      return {...this.value.film};
    }

    /** True when this frame's renders carry the film process correction. */
    corrects(frameLight) {
      return filmCorrects(this.value.film, frameLight);
    }

    /** Save new roll settings on the server. */
    async setFilm(value) {
      const film = normalizedFilm(value);
      if (JSON.stringify(film) === JSON.stringify(this.value.film)) {
        this._draw();
        return false;
      }
      const requestVersion = ++this.requestVersion;
      this.value = {...this.value, film};
      this._draw();
      try {
        return this._apply(await this.services.requestFilm(film), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) {
          this.services.onError(error);
          await this.refresh();
        }
        return false;
      }
    }

    async remeasureBase() {
      if (!this.value.available || this._busy()) return false;
      const requestVersion = ++this.requestVersion;
      this._stopPolling();
      try {
        return this._apply(await this.services.requestRemeasure(), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) {
          this.services.onError(error);
          await this.refresh();
        }
        return false;
      }
    }

    async clearBase() {
      if (!this.value.available || !this.value.measured || this._busy()) return false;
      const requestVersion = ++this.requestVersion;
      this._stopPolling();
      try {
        return this._apply(await this.services.requestClear(), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) {
          this.services.onError(error);
          await this.refresh();
        }
        return false;
      }
    }

    _busy() {
      return this.value.state === 'queued' || this.value.state === 'measuring';
    }

    _draw() {
      this.statusElement.textContent = this.value.message;
      const film = this.value.film;
      if (this.alignBase) this.alignBase.checked = film.align_base;
      if (this.anchorBlack) this.anchorBlack.checked = film.anchor_black;
      if (this.slopes) this.slopes.value = film.slopes;
      if (this.lightBalance) this.lightBalance.value = film.light_balance;
      if (this.neutralizeSection) {
        this.neutralizeSection.classList.toggle('hidden', film.slopes !== 'measured');
      }
      const busy = this._busy();
      if (this.remeasureButton) {
        this.remeasureButton.disabled = !this.value.available || this.value.image_count < 1 || busy;
      }
      if (this.clearButton) {
        this.clearButton.disabled = !this.value.available || !this.value.measured || busy;
      }
      for (const element of this._filmElements()) {
        if (element) element.disabled = !this.value.available;
      }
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
        if (!this.disposed && requestVersion === this.requestVersion) {
          this.services.onError(error);
          if (this._busy()) this._schedulePoll(requestVersion);
        }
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
      for (const element of this._filmElements()) {
        element?.removeEventListener('change', this._filmChange);
      }
      this.remeasureButton?.removeEventListener('click', this._onRemeasure);
      this.clearButton?.removeEventListener('click', this._onClear);
      this.helpButton?.removeEventListener('click', this._onHelpOpen);
      this.helpCloseButton?.removeEventListener('click', this._onHelpClose);
      this.helpDialog?.removeEventListener('click', this._onHelpBackdrop);
    }
  }

  root.NkcolorRollNegativeFeature = Object.freeze({RollNegativeFeature, normalizedStatus, normalizedFilm, filmCorrects});
})(typeof globalThis === 'undefined' ? this : globalThis);
