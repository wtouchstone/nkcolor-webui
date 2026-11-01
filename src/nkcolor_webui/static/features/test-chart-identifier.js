(function (root) {
  'use strict';

  // Identify a test chart by hand (user direction, 2026-10-30). The popout
  // shows one frame large. The user clicks the 4 corners of the chart; the
  // server fits a perspective map from them (nkcolor/test_chart.py) and
  // renders the chart cropped and straightened, so it fills the popout and
  // the patches are big. Grey, red, green, and blue patches are drag
  // rectangles on that chart view; the server averages the scan pixels
  // inside each one through the inverse map. A corner can be dragged to
  // adjust it, or all corners reset and clicked again: the rectangles move
  // with the new map and stay on their patches. Every patch has a delete
  // control.
  const SVG = 'http://www.w3.org/2000/svg';
  const TOOLS = Object.freeze(['corners', 'grey', 'red', 'green', 'blue']);
  const KINDS = Object.freeze(['grey', 'red', 'green', 'blue']);
  const COPY = Object.freeze({
    hint: 'Click the 4 corners of the chart.',
    needsCorners: 'Mark the 4 corners of the chart first.',
  });
  //: The smallest drag, in screen pixels, that makes a patch; a shorter
  //: press is a click.
  const MIN_DRAG = 4;
  const noAction = () => {};

  function apply(matrix, x, y) {
    const w = matrix[2][0] * x + matrix[2][1] * y + matrix[2][2];
    return [(matrix[0][0] * x + matrix[0][1] * y + matrix[0][2]) / w,
      (matrix[1][0] * x + matrix[1][1] * y + matrix[1][2]) / w];
  }

  function invert(m) {
    const [a, b, c] = m[0], [d, e, f] = m[1], [g, h, i] = m[2];
    const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
    const det = a * A + b * B + c * C;
    if (!Number.isFinite(det) || Math.abs(det) < 1e-12) throw new RangeError('The chart map cannot be inverted.');
    return [
      [A / det, -(b * i - c * h) / det, (b * f - c * e) / det],
      [B / det, (a * i - c * g) / det, -(a * f - c * d) / det],
      [C / det, -(a * h - b * g) / det, (a * e - b * d) / det],
    ];
  }

  function node(name, attributes = {}) {
    const element = root.document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
    return element;
  }

  function normalizedMarks(chart) {
    const corners = Array.isArray(chart?.corners) && chart.corners.length === 4
      ? chart.corners.map(point => point.map(Number)) : [];
    const transform = corners.length && Array.isArray(chart?.transform) && chart.transform.length === 3
      ? chart.transform.map(row => row.map(Number)) : null;
    return {
      corners,
      patches: transform && Array.isArray(chart?.patches) ? chart.patches.filter(p => KINDS.includes(p.kind)).map(p => ({
        id: String(p.id), kind: p.kind, rect: p.rect.map(Number),
      })) : [],
      // Source to chart view, in fractions of each image; null without corners
      transform,
    };
  }

  class TestChartIdentifier {
    constructor(options = {}) {
      const e = options.elements || {};
      for (const name of ['dialog', 'title', 'close', 'viewer', 'stage', 'frame', 'layer', 'image', 'marks']) {
        if (!e[name]) throw new TypeError(`TestChartIdentifier needs a ${name} element.`);
      }
      this.elements = e;
      this.tools = Array.from(e.tools || []);
      // Optional: the reset button, the hint line, and the patch tools' wrapper
      this.resetButton = e.reset || null;
      this.hintElement = e.hint || null;
      this.patchToolsHost = e.patchTools || null;
      const services = options.services || {};
      for (const name of ['imageUrl', 'read', 'save']) {
        if (typeof services[name] !== 'function') throw new TypeError(`TestChartIdentifier needs a ${name} service.`);
      }
      this.services = Object.freeze({
        imageUrl: services.imageUrl,
        read: services.read,
        save: services.save,
        name: typeof services.name === 'function' ? services.name : (id => String(id)),
        onError: typeof services.onError === 'function' ? services.onError : noAction,
      });
      this.glyphs = options.glyphs || root.NkcolorGlyphs;
      const Viewport = options.ImageViewport || root.NkcolorImageViewport?.ImageViewport;
      this.viewport = new Viewport({
        viewer: e.viewer, stage: e.stage, frame: e.frame, image: e.layer, layers: [e.marks],
        canPan: () => !(this.view === 'chart' && this.tool),
        onLayout: () => this._draw(),
      });
      this.captureId = null;
      this.marks = normalizedMarks(null);
      this.tool = null;
      // 'frame': the whole frame, for the corners; 'chart': the chart view
      this.view = 'frame';
      this.imageView = null;
      this.drag = null;
      this.press = null;
      this.saveVersion = 0;
      this.disposed = false;
      this._listeners = [];
      this._listen(e.close, 'click', () => this.close());
      this._listen(e.dialog, 'keydown', event => { if (event.key === 'Escape') this.close(); });
      for (const button of this.tools) {
        this._listen(button, 'click', () => this.setTool(this.tool === button.dataset.tool ? null : button.dataset.tool));
      }
      if (this.resetButton) this._listen(this.resetButton, 'click', () => this.resetCorners());
      this._listen(e.viewer, 'pointerdown', event => this._down(event));
      this._listen(e.viewer, 'pointermove', event => this._move(event));
      this._listen(e.viewer, 'pointerup', event => this._up(event));
      this._listen(e.viewer, 'pointercancel', () => this._cancel());
      this._listen(e.image, 'load', () => this._loaded());
      this._listen(root, 'resize', () => { if (this.isOpen()) this.viewport.relayout(); });
    }

    _listen(target, type, listener) {
      target.addEventListener(type, listener);
      this._listeners.push([target, type, listener]);
    }

    isOpen() {
      return !this.elements.dialog.classList.contains('hidden');
    }

    /**
     * True when the chart has its 4 corners and a chart view. Not during a
     * reset: patches need the corners first.
     */
    hasChart() {
      return Boolean(this.marks.transform) && this.marks.corners.length === 4;
    }

    open(item) {
      if (this.disposed || !item) return false;
      this.captureId = String(item.id);
      this.marks = normalizedMarks(this.services.read(this.captureId));
      this.imageView = null;
      this.elements.title.textContent = this.services.name(this.captureId);
      this.elements.dialog.classList.remove('hidden');
      this.setTool(this.hasChart() ? null : 'corners');
      this.elements.dialog.focus?.();
      return true;
    }

    close() {
      this._cancel();
      this.elements.dialog.classList.add('hidden');
      this.elements.image.removeAttribute('src');
      this.imageView = null;
      this.captureId = null;
    }

    /** Pick a tool. Corners show the whole frame; the others the chart view. */
    setTool(tool) {
      let next = TOOLS.includes(tool) ? tool : null;
      if (!this.hasChart() && next !== 'corners') next = 'corners';
      this.tool = next;
      this._showView(next === 'corners' ? 'frame' : 'chart');
      this._drawControls();
    }

    _showView(view, reload = false) {
      this.view = view;
      if (!this.captureId) return;
      if (reload || this.imageView !== view) {
        this.imageView = view;
        this.elements.image.src = this.services.imageUrl(this.captureId, view);
      }
      this._draw();
    }

    _drawControls() {
      for (const button of this.tools) {
        const active = button.dataset.tool === this.tool;
        button.classList.toggle('active', active);
        button.setAttribute('aria-pressed', String(active));
        if (KINDS.includes(button.dataset.tool)) button.disabled = !this.hasChart();
      }
      if (this.patchToolsHost) this.patchToolsHost.title = this.hasChart() ? '' : COPY.needsCorners;
      const placing = this.view === 'frame' && this.marks.corners.length < 4;
      if (this.resetButton) this.resetButton.classList.toggle('hidden', this.view !== 'frame' || !this.marks.corners.length);
      if (this.hintElement) {
        this.hintElement.textContent = placing ? COPY.hint : '';
        this.hintElement.classList.toggle('hidden', !placing);
      }
      this.elements.viewer.classList.toggle('drawing', placing || (this.view === 'chart' && Boolean(this.tool)));
    }

    // A local corner edit makes the reply to an older save stale, so the
    // reply cannot put back the corners the user is changing. The marks
    // sent next carry their own map, so the server still moves each patch.
    _editCorners() {
      this.saveVersion += 1;
    }

    /** Clear the corners so the user can click 4 new ones. */
    resetCorners() {
      if (!this.captureId) return false;
      this._cancel();
      this._editCorners();
      this.marks.corners = [];
      this.tool = 'corners';
      this._showView('frame');
      this._drawControls();
      return true;
    }

    /** Marks from the server: keep them unless a newer save is under way. */
    sync(chart, version = this.saveVersion) {
      if (version !== this.saveVersion) return false;
      this.marks = normalizedMarks(chart);
      if (!this.hasChart() && this.tool !== 'corners') this.setTool('corners');
      this._drawControls();
      this._draw();
      return true;
    }

    _loaded() {
      const {naturalWidth: width, naturalHeight: height} = this.elements.image;
      if (!width || !height) return;
      this.viewport.setSource({width, height});
    }

    // Fractions of the shown image for a pointer event.
    _point(event) {
      const box = this.elements.frame.getBoundingClientRect();
      return [(event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height];
    }

    _down(event) {
      if (event.button !== 0 || !this.captureId) return;
      if (event.target.closest?.('[data-mark-action]')) return;
      if (this.view === 'frame') {
        // A click places a corner; a drag pans
        this.press = {pointerId: event.pointerId, x: event.clientX, y: event.clientY};
        return;
      }
      if (!this.tool) return;
      event.preventDefault();
      const start = this._point(event);
      this.drag = {pointerId: event.pointerId, kind: this.tool, start, end: start, x: event.clientX, y: event.clientY};
      try { this.elements.viewer.setPointerCapture(event.pointerId); } catch {}
      this._draw();
    }

    _move(event) {
      if (!this.drag || event.pointerId !== this.drag.pointerId) return;
      const point = this._point(event);
      if (this.drag.corner !== undefined) {
        this.marks.corners[this.drag.corner] = point.map(value => Math.min(1, Math.max(0, value)));
      } else {
        this.drag.end = point;
      }
      this._draw();
    }

    _up(event) {
      const press = this.press;
      if (press && event.pointerId === press.pointerId) {
        this.press = null;
        const click = Math.hypot(event.clientX - press.x, event.clientY - press.y) < MIN_DRAG;
        if (click && this.view === 'frame' && this.marks.corners.length < 4) this._addCorner(this._point(event));
        return;
      }
      const drag = this.drag;
      if (!drag || event.pointerId !== drag.pointerId) return;
      this.drag = null;
      try { this.elements.viewer.releasePointerCapture(event.pointerId); } catch {}
      if (drag.corner !== undefined) {
        if (this.marks.corners.length === 4) this._save({cornersChanged: true});
        else this._draw();
        return;
      }
      if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < MIN_DRAG) {
        this._draw();
        return;
      }
      const [x0, y0] = drag.start, [x1, y1] = drag.end;
      this.marks.patches.push({
        id: `p${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
        kind: drag.kind,
        rect: [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)],
      });
      this._save();
    }

    _addCorner([x, y]) {
      if (x < 0 || x > 1 || y < 0 || y > 1) return false;
      this._editCorners();
      this.marks.corners.push([x, y]);
      this._drawControls();
      if (this.marks.corners.length === 4) this._save({cornersChanged: true, openChart: true});
      else this._draw();
      return true;
    }

    _cancel() {
      this.press = null;
      if (!this.drag) return;
      this.drag = null;
      this._draw();
    }

    remove(index) {
      this.marks.patches.splice(index, 1);
      this._save();
    }

    /**
     * Save the marks. ``cornersChanged`` makes the chart view out of date;
     * ``openChart`` then shows the new chart view with the grey patch tool.
     */
    async _save({cornersChanged = false, openChart = false} = {}) {
      if (!this.captureId) return false;
      const version = ++this.saveVersion;
      const captureId = this.captureId;
      const marks = {
        capture_id: captureId,
        corners: this.marks.corners.length === 4 ? this.marks.corners : [],
        patches: this.marks.patches,
      };
      // Rectangles go with the map they were drawn under
      if (this.marks.transform) marks.rect_transform = this.marks.transform;
      this._draw();
      try {
        const chart = await this.services.save(captureId, marks);
        if (captureId !== this.captureId || !this.sync(chart, version)) return true;
        if (openChart && this.hasChart()) {
          this.tool = 'grey';
          this._showView('chart', true);
          this._drawControls();
        } else if (cornersChanged && this.view === 'chart') {
          this._showView('chart', true);
        } else if (cornersChanged) {
          // The chart view is out of date; reload it when it shows again
          this.imageView = this.imageView === 'chart' ? null : this.imageView;
        }
        return true;
      } catch (error) {
        this.services.onError(error);
        if (captureId === this.captureId && version === this.saveVersion) {
          this.marks = normalizedMarks(this.services.read(captureId));
          this._drawControls();
          this._draw();
        }
        return false;
      }
    }

    _removeButton(x, y, index, size) {
      const group = node('g', {
        class: 'chart-mark-remove', 'data-mark-action': 'remove', role: 'button', tabindex: 0,
        transform: `translate(${(x - size / 2).toFixed(1)},${(y - size / 2).toFixed(1)}) scale(${(size / 24).toFixed(3)})`,
      });
      group.append(node('rect', {x: 0, y: 0, width: 24, height: 24, rx: 12}),
        node('path', {d: this.glyphs.path('removeCircle')}));
      const remove = event => {
        event.preventDefault();
        event.stopPropagation();
        this.remove(index);
      };
      group.addEventListener('pointerdown', event => event.stopPropagation());
      group.addEventListener('click', remove);
      group.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') remove(event); });
      return group;
    }

    _cornerHandle(x, y, index) {
      const handle = node('circle', {class: 'chart-corner-handle', cx: x, cy: y, r: 7, 'data-mark-action': 'move'});
      handle.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        event.stopPropagation();
        this.press = null;
        this._editCorners();
        this.drag = {pointerId: event.pointerId, corner: index, x: event.clientX, y: event.clientY};
        try { this.elements.viewer.setPointerCapture(event.pointerId); } catch {}
      });
      return handle;
    }

    _drawFrame(svg, width, height) {
      const corners = this.marks.corners.map(([x, y]) => [x * width, y * height]);
      // Where the patches are on the frame, through the inverse map
      if (this.marks.transform && this.marks.corners.length === 4) {
        let inverse = null;
        try { inverse = invert(this.marks.transform); } catch {}
        if (inverse) for (const patch of this.marks.patches) {
          const [x0, y0, x1, y1] = patch.rect;
          const points = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(([x, y]) => {
            const [u, v] = apply(inverse, x, y);
            return `${(u * width).toFixed(1)},${(v * height).toFixed(1)}`;
          });
          svg.append(node('polygon', {class: `chart-patch chart-patch-${patch.kind}`, points: points.join(' ')}));
        }
      }
      if (corners.length > 1) {
        svg.append(node(corners.length === 4 ? 'polygon' : 'polyline', {
          class: 'chart-corner-outline', points: corners.map(p => p.map(v => v.toFixed(1)).join(',')).join(' '),
        }));
      }
      corners.forEach(([x, y], index) => svg.append(this._cornerHandle(x, y, index)));
    }

    _drawChart(svg, width, height) {
      const size = 18;
      this.marks.patches.forEach((patch, index) => {
        const [x0, y0, x1, y1] = patch.rect;
        svg.append(node('rect', {
          class: `chart-patch chart-patch-${patch.kind}`,
          x: x0 * width, y: y0 * height, width: (x1 - x0) * width, height: (y1 - y0) * height,
        }), this._removeButton(x1 * width, y0 * height, index, size));
      });
      const drag = this.drag;
      if (drag && drag.corner === undefined) {
        const [x0, y0] = drag.start, [x1, y1] = drag.end;
        svg.append(node('rect', {
          class: `chart-patch chart-patch-${drag.kind} pending`,
          x: Math.min(x0, x1) * width, y: Math.min(y0, y1) * height,
          width: Math.abs(x1 - x0) * width, height: Math.abs(y1 - y0) * height,
        }));
      }
    }

    _draw() {
      const svg = this.elements.marks;
      svg.replaceChildren();
      const frame = this.viewport.snapshot().frame;
      const width = frame.width || 1, height = frame.height || 1;
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      if (this.view === 'frame') this._drawFrame(svg, width, height);
      else this._drawChart(svg, width, height);
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      for (const [target, type, listener] of this._listeners) target.removeEventListener(type, listener);
      this._listeners = [];
      this.viewport.destroy();
    }
  }

  root.NkcolorTestChartIdentifier = Object.freeze({
    TestChartIdentifier, invert, apply, normalizedMarks, TOOLS, COPY,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
