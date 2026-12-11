(function (root) {
  'use strict';

  // The Pre-calibration roll analysis (user direction, 2026-10-29) and Auto
  // neutralize, in one place (user direction, 2026-11-03: "everything auto
  // neutralization in one spot ... check boxes for what goes into the
  // algo"). The check boxes pick the inputs: the roll's frames by light
  // (daylight, tungsten, flash, overcast; 2026-11-18) and its test chart
  // greys. A frame set to "exclude" never goes in. A frame with test chart
  // marks shows a flag on its card. When a checked roll input
  // needs an analysis the roll has not had, the button analyzes it first and
  // says so. The analysis detects each frame's light; each frame card shows
  // that light and lets the user override it. Every checked input goes into
  // one curve per channel, the shared pre-calibration density curves (user
  // direction, 2026-11-18); the result replaces the user's curve edits. The
  // result also says which stretch of each curve each input decides, so the
  // density curve can show it. The methods are in nkcolor/roll_light.py and nkcolor/roll_grey.py. The
  // automatic chart detection is removed (user direction, 2026-11-03); test
  // charts are marked by hand.
  const STATES = ['idle', 'queued', 'running', 'failed'];
  const TASKS = ['', 'collect', 'neutralize'];
  // Each card cycles through these (user direction, 2026-11-18)
  const LIGHTS = ['daylight', 'tungsten', 'flash', 'overcast', 'exclude'];
  const FRAME_INPUTS = Object.freeze(['daylight', 'tungsten', 'flash', 'overcast']);
  const CHANNELS = Object.freeze(['red', 'green', 'blue']);
  const SOURCES = Object.freeze(['charts', 'greys', 'roll']);
  const COPY = Object.freeze({
    identify: 'Identify test charts',
    identifyHover: 'Identify test chart',
    analyzing: 'Analyzing…',
    neutralize: 'Neutralize',
    // Wording given by the user (2026-11-03)
    analyzeAndNeutralize: 'Analyze roll and neutralize',
    neutralizing: 'Neutralizing…',
    daylight: 'Daylight frames',
    tungsten: 'Tungsten frames',
    flash: 'Flash frames',
    overcast: 'Overcast frames',
    charts: 'Test chart greys',
    chartFlag: 'Test chart',
    counted: (label, count) => `${label} (${count})`,
    chooseInput: 'Check at least one input.',
    noFrames: light => `No ${light} frames on this roll.`,
    chartNeedsGreys: 'Mark at least 2 grey patches.',
    // Picked greys (user direction, 2026-11-23); wording waits for approval
    greys: 'Picked greys',
    greysNeedPicks: 'Pick a grey with the grey dropper first.',
    dropper: 'Grey dropper',
    clearGreys: 'Clear picked greys',
  });
  // "greys" is optional: a page without its check box has the others only
  const INPUTS = Object.freeze([...FRAME_INPUTS, 'charts', 'greys']);
  const OPTIONAL_INPUTS = Object.freeze(['greys']);
  const INPUT_STORAGE_KEY = 'nkcolor-neutralize-inputs';
  // The light hover text is the light's name only (user direction, 2026-11-18)
  const LIGHT_NAMES = Object.freeze({
    daylight: 'Daylight', tungsten: 'Tungsten', flash: 'Flash', overcast: 'Overcast',
    exclude: 'Excluded from Neutralize',
  });
  const LIGHT_GLYPHS = Object.freeze({
    daylight: 'daylight', tungsten: 'tungstenLight', flash: 'flash', overcast: 'overcast', exclude: 'removeCircle',
  });
  const nextLight = light => LIGHTS[(LIGHTS.indexOf(light) + 1) % LIGHTS.length];
  /** The hover text of a light badge: the light's name. */
  function lightTitle(light) {
    return LIGHT_NAMES[light];
  }
  const noAction = () => {};

  function requireElement(value, name) {
    if (!value || typeof value.addEventListener !== 'function') {
      throw new TypeError(`RollAnalysisFeature needs a ${name} element.`);
    }
    return value;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`RollAnalysisFeature needs a ${name} service.`);
    }
    return value;
  }

  function numbers(value) {
    return Array.isArray(value) ? value.map(Number).filter(Number.isFinite) : [];
  }

  /** Per channel, the stretches of the curve's input each input decides, 0 to 1. */
  function normalizedSources(value) {
    if (!value || typeof value !== 'object') return null;
    return Object.fromEntries(CHANNELS.map(name => [name, (Array.isArray(value[name]) ? value[name] : [])
      .filter(item => item && SOURCES.includes(item.source) && Array.isArray(item.range))
      .map(item => ({source: item.source, range: item.range.slice(0, 2).map(Number),
        ...(Array.isArray(item.density) ? {density: item.density.slice(0, 2).map(Number)} : {})}))
      .filter(item => item.range.length === 2 && item.range.every(Number.isFinite) && item.range[1] > item.range[0])]));
  }

  function normalizedResult(value) {
    if (!value || typeof value !== 'object') return null;
    const curves = value.curves && typeof value.curves === 'object'
      ? Object.fromEntries(CHANNELS.filter(name => Array.isArray(value.curves[name]))
        .map(name => [name, value.curves[name].map(point => point.map(Number))]))
      : null;
    const densityCurves = value.density_curves && typeof value.density_curves === 'object'
      ? Object.fromEntries(CHANNELS.filter(name => Array.isArray(value.density_curves[name]))
        .map(name => [name, value.density_curves[name].map(point => point.map(Number))]))
      : null;
    // The bounds the curves are drawn over: the measured range with room for
    // the curves' output (2026-11-23)
    const bounds = Array.isArray(value.bounds) && value.bounds.length === 3
      && value.bounds.every(pair => Array.isArray(pair) && pair.length === 2 && pair.every(Number.isFinite)
        && pair[1] > pair[0])
      ? value.bounds.map(pair => pair.map(Number)) : null;
    return {
      curves,
      densityCurves,
      bounds,
      sources: normalizedSources(value.sources),
      frameCount: Math.max(0, Number(value.frame_count) || 0),
      source: String(value.source || ''),
    };
  }

  function normalizedStatus(value = {}) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError('Roll analysis status must be an object.');
    }
    const state = String(value.state || 'idle');
    if (!STATES.includes(state)) throw new RangeError('Roll analysis state is invalid.');
    const task = String(value.task || '');
    if (!TASKS.includes(task)) throw new RangeError('Roll analysis task is invalid.');
    const frames = new Map();
    for (const frame of Array.isArray(value.frames) ? value.frames : []) {
      if (!frame || !LIGHTS.includes(frame.light) || !LIGHTS.includes(frame.detected)) continue;
      frames.set(String(frame.capture_id), {
        light: frame.light,
        detected: frame.detected,
      });
    }
    const testCharts = new Map();
    for (const chart of Array.isArray(value.test_charts) ? value.test_charts : []) {
      if (chart && chart.capture_id !== undefined) testCharts.set(String(chart.capture_id), chart);
    }
    return {
      available: Boolean(value.available),
      fromCharts: Boolean(value.from_charts),
      state,
      task,
      image_count: Math.max(0, Number(value.image_count) || 0),
      analyzed: Boolean(value.analyzed),
      testCharts,
      chartGreys: Math.max(0, Number(value.chart_greys) || 0),
      greyPicks: Math.max(0, Number(value.grey_picks) || 0),
      frames,
      result: normalizedResult(value.result),
      message: String(value.message || ''),
    };
  }

  /** The card badges for one frame: its light (glyph name, state, hover
   * text), and ``chart`` when it has test
   * chart marks. Null when there is neither. */
  function lightBadge(frame, chart = false) {
    if (!frame && !chart) return null;
    if (!frame) return {light: '', glyph: '', marked: false, title: '', chart: true, chartTitle: COPY.chartFlag};
    const marked = frame.light !== frame.detected;
    return {
      light: frame.light,
      glyph: LIGHT_GLYPHS[frame.light],
      marked,
      title: lightTitle(frame.light),
      chart: Boolean(chart),
      chartTitle: COPY.chartFlag,
    };
  }

  function framesEqual(a, b) {
    if (a.size !== b.size) return false;
    for (const [key, value] of a) {
      const other = b.get(key);
      if (
        !other || other.light !== value.light || other.detected !== value.detected
      ) return false;
    }
    return true;
  }

  class RollAnalysisFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      // Optional: the "Identify test charts" mode switch.
      this.identifyButton = elements.identify || null;
      this.identifying = false;
      this.neutralizeButton = requireElement(elements.neutralize, 'neutralize button');
      // The hover text of a disabled button lives on its wrapper.
      this.neutralizeHost = elements.neutralizeHost || this.neutralizeButton;
      this.statusElement = requireElement(elements.status, 'status');
      // The inputs: a check box, its label, and its wrapper for hover text each.
      const inputs = elements.inputs || {};
      this.inputNames = INPUTS.filter(name => !OPTIONAL_INPUTS.includes(name) || inputs[name]?.box);
      this.inputs = Object.fromEntries(this.inputNames.map(name => {
        const value = inputs[name] || {};
        const box = requireElement(value.box, `${name} check box`);
        return [name, {box, label: value.label || null, host: value.host || box}];
      }));
      // Optional: the grey dropper switch and the button that clears the
      // picks (user direction, 2026-11-23: "move it up into the top area
      // near test charts")
      this.dropperButton = elements.dropper || null;
      this.clearGreysButton = elements.clearGreys || null;
      this.picking = false;
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'requestStatus'),
        requestNeutralize: requireFunction(services.requestNeutralize, 'requestNeutralize'),
        requestLight: requireFunction(services.requestLight, 'requestLight'),
        requestTestChart: typeof services.requestTestChart === 'function' ? services.requestTestChart : null,
        storage: services.storage === undefined ? root.localStorage : services.storage,
        onRollConversionChanged: typeof services.onRollConversionChanged === 'function'
          ? services.onRollConversionChanged : noAction,
        onFrameConversionChanged: typeof services.onFrameConversionChanged === 'function'
          ? services.onFrameConversionChanged : null,
        onIdentifyChanged: typeof services.onIdentifyChanged === 'function' ? services.onIdentifyChanged : noAction,
        onPickingChanged: typeof services.onPickingChanged === 'function' ? services.onPickingChanged : noAction,
        requestGreyPick: typeof services.requestGreyPick === 'function' ? services.requestGreyPick : null,
        requestClearGreys: typeof services.requestClearGreys === 'function' ? services.requestClearGreys : null,
        applyCurves: requireFunction(services.applyCurves, 'applyCurves'),
        // Which stretch of each density curve each input decides, or null
        onSourcesChanged: typeof services.onSourcesChanged === 'function' ? services.onSourcesChanged : noAction,
        onFramesChanged: typeof services.onFramesChanged === 'function' ? services.onFramesChanged : noAction,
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
      // Set by neutralize(): the next finished result supplies the curves. A
      // result loaded with the roll does not change the curves.
      this._applyNext = false;
      this._readInputs();
      this._inputChange = () => this._writeInputs();
      for (const name of this.inputNames) this.inputs[name].box.addEventListener('change', this._inputChange);
      this._neutralizeClick = () => this.neutralize();
      this._identifyClick = () => this.setIdentifying(!this.identifying);
      this.identifyButton?.addEventListener('click', this._identifyClick);
      this._dropperClick = () => this.setPicking(!this.picking);
      this._clearGreysClick = () => this.clearGreyPicks();
      this.dropperButton?.addEventListener('click', this._dropperClick);
      this.clearGreysButton?.addEventListener('click', this._clearGreysClick);
      this.neutralizeButton.addEventListener('click', this._neutralizeClick);
      // The curve sources as last sent; undefined until the first status.
      this._sourcesKey = undefined;
      this._draw();
    }

    // The checked inputs are kept in this browser, like other page choices.
    _readInputs() {
      let saved = null;
      try { saved = JSON.parse(this.services.storage?.getItem(INPUT_STORAGE_KEY) || 'null'); } catch {}
      for (const name of this.inputNames) {
        if (typeof saved?.[name] === 'boolean') this.inputs[name].box.checked = saved[name];
      }
      // The user's choices; a box that cannot run shows unchecked without losing its choice
      this._wanted = Object.fromEntries(this.inputNames.map(name => [name, Boolean(this.inputs[name].box.checked)]));
    }

    _writeInputs() {
      for (const name of this.inputNames) {
        if (!this.inputs[name].box.disabled) this._wanted[name] = Boolean(this.inputs[name].box.checked);
      }
      try { this.services.storage?.setItem(INPUT_STORAGE_KEY, JSON.stringify(this._wanted)); } catch {}
      this._draw();
    }

    /** The checked inputs, as the neutralize request sends them. */
    checkedInputs() {
      return Object.fromEntries(this.inputNames.map(name => [name, Boolean(this._wanted[name])]));
    }

    /** True when the roll has enough marked chart greys to neutralize from. */
    chartsUsable() {
      return this.value.chartGreys >= 2;
    }

    _busy() {
      return this.value.state === 'queued' || this.value.state === 'running';
    }

    _counts() {
      const counts = Object.fromEntries(LIGHTS.map(light => [light, 0]));
      for (const frame of this.value.frames.values()) counts[frame.light] += 1;
      return counts;
    }

    /** Which checked inputs can run, and why an input cannot. */
    _inputStates() {
      const counts = this._counts();
      const states = {};
      // Every frame has a light without an analysis (2026-11-27)
      const known = this.value.frames.size > 0;
      for (const name of FRAME_INPUTS) {
        const none = known && counts[name] === 0;
        states[name] = {usable: !none, why: none ? COPY.noFrames(name) : '',
          label: known ? COPY.counted(COPY[name], counts[name]) : COPY[name]};
      }
      const greys = this.value.chartGreys;
      states.charts = {usable: greys >= 2, why: greys >= 2 ? '' : COPY.chartNeedsGreys,
        label: greys ? COPY.counted(COPY.charts, greys) : COPY.charts};
      const picks = this.value.greyPicks;
      states.greys = {usable: picks >= 1, why: picks >= 1 ? '' : COPY.greysNeedPicks,
        label: picks ? COPY.counted(COPY.greys, picks) : COPY.greys};
      return states;
    }

    _draw() {
      const busy = this._busy();
      const states = this._inputStates();
      const checked = this.checkedInputs();
      for (const name of this.inputNames) {
        const {box, label, host} = this.inputs[name];
        box.disabled = !this.value.available || busy || !states[name].usable;
        // An input that cannot run shows unchecked; the saved choice comes back
        // when it can run again (user direction, 2026-11-18)
        box.checked = states[name].usable && Boolean(this._wanted[name]);
        if (label) label.textContent = states[name].label;
        host.title = states[name].why;
      }
      const chosen = this.inputNames.filter(name => checked[name] && states[name].usable);
      const rollChosen = chosen.some(name => FRAME_INPUTS.includes(name));
      const analyzeFirst = rollChosen && !this.value.analyzed;
      this.neutralizeButton.disabled = !this.value.available || this.value.image_count < 1 || busy || !chosen.length;
      this.neutralizeButton.textContent = busy
        ? (this.value.task === 'collect' ? COPY.analyzing : COPY.neutralizing)
        : analyzeFirst ? COPY.analyzeAndNeutralize : COPY.neutralize;
      const help = chosen.length || busy ? '' : COPY.chooseInput;
      this.neutralizeHost.title = help;
      if (this.neutralizeHost !== this.neutralizeButton) this.neutralizeButton.title = help;
      if (this.identifyButton) {
        this.identifyButton.disabled = !this.value.available || this.value.image_count < 1;
        this.identifyButton.textContent = COPY.identify;
        this.identifyButton.classList.toggle('active', this.identifying);
        this.identifyButton.setAttribute('aria-pressed', String(this.identifying));
      }
      if (this.dropperButton) {
        this.dropperButton.disabled = !this.value.available || this.value.image_count < 1
          || !this.services.requestGreyPick;
        this.dropperButton.textContent = COPY.dropper;
        this.dropperButton.classList.toggle('active', this.picking);
        this.dropperButton.setAttribute('aria-pressed', String(this.picking));
      }
      if (this.clearGreysButton) {
        this.clearGreysButton.disabled = !this.value.available || busy || this.value.greyPicks < 1
          || !this.services.requestClearGreys;
        this.clearGreysButton.textContent = COPY.clearGreys;
      }
      this.statusElement.textContent = this.value.message;
    }

    _stopPolling() {
      if (this.pollTimer !== null) this.services.cancel(this.pollTimer);
      this.pollTimer = null;
    }

    _apply(value, requestVersion = this.requestVersion) {
      if (this.disposed || requestVersion !== this.requestVersion) return false;
      const before = this.value.frames;
      const beforeCharts = [...this.value.testCharts.keys()].sort().join('\0');
      const wasBusy = this._busy();
      this.value = normalizedStatus(value);
      this._draw();
      if (this._busy()) this._schedulePoll(requestVersion);
      else this._stopPolling();
      if (this._applyNext && !this._busy()) {
        this._applyNext = false;
        if (this.value.state !== 'failed' && this.value.result?.curves) {
          this.services.applyCurves(this.value.result.curves, this.value.result.densityCurves,
            this.value.result.bounds);
        }
      }
      const charts = [...this.value.testCharts.keys()].sort().join('\0');
      if (!framesEqual(before, this.value.frames) || charts !== beforeCharts) this.services.onFramesChanged();
      // An analysis run measures the roll film base first (2026-11-04), so
      // the end of a run can change every Nikon render.
      if (wasBusy && !this._busy()) this.services.onRollConversionChanged();
      const sources = this.value.result?.sources || null;
      const key = JSON.stringify(sources);
      if (key !== this._sourcesKey) {
        this._sourcesKey = key;
        this.services.onSourcesChanged(sources);
      }
      return true;
    }

    /** Switch the grey dropper on or off. It and "Identify test charts"
     * are never on together. */
    setPicking(value) {
      const next = Boolean(value) && Boolean(this.services.requestGreyPick);
      if (next === this.picking) return false;
      if (next && this.identifying) this.setIdentifying(false);
      this.picking = next;
      this._draw();
      this.services.onPickingChanged(next);
      return true;
    }

    /** Mark one spot of a card as grey; resolves when the status has the pick. */
    async addGreyPick(captureId, point) {
      if (!this.services.requestGreyPick || this.disposed) return false;
      const requestVersion = ++this.requestVersion;
      try {
        return this._apply(await this.services.requestGreyPick({capture_id: String(captureId), point}),
          requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) this.services.onError(error);
        return false;
      }
    }

    /** Remove every picked grey of the roll. */
    clearGreyPicks() {
      if (!this.clearGreysButton || !this.services.requestClearGreys) return Promise.resolve(false);
      return this._run(this.clearGreysButton, () => this.services.requestClearGreys(), false);
    }

    /** Switch the "Identify test charts" mode on or off. */
    setIdentifying(value) {
      const next = Boolean(value);
      if (next === this.identifying) return false;
      if (next && this.picking) this.setPicking(false);
      this.identifying = next;
      this._draw();
      this.services.onIdentifyChanged(next);
      return true;
    }

    /** One frame's saved test chart marks, or null. */
    testChart(captureId) {
      return this.value.testCharts.get(String(captureId)) || null;
    }

    /** Save one frame's marks; resolves to the frame's chart as measured. */
    async saveTestChart(captureId, marks) {
      if (!this.services.requestTestChart) throw new Error('Test charts cannot be saved here.');
      const requestVersion = ++this.requestVersion;
      const value = await this.services.requestTestChart(marks);
      this._apply(value, requestVersion);
      return normalizedStatus(value).testCharts.get(String(captureId)) || null;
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
      this._sourcesKey = undefined;
      this.refresh();
      return true;
    }

    async _run(button, request, applyNext) {
      if (this.disposed || button.disabled) return false;
      const requestVersion = ++this.requestVersion;
      button.disabled = true;
      this._applyNext = applyNext;
      try {
        return this._apply(await request(), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) {
          this._applyNext = false;
          this._draw();
          this.services.onError(error);
        }
        return false;
      }
    }

    /** Neutralize from the checked inputs that can run; the server analyzes first when needed. */
    neutralize() {
      const states = this._inputStates();
      const checked = this.checkedInputs();
      const inputs = Object.fromEntries(this.inputNames.map(name => [name, checked[name] && states[name].usable]));
      return this._run(this.neutralizeButton, () => this.services.requestNeutralize(inputs), true);
    }

    /** The card badges for one image, or null when the roll status does not list it. */
    frameLight(captureId) {
      const key = String(captureId);
      return lightBadge(this.value.frames.get(key), this.value.testCharts.has(key));
    }

    /** Move one image to the next light: daylight, tungsten, flash, overcast, exclude. */
    toggleFrameLight(captureId) {
      // The frame's light decides its light shift (2026-11-05), so the roll
      // conversion may change: the roll status says when.
      return this._toggle(captureId, frame => ({light: nextLight(frame.light)}),
        async (key, change) => {
          const value = await this.services.requestLight(key, change.light);
          // Only this frame's conversion changed (2026-11-21)
          if (this.services.onFrameConversionChanged) this.services.onFrameConversionChanged(key);
          else this.services.onRollConversionChanged();
          return value;
        });
    }

    async _toggle(captureId, changeFor, request) {
      const key = String(captureId);
      const frame = this.value.frames.get(key);
      if (this.disposed || !frame) return false;
      const change = changeFor(frame);
      const requestVersion = ++this.requestVersion;
      const frames = new Map(this.value.frames);
      frames.set(key, {...frame, ...change});
      this.value = {...this.value, frames};
      this.services.onFramesChanged();
      try {
        return this._apply(await request(key, change), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) {
          this.services.onError(error);
          await this.refresh();
        }
        return false;
      }
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      this.requestVersion += 1;
      this._stopPolling();
      for (const name of this.inputNames) this.inputs[name].box.removeEventListener('change', this._inputChange);
      this.identifyButton?.removeEventListener('click', this._identifyClick);
      this.dropperButton?.removeEventListener('click', this._dropperClick);
      this.clearGreysButton?.removeEventListener('click', this._clearGreysClick);
      this.neutralizeButton.removeEventListener('click', this._neutralizeClick);
    }
  }

  root.NkcolorRollAnalysisFeature = Object.freeze({
    RollAnalysisFeature, normalizedStatus, lightBadge, lightTitle, COPY, LIGHTS, INPUT_STORAGE_KEY,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
