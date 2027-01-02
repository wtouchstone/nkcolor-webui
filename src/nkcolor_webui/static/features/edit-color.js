(function (root) {
  'use strict';

  const COLORS = Object.freeze({
    red: '#ed6666',
    green: '#67d391',
    blue: '#65a8ef',
    white: '#f6f6f6',
  });
  const RGB_CHANNELS = Object.freeze(['red', 'green', 'blue']);
  const TONE_CHANNELS = Object.freeze(['master', ...RGB_CHANNELS]);
  const LCH_CHANNELS = Object.freeze(['lightness', 'chroma', 'hue']);

  function noAction() {}

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditColorFeature ${name} must be a function.`);
    }
    return value;
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function requireElement(value, name) {
    if (!value || typeof value.addEventListener !== 'function') {
      throw new TypeError(`EditColorFeature needs the ${name} element.`);
    }
    return value;
  }

  function optionalElement(value, name) {
    return value === undefined || value === null ? null : requireElement(value, name);
  }

  function component(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditColorFeature needs the ${name} component.`);
    }
    return value;
  }

  //: The largest manual balance value; the server rejects more
  //: (``nkcolor.nikon.edit.INVERSION_BALANCE_LIMIT``) and the sliders stop there.
  const INVERSION_BALANCE_LIMIT = 0.5;

  function clampBalance(value) {
    const number = Number(value) || 0;
    return Math.max(-INVERSION_BALANCE_LIMIT, Math.min(INVERSION_BALANCE_LIMIT, number));
  }

  function clamp01(value) {
    return Math.max(0, Math.min(1, Number(value) || 0));
  }

  function emptyRgbHistograms() {
    return Object.fromEntries(
      ['red', 'green', 'blue', 'white'].map(name => [name, new Array(256).fill(0)]),
    );
  }

  function emptyLchHistograms() {
    return Object.fromEntries(
      LCH_CHANNELS.map(name => [name, new Array(256).fill(0)]),
    );
  }

  function emptyClipping() {
    return {
      total: 0,
      shadows: [0, 0, 0],
      highlights: [0, 0, 0],
      anyShadows: 0,
      anyHighlights: 0,
    };
  }

  function svgElement(document, name, attributes = {}, text = null) {
    const element = document.createElementNS('http://www.w3.org/2000/svg', name);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    if (text !== null) element.textContent = text;
    return element;
  }

  const TONE_GRID = 'M30 290H290M30 225H290M30 160H290M30 95H290M30 30H290M30 30V290M95 30V290M160 30V290M225 30V290M290 30V290';
  // Nikon's hue editor parts are drawn at Nikon's pixel sizes times this,
  // so that they keep their size relative to our 260-unit graph.
  const HUE_SCALE = 1.6;
  // Recent hue backgrounds kept as PNG data (about 6 KB each).
  const HUE_BACKGROUND_CACHE = 64;
  const HUE_RANGE_BOX = Object.freeze({x: 290 - 21 * HUE_SCALE, y: 290 + HUE_SCALE, width: 21 * HUE_SCALE, height: 8 * HUE_SCALE});
  // Nikon Scan's own hover text (NSSLang4.dll).
  const HUE_WIDTH_HELP = 'Adjust the width of a range of colors to be changed';
  const HUE_RANGE_HELP = 'Adjust the range of the hue editor';
  const HUE_GRAPH_HELP = 'The center line represents unchanged colors. Drag a point above or below to change a range of colors';
  function toneX(value) {
    return 30 + 260 * value;
  }

  function toneY(value) {
    return 290 - 260 * value;
  }

  // One unit of the 260-unit tone graph, as a fraction of the input range.
  // Nikon Scan sets the black and white point gap in graph pixels.
  const TONE_PIXEL = 1 / 260;

  function curveRadius(plot, pixels) {
    const box = plot.getBoundingClientRect();
    const view = plot.viewBox?.baseVal;
    const scale = Math.min(
      box.width / Math.max(1, view?.width || 320),
      box.height / Math.max(1, view?.height || 320),
    );
    return scale > 0 ? pixels / scale : pixels;
  }

  function clippingPercent(count, total) {
    if (!count || !total) return '0%';
    const value = count / total * 100;
    if (value < 0.01) return '<0.01%';
    if (value < 1) return `${value.toFixed(2)}%`;
    return `${value.toFixed(1)}%`;
  }

  function clippingColor(counts) {
    if (!counts.some(Boolean)) return '#777777';
    return `rgb(${counts[0] ? 240 : 52}, ${counts[1] ? 240 : 52}, ${counts[2] ? 240 : 52})`;
  }

  // The wheel layout is designed at 120 canvas pixels. Larger canvases scale
  // every distance, so a screen-sized canvas keeps the same layout.
  const WHEEL_DESIGN_SIZE = 120;

  function gradeGeometry(canvas) {
    const scale = Math.min(canvas.width, canvas.height) / WHEEL_DESIGN_SIZE;
    const centerX = canvas.width / 2;
    const centerY = canvas.height / 2;
    const outer = Math.min(canvas.width, canvas.height) / 2 - 6 * scale;
    return {centerX, centerY, outer, inner: outer - 11 * scale, scale};
  }

  // Give the canvas one pixel for each screen pixel it covers. 2026-10-29:
  // a 120-pixel canvas stretched to the panel and the screen showed jagged
  // edges.
  function fitWheelCanvas(canvas, pixelRatio = 1) {
    const width = Number(canvas.clientWidth) || 0;
    if (width <= 0) return false;
    const target = Math.max(1, Math.round(width * pixelRatio));
    if (canvas.width === target && canvas.height === target) return false;
    canvas.width = target;
    canvas.height = target;
    return true;
  }

  function curveIsIdentity(points) {
    return points.length >= 2
      && points[0][0] === 0
      && points[0][1] === 0
      && points.at(-1)[0] === 1
      && points.at(-1)[1] === 1
      && points.every(point => Math.abs(point[0] - point[1]) < 1e-12);
  }

  function hueCurveIsIdentity(points) {
    return points.length === 2
      && points[0][0] === 0
      && points[0][1] === 0.5
      && points[1][0] === 1
      && points[1][1] === 0.5;
  }

  /**
   * List what makes the inversion itself differ from Nikon's.
   * `options.ls5000Black` tells whether the LS-5000 black setting changes the
   * open image (LS-8000 scans only).
   */
  function exactDeviations(state, options = {}) {
    const changes = [];
    if (state.analysis_rect) changes.push('Analysis rectangle');
    if (
      RGB_CHANNELS.some(channel => !curveIsIdentity(state.curves[channel]))
      || state.matrix.some((row, rowIndex) => row.some(
        (value, columnIndex) => value !== (rowIndex === columnIndex ? 1 : 0),
      ))
      || state.shadow_rolloff === true
    ) changes.push('Pre-calibration');
    if (state.inversion_balance?.nikon === false) changes.push('Manual color balance');
    if (options.ls5000Black && state.ls5000_black?.clip === true) {
      changes.push(state.ls5000_black.channel_mix === true
        ? 'LS-8000 black point fix and channel mix'
        : 'LS-8000 black point fix');
    }
    // Only the inversion decides exactness. Color edits, highlight recovery,
    // dust removal and the enhancement processors work on Nikon's output.
    return changes;
  }

  function drawTonePixelProbe(options = {}) {
    const group = options.element;
    if (!group) return false;
    group.replaceChildren();
    const pixels = options.probe?.[options.mode];
    if (!pixels) return false;
    const channel = options.channel;
    const name = channel === 'master' ? 'white' : channel;
    const index = RGB_CHANNELS.indexOf(channel);
    const code = channel === 'master'
      ? Math.round(0.2126 * pixels[0] + 0.7152 * pixels[1] + 0.0722 * pixels[2])
      : pixels[index];
    const normalize = options.normalizedCurveHistogram
      || root.NkcolorHistogramView?.normalizedCurveHistogram;
    const valueAt = options.histogramValueAt
      || root.NkcolorHistogramView?.histogramValueAt;
    const values = normalize(Array.from(options.histograms[name], Number));
    const x = code / 255;
    const value = valueAt(values, x);
    const document = group.ownerDocument;
    const circle = svgElement(document, 'circle', {
      cx: toneX(x),
      cy: toneY(value * 0.92),
      r: 5,
      fill: options.color,
      class: 'pixel-probe-dot',
    });
    const title = svgElement(document, 'title');
    title.textContent = `Hovered pixel: ${code}`;
    circle.append(title);
    group.append(circle);
    return true;
  }

  function toneExtreme(pixels, channel, white) {
    if (!pixels) return null;
    let best = white ? -1 : 256;
    for (let index = 0; index < pixels.length; index += 4) {
      if (pixels[index + 3] === 0) continue;
      const red = pixels[index];
      const green = pixels[index + 1];
      const blue = pixels[index + 2];
      const value = channel === 'master'
        ? Math.round(0.2126 * red + 0.7152 * green + 0.0722 * blue)
        : pixels[index + RGB_CHANNELS.indexOf(channel)];
      best = white ? Math.max(best, value) : Math.min(best, value);
    }
    return best < 0 || best > 255 ? null : best / 255;
  }

  function autoToneEndpoints(state, pixels, which) {
    const black = which !== 'white';
    const white = which !== 'black';
    const margin = 0.005;
    let changed = false;
    for (const channel of RGB_CHANNELS) {
      const points = state.output.curves[channel];
      if (black) {
        const value = toneExtreme(pixels, channel, false);
        if (value !== null) {
          points[0] = [Math.min(value, points[1][0] - margin), 0];
          changed = true;
        }
      }
      if (white) {
        const value = toneExtreme(pixels, channel, true);
        if (value !== null) {
          points[points.length - 1] = [Math.max(value, points.at(-2)[0] + margin), 1];
          changed = true;
        }
      }
    }
    return changed;
  }

  function wheelColor(hue, saturation = 1, value = 1) {
    const chroma = value * saturation;
    const x = chroma * (1 - Math.abs((hue / 60) % 2 - 1));
    const minimum = value - chroma;
    let rgb;
    if (hue < 60) rgb = [chroma, x, 0];
    else if (hue < 120) rgb = [x, chroma, 0];
    else if (hue < 180) rgb = [0, chroma, x];
    else if (hue < 240) rgb = [0, x, chroma];
    else if (hue < 300) rgb = [x, 0, chroma];
    else rgb = [chroma, 0, x];
    return rgb.map(channel => Math.round((channel + minimum) * 255));
  }

  function drawGradingWheelPixels(canvas, value, set) {
    const context = canvas.getContext('2d');
    const {centerX: cx, centerY: cy, outer, inner, scale} = gradeGeometry(canvas);
    const image = context.createImageData(canvas.width, canvas.height);
    for (let y = 0; y < canvas.height; y += 1) {
      for (let x = 0; x < canvas.width; x += 1) {
        // Sample the pixel centre. Each edge blends over one pixel, so the
        // outer edge and the ring edge are smooth.
        const dx = x + 0.5 - cx;
        const dy = cy - (y + 0.5);
        const distance = Math.hypot(dx, dy);
        const index = (y * canvas.width + x) * 4;
        const coverage = clamp01(outer - distance + 0.5);
        if (coverage > 0) {
          const hue = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360;
          const disc = wheelColor(hue, clamp01(distance / inner), 0.92);
          const ring = wheelColor(hue, 1, 0.78);
          const mix = clamp01(distance - inner + 0.5);
          image.data[index] = Math.round(disc[0] + (ring[0] - disc[0]) * mix);
          image.data[index + 1] = Math.round(disc[1] + (ring[1] - disc[1]) * mix);
          image.data[index + 2] = Math.round(disc[2] + (ring[2] - disc[2]) * mix);
          image.data[index + 3] = Math.round(255 * coverage);
        } else image.data[index + 3] = 0;
      }
    }
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.putImageData(image, 0, 0);
    const [hue, amount] = value;
    const angle = hue * Math.PI / 180;
    const innerX = cx + Math.cos(angle) * amount * inner;
    const innerY = cy - Math.sin(angle) * amount * inner;
    const outerX = cx + Math.cos(angle) * outer;
    const outerY = cy - Math.sin(angle) * outer;
    context.globalAlpha = set ? 1 : 0.42;
    context.beginPath();
    context.moveTo(cx, cy);
    context.lineTo(outerX, outerY);
    context.strokeStyle = 'rgba(255,255,255,.45)';
    context.lineWidth = scale;
    context.stroke();
    for (const [x, y, radius, fill] of [
      [innerX, innerY, 5 * scale, '#fff'],
      [outerX, outerY, 4 * scale, '#111'],
    ]) {
      context.beginPath();
      context.arc(x, y, radius, 0, Math.PI * 2);
      context.fillStyle = fill;
      context.fill();
      context.lineWidth = 2 * scale;
      context.strokeStyle = '#fff';
      context.stroke();
    }
    context.globalAlpha = 1;
  }

  class EditColorFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('EditColorFeature options must be an object.');
      }
      const elements = options.elements || {};
      this._elements = {
        sidebar: requireElement(elements.sidebar, 'sidebar'),
        overviewCanvas: requireElement(elements.overviewCanvas, 'overview canvas'),
        shadowClipping: requireElement(elements.shadowClipping, 'shadow clipping'),
        highlightClipping: requireElement(elements.highlightClipping, 'highlight clipping'),
        histogramModeToggle: requireElement(
          elements.histogramModeToggle,
          'histogram mode toggle',
        ),
        tone: this._curveElements(elements.tone, 'tone'),
        lch: this._curveElements(elements.lch, 'LCH'),
        sliders: Array.isArray(elements.sliders) ? elements.sliders.slice() : [],
        gradingWheels: Array.isArray(elements.gradingWheels)
          ? elements.gradingWheels.slice()
          : [],
        gradeNumbers: Array.isArray(elements.gradeNumbers)
          ? elements.gradeNumbers.slice()
          : [],
        exactModeStatus: elements.exactModeStatus || null,
        cms: optionalElement(elements.cms, 'Nikon CMS input'),
        cmsControl: optionalElement(elements.cmsControl, 'Nikon CMS control'),
        highlightRecovery: optionalElement(
          elements.highlightRecovery,
          'highlight recovery input',
        ),
        highlightRecoveryControls: optionalElement(
          elements.highlightRecoveryControls,
          'highlight recovery controls',
        ),
        highlightRecoveryKnee: optionalElement(
          elements.highlightRecoveryKnee,
          'highlight recovery knee input',
        ),
        highlightRecoveryKneeValue: optionalElement(
          elements.highlightRecoveryKneeValue,
          'highlight recovery knee value',
        ),
        bandingCorrection: optionalElement(elements.bandingCorrection, 'banding correction input'),
        bandingCorrectionControl: optionalElement(elements.bandingCorrectionControl, 'banding correction control'),
        nikonColorBalance: optionalElement(elements.nikonColorBalance, 'Nikon color balance input'),
        inversionBalanceControls: optionalElement(
          elements.inversionBalanceControls,
          'inversion balance controls',
        ),
        inversionBalanceRed: optionalElement(elements.inversionBalanceRed, 'inversion red input'),
        inversionBalanceRedValue: optionalElement(
          elements.inversionBalanceRedValue,
          'inversion red value',
        ),
        inversionBalanceBlue: optionalElement(elements.inversionBalanceBlue, 'inversion blue input'),
        inversionBalanceBlueValue: optionalElement(
          elements.inversionBalanceBlueValue,
          'inversion blue value',
        ),
        ls5000BlackSection: optionalElement(elements.ls5000BlackSection, 'LS-5000 black section'),
        ls5000BlackClip: optionalElement(elements.ls5000BlackClip, 'LS-5000 black clip input'),
        ls5000ChannelMix: optionalElement(elements.ls5000ChannelMix, 'LS-5000 channel mix input'),
        ls5000ChannelMixControl: optionalElement(
          elements.ls5000ChannelMixControl,
          'LS-5000 channel mix control',
        ),
        dustHealTools: optionalElement(elements.dustHealTools, 'dust heal tools'),
        dustBrush: optionalElement(elements.dustBrush, 'dust brush button'),
        dustMaskEye: optionalElement(elements.dustMaskEye, 'dust mask eye button'),
        dustBrushSize: optionalElement(elements.dustBrushSize, 'dust brush size'),
        infraredDust: optionalElement(elements.infraredDust, 'infrared dust input'),
        infraredDustControl: optionalElement(
          elements.infraredDustControl,
          'infrared dust control',
        ),
        infraredDustHelp: optionalElement(elements.infraredDustHelp, 'infrared dust help'),
        enhancementRoc: optionalElement(elements.enhancementRoc, 'Digital ROC input'),
        enhancementRocValue: optionalElement(
          elements.enhancementRocValue,
          'Digital ROC value',
        ),
        enhancementGem: optionalElement(elements.enhancementGem, 'Digital GEM input'),
        enhancementGemValue: optionalElement(
          elements.enhancementGemValue,
          'Digital GEM value',
        ),
        enhancementDeeEnabled: optionalElement(
          elements.enhancementDeeEnabled,
          'Digital DEE input',
        ),
        enhancementDeeControls: optionalElement(
          elements.enhancementDeeControls,
          'Digital DEE controls',
        ),
        enhancementDeeShadow: optionalElement(
          elements.enhancementDeeShadow,
          'Digital DEE shadow input',
        ),
        enhancementDeeShadowValue: optionalElement(
          elements.enhancementDeeShadowValue,
          'Digital DEE shadow value',
        ),
        enhancementDeeHighlight: optionalElement(
          elements.enhancementDeeHighlight,
          'Digital DEE highlight input',
        ),
        enhancementDeeHighlightValue: optionalElement(
          elements.enhancementDeeHighlightValue,
          'Digital DEE highlight value',
        ),
        enhancementDeeThreshold: optionalElement(
          elements.enhancementDeeThreshold,
          'Digital DEE threshold input',
        ),
        enhancementDeeThresholdValue: optionalElement(
          elements.enhancementDeeThresholdValue,
          'Digital DEE threshold value',
        ),
        resetAll: optionalElement(elements.resetAll, 'reset all button'),
        histogramReadout: elements.histogramReadout || null,
      };
      if (!options.state || typeof options.state !== 'object') {
        throw new TypeError('EditColorFeature needs edit state.');
      }
      this.state = options.state;
      const components = options.components || {};
      this._CurveEditor = component(components.CurveEditor, 'CurveEditor');
      this._HistogramView = component(components.HistogramView, 'HistogramView');
      this._RangeControl = component(components.RangeControl, 'RangeControl');
      this._ScrubNumber = component(components.ScrubNumber, 'ScrubNumber');
      const curves = options.curves || {};
      this._evaluate = requireFunction(curves.evaluate, 'curves.evaluate');
      this._curvesEqual = requireFunction(curves.equal, 'curves.equal');
      this._identity = requireFunction(curves.identity, 'curves.identity');
      this._hueIdentity = requireFunction(curves.hueIdentity, 'curves.hueIdentity');
      this._hueShift = optionalFunction(
        curves.hueShift,
        'curves.hueShift',
        (points, value) => this._evaluate(points, value) - 0.5,
      );
      // Nikon Scan's Curves gamma. The app passes the output-edit pixel math;
      // without it the curve shows no gamma and the triangle stays at the
      // middle of the black and white points.
      this._toneValue = optionalFunction(
        curves.toneValue,
        'curves.toneValue',
        (points, _gamma, x) => this._evaluate(points, x),
      );
      this._toneMidpoint = optionalFunction(
        curves.toneMidpoint,
        'curves.toneMidpoint',
        points => (points[0][0] + points[points.length - 1][0]) / 2,
      );
      this._toneGamma = optionalFunction(curves.toneGamma, 'curves.toneGamma', () => 1);
      // Nikon Scan draws a curve point on the curve that the gamma shapes,
      // and a drag stores the value under the gamma (edit-pixels.js
      // tonePointShown and tonePointStored). Without them a point is drawn
      // at its stored value.
      this._tonePointShown = optionalFunction(
        curves.tonePointShown,
        'curves.tonePointShown',
        (points, _gamma, index) => points[index][1],
      );
      this._tonePointStored = optionalFunction(
        curves.tonePointStored,
        'curves.tonePointStored',
        (_points, _gamma, _index, _x, y) => y,
      );
      this._hueColor = optionalFunction(
        curves.hueColor,
        'curves.hueColor',
        () => [128, 128, 128],
      );
      this._hueRange = 1;
      const pixels = options.pixels || {};
      this._analyzePixels = requireFunction(pixels.analyze, 'pixels.analyze');
      this._drawWheelPixels = optionalFunction(
        pixels.drawWheel,
        'pixels.drawWheel',
        drawGradingWheelPixels,
      );
      this._readCropPixels = requireFunction(options.readCropPixels, 'readCropPixels');
      const callbacks = options.callbacks || {};
      this._previewCallback = optionalFunction(callbacks.preview, 'callbacks.preview');
      this._commitCallback = optionalFunction(callbacks.commit, 'callbacks.commit');
      this._errorCallback = optionalFunction(callbacks.error, 'callbacks.error');
      // Called after sync() so a control outside this feature can follow the
      // state, such as the HSL color swatches.
      this._syncedCallback = optionalFunction(callbacks.synced, 'callbacks.synced');
      this._autoToneCallback = optionalFunction(
        callbacks.autoTone,
        'callbacks.autoTone',
        which => this.autoToneEndpoint(which),
      );
      this._toneProbeCallback = optionalFunction(
        callbacks.drawToneProbe,
        'callbacks.drawToneProbe',
        drawTonePixelProbe,
      );
      const lifecycle = options.lifecycle;
      if (lifecycle !== undefined && (
        !lifecycle || typeof lifecycle !== 'object' || Array.isArray(lifecycle)
      )) {
        throw new TypeError('EditColorFeature lifecycle must be an object.');
      }
      this._ownsLifecycle = lifecycle !== undefined;
      const lifecycleServices = lifecycle || {};
      this._lifecycle = Object.freeze({
        commitBatch: optionalFunction(
          lifecycleServices.commitBatch,
          'lifecycle.commitBatch',
        ),
        scheduleState: optionalFunction(
          lifecycleServices.scheduleState,
          'lifecycle.scheduleState',
        ),
        queueLive: optionalFunction(lifecycleServices.queueLive, 'lifecycle.queueLive'),
        loadSettledPreview: optionalFunction(
          lifecycleServices.loadSettledPreview,
          'lifecycle.loadSettledPreview',
        ),
        queueHistograms: optionalFunction(
          lifecycleServices.queueHistograms,
          'lifecycle.queueHistograms',
        ),
        markNikonRebuild: optionalFunction(
          lifecycleServices.markNikonRebuild,
          'lifecycle.markNikonRebuild',
        ),
        reload: optionalFunction(lifecycleServices.reload, 'lifecycle.reload'),
      });
      const inversion = options.inversion || {};
      // Nikon's own red and blue balance for the open image, in the editor scale.
      this._requestNikonBalance = optionalFunction(
        inversion.requestNikonBalance,
        'inversion.requestNikonBalance',
        async () => ({red: 0, blue: 0}),
      );
      // Switches the server's banding correction for the open image.
      this._setBanding = optionalFunction(
        inversion.setBanding,
        'inversion.setBanding',
        async () => false,
      );
      const exact = options.exact || {};
      this._exactAvailable = optionalFunction(exact.available, 'exact.available', () => true);
      // Text that marks a pipeline not yet compared with Nikon Scan (2026-11-13)
      this._exactNote = optionalFunction(exact.note, 'exact.note', () => '');
      this._exactChanges = optionalFunction(
        exact.changes,
        'exact.changes',
        () => exactDeviations(this.state, {ls5000Black: this._ls5000BlackAvailable}),
      );

      this._histogramMode = 'source';
      this._sourceHistograms = emptyRgbHistograms();
      this._liveHistograms = emptyRgbHistograms();
      this._lchHistograms = emptyLchHistograms();
      this._clipping = emptyClipping();
      this._histogramGeneration = 0;
      this._toneProbe = null;
      this._curveEditors = [];
      this._rangeControls = [];
      this._scrubNumbers = [];
      this._listeners = [];
      this._wheelInteractions = new Map();
      this._bound = false;
      this._disposed = false;
      this._infraredAvailable = false;
      this._bandingAvailable = true;
      this._ls5000BlackAvailable = false;

      this._histogramScale = 'log';
      this._overviewView = new this._HistogramView({
        mode: 'combined-rgb-canvas',
        target: this._elements.overviewCanvas,
      });
      this._toneHistogramView = new this._HistogramView({
        mode: 'curve-svg',
        target: this._elements.tone.histogram,
      });
      this._lchHistogramView = new this._HistogramView({
        mode: 'lch-svg',
        target: this._elements.lch.histogram,
      });
    }

    _curveElements(value, name) {
      const source = value || {};
      return {
        plot: requireElement(source.plot, `${name} curve plot`),
        line: requireElement(source.line, `${name} curve line`),
        handles: requireElement(source.handles, `${name} curve handles`),
        histogram: requireElement(source.histogram, `${name} histogram`),
        channel: requireElement(source.channel, `${name} channel`),
        axisHandles: source.axisHandles || null,
        midpoint: source.midpoint || null,
        pixelProbe: source.pixelProbe || null,
        reset: source.reset || null,
        resetAll: source.resetAll || null,
        grid: source.grid || null,
        hueBackground: source.hueBackground || null,
        hueParts: source.hueParts || null,
        hueReadout: source.hueReadout || null,
        hueInput: source.hueInput || null,
        hueOutput: source.hueOutput || null,
        autoBlack: source.autoBlack || null,
        autoWhite: source.autoWhite || null,
        autoBoth: source.autoBoth || null,
      };
    }

    get histogramMode() {
      return this._histogramMode;
    }

    get histograms() {
      return {
        source: this._sourceHistograms,
        live: this._liveHistograms,
        lch: this._lchHistograms,
        clipping: this._clipping,
      };
    }

    get interactionActive() {
      return this._rangeControls.some(control => control.active)
        || this._curveEditors.some(editor => Boolean(editor.drag))
        || this._wheelInteractions.size > 0;
    }

    get toneEditor() {
      return this._curveEditors[0] || null;
    }

    get lchEditor() {
      return this._curveEditors[1] || null;
    }

    /** The LCH channel shown: a pressed channel button, or a select's value. */
    get lchChannel() {
      const control = this._elements.lch.channel;
      const pressed = control.querySelector?.('[data-channel][aria-checked="true"]');
      const value = pressed ? pressed.dataset.channel : control.value;
      return LCH_CHANNELS.includes(value) ? value : 'lightness';
    }

    setLchChannel(value) {
      if (!LCH_CHANNELS.includes(value)) {
        throw new RangeError('EditColorFeature LCH channel must be lightness, chroma, or hue.');
      }
      const control = this._elements.lch.channel;
      const buttons = control.querySelectorAll?.('[data-channel]') || [];
      for (const button of buttons) {
        const selected = button.dataset.channel === value;
        button.setAttribute('aria-checked', String(selected));
        button.classList.toggle('active', selected);
      }
      if (!buttons.length) control.value = value;
      this.drawLchCurve();
      return value;
    }

    autoToneEndpoint(which) {
      return autoToneEndpoints(this.state, this._readCropPixels(), which);
    }

    _listen(element, name, callback, options) {
      element.addEventListener(name, callback, options);
      this._listeners.push([element, name, callback, options]);
    }

    bind() {
      if (this._disposed || this._bound) return this;
      this._bound = true;
      const tone = this._elements.tone;
      const lch = this._elements.lch;
      this._curveEditors.push(new this._CurveEditor({
        mode: 'rgb-tone',
        plot: tone.plot,
        selection: () => {
          const key = tone.channel.value;
          return {key, points: this.state.output.curves[key]};
        },
        draw: () => this.drawToneCurve(),
        preview: () => this._preview('curve'),
        commit: detail => this._curveCommit('curve', detail),
        special: (event, selection) => this._toneMidpointDrag(event, selection),
        // Nikon Scan keeps the black and white input points two graph
        // pixels apart (NikonScan4.ds 0x10111a54 and 0x10111ef2).
        endGap: 2 * TONE_PIXEL,
        shownY: (selection, points, index) => this._tonePointShown(
          points, this.toneGamma(selection.key), index,
        ),
        storedY: (selection, points, index, x, y) => this._tonePointStored(
          points, this.toneGamma(selection.key), index, x, y,
        ),
      }));
      this._lchEditor = new this._CurveEditor({
        mode: 'lch',
        plot: lch.plot,
        selection: () => {
          const key = this.lchChannel;
          return {key, points: this.state.output.lch[key]};
        },
        draw: () => this.drawLchCurve(),
        preview: () => this._preview('lch'),
        commit: detail => this._curveCommit('lch', detail),
        monotone: selection => selection.key !== 'hue',
        ring: selection => selection.key === 'hue',
        hueRange: () => this._hueRange,
      });
      this._curveEditors.push(this._lchEditor);
      this._bindHueControls();
      this._listen(tone.channel, 'change', () => this.drawToneCurve());
      this._listen(lch.channel, 'change', () => this.drawLchCurve());
      // Lightness | Chroma | Hue are all visible at once (user direction, 2026-10-09).
      this._listen(lch.channel, 'click', event => {
        const button = event.target.closest?.('[data-channel]');
        if (button && lch.channel.contains(button)) this.setLchChannel(button.dataset.channel);
      });
      this._listen(this._elements.histogramModeToggle, 'click', () => {
        this.setHistogramMode(this._histogramMode === 'live' ? 'source' : 'live');
      });
      this._bindCurveActions();
      this._bindSliders();
      this._bindGrading();
      this._bindOutputControls();
      this._bindEnhancementControls();
      this._bindInversionBalance();
      this._bindLs5000Black();
      this.sync();
      return this;
    }

    _ls5000Black() {
      if (!this.state.ls5000_black || typeof this.state.ls5000_black !== 'object') {
        this.state.ls5000_black = {clip: false, channel_mix: false};
      }
      return this.state.ls5000_black;
    }

    // The LS-5000 black setting changes Nikon's tables, so it rebuilds them
    // as the inversion balance does.
    _bindLs5000Black() {
      const {ls5000BlackClip, ls5000ChannelMix} = this._elements;
      for (const [input, key] of [[ls5000BlackClip, 'clip'], [ls5000ChannelMix, 'channel_mix']]) {
        if (!input) continue;
        this._listen(input, 'change', () => {
          if (input.disabled) return;
          this._ls5000Black()[key] = input.checked;
          this._syncLs5000Black();
          this._commitInversion('ls5000-black');
        });
      }
    }

    _syncLs5000Black() {
      const {ls5000BlackSection, ls5000BlackClip, ls5000ChannelMix, ls5000ChannelMixControl} = this._elements;
      const value = this._ls5000Black();
      const clip = value.clip === true;
      if (ls5000BlackSection) {
        ls5000BlackSection.classList.toggle('hidden', !this._ls5000BlackAvailable);
      }
      if (ls5000BlackClip) ls5000BlackClip.checked = clip;
      if (ls5000ChannelMix) {
        ls5000ChannelMix.checked = value.channel_mix === true;
        ls5000ChannelMix.disabled = !clip;
      }
      const why = 'Turn on the LS-8000 black point fix to use the channel mix.';
      for (const element of [ls5000ChannelMix, ls5000ChannelMixControl]) {
        if (!element) continue;
        if (clip) element.removeAttribute('title');
        else element.title = why;
      }
    }

    /**
     * Show the LS-5000 black setting only for an LS-8000 scan (user request,
     * 2026-11-10). It has no effect on other scanners.
     */
    setLs5000BlackAvailability(available) {
      this._ls5000BlackAvailable = Boolean(available);
      this._syncLs5000Black();
      this.syncExactStatus();
      return this._ls5000BlackAvailable;
    }

    /** The setting for a render request: null when it is off or does not apply. */
    ls5000BlackPayload() {
      const value = this._ls5000Black();
      if (!this._ls5000BlackAvailable || value.clip !== true) return null;
      return {clip: true, channel_mix: value.channel_mix === true};
    }

    _inversionBalance() {
      if (!this.state.inversion_balance || typeof this.state.inversion_balance !== 'object') {
        this.state.inversion_balance = {nikon: true};
      }
      return this.state.inversion_balance;
    }

    // The balance changes Nikon's tables, so it rebuilds them as highlight
    // recovery does.
    _commitInversion(kind) {
      const detail = {kind, state: this.state};
      if (!this._ownsLifecycle) {
        this.syncExactStatus();
        this._commitCallback(detail);
        return;
      }
      this._lifecycle.commitBatch(detail);
      this._lifecycle.scheduleState(detail);
      this.syncExactStatus();
      this._lifecycle.markNikonRebuild(detail);
      this._lifecycle.loadSettledPreview(detail);
    }

    _bindInversionBalance() {
      const elements = this._elements;
      for (const [input, output, name] of [
        [elements.inversionBalanceRed, elements.inversionBalanceRedValue, 'red'],
        [elements.inversionBalanceBlue, elements.inversionBalanceBlueValue, 'blue'],
      ]) {
        if (!input) continue;
        const control = new this._RangeControl({
          input,
          output: requireElement(output, `inversion ${name} value`),
          read: () => Number(this._inversionBalance()[name]) || 0,
          write: value => { this._inversionBalance()[name] = value; },
          preview: noAction,
          commit: () => this._commitInversion('inversion-balance'),
          format: value => Number(value).toFixed(3),
          reset: 0,
        });
        this._rangeControls.push(control);
      }
      const toggle = elements.nikonColorBalance;
      if (!toggle) return;
      this._listen(toggle, 'change', async () => {
        const balance = this._inversionBalance();
        if (toggle.checked) {
          balance.nikon = true;
          this._syncInversionBalance();
          this._commitInversion('inversion-balance');
          return;
        }
        if (!Number.isFinite(balance.red) || !Number.isFinite(balance.blue)) {
          // Start from Nikon's balance for this image, so turning it off
          // changes nothing until a slider moves.
          let start = {red: 0, blue: 0};
          try {
            start = await this._requestNikonBalance();
          } catch (_error) {
            // Without Nikon's values the sliders start at no balance.
          }
          // The user opened another image while the request ran.
          if (this._disposed || this.state.inversion_balance !== balance) return;
          // Nikon's own value can be past the sliders' end (frame 005 of
          // the Berlin 500T roll, 2026-11-07); start at the end instead.
          balance.red = clampBalance(start?.red);
          balance.blue = clampBalance(start?.blue);
        }
        balance.nikon = false;
        this._syncInversionBalance();
        for (const control of this._rangeControls) control.sync();
        this._commitInversion('inversion-balance');
      });
    }

    _syncInversionBalance() {
      const elements = this._elements;
      const nikon = this._inversionBalance().nikon !== false;
      if (elements.nikonColorBalance) elements.nikonColorBalance.checked = nikon;
      if (elements.inversionBalanceControls) {
        elements.inversionBalanceControls.classList.toggle('hidden', nikon);
      }
    }

    _bindOutputControls() {
      const {cms, highlightRecovery, bandingCorrection, resetAll} = this._elements;
      // Banding correction runs on the server's copy of the scan pixels, so the
      // server reopens the image before the new render (2026-11-03).
      if (bandingCorrection) this._listen(bandingCorrection, 'change', async () => {
        const enabled = bandingCorrection.checked;
        this.state.banding_correction = enabled;
        const detail = {kind: 'banding-correction', state: this.state};
        if (!this._ownsLifecycle) {
          this._commitCallback(detail);
          return;
        }
        this._lifecycle.commitBatch(detail);
        this._lifecycle.scheduleState(detail);
        bandingCorrection.disabled = true;
        try {
          await this._setBanding(enabled);
        } finally {
          bandingCorrection.disabled = !this._bandingAvailable;
        }
        if (this._disposed || this.state.banding_correction !== enabled) return;
        this._lifecycle.markNikonRebuild(detail);
        this._lifecycle.loadSettledPreview(detail);
      });
      if (cms) this._listen(cms, 'change', () => {
        if (cms.disabled) return;
        this.state.cms = cms.checked;
        const detail = {kind: 'cms', state: this.state};
        if (this._ownsLifecycle) {
          this._lifecycle.commitBatch(detail);
          this._lifecycle.scheduleState(detail);
          this._lifecycle.loadSettledPreview(detail);
        } else this._commitCallback(detail);
      });
      if (highlightRecovery) this._listen(highlightRecovery, 'change', () => {
        this.state.highlight_recovery = highlightRecovery.checked;
        this._syncHighlightRecoveryControls();
        const detail = {kind: 'highlight-recovery', state: this.state};
        if (this._ownsLifecycle) {
          this._lifecycle.commitBatch(detail);
          this._lifecycle.scheduleState(detail);
          this.syncExactStatus();
          this._lifecycle.markNikonRebuild(detail);
          this._lifecycle.loadSettledPreview(detail);
        } else this._commitCallback(detail);
      });
      const {highlightRecoveryKnee, highlightRecoveryKneeValue} = this._elements;
      if (highlightRecoveryKnee) {
        const readKnee = () => {
          const raw = Number(this.state.highlight_recovery_knee);
          return Number.isFinite(raw) ? Math.max(0.50, Math.min(0.95, raw)) : 0.90;
        };
        const commitKnee = () => {
          const detail = {kind: 'highlight-recovery-knee', state: this.state};
          if (this._ownsLifecycle) {
            this._lifecycle.commitBatch(detail);
            this._lifecycle.scheduleState(detail);
            this._lifecycle.queueLive(detail);
          } else this._commitCallback(detail);
        };
        const control = new this._RangeControl({
          input: highlightRecoveryKnee,
          output: requireElement(highlightRecoveryKneeValue, 'highlight recovery knee value'),
          read: readKnee,
          write: value => {
            this.state.highlight_recovery_knee = Math.max(0.50, Math.min(0.95, Number(value) || 0.90));
          },
          preview: () => {
            if (this._ownsLifecycle) this._lifecycle.queueLive({kind: 'highlight-recovery-knee', state: this.state});
          },
          commit: commitKnee,
          format: value => Number(value).toFixed(2),
          reset: 0.90,
        });
        this._rangeControls.push(control);
      }
      if (resetAll) this._listen(resetAll, 'click', () => {
        for (const channel of RGB_CHANNELS) this.state.curves[channel] = this._identity();
        this.state.matrix = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
        this.state.shadow_rolloff = false;
        this.state.enhancement = {
          gem: 0,
          roc: 0,
          dee: {enabled: false, shadow: 0, highlight: 0, threshold: 0},
        };
        this.state.infrared_dust = 'off';
        this.state.optical_dust_detect = false;
        this.state.optical_dust_model = 'ml';
        this.state.dust_strokes = [];
        this._syncHealTools();
        this.state.inversion_balance = {nikon: true};
        this._syncEnhancementControls();
        this._syncInversionBalance();
        this._lifecycle.reload({kind: 'reset-all', state: this.state});
      });
    }

    _enhancementState() {
      if (!this.state.enhancement || typeof this.state.enhancement !== 'object') {
        this.state.enhancement = {};
      }
      const enhancement = this.state.enhancement;
      if (!enhancement.dee || typeof enhancement.dee !== 'object') enhancement.dee = {};
      return enhancement;
    }

    _bindEnhancementRange(input, output, read, write, kind) {
      if (!input) return;
      const control = new this._RangeControl({
        input,
        output: requireElement(output, `${kind} value`),
        read,
        write: value => write(Math.round(value)),
        preview: noAction,
        commit: () => this._commit(kind),
        reset: 0,
      });
      this._rangeControls.push(control);
    }

    _bindEnhancementControls() {
      const elements = this._elements;
      this._bindEnhancementRange(
        elements.enhancementRoc,
        elements.enhancementRocValue,
        () => Number(this._enhancementState().roc) || 0,
        value => { this._enhancementState().roc = value; },
        'digital-roc',
      );
      this._bindEnhancementRange(
        elements.enhancementGem,
        elements.enhancementGemValue,
        () => Number(this._enhancementState().gem) || 0,
        value => { this._enhancementState().gem = value; },
        'digital-gem',
      );
      for (const [input, output, key] of [
        [elements.enhancementDeeShadow, elements.enhancementDeeShadowValue, 'shadow'],
        [elements.enhancementDeeHighlight, elements.enhancementDeeHighlightValue, 'highlight'],
        [elements.enhancementDeeThreshold, elements.enhancementDeeThresholdValue, 'threshold'],
      ]) {
        this._bindEnhancementRange(
          input,
          output,
          () => Number(this._enhancementState().dee[key]) || 0,
          value => { this._enhancementState().dee[key] = value; },
          'digital-dee',
        );
      }
      if (elements.enhancementDeeEnabled) {
        this._listen(elements.enhancementDeeEnabled, 'change', () => {
          this._enhancementState().dee.enabled = elements.enhancementDeeEnabled.checked;
          this._syncEnhancementControls();
          this._commit('digital-dee');
        });
      }
      if (elements.infraredDust) {
        this._listen(elements.infraredDust, 'change', () => {
          const value = elements.infraredDust.value;
          if ((value === 'normal' || value === 'fine') && !this._infraredAvailable) {
            elements.infraredDust.value = this.state.optical_dust_detect
              ? 'optical'
              : String(this.state.infrared_dust || 'off');
            return;
          }
          if (value === 'optical') {
            this.state.infrared_dust = 'off';
            this.state.optical_dust_detect = true;
            this.state.optical_dust_model = 'ml';
          } else {
            this.state.infrared_dust = value;
            this.state.optical_dust_detect = false;
          }
          this._syncHealTools();
          this._commit('infrared-dust');
        });
      }
    }

    _syncEnhancementControls() {
      const elements = this._elements;
      const enhancement = this._enhancementState();
      enhancement.gem = Number(enhancement.gem) || 0;
      enhancement.roc = Number(enhancement.roc) || 0;
      enhancement.dee.enabled = Boolean(enhancement.dee.enabled);
      for (const [input, output, value] of [
        [elements.enhancementRoc, elements.enhancementRocValue, enhancement.roc],
        [elements.enhancementGem, elements.enhancementGemValue, enhancement.gem],
        [elements.enhancementDeeShadow, elements.enhancementDeeShadowValue, Number(enhancement.dee.shadow) || 0],
        [elements.enhancementDeeHighlight, elements.enhancementDeeHighlightValue, Number(enhancement.dee.highlight) || 0],
        [elements.enhancementDeeThreshold, elements.enhancementDeeThresholdValue, Number(enhancement.dee.threshold) || 0],
      ]) {
        if (input) input.value = String(value);
        if (output) output.value = String(value);
      }
      if (elements.enhancementDeeEnabled) {
        elements.enhancementDeeEnabled.checked = enhancement.dee.enabled;
      }
      if (elements.enhancementDeeControls) {
        elements.enhancementDeeControls.classList.toggle(
          'disabled-controls',
          !enhancement.dee.enabled,
        );
      }
      for (const input of [
        elements.enhancementDeeShadow,
        elements.enhancementDeeHighlight,
        elements.enhancementDeeThreshold,
      ]) {
        if (!input) continue;
        const control = this._rangeControls.find(item => item.input === input);
        if (control) control.setDisabled(!enhancement.dee.enabled);
        else input.disabled = !enhancement.dee.enabled;
      }
      if (elements.infraredDust) {
        if (this.state.optical_dust_detect === true) {
          this.state.infrared_dust = 'off';
          this.state.optical_dust_model = 'ml';
          elements.infraredDust.value = 'optical';
        } else {
          let value = String(this.state.infrared_dust || 'off');
          if (value === 'optical') {
            value = 'off';
            this.state.infrared_dust = 'off';
          }
          elements.infraredDust.value = (value === 'normal' || value === 'fine') && !this._infraredAvailable ? 'off' : value;
          if (elements.infraredDust.value !== this.state.infrared_dust) this.state.infrared_dust = elements.infraredDust.value;
        }
      }
      this._syncHealTools();
    }

    _syncHealTools() {
      document.dispatchEvent(new CustomEvent('nkcolor:heal-sync'));
    }

    /** Whether the open scan has an infrared layer for edit-time dust removal. */
    get infraredAvailable() {
      return this._infraredAvailable;
    }

    setInfraredAvailability(available) {
      this._infraredAvailable = Boolean(available);
      const {infraredDust, infraredDustControl, infraredDustHelp} = this._elements;
      if (infraredDust) {
        infraredDust.disabled = false;
        for (const option of infraredDust.options || []) {
          if (option.value === 'normal' || option.value === 'fine') option.disabled = !this._infraredAvailable;
        }
      }
      if (infraredDustControl) {
        infraredDustControl.classList.remove('unavailable');
        infraredDustControl.removeAttribute('aria-disabled');
        infraredDustControl.title = this._infraredAvailable
          ? 'IR Normal and IR Fine use the infrared layer. Optical (ML) detects dust without infrared.'
          : 'No infrared layer on this scan. IR Normal and IR Fine are unavailable; Optical (ML) works without infrared.';
        if (infraredDust) infraredDust.title = infraredDustControl.title;
      }
      if (infraredDustHelp) {
        infraredDustHelp.textContent = this._infraredAvailable
          ? 'IR Normal and IR Fine use the packed TIFF infrared channel. Optical (ML) detects dust without infrared.'
          : 'No infrared layer on this scan. Optical (ML) works without infrared.';
      }
      this._syncEnhancementControls();
      return this._infraredAvailable;
    }

    /**
     * Disable the banding switch on a scan known to be Super Fine (user
     * direction, 2026-11-06: only when the scan command says so; unknown
     * scans keep the switch).
     */
    setBandingAvailability(available) {
      this._bandingAvailable = Boolean(available);
      const {bandingCorrection, bandingCorrectionControl} = this._elements;
      const why = 'Not available: this scan was made in Super Fine mode, which reads one CCD row, so it has no multi-line banding to correct.';
      for (const element of [bandingCorrection, bandingCorrectionControl]) {
        if (!element) continue;
        if (this._bandingAvailable) element.removeAttribute('title');
        else element.title = why;
      }
      if (bandingCorrection) bandingCorrection.disabled = !this._bandingAvailable;
      if (bandingCorrectionControl) {
        bandingCorrectionControl.classList.toggle('unavailable', !this._bandingAvailable);
        bandingCorrectionControl.setAttribute('aria-disabled', String(!this._bandingAvailable));
      }
      return this._bandingAvailable;
    }

    _bindCurveActions() {
      const tone = this._elements.tone;
      const lch = this._elements.lch;
      if (tone.reset) this._listen(tone.reset, 'click', () => {
        this.state.output.curves[tone.channel.value] = this._identity();
        if (this.toneGamma(tone.channel.value) !== 1) this._setToneGamma(tone.channel.value, 1);
        this.drawToneCurve();
        this._preview('curve-reset');
        this._commit('curve-reset');
      });
      if (tone.resetAll) this._listen(tone.resetAll, 'click', () => {
        for (const channel of TONE_CHANNELS) {
          this.state.output.curves[channel] = this._identity();
          if (this.toneGamma(channel) !== 1) this._setToneGamma(channel, 1);
        }
        this.drawToneCurve();
        this._preview('curve-reset-all');
        this._commit('curve-reset-all');
      });
      if (lch.reset) this._listen(lch.reset, 'click', () => {
        const channel = this.lchChannel;
        this.state.output.lch[channel] = channel === 'hue'
          ? this._hueIdentity()
          : this._identity();
        if (channel === 'hue') this.state.output.lch.hue_offset = 0;
        this.drawLchCurve();
        this._preview('lch-reset');
        this._commit('lch-reset');
      });
      if (lch.resetAll) this._listen(lch.resetAll, 'click', () => {
        for (const channel of LCH_CHANNELS) {
          this.state.output.lch[channel] = channel === 'hue'
            ? this._hueIdentity()
            : this._identity();
        }
        this.state.output.lch.hue_offset = 0;
        this.drawLchCurve();
        this._preview('lch-reset-all');
        this._commit('lch-reset-all');
      });
      for (const [element, which] of [
        [tone.autoBlack, 'black'],
        [tone.autoWhite, 'white'],
        [tone.autoBoth, 'both'],
      ]) {
        if (!element) continue;
        this._listen(element, 'click', () => {
          if (this._autoToneCallback(which, this.state) === false) return;
          this.drawToneCurve();
          this._preview('auto-tone');
          this._commit('auto-tone', {which});
        });
      }
    }

    /** The Curves gamma of one tone channel. 1 leaves the curve unchanged. */
    toneGamma(channel) {
      const gamma = this.state.output.curve_gamma?.[channel];
      return typeof gamma === 'number' && Number.isFinite(gamma) ? gamma : 1;
    }

    _setToneGamma(channel, gamma) {
      const output = this.state.output;
      if (!output.curve_gamma || typeof output.curve_gamma !== 'object') {
        output.curve_gamma = {master: 1, red: 1, green: 1, blue: 1};
      }
      output.curve_gamma[channel] = gamma;
    }

    // Nikon Scan's grey triangle (NikonScan4.ds 0x10110bd0): a drag sets the
    // channel gamma from the triangle's place between the black and white
    // points. It changes the curve shape and adds no point.
    _toneMidpointDrag(event, selection) {
      if (event.target.dataset.curveMidpoint === undefined) return null;
      const channel = selection.key;
      const before = this.toneGamma(channel);
      return {
        handle: {
          move: pointer => {
            const gamma = this._toneGamma(selection.points, pointer[0]);
            if (gamma === this.toneGamma(channel)) return false;
            this._setToneGamma(channel, gamma);
            return true;
          },
          finish: () => {
            const after = this.toneGamma(channel);
            if (after !== before) this._commit('curve-gamma', {channel, before, after});
          },
        },
      };
    }

    _bindSliders() {
      for (const slider of this._elements.sliders) {
        const read = requireFunction(slider.read, 'slider.read');
        const write = requireFunction(slider.write, 'slider.write');
        const control = new this._RangeControl({
          input: requireElement(slider.input, 'slider input'),
          output: requireElement(slider.output, 'slider output'),
          read,
          write,
          preview: () => this._preview('slider'),
          commit: () => this._commit('slider'),
          format: slider.format,
          reset: slider.reset ?? 0,
        });
        this._rangeControls.push(control);
      }
    }

    _bindGrading() {
      for (const canvas of this._elements.gradingWheels) {
        requireElement(canvas, 'grading wheel');
        const handlers = {
          pointerdown: event => this._beginGrade(canvas, event),
          pointermove: event => this._moveGrade(canvas, event),
          pointerup: event => this._finishGrade(canvas, event),
          pointercancel: event => this._finishGrade(canvas, event),
          lostpointercapture: event => this._finishGrade(canvas, event),
          dblclick: () => this._resetGrade(canvas),
        };
        for (const [name, handler] of Object.entries(handlers)) {
          this._listen(canvas, name, handler);
        }
      }
      // A closed section has no width. Draw again when a wheel gets a size.
      if (typeof root.ResizeObserver === 'function' && this._elements.gradingWheels.length) {
        this._wheelResize = new root.ResizeObserver(entries => {
          for (const entry of entries) this._drawGrade(entry.target);
        });
        for (const canvas of this._elements.gradingWheels) this._wheelResize.observe(canvas);
      }
      for (const input of this._elements.gradeNumbers) {
        requireElement(input, 'grading number');
        const apply = value => this._setGradeNumber(input, value);
        this._listen(input, 'input', () => apply(Number(input.value) || 0));
        this._listen(input, 'change', () => this._commit('grading-number'));
        this._scrubNumbers.push(new this._ScrubNumber(input, {
          get: () => Number(input.value) || 0,
          valueAt: (start, delta) => start + delta * (
            input.dataset.gradeValue === 'hue' ? 1 : 0.5
          ),
          set: apply,
          finish: moved => {
            if (moved) this._commit('grading-number');
          },
        }));
      }
    }

    _bindHueControls() {
      const lch = this._elements.lch;
      if (!lch.hueParts) return;
      // Nikon shows points only while the graph has keyboard focus.
      this._listen(lch.plot, 'pointerdown', () => {
        if (this.lchChannel === 'hue') lch.plot.focus?.({preventScroll: true});
      });
      this._listen(lch.hueParts, 'pointerdown', event => this._huePartDown(event));
      this._listen(lch.hueParts, 'pointermove', event => this._huePartMove(event));
      this._listen(lch.hueParts, 'pointerup', event => this._huePartUp(event, true));
      this._listen(lch.hueParts, 'pointercancel', event => this._huePartUp(event, false));
    }

    _selectedHuePoint() {
      const index = this._lchEditor?.activeIndex;
      const points = this.state.output.lch.hue;
      return Number.isInteger(index) && index >= 0 && index < points.length ? points[index] : null;
    }

    _hueOffset() {
      return Number(this.state.output.lch.hue_offset) || 0;
    }

    _hueSnapshot() {
      return JSON.stringify([this.state.output.lch.hue, this._hueOffset()]);
    }

    // Offset strip, width strip and range button (NikonScan4.ds 0x1010ad20).
    // The strips grab only within 11 px of their marker.
    _huePartDown(event) {
      const part = event.target.closest?.('[data-hue-part]')?.dataset.huePart;
      if (!part || event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      const lch = this._elements.lch;
      lch.plot.focus?.({preventScroll: true});
      const [x, y] = this._lchEditor.position(event, false);
      const reach = 11 * HUE_SCALE / 260;
      if (part === 'offset' && Math.abs(y - this._hueY(this._hueOffset())) > reach) return;
      const point = this._selectedHuePoint();
      if (part === 'width' && (!point || Math.abs(x - point[2]) > reach)) return;
      this._hueDrag = {part, pointerId: event.pointerId, before: this._hueSnapshot(), pressed: part === 'range'};
      try { lch.hueParts.setPointerCapture(event.pointerId); } catch {}
      this.drawLchCurve();
    }

    _huePartMove(event) {
      const drag = this._hueDrag;
      if (!drag || event.pointerId !== drag.pointerId) return;
      event.preventDefault();
      const [x, y] = this._lchEditor.position(event, false);
      if (drag.part === 'offset') {
        this.state.output.lch.hue_offset = this._hueRange * (2 * clamp01(y) - 1) / 3;
        this._preview('lch');
      } else if (drag.part === 'width') {
        const point = this._selectedHuePoint();
        if (point) point[2] = Math.min(clamp01(x), 0.5);
        this._preview('lch');
      } else {
        const box = HUE_RANGE_BOX, ux = 30 + 260 * x, uy = 30 + 260 * (1 - y);
        drag.pressed = ux >= box.x && ux <= box.x + box.width && uy >= box.y && uy <= box.y + box.height;
      }
      this.drawLchCurve();
    }

    _huePartUp(event, completed) {
      const drag = this._hueDrag;
      if (!drag || event.pointerId !== drag.pointerId) return;
      this._hueDrag = null;
      try { this._elements.lch.hueParts.releasePointerCapture(event.pointerId); } catch {}
      if (drag.part === 'range') {
        if (completed && drag.pressed) this._hueRange = this._hueRange % 3 + 1;
      } else if (this._hueSnapshot() !== drag.before) {
        this._commit('lch', {selection: {key: 'hue', points: this.state.output.lch.hue}});
      }
      this.drawLchCurve();
    }

    _curveCommit(kind, detail) {
      if (detail.selection?.key === 'hue'
        ? JSON.stringify(detail.before) === JSON.stringify(detail.points)
        : this._curvesEqual(detail.before, detail.points)) return false;
      this._commit(kind, detail);
      return true;
    }

    _preview(kind) {
      const detail = {kind, state: this.state};
      if (!this._ownsLifecycle) {
        this._previewCallback(detail);
        return;
      }
      this.syncExactStatus();
      this._lifecycle.queueLive(detail);
    }

    _commit(kind, detail = {}) {
      const event = {kind, state: this.state, ...detail};
      if (!this._ownsLifecycle) {
        this.syncExactStatus();
        this._commitCallback(event);
        return;
      }
      this._lifecycle.commitBatch(event);
      this._lifecycle.scheduleState(event);
      this.syncExactStatus();
      this._lifecycle.loadSettledPreview(event);
      this._lifecycle.queueHistograms(event);
    }

    setHistogramMode(value) {
      if (value !== 'source' && value !== 'live') {
        throw new RangeError('EditColorFeature histogram mode must be source or live.');
      }
      this._histogramMode = value;
      const toggle = this._elements.histogramModeToggle;
      toggle.dataset.mode = value;
      toggle.setAttribute('aria-pressed', String(value === 'live'));
      this.drawToneCurve();
      return value;
    }

    setToneProbe(value) {
      this._toneProbe = value || null;
      this.drawToneCurve();
      if (this.lchChannel === 'hue') this.drawLchCurve();
      this._drawOverview();
    }

    /**
     * The hovered pixel on the top histogram, which is always live: dotted
     * lines at its RGB, red, green, and blue values, and the same values as
     * numbers below the plot (user direction, 2026-10-09).
     */
    _overviewProbe() {
      const pixel = this._toneProbe?.live;
      if (!pixel) return null;
      const [red, green, blue] = Array.from(pixel, Number);
      return [
        {name: 'white', label: 'RGB', value: Math.round(0.2126 * red + 0.7152 * green + 0.0722 * blue)},
        {name: 'red', label: 'R', value: red},
        {name: 'green', label: 'G', value: green},
        {name: 'blue', label: 'B', value: blue},
      ];
    }

    /** The top histogram's height scale: 'log' or 'linear'. */
    setHistogramScale(scale) {
      const next = scale === 'linear' ? 'linear' : 'log';
      if (next === this._histogramScale) return false;
      this._histogramScale = next;
      if (this._liveHistograms) this._drawOverview();
      return true;
    }

    _drawOverview() {
      const probe = this._overviewProbe();
      this._overviewView.draw({histograms: this._liveHistograms, probe, scale: this._histogramScale});
      const readout = this._elements.histogramReadout;
      if (!readout) return;
      const document = readout.ownerDocument;
      readout.replaceChildren(...(probe || []).map(item => {
        const span = document.createElement('span');
        span.className = `probe-value probe-${item.name}`;
        span.textContent = `${item.label} ${item.value}`;
        return span;
      }));
    }

    async refreshHistograms() {
      if (this._disposed) return false;
      const generation = ++this._histogramGeneration;
      const cropPixels = this._readCropPixels();
      if (!cropPixels) {
        this.clearHistograms();
        return false;
      }
      try {
        const result = await Promise.resolve(this._analyzePixels(cropPixels, this.state));
        if (this._disposed || generation !== this._histogramGeneration) return false;
        this.setHistograms(result);
        return true;
      } catch (error) {
        if (!this._disposed && generation === this._histogramGeneration) {
          this._errorCallback(error);
        }
        return false;
      }
    }

    setHistograms(result = {}) {
      this._sourceHistograms = result.sourceHistograms || emptyRgbHistograms();
      this._liveHistograms = result.liveHistograms || emptyRgbHistograms();
      this._lchHistograms = result.lchHistograms || emptyLchHistograms();
      this._clipping = result.clipping || emptyClipping();
      this._drawOverview();
      this.drawToneCurve();
      this.drawLchCurve();
      this._drawClipping();
    }

    clearHistograms() {
      this._histogramGeneration += 1;
      this._sourceHistograms = emptyRgbHistograms();
      this._liveHistograms = emptyRgbHistograms();
      this._lchHistograms = emptyLchHistograms();
      this._clipping = emptyClipping();
      this._overviewView.clear();
      this._toneHistogramView.clear();
      this._lchHistogramView.clear();
      this._drawClipping();
    }

    _curvePath(points, gamma = 1) {
      let path = '';
      for (let index = 0; index <= 180; index += 1) {
        const x = index / 180;
        const y = clamp01(gamma === 1
          ? this._evaluate(points, x)
          : this._toneValue(points, gamma, x));
        path += `${index ? 'L' : 'M'}${toneX(x)} ${toneY(y)}`;
      }
      return path;
    }

    _drawHandles(elements, points, color, shown = index => points[index][1]) {
      const visibleRadius = curveRadius(elements.plot, 3);
      const hitRadius = curveRadius(elements.plot, 9);
      const document = elements.plot.ownerDocument;
      elements.handles.replaceChildren();
      points.forEach((point, index) => {
        const y = shown(index);
        const hit = svgElement(document, 'circle', {
          cx: toneX(point[0]),
          cy: toneY(y),
          r: hitRadius,
          class: 'handle curve-handle-hit',
        });
        hit.dataset.curveIndex = index;
        const dot = svgElement(document, 'circle', {
          cx: toneX(point[0]),
          cy: toneY(y),
          r: visibleRadius,
          fill: color,
          class: 'curve-handle-dot',
        });
        elements.handles.append(hit, dot);
      });
    }

    // The shared curve tool draws the reference lines. The black and white
    // points of these curves are their first and last points. Before bind()
    // there is no curve tool, and the lines wait for the first draw after it.
    _drawReferences(editor, elements, points) {
      editor?.drawReferences({
        black: points ? points[0] : null,
        white: points ? points[points.length - 1] : null,
        before: elements.line,
      });
    }

    drawToneCurve() {
      const elements = this._elements.tone;
      const channel = elements.channel.value;
      const points = this.state.output.curves[channel];
      const color = channel === 'master' ? COLORS.white : COLORS[channel];
      const gamma = this.toneGamma(channel);
      elements.line.setAttribute('d', this._curvePath(points, gamma));
      elements.line.style.stroke = color;
      this._drawReferences(this.toneEditor, elements, points);
      this._toneHistogramView.draw({
        histograms: this._histogramMode === 'live'
          ? this._liveHistograms
          : this._sourceHistograms,
        channel,
      });
      this._drawHandles(elements, points, color, index => this._tonePointShown(points, gamma, index));
      if (elements.axisHandles) {
        const document = elements.plot.ownerDocument;
        elements.axisHandles.replaceChildren();
        for (const index of [0, points.length - 1]) {
          const point = points[index];
          const x = toneX(point[0]);
          const y = toneY(point[1]);
          const xTick = svgElement(document, 'polygon', {
            points: `${x - 4},312 ${x + 4},312 ${x},298`,
            fill: color,
            class: 'axis-handle',
          });
          const yTick = svgElement(document, 'polygon', {
            points: `8,${y - 4} 8,${y + 4} 22,${y}`,
            fill: color,
            class: 'axis-handle',
          });
          xTick.dataset.curveIndex = index;
          xTick.dataset.curveAxis = 'x';
          yTick.dataset.curveIndex = index;
          yTick.dataset.curveAxis = 'y';
          elements.axisHandles.append(xTick, yTick);
        }
      }
      if (elements.midpoint) {
        // Nikon's triangle position (NikonScan4.ds 0x1010cd40): it follows
        // the black and white points and the channel gamma.
        const x = toneX(this._toneMidpoint(points, gamma));
        const marker = svgElement(elements.plot.ownerDocument, 'polygon', {
          points: `${x - 5},312 ${x + 5},312 ${x},298`,
          class: 'midpoint-handle',
        });
        marker.dataset.curveMidpoint = '1';
        elements.midpoint.replaceChildren(marker);
      }
      this._toneProbeCallback({
        element: elements.pixelProbe,
        probe: this._toneProbe,
        mode: this._histogramMode,
        channel,
        histograms: this._histogramMode === 'live'
          ? this._liveHistograms
          : this._sourceHistograms,
        color,
      });
    }

    drawLchCurve() {
      const elements = this._elements.lch;
      const channel = this.lchChannel;
      const points = this.state.output.lch[channel];
      const hue = channel === 'hue';
      elements.plot.classList.toggle('hue-mode', hue);
      elements.hueReadout?.classList.toggle('hidden', !hue);
      if (elements.grid) elements.grid.setAttribute('d', hue ? this._hueGridPath() : TONE_GRID);
      if (hue) {
        // The hue ring has no end points, so it has no reference lines.
        this._drawReferences(this._lchEditor, elements, null);
        this._drawHueGraph(elements, points);
        return;
      }
      const color = channel === 'lightness' ? COLORS.white : '#d9a7ff';
      elements.hueParts?.replaceChildren();
      this._drawReferences(this._lchEditor, elements, points);
      elements.line.setAttribute('d', this._curvePath(points));
      elements.line.style.stroke = color;
      elements.line.style.strokeWidth = '';
      elements.line.style.shapeRendering = '';
      this._lchHistogramView.draw({channel, histograms: this._lchHistograms, color});
      this._drawHandles(elements, points, color);
    }

    // Nikon's Hue tab (docs/research/32-nikon-hue-editor.md, "Dialog layout
    // and controls"). No histogram is drawn on Hue (0x10108496).
    _drawHueGraph(elements, points) {
      const offset = this._hueOffset();
      this._lchHistogramView.clear();
      this._drawHueBackground(elements, offset);
      elements.line.setAttribute('d', this._hueCurvePath(points));
      elements.line.style.stroke = '#000';
      elements.line.style.strokeWidth = '1';
      elements.line.style.shapeRendering = 'crispEdges';
      this._drawHueHandles(elements, points);
      this._drawHueParts(elements, points, offset);
      this._drawHueReadout(elements, points, offset);
    }

    // Graph height for a value v at range R: the top edge is +R x 60 degrees.
    _hueY(value) {
      return clamp01(0.5 + 1.5 * value / this._hueRange);
    }

    // One black pixel per column, not joined (NikonScan4.ds 0x101104c0).
    _hueCurvePath(points) {
      let path = '';
      for (let column = 0; column < 260; column += 1) {
        const y = Math.round(toneY(this._hueY(this._hueShift(points, column / 260))));
        path += `M${30 + column} ${y + 0.5}h1`;
      }
      return path;
    }

    // Dotted guides: verticals every 60 degrees of input hue; horizontals where
    // v - O is a multiple of 1/3, the centre guide included
    // (NikonScan4.ds 0x10107ac0, 0x10107b2a).
    _hueGridPath() {
      const offset = this._hueOffset();
      let path = '';
      for (let k = 1; k < 6; k += 1) path += `M${toneX(k / 6)} 30V290`;
      for (let k = -6; k <= 6; k += 1) {
        const value = offset + k / 3;
        if (Math.abs(value) <= this._hueRange / 3 + 1e-9) path += `M30 ${toneY(this._hueY(value))}H290`;
      }
      return path;
    }

    // A 5 px black disc per point; the selected point adds a 9 px ring
    // (bitmap 32082).
    _drawHueHandles(elements, points) {
      const document = elements.plot.ownerDocument;
      const selected = this._lchEditor?.activeIndex;
      elements.handles.replaceChildren(...points.flatMap((point, index) => {
        const cx = toneX(point[0]), cy = toneY(this._hueY(point[1]));
        const nodes = [
          svgElement(document, 'circle', {cx, cy, r: 9, class: 'handle curve-handle-hit', 'data-curve-index': index}),
          svgElement(document, 'circle', {cx, cy, r: 2.5 * HUE_SCALE, class: 'hue-point', fill: '#000', 'pointer-events': 'none'}),
        ];
        if (index === selected) {
          nodes.push(svgElement(document, 'circle', {
            cx, cy, r: 4.5 * HUE_SCALE, class: 'hue-point', fill: 'none', stroke: '#000', 'pointer-events': 'none',
          }));
        }
        return nodes;
      }));
    }

    _drawHueParts(elements, points, offset) {
      const group = elements.hueParts;
      if (!group) return;
      const document = elements.plot.ownerDocument;
      // Nikon's parts keep Nikon's shapes and behaviour. Their colours come
      // from the stylesheet, so they stay legible on our dark panel
      // (user direction, 2026-10-09).
      const k = HUE_SCALE, nodes = [];
      nodes.push(svgElement(document, 'rect', {x: 30, y: 30, width: 260, height: 260, class: 'hue-frame', 'pointer-events': 'none'}));
      // Offset strip: 7 px wide, 1 px right of the graph, 5 px past top and bottom.
      const strip = {x: 290 + k, y: 30 - 5 * k, width: 7 * k, height: 260 + 10 * k};
      const offsetPart = svgElement(document, 'g', {'data-hue-part': 'offset', class: 'hue-strip'});
      offsetPart.append(svgElement(document, 'rect', {...strip, class: 'hue-hit'}));
      if (Math.abs(offset) <= this._hueRange / 3 + 1e-9) {
        const my = toneY(this._hueY(offset));
        offsetPart.append(svgElement(document, 'polygon', {
          points: `${strip.x},${my} ${strip.x + 6 * k},${my - 5.5 * k} ${strip.x + 6 * k},${my + 5.5 * k}`, class: 'hue-marker',
        }));
      } else {
        // Out of range: a 7x4 arrow (bitmap 32086, both frames point up).
        const ay = offset > 0 ? strip.y : strip.y + strip.height - 4 * k;
        offsetPart.append(svgElement(document, 'polygon', {
          points: `${strip.x},${ay + 4 * k} ${strip.x + 7 * k},${ay + 4 * k} ${strip.x + 3.5 * k},${ay}`, class: 'hue-marker',
        }));
      }
      nodes.push(offsetPart);
      // Width strip: a groove half the graph wide (0 to 0.5 of a turn) under
      // the graph; a diamond thumb for the selected point (bitmap 32084).
      const widthPart = svgElement(document, 'g', {'data-hue-part': 'width', class: 'hue-strip'});
      const groove = 290 + k + 4 * k;
      widthPart.append(
        svgElement(document, 'title', {}, HUE_WIDTH_HELP),
        svgElement(document, 'rect', {x: 30 - 3 * k, y: 290 + k, width: 130 + 6 * k, height: 8 * k, class: 'hue-hit'}),
        svgElement(document, 'line', {x1: 30, y1: groove, x2: 160, y2: groove, class: 'hue-groove'}),
      );
      const selected = this._selectedHuePoint();
      if (selected) {
        const tx = toneX(selected[2]);
        widthPart.append(svgElement(document, 'polygon', {
          points: `${tx},${groove - 4 * k} ${tx + 3.5 * k},${groove} ${tx},${groove + 4 * k} ${tx - 3.5 * k},${groove}`, class: 'hue-marker',
        }));
      }
      nodes.push(widthPart);
      // Range button: 21x8 bevel at the bottom right, label 60 / 120 / 180
      // (bitmap 32085).
      const box = HUE_RANGE_BOX, pressed = this._hueDrag?.part === 'range' && this._hueDrag.pressed;
      // Drawn like our other buttons; the pressed state shows while held.
      const range = svgElement(document, 'g', {'data-hue-part': 'range', class: `hue-range-button${pressed ? ' pressed' : ''}`});
      range.append(
        svgElement(document, 'title', {}, HUE_RANGE_HELP),
        svgElement(document, 'rect', {...box, rx: 2.5}),
        svgElement(document, 'text', {
          x: box.x + box.width / 2, y: box.y + box.height / 2, 'text-anchor': 'middle', 'dominant-baseline': 'central',
        }, String(this._hueRange * 60)),
      );
      nodes.push(range);
      const probe = this._hueProbeTurns();
      if (probe !== null) {
        const px = toneX(probe), py = toneY(this._hueY(this._hueShift(points, probe)));
        nodes.push(svgElement(document, 'polygon', {
          points: `${px},${py - 4} ${px + 4},${py} ${px},${py + 4} ${px - 4},${py}`,
          'pointer-events': 'none', class: 'hue-cursor',
        }));
      }
      group.replaceChildren(...nodes);
    }

    // Lab hue of the hovered pixel as it enters the hue step, or null.
    _hueProbeTurns() {
      const pixel = this._toneProbe?.beforeHue;
      const module = root.NkcolorHueCurve;
      if (!pixel || !module) return null;
      return module.rgbHueTurns(pixel[0] / 255, pixel[1] / 255, pixel[2] / 255);
    }

    // "Input:" and "Output:" in whole degrees, for the dragged point or the
    // hovered pixel.
    _drawHueReadout(elements, points, offset) {
      if (!elements.hueInput || !elements.hueOutput) return;
      const dragged = this._lchEditor?.drag;
      const input = dragged ? points[dragged.index]?.[0] ?? null : this._hueProbeTurns();
      const module = root.NkcolorHueCurve;
      if (input === null || !module) {
        elements.hueInput.textContent = '';
        elements.hueOutput.textContent = '';
        return;
      }
      const output = module.hueTableTurns(points, Math.floor(input * 65536 + 0.5) & 0xffff, offset);
      elements.hueInput.textContent = `${Math.round(input * 360) % 360}°`;
      elements.hueOutput.textContent = `${Math.round(output * 360) % 360}°`;
    }

    _drawHueBackground(elements, offset) {
      const image = elements.hueBackground;
      if (!image) return;
      const key = `${this._hueRange}:${offset}`;
      if (this._hueBackgroundKey === key) return;
      const document = elements.plot.ownerDocument;
      // An offset drag revisits the same offsets: keep recent backgrounds.
      // The pixels for a key never change, so a cached image is exact.
      if (!this._hueBackgrounds) this._hueBackgrounds = new Map();
      const cached = this._hueBackgrounds.get(key);
      if (cached) {
        this._hueBackgrounds.delete(key);
        this._hueBackgrounds.set(key, cached);
        image.setAttribute('href', cached);
        if (!image.querySelector?.('title')) image.append(svgElement(document, 'title', {}, HUE_GRAPH_HELP));
        this._hueBackgroundKey = key;
        return;
      }
      const canvas = this._hueCanvas || document?.createElement?.('canvas');
      const context = canvas?.getContext?.('2d');
      if (!context) return;
      this._hueCanvas = canvas;
      const size = 260;
      canvas.width = size;
      canvas.height = size;
      const pixels = context.createImageData(size, size);
      for (let row = 0; row < size; row += 1) {
        const y = 1 - 2 * (row + 0.5) / size;
        for (let column = 0; column < size; column += 1) {
          const [r, g, b] = this._hueColor(column / size, y, this._hueRange, offset);
          const index = (row * size + column) * 4;
          pixels.data[index] = r;
          pixels.data[index + 1] = g;
          pixels.data[index + 2] = b;
          pixels.data[index + 3] = 255;
        }
      }
      context.putImageData(pixels, 0, 0);
      const url = canvas.toDataURL('image/png');
      this._hueBackgrounds.set(key, url);
      if (this._hueBackgrounds.size > HUE_BACKGROUND_CACHE) {
        this._hueBackgrounds.delete(this._hueBackgrounds.keys().next().value);
      }
      image.setAttribute('href', url);
      if (!image.querySelector?.('title')) image.append(svgElement(document, 'title', {}, HUE_GRAPH_HELP));
      this._hueBackgroundKey = key;
    }

    _drawClipping() {
      const total = Number(this._clipping.total) || 0;
      for (const [element, label, counts, any] of [
        [
          this._elements.shadowClipping,
          'Shadows',
          this._clipping.shadows || [0, 0, 0],
          Number(this._clipping.anyShadows) || 0,
        ],
        [
          this._elements.highlightClipping,
          'Highlights',
          this._clipping.highlights || [0, 0, 0],
          Number(this._clipping.anyHighlights) || 0,
        ],
      ]) {
        const text = `${label} clipped: ${clippingPercent(any, total)}`
          + ` · R ${clippingPercent(counts[0], total)}`
          + ` · G ${clippingPercent(counts[1], total)}`
          + ` · B ${clippingPercent(counts[2], total)}`;
        element.style.color = clippingColor(counts);
        element.classList.toggle('active', any > 0);
        element.dataset.tooltip = text;
        element.setAttribute('aria-label', text);
      }
    }

    _drawGrade(canvas) {
      const name = canvas.dataset.grade;
      const value = this.state.output.grading[name];
      const isSet = Boolean(this.state.grading_set[name]);
      fitWheelCanvas(canvas, Number(root.devicePixelRatio) || 1);
      this._drawWheelPixels(canvas, value, isSet);
      for (const input of this._elements.gradeNumbers) {
        if (input.dataset.grade !== name) continue;
        input.value = String(Math.round(
          input.dataset.gradeValue === 'hue' ? value[0] % 360 : value[1] * 100,
        ));
      }
    }

    drawGradingWheels() {
      for (const canvas of this._elements.gradingWheels) this._drawGrade(canvas);
    }

    _gradePoint(canvas, event) {
      const box = canvas.getBoundingClientRect();
      const scaleX = canvas.width / Math.max(1, box.width);
      const scaleY = canvas.height / Math.max(1, box.height);
      const geometry = gradeGeometry(canvas);
      return {
        ...geometry,
        x: (event.clientX - box.left) * scaleX,
        y: (event.clientY - box.top) * scaleY,
      };
    }

    _beginGrade(canvas, event) {
      if (event.button !== 0 || this._wheelInteractions.has(canvas)) return;
      const point = this._gradePoint(canvas, event);
      const dx = point.x - point.centerX;
      const dy = point.centerY - point.y;
      const distance = Math.hypot(dx, dy);
      if (distance > point.outer + 4 * point.scale) return;
      const name = canvas.dataset.grade;
      const current = this.state.output.grading[name];
      let mode = 'both';
      if (this.state.grading_set[name]) {
        const angle = current[0] * Math.PI / 180;
        const innerX = point.centerX + Math.cos(angle) * current[1] * point.inner;
        const innerY = point.centerY - Math.sin(angle) * current[1] * point.inner;
        const outerX = point.centerX + Math.cos(angle) * point.outer;
        const outerY = point.centerY - Math.sin(angle) * point.outer;
        const innerDistance = Math.hypot(point.x - innerX, point.y - innerY);
        const outerDistance = Math.hypot(point.x - outerX, point.y - outerY);
        const reach = 9 * point.scale;
        if (innerDistance > reach && outerDistance > reach) return;
        mode = outerDistance < innerDistance ? 'hue' : 'strength';
      }
      const interaction = {pointerId: event.pointerId, mode};
      this._wheelInteractions.set(canvas, interaction);
      try { canvas.setPointerCapture(event.pointerId); } catch {}
      this._setGradeFromPointer(canvas, event, interaction);
      event.preventDefault();
    }

    _moveGrade(canvas, event) {
      const interaction = this._wheelInteractions.get(canvas);
      if (!interaction || interaction.pointerId !== event.pointerId) return;
      if (event.buttons === 0) {
        this._finishGrade(canvas, event);
        return;
      }
      this._setGradeFromPointer(canvas, event, interaction);
    }

    _setGradeFromPointer(canvas, event, interaction) {
      const point = this._gradePoint(canvas, event);
      const dx = point.x - point.centerX;
      const dy = point.centerY - point.y;
      const rawHue = (Math.atan2(dy, dx) * 180 / Math.PI + 360) % 360;
      const name = canvas.dataset.grade;
      const current = this.state.output.grading[name];
      let hue = current[0];
      let amount = current[1];
      if (interaction.mode === 'both') {
        hue = rawHue;
        amount = Math.min(1, Math.hypot(dx, dy) / point.inner);
      } else if (interaction.mode === 'strength') {
        const angle = hue * Math.PI / 180;
        amount = clamp01((dx * Math.cos(angle) + dy * Math.sin(angle)) / point.inner);
      } else {
        hue = rawHue;
      }
      this.state.output.grading[name] = [hue, amount];
      this.state.grading_set[name] = true;
      this._drawGrade(canvas);
      this._preview('grading');
    }

    _finishGrade(canvas, event) {
      const interaction = this._wheelInteractions.get(canvas);
      if (!interaction) return;
      if (event?.pointerId !== undefined && event.pointerId !== interaction.pointerId) return;
      this._wheelInteractions.delete(canvas);
      try {
        if (canvas.hasPointerCapture(interaction.pointerId)) {
          canvas.releasePointerCapture(interaction.pointerId);
        }
      } catch {}
      this._commit('grading');
    }

    _resetGrade(canvas) {
      this._wheelInteractions.delete(canvas);
      const name = canvas.dataset.grade;
      this.state.output.grading[name] = [0, 0];
      this.state.grading_set[name] = false;
      this._drawGrade(canvas);
      this._preview('grading-reset');
      this._commit('grading-reset');
    }

    _setGradeNumber(input, value) {
      const name = input.dataset.grade;
      const current = this.state.output.grading[name];
      if (input.dataset.gradeValue === 'hue') {
        this.state.output.grading[name] = [((value % 360) + 360) % 360, current[1]];
      } else {
        this.state.output.grading[name] = [current[0], clamp01(value / 100)];
      }
      this.state.grading_set[name] = true;
      const canvas = this._elements.gradingWheels.find(item => item.dataset.grade === name);
      if (canvas) this._drawGrade(canvas);
      this._preview('grading-number');
    }

    syncExactStatus() {
      const element = this._elements.exactModeStatus;
      if (!element) return;
      const available = Boolean(this._exactAvailable());
      const changes = Array.from(this._exactChanges(this.state) || []);
      const note = String(this._exactNote() || '');
      element.className = 'exact-mode-status';
      if (!available && note) {
        // A slide: Nikon's slide tables, not yet compared with Nikon Scan
        element.classList.add('unvalidated');
        element.textContent = 'Exact Nikon, not validated';
        element.title = note;
      } else if (!available) {
        element.classList.add('emulated');
        element.textContent = 'Emulated inversion';
        element.title = 'This image has no complete Nikon capture data.';
      } else if (changes.length) {
        element.classList.add('modified');
        element.textContent = `Modified from exact Nikon · ${changes.join(', ')}`;
        element.title = 'These active settings change exact Nikon output.';
      } else if (note) {
        element.classList.add('unvalidated');
        element.textContent = 'Exact Nikon, not validated';
        element.title = note;
      } else {
        element.textContent = 'Exact Nikon';
        element.title = 'No active color setting changes Nikon output.';
      }
    }

    setCmsAvailability(available) {
      const input = this._elements.cms;
      if (!input) return false;
      const enabled = Boolean(available);
      const control = this._elements.cmsControl;
      const message = (
        'Nikon CMS is unavailable because this scan does not identify a scanner '
        + 'with a supported Nikon color profile.'
      );
      input.disabled = !enabled;
      if (control) {
        control.classList.toggle('unavailable', !enabled);
        control.title = enabled ? 'Use the Nikon CMS color transform.' : message;
        control.setAttribute('aria-disabled', String(!enabled));
      }
      if (!enabled) {
        input.checked = false;
        this.state.cms = false;
      }
      return enabled;
    }

    _syncHighlightRecoveryControls() {
      const enabled = Boolean(this.state.highlight_recovery);
      if (this._elements.highlightRecovery) {
        this._elements.highlightRecovery.checked = enabled;
      }
      if (this._elements.highlightRecoveryControls) {
        this._elements.highlightRecoveryControls.classList.toggle('hidden', !enabled);
      }
    }

    sync() {
      if (this._disposed) return false;
      if (this._elements.cms) {
        this._elements.cms.checked = Boolean(this.state.cms) && !this._elements.cms.disabled;
      }
      this._syncHighlightRecoveryControls();
      if (this._elements.bandingCorrection) {
        this._elements.bandingCorrection.checked = Boolean(this.state.banding_correction);
      }
      this._syncEnhancementControls();
      this._syncInversionBalance();
      this._syncLs5000Black();
      for (const control of this._rangeControls) control.sync();
      this.setHistogramMode(this._histogramMode);
      this.drawLchCurve();
      this.drawGradingWheels();
      this._drawClipping();
      this.syncExactStatus();
      this._syncedCallback();
      return true;
    }

    dispose() {
      if (this._disposed) return;
      this._disposed = true;
      this._histogramGeneration += 1;
      for (const editor of this._curveEditors) editor.destroy();
      for (const control of this._rangeControls) control.destroy();
      for (const scrub of this._scrubNumbers) scrub.destroy();
      for (const [element, name, callback, options] of this._listeners) {
        element.removeEventListener(name, callback, options);
      }
      this._curveEditors.length = 0;
      this._rangeControls.length = 0;
      this._scrubNumbers.length = 0;
      this._listeners.length = 0;
      this._wheelInteractions.clear();
      this._wheelResize?.disconnect();
      this._wheelResize = null;
    }
  }

  root.NkcolorEditColorFeature = Object.freeze({
    EditColorFeature,
    COLORS,
    exactDeviations,
    drawTonePixelProbe,
    autoToneEndpoints,
    drawGradingWheelPixels,
    fitWheelCanvas,
    emptyRgbHistograms,
    emptyLchHistograms,
    emptyClipping,
    clippingPercent,
    clippingColor,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
