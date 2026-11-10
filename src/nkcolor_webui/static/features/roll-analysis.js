(function (root) {
  'use strict';

  // The Pre-calibration roll analysis (user direction, 2026-10-29) and Auto
  // neutralize, in one place (user direction, 2026-11-03: "everything auto
  // neutralization in one spot ... check boxes for what goes into the
  // algo"). The check boxes pick the inputs: the roll's daylight frames, its
  // tungsten frames, and its test chart greys. When a checked roll input
  // needs an analysis the roll has not had, the button analyzes it first and
  // says so. The analysis detects each frame's light; each frame card shows
  // that light and lets the user override it. Without charts the result is
  // the curve points of the shared pre-calibration density curves; with
  // charts it is the test chart grey line. The chart shows, for each
  // channel, the density to add at each green density so a grey is neutral.
  // The methods are in nkcolor/roll_light.py and nkcolor/roll_grey.py. The
  // automatic chart detection is removed (user direction, 2026-11-03); test
  // charts are marked by hand.
  const STATES = ['idle', 'queued', 'running', 'failed'];
  const TASKS = ['', 'collect', 'neutralize'];
  const LIGHTS = ['daylight', 'tungsten'];
  const SVG = 'http://www.w3.org/2000/svg';
  const CHANNELS = Object.freeze(['red', 'green', 'blue']);
  const NAMES = Object.freeze({red: 'Red', green: 'Green', blue: 'Blue'});
  const PLOT = Object.freeze({left: 40, right: 312, top: 10, bottom: 168, width: 320, height: 200});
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
    charts: 'Test chart greys',
    counted: (label, count) => `${label} (${count})`,
    chooseInput: 'Check at least one input.',
    noFrames: light => `No ${light} frames on this roll.`,
    chartNeedsGreys: 'Mark at least 2 grey patches.',
    greyLine: 'Test chart correction',
    greyLineHelp: "Moves the film base and the test chart greys onto Nikon's grey line.",
  });
  const INPUTS = Object.freeze(['daylight', 'tungsten', 'charts']);
  const INPUT_STORAGE_KEY = 'nkcolor-neutralize-inputs';
  const LIGHT_TITLES = Object.freeze({
    'tungsten:detected': 'Detected tungsten light. Click to mark as daylight.',
    'daylight:detected': 'Detected daylight. Click to mark as tungsten.',
    'tungsten:marked': 'Marked as tungsten light. Click to mark as daylight.',
    'daylight:marked': 'Marked as daylight. Click to mark as tungsten.',
  });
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

  function normalizedResult(value) {
    if (!value || typeof value !== 'object') return null;
    const green = numbers(value.green);
    const adjustments = value.adjustments || {};
    const lines = value.lines || {};
    const curves = value.curves && typeof value.curves === 'object'
      ? Object.fromEntries(CHANNELS.filter(name => Array.isArray(value.curves[name]))
        .map(name => [name, value.curves[name].map(point => point.map(Number))]))
      : null;
    const result = {
      green,
      curves,
      adjustments: Object.fromEntries(CHANNELS.map(name => [name, numbers(adjustments[name])])),
      lines: Object.fromEntries(['red', 'blue'].map(name => [name, numbers(lines[name])])),
      frameCount: Math.max(0, Number(value.frame_count) || 0),
      source: String(value.source || ''),
      nikonLines: value.nikon_lines && typeof value.nikon_lines === 'object'
        ? Object.fromEntries(['red', 'blue'].map(name => [name, Number(value.nikon_lines[name])])) : null,
    };
    return CHANNELS.some(name => result.adjustments[name].length !== green.length) ? null : result;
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
    const greyLine = value.grey_line && typeof value.grey_line === 'object'
      ? {on: Boolean(value.grey_line.on), summary: value.grey_line.summary || null} : null;
    return {
      available: Boolean(value.available),
      fromCharts: Boolean(value.from_charts),
      greyLine,
      state,
      task,
      image_count: Math.max(0, Number(value.image_count) || 0),
      analyzed: Boolean(value.analyzed),
      testCharts,
      chartGreys: Math.max(0, Number(value.chart_greys) || 0),
      frames,
      result: normalizedResult(value.result),
      message: String(value.message || ''),
    };
  }

  /** The card badge for one frame's light: glyph name, state, and hover text. */
  function lightBadge(frame) {
    if (!frame) return null;
    const marked = frame.light !== frame.detected;
    return {
      light: frame.light,
      glyph: frame.light === 'tungsten' ? 'tungstenLight' : 'daylight',
      marked,
      title: LIGHT_TITLES[`${frame.light}:${marked ? 'marked' : 'detected'}`],
    };
  }

  function signed(value) {
    return `${value >= 0 ? '+' : ''}${value.toFixed(2)}`;
  }

  function lineText(result) {
    if (!result) return '';
    return ['red', 'blue'].map(name => {
      const [slope, offset, bend] = result.lines[name];
      if (![slope, offset, bend].every(Number.isFinite)) return '';
      const nikon = result.nikonLines?.[name];
      if (Number.isFinite(nikon)) {
        return `${NAMES[name]}: ${slope.toFixed(2)} x green ${signed(offset)}; Nikon expects ${nikon.toFixed(2)}.`;
      }
      return `${NAMES[name]}: ${slope.toFixed(2)} x green ${signed(offset)}, bends ${bend.toFixed(2)}.`;
    }).filter(Boolean).join(' ');
  }

  function element(name, attributes = {}, text = '') {
    const node = root.document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
    if (text) node.textContent = text;
    return node;
  }

  // Draw density to add (y) against green density above film base (x).
  function drawChart(svg, result) {
    svg.replaceChildren();
    if (!result || !result.green.length) return false;
    const xs = result.green;
    const all = CHANNELS.flatMap(name => result.adjustments[name]);
    const reach = Math.max(0.1, ...all.map(Math.abs)) * 1.1;
    const xMax = Math.max(...xs) || 1;
    const x = value => PLOT.left + (value / xMax) * (PLOT.right - PLOT.left);
    const y = value => PLOT.top + (1 - (value + reach) / (2 * reach)) * (PLOT.bottom - PLOT.top);
    svg.append(
      element('rect', {class: 'grey-frame', x: PLOT.left, y: PLOT.top,
        width: PLOT.right - PLOT.left, height: PLOT.bottom - PLOT.top}),
      element('line', {class: 'grey-zero', x1: PLOT.left, x2: PLOT.right, y1: y(0), y2: y(0)}),
      element('text', {class: 'grey-axis', x: PLOT.left - 4, y: y(reach) + 8, 'text-anchor': 'end'}, signed(reach)),
      element('text', {class: 'grey-axis', x: PLOT.left - 4, y: y(0) + 3, 'text-anchor': 'end'}, '0'),
      element('text', {class: 'grey-axis', x: PLOT.left - 4, y: y(-reach), 'text-anchor': 'end'}, signed(-reach)),
      element('text', {class: 'grey-axis', x: PLOT.left, y: PLOT.bottom + 12}, '0'),
      element('text', {class: 'grey-axis', x: PLOT.right, y: PLOT.bottom + 12, 'text-anchor': 'end'}, xMax.toFixed(2)),
      element('text', {class: 'grey-axis', x: (PLOT.left + PLOT.right) / 2, y: PLOT.bottom + 26, 'text-anchor': 'middle'},
        'Green density'),
      element('text', {class: 'grey-axis', x: 10, y: (PLOT.top + PLOT.bottom) / 2, 'text-anchor': 'middle',
        transform: `rotate(-90 10 ${(PLOT.top + PLOT.bottom) / 2})`}, 'Density to add'),
    );
    for (const name of CHANNELS) {
      const points = xs.map((value, index) => `${x(value).toFixed(1)},${y(result.adjustments[name][index]).toFixed(1)}`);
      svg.append(element('polyline', {class: `grey-line grey-line-${name}`, points: points.join(' ')}));
    }
    return true;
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
      this.chartElement = requireElement(elements.chart, 'chart');
      this.linesElement = requireElement(elements.lines, 'lines');
      // Optional: the switch for the test chart grey line.
      this.greyLineButtons = [].concat(elements.greyLine || []).filter(Boolean);
      // The inputs: a check box, its label, and its wrapper for hover text each.
      const inputs = elements.inputs || {};
      this.inputs = Object.fromEntries(INPUTS.map(name => {
        const value = inputs[name] || {};
        const box = requireElement(value.box, `${name} check box`);
        return [name, {box, label: value.label || null, host: value.host || box}];
      }));
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'requestStatus'),
        requestNeutralize: requireFunction(services.requestNeutralize, 'requestNeutralize'),
        requestLight: requireFunction(services.requestLight, 'requestLight'),
        requestTestChart: typeof services.requestTestChart === 'function' ? services.requestTestChart : null,
        requestGreyLine: typeof services.requestGreyLine === 'function' ? services.requestGreyLine : null,
        storage: services.storage === undefined ? root.localStorage : services.storage,
        onRollConversionChanged: typeof services.onRollConversionChanged === 'function'
          ? services.onRollConversionChanged : noAction,
        onIdentifyChanged: typeof services.onIdentifyChanged === 'function' ? services.onIdentifyChanged : noAction,
        onTestChartsChanged: typeof services.onTestChartsChanged === 'function' ? services.onTestChartsChanged : noAction,
        applyCurves: requireFunction(services.applyCurves, 'applyCurves'),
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
      for (const name of INPUTS) this.inputs[name].box.addEventListener('change', this._inputChange);
      this._neutralizeClick = () => this.neutralize();
      this._identifyClick = () => this.setIdentifying(!this.identifying);
      this.identifyButton?.addEventListener('click', this._identifyClick);
      this.neutralizeButton.addEventListener('click', this._neutralizeClick);
      this._greyLineClick = () => this.setGreyLine(!this.greyLineOn());
      for (const button of this.greyLineButtons) button.addEventListener('click', this._greyLineClick);
      // The grey line as last seen; undefined until the first status.
      this._greyLineKey = undefined;
      this._draw();
    }

    // The checked inputs are kept in this browser, like other page choices.
    _readInputs() {
      let saved = null;
      try { saved = JSON.parse(this.services.storage?.getItem(INPUT_STORAGE_KEY) || 'null'); } catch {}
      for (const name of INPUTS) {
        if (typeof saved?.[name] === 'boolean') this.inputs[name].box.checked = saved[name];
      }
    }

    _writeInputs() {
      const value = this.checkedInputs();
      try { this.services.storage?.setItem(INPUT_STORAGE_KEY, JSON.stringify(value)); } catch {}
      this._draw();
    }

    /** The checked inputs, as the neutralize request sends them. */
    checkedInputs() {
      return Object.fromEntries(INPUTS.map(name => [name, Boolean(this.inputs[name].box.checked)]));
    }

    /** True when the roll's test chart grey line is on. */
    /** True when the roll has enough marked chart greys for the test chart correction. */
    chartsUsable() {
      return this.value.chartGreys >= 2;
    }

    greyLineOn() {
      return Boolean(this.value.greyLine?.on);
    }

    /** Switch the test chart grey line on or off. */
    async setGreyLine(on) {
      if (this.disposed || !this.services.requestGreyLine || !this.value.greyLine) return false;
      const requestVersion = ++this.requestVersion;
      for (const button of this.greyLineButtons) button.disabled = true;
      try {
        return this._apply(await this.services.requestGreyLine(Boolean(on)), requestVersion);
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) {
          this._draw();
          this.services.onError(error);
        }
        return false;
      }
    }

    _busy() {
      return this.value.state === 'queued' || this.value.state === 'running';
    }

    _counts() {
      const counts = {daylight: 0, tungsten: 0};
      for (const frame of this.value.frames.values()) counts[frame.light] += 1;
      return counts;
    }

    /** Which checked inputs can run, and why an input cannot. */
    _inputStates() {
      const counts = this._counts();
      const states = {};
      for (const name of ['daylight', 'tungsten']) {
        const none = this.value.analyzed && counts[name] === 0;
        states[name] = {usable: !none, why: none ? COPY.noFrames(name) : '',
          label: this.value.analyzed ? COPY.counted(COPY[name], counts[name]) : COPY[name]};
      }
      const greys = this.value.chartGreys;
      states.charts = {usable: greys >= 2, why: greys >= 2 ? '' : COPY.chartNeedsGreys,
        label: greys ? COPY.counted(COPY.charts, greys) : COPY.charts};
      return states;
    }

    _draw() {
      const busy = this._busy();
      const states = this._inputStates();
      const checked = this.checkedInputs();
      for (const name of INPUTS) {
        const {box, label, host} = this.inputs[name];
        box.disabled = !this.value.available || busy || !states[name].usable;
        if (label) label.textContent = states[name].label;
        host.title = states[name].why;
      }
      const chosen = INPUTS.filter(name => checked[name] && states[name].usable);
      const rollChosen = chosen.includes('daylight') || chosen.includes('tungsten');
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
      for (const button of this.greyLineButtons) {
        const line = this.value.greyLine;
        button.classList.toggle('hidden', !line);
        button.disabled = !line || busy;
        button.textContent = COPY.greyLine;
        button.title = COPY.greyLineHelp;
        button.classList.toggle('active', Boolean(line?.on));
        button.setAttribute('aria-pressed', String(Boolean(line?.on)));
      }
      this.statusElement.textContent = this.value.message;
      const drawn = drawChart(this.chartElement, this.value.result);
      this.chartElement.classList.toggle('hidden', !drawn);
      this.linesElement.textContent = lineText(this.value.result);
    }

    _stopPolling() {
      if (this.pollTimer !== null) this.services.cancel(this.pollTimer);
      this.pollTimer = null;
    }

    _apply(value, requestVersion = this.requestVersion) {
      if (this.disposed || requestVersion !== this.requestVersion) return false;
      const before = this.value.frames;
      const wasBusy = this._busy();
      this.value = normalizedStatus(value);
      this._draw();
      if (this._busy()) this._schedulePoll(requestVersion);
      else this._stopPolling();
      if (this._applyNext && !this._busy()) {
        this._applyNext = false;
        if (this.value.state !== 'failed' && this.value.result?.curves) {
          this.services.applyCurves(this.value.result.curves);
        }
      }
      if (!framesEqual(before, this.value.frames)) this.services.onFramesChanged();
      this.services.onTestChartsChanged();
      // A new or switched grey line changes every Nikon render.
      const line = this.value.greyLine;
      const key = line ? JSON.stringify([line.on, line.summary]) : '';
      // An analysis run measures the roll film base first (2026-11-04), so
      // the end of a run can change every Nikon render too.
      const lineChanged = this._greyLineKey !== undefined && key !== this._greyLineKey;
      if (lineChanged || (wasBusy && !this._busy())) this.services.onRollConversionChanged();
      this._greyLineKey = key;
      return true;
    }

    /** Switch the "Identify test charts" mode on or off. */
    setIdentifying(value) {
      const next = Boolean(value);
      if (next === this.identifying) return false;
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
      this._greyLineKey = undefined;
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
      const inputs = Object.fromEntries(INPUTS.map(name => [name, checked[name] && states[name].usable]));
      return this._run(this.neutralizeButton, () => this.services.requestNeutralize(inputs), true);
    }

    /** The light badge for one image, or null when it has no analysis. */
    frameLight(captureId) {
      return lightBadge(this.value.frames.get(String(captureId)));
    }

    /** Switch one image between daylight and tungsten. */
    toggleFrameLight(captureId) {
      // The frame's light decides its light shift (2026-11-05), so the roll
      // conversion may change: the roll status says when.
      return this._toggle(captureId, frame => ({light: frame.light === 'tungsten' ? 'daylight' : 'tungsten'}),
        async (key, change) => {
          const value = await this.services.requestLight(key, change.light);
          this.services.onRollConversionChanged();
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
      for (const name of INPUTS) this.inputs[name].box.removeEventListener('change', this._inputChange);
      this.identifyButton?.removeEventListener('click', this._identifyClick);
      this.neutralizeButton.removeEventListener('click', this._neutralizeClick);
      for (const button of this.greyLineButtons) button.removeEventListener('click', this._greyLineClick);
    }
  }

  root.NkcolorRollAnalysisFeature = Object.freeze({
    RollAnalysisFeature, normalizedStatus, lightBadge, lineText, drawChart, COPY, LIGHT_TITLES, INPUT_STORAGE_KEY,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
