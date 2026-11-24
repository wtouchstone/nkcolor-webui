(function (root) {
  'use strict';

  const COLORS = Object.freeze({
    red: '#ed6666',
    green: '#67d391',
    blue: '#65a8ef',
    white: '#f6f6f6',
  });

  const MODES = Object.freeze({
    'combined-rgb-canvas': Object.freeze({kind: 'canvas', buckets: 96}),
    'density-svg': Object.freeze({kind: 'density', heightScale: 0.9}),
    'curve-svg': Object.freeze({kind: 'curve', heightScale: 0.92}),
    'lch-svg': Object.freeze({kind: 'curve', heightScale: 0.92}),
  });

  const clamp01 = value => Math.max(0, Math.min(1, value));

  function bucketCounts(values, count) {
    if (!Number.isInteger(count) || count < 1) throw new RangeError('Histogram bucket count must be positive');
    const buckets = new Array(count).fill(0);
    Array.from(values || [], Number).forEach((value, index, source) => {
      buckets[Math.min(count - 1, Math.floor(index * count / source.length))] += value;
    });
    return buckets;
  }

  function smoothHistogram(values) {
    const source = Array.from(values || [], Number);
    if (!source.length) return [];
    const weights = [1, 2, 1];
    return source.map((_, index) => {
      let total = 0;
      for (let offset = -1; offset <= 1; offset += 1) {
        total += source[Math.max(0, Math.min(source.length - 1, index + offset))]
          * weights[offset + 1];
      }
      return total / 4;
    });
  }

  /** Display buckets. ``scale`` 'log' plots the log of each count, 'linear'
   * the count, as the curve histograms do (user direction, 2026-11-18). */
  function displayHistogram(values, buckets = 96, scale = 'log') {
    const counts = bucketCounts(values, buckets);
    return smoothHistogram(scale === 'linear' ? counts : counts.map(value => Math.log1p(value)));
  }

  function normalizedCurveHistogram(values) {
    const smoothed = smoothHistogram(values);
    const peak = Math.max(0.001, ...smoothed);
    return smoothed.map(value => value / peak);
  }

  /** Position (0 to 1) of an 8-bit value on a plot of display buckets. */
  function bucketPosition(value, buckets = 96) {
    const index = (Math.max(0, Math.min(255, Number(value) || 0)) + 0.5) * buckets / 256 - 0.5;
    return clamp01(index / Math.max(1, buckets - 1));
  }

  function histogramValueAt(values, x) {
    if (!values || !values.length) return 0;
    const position = clamp01(x) * (values.length - 1);
    const left = Math.floor(position);
    const right = Math.min(values.length - 1, left + 1);
    const fraction = position - left;
    return values[left] * (1 - fraction) + values[right] * fraction;
  }

  const densityX = x => 18 + 268 * x;
  const densityY = y => 202 - 184 * y;
  const curveX = x => 30 + 260 * x;
  const curveY = y => 290 - 260 * y;

  function areaPath(values, xPosition, yPosition, heightScale) {
    if (!values) return '';
    let path = `M ${xPosition(0)} ${yPosition(0)}`;
    values.forEach((value, index) => {
      path += ` L ${xPosition(index / (values.length - 1))} ${yPosition(value * heightScale)}`;
    });
    return `${path} L ${xPosition(1)} ${yPosition(0)} Z`;
  }

  function linePath(values, xPosition = curveX, yPosition = curveY, heightScale = 0.92) {
    if (!values || !values.length) return '';
    let path = '';
    values.forEach((value, index) => {
      path += `${index ? ' L ' : 'M '}${xPosition(index / (values.length - 1))} ${yPosition(value * heightScale)}`;
    });
    return path;
  }

  function selectedRgbName(channel) {
    return channel === 'master' ? 'white' : channel;
  }

  function selectRgbHistogram(histograms, channel) {
    const name = selectedRgbName(channel);
    return {name, values: histograms?.[name] || []};
  }

  const HISTOGRAM_ADAPTERS = Object.freeze({
    combinedRgb(input) {
      const histograms = input?.histograms || input || {};
      return {
        series: ['red', 'green', 'blue', 'white'].map(name => ({
          name,
          color: COLORS[name],
          values: displayHistogram(histograms[name] || [], 96, input?.scale),
        })),
        // Hovered pixel: one dotted line per value, as [{name, value}] in 0 to 255.
        probe: Array.isArray(input?.probe) ? input.probe : null,
      };
    },
    density(input) {
      const channel = input.channel;
      return {
        color: input.color || COLORS[channel],
        values: input.values || input.histograms?.[channel] || [],
        probe: input.probe || null,
      };
    },
    curve(input) {
      const selected = selectRgbHistogram(input.histograms, input.channel);
      return {
        color: input.color || COLORS[selected.name],
        values: normalizedCurveHistogram(selected.values),
        probe: input.probe || null,
      };
    },
    lch(input) {
      return {
        color: input.color,
        values: normalizedCurveHistogram(input.values || input.histograms?.[input.channel] || []),
        probe: input.probe || null,
      };
    },
  });

  function svgElement(document, name, attributes = {}) {
    const element = document.createElementNS('http://www.w3.org/2000/svg', name);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    return element;
  }

  class HistogramView {
    constructor(options = {}) {
      const mode = MODES[options.mode];
      if (!mode) throw new RangeError(`Unknown HistogramView mode: ${options.mode}`);
      if (!options.target) throw new TypeError('HistogramView target is required');
      this.modeName = options.mode;
      this.mode = mode;
      this.target = options.target;
      this.probeTarget = options.probeTarget || null;
      this.adapter = options.adapter || HISTOGRAM_ADAPTERS[
        options.mode === 'combined-rgb-canvas'
          ? 'combinedRgb'
          : options.mode === 'density-svg'
            ? 'density'
            : options.mode === 'lch-svg' ? 'lch' : 'curve'
      ];
      if (typeof this.adapter !== 'function') throw new TypeError('HistogramView adapter must be a function');
      this.drawCount = 0;
    }

    draw(input) {
      const data = this.adapter(input);
      if (this.mode.kind === 'canvas') this.drawCanvas(data);
      else if (this.mode.kind === 'density') this.drawDensity(data);
      else this.drawCurve(data);
      if (this.probeTarget) this.drawProbe(data.probe);
      this.drawCount += 1;
      return data;
    }

    drawCanvas(data) {
      const canvas = this.target;
      const context = canvas.getContext('2d');
      const width = canvas.width;
      const height = canvas.height;
      const padding = 4;
      const peak = Math.max(0.001, ...data.series.flatMap(series => series.values));
      context.clearRect(0, 0, width, height);
      context.strokeStyle = '#363636';
      context.lineWidth = 1;
      context.beginPath();
      for (let step = 1; step < 4; step += 1) {
        const x = padding + step / 4 * (width - 2 * padding);
        const y = padding + step / 4 * (height - 2 * padding);
        context.moveTo(x, padding);
        context.lineTo(x, height - padding);
        context.moveTo(padding, y);
        context.lineTo(width - padding, y);
      }
      context.stroke();
      context.lineJoin = 'round';
      context.lineCap = 'round';
      const Path = canvas.ownerDocument.defaultView.Path2D;
      for (const series of data.series) {
        const line = new Path();
        const fill = new Path();
        series.values.forEach((value, index) => {
          const x = padding + index / (series.values.length - 1) * (width - 2 * padding);
          const y = height - padding - value / peak * (height - 2 * padding);
          if (index) {
            line.lineTo(x, y);
            fill.lineTo(x, y);
          } else {
            line.moveTo(x, y);
            fill.moveTo(x, height - padding);
            fill.lineTo(x, y);
          }
        });
        fill.lineTo(width - padding, height - padding);
        fill.closePath();
        context.fillStyle = series.name === 'white' ? 'rgba(255,255,255,.025)' : `${series.color}16`;
        context.fill(fill);
        context.strokeStyle = series.name === 'white' ? 'rgba(255,255,255,.92)' : series.color;
        context.lineWidth = series.name === 'white' ? 1.45 : 1.2;
        context.stroke(line);
      }
      if (data.probe) this.drawCanvasProbe(context, data.probe, width, height, padding);
    }

    drawCanvasProbe(context, probe, width, height, padding) {
      const buckets = this.mode.buckets || 96;
      context.save();
      context.setLineDash([2, 3]);
      context.lineWidth = 1;
      for (const item of probe) {
        const x = Math.round(padding + bucketPosition(item.value, buckets) * (width - 2 * padding)) + 0.5;
        context.strokeStyle = COLORS[item.name] || COLORS.white;
        context.beginPath();
        context.moveTo(x, padding);
        context.lineTo(x, height - padding);
        context.stroke();
      }
      context.restore();
    }

    drawDensity(data) {
      this.target.setAttribute(
        'd',
        areaPath(data.values, densityX, densityY, this.mode.heightScale),
      );
      this.target.style.fill = `${data.color}38`;
      this.target.style.stroke = data.color;
    }

    drawCurve(data) {
      const document = this.target.ownerDocument;
      const fill = svgElement(document, 'path', {
        d: areaPath(data.values, curveX, curveY, this.mode.heightScale),
        class: 'tone-histogram-fill',
      });
      const outline = svgElement(document, 'path', {
        d: linePath(data.values, curveX, curveY, this.mode.heightScale),
        class: 'tone-histogram-path',
      });
      fill.style.fill = data.color;
      outline.style.stroke = data.color;
      this.target.replaceChildren(fill, outline);
    }

    drawProbe(probe) {
      this.probeTarget.replaceChildren();
      if (!probe) return;
      const document = this.probeTarget.ownerDocument;
      // A probe with a line also marks its place across the plot, and a
      // label shows its value (the Pre-calibration curve, 2026-11-23)
      if (Array.isArray(probe.line) && probe.line.length === 4) {
        const [x1, y1, x2, y2] = probe.line;
        this.probeTarget.append(svgElement(document, 'line', {
          x1, y1, x2, y2, stroke: probe.color, class: 'pixel-probe-line',
        }));
      }
      if (probe.label) {
        const label = svgElement(document, 'text', {
          x: probe.label.x, y: probe.label.y, fill: probe.color, class: 'pixel-probe-label',
          'text-anchor': probe.label.anchor || 'start',
        });
        label.textContent = probe.label.text;
        this.probeTarget.append(label);
      }
      const circle = svgElement(document, 'circle', {
        cx: probe.cx,
        cy: probe.cy,
        r: probe.radius === undefined ? 5 : probe.radius,
        fill: probe.color,
        class: 'pixel-probe-dot',
      });
      if (probe.title) {
        const title = svgElement(document, 'title');
        title.textContent = probe.title;
        circle.append(title);
      }
      this.probeTarget.append(circle);
    }

    clear() {
      if (this.mode.kind === 'canvas') {
        this.target.getContext('2d').clearRect(0, 0, this.target.width, this.target.height);
      } else if (this.mode.kind === 'density') {
        this.target.setAttribute('d', '');
      } else {
        this.target.replaceChildren();
      }
      if (this.probeTarget) this.probeTarget.replaceChildren();
    }
  }

  root.NkcolorHistogramView = Object.freeze({
    HistogramView,
    HISTOGRAM_MODES: MODES,
    HISTOGRAM_ADAPTERS,
    bucketCounts,
    smoothHistogram,
    displayHistogram,
    normalizedCurveHistogram,
    histogramValueAt,
    bucketPosition,
    areaPath,
    linePath,
    selectRgbHistogram,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
