(function (root) {
  'use strict';

  const clamp01 = value => Math.max(0, Math.min(1, value));
  const clonePoints = points => points.map(point => point.slice());
  const pointsEqual = (first, second) => JSON.stringify(first) === JSON.stringify(second);

  function slopes(points) {
    if (points.length === 2) {
      const slope = (points[1][1] - points[0][1]) / (points[1][0] - points[0][0]);
      return [slope, slope];
    }
    const widths = [];
    const differences = [];
    const result = new Array(points.length).fill(0);
    for (let index = 0; index < points.length - 1; index += 1) {
      widths.push(points[index + 1][0] - points[index][0]);
      differences.push((points[index + 1][1] - points[index][1]) / widths[index]);
    }
    for (let index = 1; index < points.length - 1; index += 1) {
      if (differences[index - 1] * differences[index] > 0) {
        const first = 2 * widths[index] + widths[index - 1];
        const second = widths[index] + 2 * widths[index - 1];
        result[index] = (first + second) / (
          first / differences[index - 1] + second / differences[index]
        );
      }
    }
    const endpoint = (firstWidth, secondWidth, firstDifference, secondDifference) => {
      let value = (
        (2 * firstWidth + secondWidth) * firstDifference - firstWidth * secondDifference
      ) / (firstWidth + secondWidth);
      if (Math.sign(value) !== Math.sign(firstDifference)) return 0;
      if (
        Math.sign(firstDifference) !== Math.sign(secondDifference)
        && Math.abs(value) > Math.abs(3 * firstDifference)
      ) value = 3 * firstDifference;
      return value;
    };
    result[0] = endpoint(widths[0], widths[1], differences[0], differences[1]);
    result[result.length - 1] = endpoint(
      widths[widths.length - 1],
      widths[widths.length - 2],
      differences[differences.length - 1],
      differences[differences.length - 2],
    );
    return result;
  }

  // Slopes of the last curve seen for each point array, with a copy of its
  // coordinates. A curve editor changes points in place, so each call checks
  // the copy before it reuses the slopes. The arithmetic is unchanged.
  const slopeCache = new WeakMap();

  function cachedSlopes(points) {
    let entry = slopeCache.get(points);
    if (entry && entry.coordinates.length === points.length * 2) {
      const coordinates = entry.coordinates;
      let same = true;
      for (let index = 0; index < points.length; index += 1) {
        if (coordinates[2 * index] !== points[index][0] || coordinates[2 * index + 1] !== points[index][1]) {
          same = false;
          break;
        }
      }
      if (same) return entry.slopes;
    }
    const coordinates = new Float64Array(points.length * 2);
    for (let index = 0; index < points.length; index += 1) {
      coordinates[2 * index] = points[index][0];
      coordinates[2 * index + 1] = points[index][1];
    }
    entry = {coordinates, slopes: slopes(points)};
    slopeCache.set(points, entry);
    return entry.slopes;
  }

  /** An evaluator with the slopes of a fixed copy of the points. */
  function prepareCurve(points) {
    const copy = points.map(point => [point[0], point[1]]);
    return x => evaluateCurve(copy, x);
  }

  function evaluateCurve(points, x) {
    const curveSlopes = cachedSlopes(points);
    if (x <= points[0][0]) return points[0][1];
    if (x >= points[points.length - 1][0]) return points[points.length - 1][1];
    let index = 0;
    while (points[index + 1][0] < x) index += 1;
    const width = points[index + 1][0] - points[index][0];
    const position = (x - points[index][0]) / width;
    const squared = position * position;
    const cubed = squared * position;
    return (2 * cubed - 3 * squared + 1) * points[index][1]
      + (cubed - 2 * squared + position) * width * curveSlopes[index]
      + (-2 * cubed + 3 * squared) * points[index + 1][1]
      + (cubed - squared) * width * curveSlopes[index + 1];
  }

  function curveFunctionsEqual(first, second) {
    for (let index = 0; index <= 256; index += 1) {
      const x = index / 256;
      if (Math.abs(evaluateCurve(first, x) - evaluateCurve(second, x)) > 1e-10) return false;
    }
    return true;
  }

  function freezeMode(mode) {
    return Object.freeze({...mode});
  }

  const CURVE_EDITOR_MODES = Object.freeze({
    density: freezeMode({
      viewWidth: 300,
      viewHeight: 220,
      originX: 18,
      originY: 18,
      contentWidth: 268,
      contentHeight: 184,
    }),
    'rgb-tone': freezeMode({
      viewWidth: 320,
      viewHeight: 320,
      originX: 30,
      originY: 30,
      contentWidth: 260,
      contentHeight: 260,
    }),
    lch: freezeMode({
      viewWidth: 320,
      viewHeight: 320,
      originX: 30,
      originY: 30,
      contentWidth: 260,
      contentHeight: 260,
      monotone: selection => selection.key !== 'hue',
      ring: selection => selection.key === 'hue',
    }),
  });

  function requireFunction(value, name) {
    if (typeof value !== 'function') throw new TypeError(`${name} must be a function`);
    return value;
  }

  const SVG_NAMESPACE = 'http://www.w3.org/2000/svg';

  // The group that holds the reference lines of each plot.
  const referenceGroups = new WeakMap();

  function modeGeometry(mode) {
    const geometry = typeof mode === 'string' ? CURVE_EDITOR_MODES[mode] : mode;
    if (!geometry) throw new RangeError(`Unknown CurveEditor mode: ${mode}`);
    return geometry;
  }

  // The part of the line through two curve points that lies inside the plot
  // area, as two points from 0 to 1. It is null when no part lies inside.
  function plotAreaSegment(first, second) {
    const direction = [second[0] - first[0], second[1] - first[1]];
    let low = -Infinity;
    let high = Infinity;
    for (let axis = 0; axis < 2; axis += 1) {
      if (direction[axis] === 0) {
        if (first[axis] < 0 || first[axis] > 1) return null;
        continue;
      }
      const enter = -first[axis] / direction[axis];
      const leave = (1 - first[axis]) / direction[axis];
      low = Math.max(low, Math.min(enter, leave));
      high = Math.min(high, Math.max(enter, leave));
    }
    if (!Number.isFinite(low) || !Number.isFinite(high) || low > high) return null;
    return [low, high].map(step => [
      first[0] + step * direction[0],
      first[1] + step * direction[1],
    ]);
  }

  /**
   * Draws the reference lines of a curve plot. A thin solid line goes from
   * the bottom left to the top right of the plot area. A thin dashed line
   * goes through the black and white points and continues to the edges of
   * the plot area. Both lines go directly before ``before``, a child of the
   * plot such as the curve line, so the curve and its points stay on top.
   * Null black and white points remove both lines, as on the hue ring.
   */
  function drawCurveReferences({plot, mode, black, white, before}) {
    const geometry = modeGeometry(mode);
    if (!before || before.parentNode !== plot) {
      throw new TypeError('Curve reference lines need a child of the plot to go before.');
    }
    const document = plot.ownerDocument;
    let group = referenceGroups.get(plot);
    if (!group) {
      group = document.createElementNS(SVG_NAMESPACE, 'g');
      group.setAttribute('data-curve-references', '');
      referenceGroups.set(plot, group);
    }
    if (group.parentNode !== plot || group.nextSibling !== before) plot.insertBefore(group, before);
    if (!black || !white) {
      group.replaceChildren();
      return group;
    }
    const x = value => geometry.originX + geometry.contentWidth * value;
    const y = value => geometry.originY + geometry.contentHeight * (1 - value);
    const line = (className, start, end) => {
      const node = document.createElementNS(SVG_NAMESPACE, 'line');
      node.setAttribute('class', className);
      node.setAttribute('x1', x(start[0]));
      node.setAttribute('y1', y(start[1]));
      node.setAttribute('x2', x(end[0]));
      node.setAttribute('y2', y(end[1]));
      return node;
    };
    const lines = [line('curve-reference curve-reference-diagonal', [0, 0], [1, 1])];
    const segment = plotAreaSegment(black, white);
    if (segment) {
      lines.push(line('curve-reference curve-reference-black-white', segment[0], segment[1]));
    }
    group.replaceChildren(...lines);
    return group;
  }

  class CurveEditor {
    constructor(options = {}) {
      if (!options.plot || typeof options.plot.addEventListener !== 'function') {
        throw new TypeError('CurveEditor plot must support pointer events');
      }
      const modeName = options.mode || 'density';
      const mode = CURVE_EDITOR_MODES[modeName];
      if (!mode) throw new RangeError(`Unknown CurveEditor mode: ${modeName}`);
      this.options = {...mode, ...options};
      this.mode = modeName;
      this.plot = options.plot;
      this.drag = null;
      this.destroyed = false;
      // The last point pressed. The hue editor's width control acts on it.
      this.activeIndex = null;
      requireFunction(options.selection, 'CurveEditor selection');
      requireFunction(options.draw, 'CurveEditor draw');
      this.handlers = Object.freeze({
        pointerdown: event => this.begin(event),
        pointermove: event => this.move(event),
        pointerup: event => this.finish(event),
        pointercancel: event => this.finish(event),
        lostpointercapture: event => this.finish(event),
        dblclick: event => this.remove(event),
      });
      for (const [name, handler] of Object.entries(this.handlers)) {
        this.plot.addEventListener(name, handler);
      }
    }

    selection() {
      return this.options.selection();
    }

    // Nikon's hue editor (docs/research/32-nikon-hue-editor.md): the points
    // [x, v, w] form a ring with no end points. Graph height y (0 to 1) maps
    // to v = R (2y - 1) / 3 for the range R, so the top is +R x 60 degrees.
    ring(selection) {
      return this.options.ring?.(selection) === true;
    }

    hueRange() {
      return this.options.hueRange?.() || 1;
    }

    ringValue(y) {
      return this.hueRange() * (2 * clamp01(y) - 1) / 3;
    }

    ringY(v) {
      return 0.5 + 1.5 * v / this.hueRange();
    }

    position(event, clamp = false) {
      if (this.options.position) return this.options.position(event, clamp);
      const box = this.plot.getBoundingClientRect();
      const point = [
        ((event.clientX - box.left) / box.width * this.options.viewWidth - this.options.originX)
          / this.options.contentWidth,
        1 - ((event.clientY - box.top) / box.height * this.options.viewHeight - this.options.originY)
          / this.options.contentHeight,
      ];
      return clamp ? point.map(clamp01) : point;
    }

    // Where a point is drawn, and the value a drag at a drawn height stores.
    // A curve with Nikon Scan's Curves gamma draws a point off its stored
    // value (the shownY and storedY options); other curves draw it there.
    shownY(selection, points, index) {
      return this.options.shownY ? this.options.shownY(selection, points, index) : points[index][1];
    }

    storedY(selection, points, index, x, y) {
      return this.options.storedY ? this.options.storedY(selection, points, index, x, y) : y;
    }

    // The drawn height of a point stays between the drawn heights of its
    // neighbours, so the drawn curve passes the points in order.
    constrainedY(selection, points, index, _x, y) {
      if (this.options.monotone?.(selection) === false) return clamp01(y);
      return Math.max(
        index ? this.shownY(selection, points, index - 1) : 0,
        Math.min(index < points.length - 1 ? this.shownY(selection, points, index + 1) : 1, clamp01(y)),
      );
    }

    // The curve a drag is changing, or null. A feature that reads its curve
    // as a copy (the pre-calibration density curves, 2026-11-18) draws this
    // during a drag, so the point follows the pointer before anything is
    // saved (user report, 2026-11-23).
    liveSelection() {
      return this.drag?.selection || null;
    }

    changed() {
      const selection = this.liveSelection() || this.selection();
      this.options.draw(selection);
      this.options.histogram?.(selection);
      this.options.probe?.(selection);
      this.options.preview?.(selection);
    }

    begin(event) {
      if (event.button !== 0 || this.drag || this.destroyed) return;
      const selection = this.selection();
      const points = selection.points;
      const pointer = this.position(event, false);
      const before = clonePoints(points);
      let index = null;
      let axis = 'both';
      let added = false;
      const special = this.options.special?.(event, selection, pointer);
      if (special?.handle) {
        // A control that is not a curve point, such as Nikon's grey
        // triangle. It changes its own value and adds no point.
        this.drag = {pointerId: event.pointerId, selection, points, handle: special.handle};
        this.options.dragging?.(true);
        this.activeIndex = null;
        try { this.plot.setPointerCapture(event.pointerId); } catch {}
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      if (special) {
        index = special.index;
        axis = special.axis || axis;
        added = !!special.added;
      } else {
        const handle = event.target.closest?.('[data-curve-index]');
        if (handle) {
          index = +handle.dataset.curveIndex;
          axis = handle.dataset.curveAxis || axis;
          if (this.options.canDrag?.(selection, index) === false) return;
        } else if (this.ring(selection)) {
          const x = Math.min(clamp01(pointer[0]), 1 - 1e-6);
          if (points.some(point => Math.abs(point[0] - x) < 0.01)) return;
          const v = this.ringValue(pointer[1]);
          index = points.findIndex(point => point[0] > x);
          if (index < 0) index = points.length;
          points.splice(index, 0, [x, v, Math.min(Math.abs(v) / 2, 0.5)]);
          added = true;
        } else {
          let [x, y] = pointer;
          x = clamp01(x);
          y = clamp01(y);
          const margin = 0.005;
          if (x <= points[0][0] + margin || x >= points[points.length - 1][0] - margin) return;
          index = 1;
          while (points[index][0] < x) index += 1;
          points.splice(index, 0, [x, y]);
          points[index][1] = this.storedY(
            selection, points, index, x, this.constrainedY(selection, points, index, x, y),
          );
          added = true;
        }
      }
      const endpoint = !this.ring(selection) && (index === 0 || index === points.length - 1);
      const anchor = endpoint ? pointer.map(clamp01) : pointer;
      this.drag = {
        pointerId: event.pointerId,
        selection,
        points,
        index,
        axis,
        offset: added
          ? [0, 0]
          : [
            points[index][0] - anchor[0],
            (this.ring(selection) ? this.ringY(points[index][1]) : this.shownY(selection, points, index)) - anchor[1],
          ],
        before,
        removed: false,
        added,
      };
      this.activeIndex = index;
      this.options.dragging?.(true);
      if (added) this.changed();
      try { this.plot.setPointerCapture(event.pointerId); } catch {}
      event.preventDefault();
      event.stopPropagation();
    }

    move(event) {
      const drag = this.drag;
      if (!drag || event.pointerId !== drag.pointerId || drag.removed) return;
      const pointer = this.position(event, false);
      if (drag.handle) {
        if (drag.handle.move(pointer) !== false) this.changed();
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      const raw = [pointer[0] + drag.offset[0], pointer[1] + drag.offset[1]];
      const points = drag.points;
      const index = drag.index;
      if (this.ring(drag.selection)) {
        this.moveRingPoint(drag, raw);
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      const interior = index > 0 && index < points.length - 1;
      const outside = raw[0] < 0 || raw[0] > 1 || raw[1] < 0 || raw[1] > 1;
      if (interior && drag.axis === 'both' && outside) {
        points.splice(index, 1);
        drag.removed = true;
        this.changed();
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      let [x, y] = raw.map(clamp01);
      if (!interior && drag.axis !== 'x') {
        const snap = 4 / this.options.contentHeight;
        if (y >= 1 - snap) y = 1;
        else if (y <= snap) y = 0;
      }
      // The endGap option keeps the two end points of a two-point curve at
      // least that far apart, as Nikon Scan's black and white input points.
      const margin = points.length === 2 && this.options.endGap > 0.005 ? this.options.endGap : 0.005;
      if (drag.axis !== 'y') {
        x = Math.max(
          index ? points[index - 1][0] + margin : 0,
          Math.min(index < points.length - 1 ? points[index + 1][0] - margin : 1, x),
        );
      } else {
        x = points[index][0];
      }
      if (drag.axis !== 'x') {
        points[index][1] = this.storedY(
          drag.selection, points, index, x, this.constrainedY(drag.selection, points, index, x, y),
        );
      }
      if (drag.axis !== 'y') points[index][0] = x;
      this.changed();
      event.preventDefault();
      event.stopPropagation();
    }

    moveRingPoint(drag, raw) {
      const points = drag.points;
      const index = drag.index;
      // Nikon deletes a point dragged more than 20 px outside the graph.
      const margin = 20 / this.options.contentHeight;
      if (raw[0] < -margin || raw[0] > 1 + margin || raw[1] < -margin || raw[1] > 1 + margin) {
        points.splice(index, 1);
        drag.removed = true;
        this.activeIndex = null;
        this.changed();
        return;
      }
      const low = index ? points[index - 1][0] + 0.01 : 0;
      const high = index < points.length - 1 ? points[index + 1][0] - 0.01 : 1 - 1e-6;
      const point = points[index];
      if (drag.axis !== 'y') point[0] = Math.max(low, Math.min(high, raw[0]));
      if (drag.axis !== 'x') point[1] = this.ringValue(raw[1]);
      // While a new point is dragged, its width follows its height.
      if (drag.added) point[2] = Math.min(Math.abs(2 * clamp01(raw[1]) - 1) / 2, 0.5);
      this.changed();
    }

    finish(event) {
      const drag = this.drag;
      if (!drag || event?.pointerId !== undefined && event.pointerId !== drag.pointerId) return;
      this.drag = null;
      this.options.dragging?.(false);
      if (drag.handle) {
        drag.handle.finish?.();
        try {
          if (this.plot.hasPointerCapture(drag.pointerId)) this.plot.releasePointerCapture(drag.pointerId);
        } catch {}
        return;
      }
      const changed = !pointsEqual(drag.before, drag.points);
      if (changed) this.options.commit?.({
        before: drag.before,
        points: drag.points,
        selection: drag.selection,
      });
      try {
        if (this.plot.hasPointerCapture(drag.pointerId)) this.plot.releasePointerCapture(drag.pointerId);
      } catch {}
    }

    // Draws this plot's reference lines through the given black and white
    // points. See drawCurveReferences.
    drawReferences({black, white, before}) {
      return drawCurveReferences({plot: this.plot, mode: this.options, black, white, before});
    }

    remove(event) {
      if (this.destroyed) return;
      const handle = event.target.closest?.('[data-curve-index]');
      if (!handle) return;
      const selection = this.selection();
      const points = selection.points;
      const index = +handle.dataset.curveIndex;
      if (!this.ring(selection) && (index <= 0 || index >= points.length - 1)) return;
      const before = clonePoints(points);
      points.splice(index, 1);
      this.activeIndex = null;
      this.changed();
      this.options.commit?.({before, points, selection});
      event.preventDefault();
      event.stopPropagation();
    }

    addAtLargestGap() {
      if (this.destroyed) return;
      const selection = this.selection();
      if (this.ring(selection)) return;
      const points = selection.points;
      const before = clonePoints(points);
      let gap = 0;
      let index = 0;
      for (let current = 0; current < points.length - 1; current += 1) {
        const width = points[current + 1][0] - points[current][0];
        if (width > gap) {
          gap = width;
          index = current;
        }
      }
      const x = (points[index][0] + points[index + 1][0]) / 2;
      points.splice(index + 1, 0, [x, evaluateCurve(points, x)]);
      this.changed();
      this.options.commit?.({before, points, selection});
    }

    destroy() {
      if (this.destroyed) return;
      this.finish();
      for (const [name, handler] of Object.entries(this.handlers)) {
        this.plot.removeEventListener(name, handler);
      }
      this.destroyed = true;
    }
  }

  root.NkcolorCurveEditor = Object.freeze({
    CurveEditor,
    CURVE_EDITOR_MODES,
    drawCurveReferences,
    evaluateCurve,
    prepareCurve,
    curveFunctionsEqual,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
