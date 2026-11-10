(function (root) {
  'use strict';

  // The roll film base status and the roll's film settings. The film base is
  // measured by a roll analysis run, or when the user chooses an ECN-2 film
  // type (2026-11-05), never on open. The film settings and each frame's
  // light give the frame's film process correction on the server.
  const noAction = () => {};
  const STATES = ['idle', 'queued', 'measuring', 'ready', 'failed'];
  const FILM_TYPES = ['c41', 'ecn2'];
  const LIGHTS = ['daylight', 'tungsten'];
  // The lights a roll's test charts can be shot in (user direction, 2026-11-09)
  const CHART_LIGHTS = ['tungsten', 'sunlight', 'flash', 'overcast'];
  const DEFAULT_FILM = Object.freeze({type: 'c41', ecn2_development: false, balance: 'daylight', chart_light: 'sunlight'});

  function normalizedFilm(value) {
    const film = value && typeof value === 'object' && !Array.isArray(value) ? value : DEFAULT_FILM;
    const type = FILM_TYPES.includes(film.type) ? film.type : DEFAULT_FILM.type;
    const balance = LIGHTS.includes(film.balance) ? film.balance : DEFAULT_FILM.balance;
    return {
      type,
      ecn2_development: type === 'c41' && Boolean(film.ecn2_development),
      balance,
      // Until the user picks one, the charts were shot in the film's own light
      chart_light: CHART_LIGHTS.includes(film.chart_light)
        ? film.chart_light : (balance === 'tungsten' ? 'tungsten' : 'sunlight'),
    };
  }

  /** True when this frame's renders carry the film process correction. */
  function filmCorrects(film, frameLight) {
    const value = normalizedFilm(film);
    if (value.type === 'ecn2' || value.ecn2_development) return true;
    return LIGHTS.includes(frameLight) && frameLight !== value.balance;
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
      film: normalizedFilm(value.film),
    };
  }

  class RollNegativeFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      this.statusElement = requireElement(elements.status, 'status');
      // The film controls are optional, so a status-only view still works
      this.filmType = elements.filmType ? requireElement(elements.filmType, 'film type') : null;
      this.ecn2Development = elements.ecn2Development ? requireElement(elements.ecn2Development, 'ECN-2 development') : null;
      this.ecn2DevelopmentHost = elements.ecn2DevelopmentHost || null;
      this.filmBalance = elements.filmBalance ? requireElement(elements.filmBalance, 'film balance') : null;
      this.chartLight = elements.chartLight ? requireElement(elements.chartLight, 'test chart light') : null;
      this.chartLightHost = elements.chartLightHost || null;
      // The test chart light is greyed out until the roll has usable chart marks
      this.chartsUsable = false;
      this.chartsWhy = '';
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'requestStatus'),
        requestFilm: this.filmType ? requireFunction(services.requestFilm, 'requestFilm') : noAction,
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
        type: this.filmType?.value,
        ecn2_development: Boolean(this.ecn2Development?.checked),
        balance: this.filmBalance?.value,
        chart_light: this.chartLight?.value,
      });
      for (const element of this._filmElements()) {
        element?.addEventListener('change', this._filmChange);
      }
      this._draw();
    }

    _filmElements() {
      return [this.filmType, this.ecn2Development, this.filmBalance, this.chartLight];
    }

    /** Grey out the test chart light while the roll has no usable chart marks; ``why`` is the hover text. */
    setChartsUsable(usable, why = '') {
      this.chartsUsable = Boolean(usable);
      this.chartsWhy = this.chartsUsable ? '' : String(why || '');
      this._draw();
    }

    /** The roll's film settings. */
    film() {
      return {...this.value.film};
    }

    /** True when this frame's renders carry the film process correction. */
    corrects(frameLight) {
      return filmCorrects(this.value.film, frameLight);
    }

    /** Save new film settings on the server. */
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

    _busy() {
      return this.value.state === 'queued' || this.value.state === 'measuring';
    }

    _draw() {
      this.statusElement.textContent = this.value.message;
      const film = this.value.film;
      if (this.filmType) this.filmType.value = film.type;
      if (this.ecn2Development) this.ecn2Development.checked = film.ecn2_development;
      if (this.ecn2DevelopmentHost) this.ecn2DevelopmentHost.classList.toggle('hidden', film.type !== 'c41');
      if (this.filmBalance) this.filmBalance.value = film.balance;
      if (this.chartLight) this.chartLight.value = film.chart_light;
      for (const element of this._filmElements()) {
        if (element) element.disabled = !this.value.available;
      }
      if (this.chartLight) {
        this.chartLight.disabled = !this.value.available || !this.chartsUsable;
        if (this.chartLightHost) this.chartLightHost.title = this.chartsWhy;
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
          // A failed request must not freeze a running measurement's status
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
    }
  }

  root.NkcolorRollNegativeFeature = Object.freeze({RollNegativeFeature, normalizedStatus, normalizedFilm, filmCorrects});
})(typeof globalThis === 'undefined' ? this : globalThis);
