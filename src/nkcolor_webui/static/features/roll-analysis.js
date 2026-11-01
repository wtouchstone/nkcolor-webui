(function (root) {
  'use strict';

  // The Pre-calibration roll analysis (user direction, 2026-10-29).
  // "Analyze roll" only collects the roll data that automatic steps use, and
  // detects each frame's light. Each frame card shows that light and lets
  // the user override it. "Auto neutralize" runs only when clicked: it finds
  // the grey scale from the daylight frames and puts its curve points into
  // the shared pre-calibration density curves. The chart shows, for each
  // channel, the density to add at each green density so a grey is neutral.
  // Each card also shows whether the frame has a color test chart, with its
  // light still shown (user direction, 2026-10-30). The methods are in
  // nkcolor/roll_light.py, nkcolor/roll_chart.py, and nkcolor/roll_grey.py.
  const STATES = ['idle', 'queued', 'running', 'failed'];
  const TASKS = ['', 'collect', 'neutralize'];
  const LIGHTS = ['daylight', 'tungsten'];
  const SVG = 'http://www.w3.org/2000/svg';
  const CHANNELS = Object.freeze(['red', 'green', 'blue']);
  const NAMES = Object.freeze({red: 'Red', green: 'Green', blue: 'Blue'});
  const PLOT = Object.freeze({left: 40, right: 312, top: 10, bottom: 168, width: 320, height: 200});
  const COPY = Object.freeze({
    // Renamed by the user (2026-10-30).
    analyze: 'Analyze roll for neutrals',
    identify: 'Identify test charts',
    identifyHover: 'Identify test chart',
    neutralizeCharts: 'Finds the neutral grey scale from the test chart grey patches.',
    analyzing: 'Analyzing…',
    neutralize: 'Auto neutralize',
    neutralizing: 'Neutralizing…',
    neutralizeHelp: 'Attempts to find neutral grey scale from day-lit images',
    needsAnalysis: 'Needs a roll analysis. Click Analyze roll first.',
    greyLine: 'Test chart correction',
    greyLineHelp: "Moves the film base and the test chart greys onto Nikon's grey line.",
    // The test chart chain (user report, 2026-10-30)
    chartNeutralize: 'Neutralize from test charts',
    chartNeedsGreys: 'Mark at least 2 grey patches.',
    chartAnalyzesFirst: 'Analyzes the roll first.',
  });
  const LIGHT_TITLES = Object.freeze({
    'tungsten:detected': 'Detected tungsten light. Click to mark as daylight.',
    'daylight:detected': 'Detected daylight. Click to mark as tungsten.',
    'tungsten:marked': 'Marked as tungsten light. Click to mark as daylight.',
    'daylight:marked': 'Marked as daylight. Click to mark as tungsten.',
  });
  // Wording given by the user (2026-10-30).
  const CHART_TITLES = Object.freeze({
    true: 'Color chart detected: enabled',
    false: 'Color chart detected: disabled',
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
        chart: Boolean(frame.chart),
        chartDetected: Boolean(frame.chart_detected),
        target: frame.chart_target && typeof frame.chart_target === 'object' ? frame.chart_target : null,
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

  /**
   * The card badge for one frame's color chart. It shows only when a chart
   * was detected, and then switches the chart on and off (user direction,
   * 2026-10-30).
   */
  function chartBadge(frame) {
    if (!frame || !frame.chartDetected) return null;
    return {chart: frame.chart, glyph: 'colorChart', marked: false, title: CHART_TITLES[frame.chart]};
  }

  // The grey scale and primaries patches the chart detection found (user
  // direction, 2026-10-30), drawn over the frame's render in chart-image
  // pixels. Each outline covers the middle three quarters of its patch.
  function drawChartTarget(svg, target, imageUrl) {
    svg.replaceChildren();
    const size = Array.isArray(target?.image_size) ? target.image_size.map(Number) : [];
    const box = Array.isArray(target?.box) ? target.box.map(Number) : [];
    const axes = Array.isArray(target?.axes) ? target.axes.map(axis => axis.map(Number)) : [];
    const half = Number(target?.sample_radius);
    if (size.length !== 2 || box.length !== 4 || axes.length !== 2 || !(half > 0)) return false;
    const [width, height] = size;
    const pitch = Math.hypot(...axes[0]);
    const margin = pitch * 0.6;
    const left = Math.max(0, box[0] * width - margin), top = Math.max(0, box[1] * height - margin);
    const right = Math.min(width, box[2] * width + margin), bottom = Math.min(height, box[3] * height + margin);
    svg.setAttribute('viewBox', `${left.toFixed(2)} ${top.toFixed(2)} ${(right - left).toFixed(2)} ${(bottom - top).toFixed(2)}`);
    svg.append(element('image', {href: imageUrl, x: 0, y: 0, width, height, preserveAspectRatio: 'none'}));
    const outline = (patch, className) => {
      const [x, y] = patch.center.map(Number), h = half;
      const points = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => [
        x + h * (a * axes[0][0] + b * axes[1][0]), y + h * (a * axes[0][1] + b * axes[1][1]),
      ].map(value => value.toFixed(2)).join(','));
      svg.append(element('polygon', {class: `chart-target ${className}`, points: points.join(' ')}));
    };
    for (const patch of Array.isArray(target.grey) ? target.grey : []) outline(patch, 'chart-target-grey');
    for (const name of ['red', 'green', 'blue']) {
      if (target.primaries?.[name]) outline(target.primaries[name], `chart-target-${name}`);
    }
    return true;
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
        || other.chart !== value.chart || other.chartDetected !== value.chartDetected
      ) return false;
    }
    return true;
  }

  class RollAnalysisFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      this.analyzeButton = requireElement(elements.analyze, 'analyze button');
      // Optional: the "Identify test charts" mode switch.
      this.identifyButton = elements.identify || null;
      this.identifying = false;
      this.neutralizeButton = requireElement(elements.neutralize, 'neutralize button');
      // The hover text of a disabled button lives on its wrapper.
      this.neutralizeHost = elements.neutralizeHost || this.neutralizeButton;
      this.statusElement = requireElement(elements.status, 'status');
      this.chartElement = requireElement(elements.chart, 'chart');
      // Optional: the chart target view and its caption.
      this.targetElement = elements.target || null;
      this.targetImage = elements.targetImage || null;
      this.targetCaption = elements.targetCaption || null;
      this.linesElement = requireElement(elements.lines, 'lines');
      // Optional: the switches for the test chart grey line (one beside Auto
      // neutralize, one in the roll section).
      this.greyLineButtons = [].concat(elements.greyLine || []).filter(Boolean);
      // Optional: the test chart chain button and its wrapper for hover text.
      this.chartNeutralizeButton = elements.chartNeutralize || null;
      this.chartNeutralizeHost = elements.chartNeutralizeHost || this.chartNeutralizeButton;
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'requestStatus'),
        requestCollect: requireFunction(services.requestCollect, 'requestCollect'),
        requestNeutralize: requireFunction(services.requestNeutralize, 'requestNeutralize'),
        requestLight: requireFunction(services.requestLight, 'requestLight'),
        requestChart: requireFunction(services.requestChart, 'requestChart'),
        requestTestChart: typeof services.requestTestChart === 'function' ? services.requestTestChart : null,
        requestGreyLine: typeof services.requestGreyLine === 'function' ? services.requestGreyLine : null,
        requestChartNeutralize: typeof services.requestChartNeutralize === 'function'
          ? services.requestChartNeutralize : null,
        onRollConversionChanged: typeof services.onRollConversionChanged === 'function'
          ? services.onRollConversionChanged : noAction,
        onIdentifyChanged: typeof services.onIdentifyChanged === 'function' ? services.onIdentifyChanged : noAction,
        onTestChartsChanged: typeof services.onTestChartsChanged === 'function' ? services.onTestChartsChanged : noAction,
        applyCurves: requireFunction(services.applyCurves, 'applyCurves'),
        onFramesChanged: typeof services.onFramesChanged === 'function' ? services.onFramesChanged : noAction,
        currentCaptureId: typeof services.currentCaptureId === 'function' ? services.currentCaptureId : (() => null),
        frameName: typeof services.frameName === 'function' ? services.frameName : (id => String(id)),
        chartImageUrl: typeof services.chartImageUrl === 'function' ? services.chartImageUrl : (() => ''),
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
      this._analyzeClick = () => this.analyze();
      this._neutralizeClick = () => this.neutralize();
      this.analyzeButton.addEventListener('click', this._analyzeClick);
      this._identifyClick = () => this.setIdentifying(!this.identifying);
      this.identifyButton?.addEventListener('click', this._identifyClick);
      this.neutralizeButton.addEventListener('click', this._neutralizeClick);
      this._greyLineClick = () => this.setGreyLine(!this.greyLineOn());
      for (const button of this.greyLineButtons) button.addEventListener('click', this._greyLineClick);
      this._chartNeutralizeClick = () => this.neutralizeFromCharts();
      this.chartNeutralizeButton?.addEventListener('click', this._chartNeutralizeClick);
      // The grey line as last seen; undefined until the first status.
      this._greyLineKey = undefined;
      this._draw();
    }

    /** True when the roll's test chart grey line is on. */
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

    _draw() {
      const busy = this._busy();
      this.analyzeButton.disabled = !this.value.available || this.value.image_count < 1 || busy;
      this.analyzeButton.textContent = busy && this.value.task === 'collect' ? COPY.analyzing : COPY.analyze;
      // Neutralization is exclusive: test charts when the roll has them,
      // otherwise the daylight frames (user direction, 2026-10-30). Both need
      // the analysis: with charts it supplies the shadows below the chart.
      const charts = this.value.chartGreys >= 2;
      this.neutralizeButton.disabled = !this.value.analyzed || busy;
      this.neutralizeButton.textContent = busy && this.value.task === 'neutralize'
        ? COPY.neutralizing : COPY.neutralize;
      const help = !this.value.analyzed ? COPY.needsAnalysis : charts ? COPY.neutralizeCharts : COPY.neutralizeHelp;
      if (this.identifyButton) {
        this.identifyButton.disabled = !this.value.available || this.value.image_count < 1;
        this.identifyButton.textContent = COPY.identify;
        this.identifyButton.classList.toggle('active', this.identifying);
        this.identifyButton.setAttribute('aria-pressed', String(this.identifying));
      }
      this.neutralizeHost.title = help;
      if (this.neutralizeHost !== this.neutralizeButton) this.neutralizeButton.title = help;
      for (const button of this.greyLineButtons) {
        const line = this.value.greyLine;
        button.classList.toggle('hidden', !line);
        button.disabled = !line || busy;
        button.textContent = COPY.greyLine;
        button.title = COPY.greyLineHelp;
        button.classList.toggle('active', Boolean(line?.on));
        button.setAttribute('aria-pressed', String(Boolean(line?.on)));
      }
      this._drawChartNeutralize(busy);
      this.statusElement.textContent = this.value.message;
      const drawn = drawChart(this.chartElement, this.value.result);
      this.chartElement.classList.toggle('hidden', !drawn);
      this.linesElement.textContent = lineText(this.value.result);
      this._drawTarget();
    }

    // The test chart chain: shown once a grey patch is marked; it runs the
    // roll analysis when needed, then the test chart neutralize.
    _drawChartNeutralize(busy) {
      const button = this.chartNeutralizeButton;
      if (!button) return;
      const greys = this.value.chartGreys;
      (this.chartNeutralizeHost || button).classList.toggle('hidden', greys < 1);
      button.disabled = !this.value.available || greys < 2 || busy || !this.services.requestChartNeutralize;
      button.textContent = busy && this.value.fromCharts
        ? (this.value.task === 'collect' ? COPY.analyzing : COPY.neutralizing) : COPY.chartNeutralize;
      const help = greys < 2 ? COPY.chartNeedsGreys : !this.value.analyzed && !busy ? COPY.chartAnalyzesFirst : '';
      this.chartNeutralizeHost.title = help;
      if (this.chartNeutralizeHost !== button) button.title = help;
    }

    /** The chart frame whose targets to show: the selected one, else the first. */
    targetFrame() {
      const usable = id => {
        const frame = this.value.frames.get(String(id));
        return Boolean(frame?.chartDetected && frame.chart && frame.target);
      };
      const active = this.services.currentCaptureId();
      if (active !== null && active !== undefined && usable(active)) return String(active);
      for (const id of this.value.frames.keys()) if (usable(id)) return id;
      return null;
    }

    _drawTarget() {
      if (!this.targetElement || !this.targetImage) return;
      const id = this.targetFrame();
      const frame = id === null ? null : this.value.frames.get(id);
      const drawn = Boolean(frame) && drawChartTarget(
        this.targetImage, frame.target, this.services.chartImageUrl(id, frame.target.box.join(',')),
      );
      this.targetElement.classList.toggle('hidden', !drawn);
      if (this.targetCaption) this.targetCaption.textContent = drawn ? this.services.frameName(id) : '';
    }

    /** Show the targets of the selected frame when it has a chart. */
    setActive() {
      this._drawTarget();
    }

    _stopPolling() {
      if (this.pollTimer !== null) this.services.cancel(this.pollTimer);
      this.pollTimer = null;
    }

    _apply(value, requestVersion = this.requestVersion) {
      if (this.disposed || requestVersion !== this.requestVersion) return false;
      const before = this.value.frames;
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
      if (this._greyLineKey !== undefined && key !== this._greyLineKey) this.services.onRollConversionChanged();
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

    analyze() {
      return this._run(this.analyzeButton, this.services.requestCollect, false);
    }

    neutralize() {
      return this._run(this.neutralizeButton, this.services.requestNeutralize, true);
    }

    /** Analyze the roll when needed, then neutralize from the test charts. */
    neutralizeFromCharts() {
      if (!this.chartNeutralizeButton || !this.services.requestChartNeutralize) return Promise.resolve(false);
      return this._run(this.chartNeutralizeButton, this.services.requestChartNeutralize, true);
    }

    /** The light badge for one image, or null when it has no analysis. */
    frameLight(captureId) {
      return lightBadge(this.value.frames.get(String(captureId)));
    }

    /** The chart badge for one image, or null when it has no analysis. */
    frameChart(captureId) {
      return chartBadge(this.value.frames.get(String(captureId)));
    }

    /** Switch one image between daylight and tungsten. */
    toggleFrameLight(captureId) {
      return this._toggle(captureId, frame => ({light: frame.light === 'tungsten' ? 'daylight' : 'tungsten'}),
        (key, change) => this.services.requestLight(key, change.light));
    }

    /** Switch a detected color chart on or off. */
    toggleFrameChart(captureId) {
      if (!this.value.frames.get(String(captureId))?.chartDetected) return Promise.resolve(false);
      return this._toggle(captureId, frame => ({chart: !frame.chart}),
        (key, change) => this.services.requestChart(key, change.chart));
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
      this._drawTarget();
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
      this.analyzeButton.removeEventListener('click', this._analyzeClick);
      this.identifyButton?.removeEventListener('click', this._identifyClick);
      this.neutralizeButton.removeEventListener('click', this._neutralizeClick);
      for (const button of this.greyLineButtons) button.removeEventListener('click', this._greyLineClick);
      this.chartNeutralizeButton?.removeEventListener('click', this._chartNeutralizeClick);
    }
  }

  root.NkcolorRollAnalysisFeature = Object.freeze({
    RollAnalysisFeature, normalizedStatus, lightBadge, chartBadge, lineText, drawChart, drawChartTarget, COPY,
    LIGHT_TITLES, CHART_TITLES,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
