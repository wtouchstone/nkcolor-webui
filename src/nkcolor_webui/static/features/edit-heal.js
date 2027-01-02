(function (root) {
  'use strict';

  function need(name, value) {
    if (value === undefined || value === null) throw new TypeError(`EditHealFeature needs ${name}.`);
    return value;
  }

  function clamp(value, low, high) {
    return Math.max(low, Math.min(high, value));
  }

  /**
   * Paint the optical dust mask inside #imageFrame so it follows zoom, pan,
   * live canvas previews, and tab visibility automatically. Left drag adds
   * heal strokes; right drag erases; [ / ] resizes the brush; Esc exits.
   */
  class EditHealFeature {
    constructor({state, elements, services}) {
      this.state = need('state', state);
      this._elements = {
        imageFrame: need('imageFrame', elements.imageFrame),
        autoDetect: elements.autoDetect || null,
        modelSelect: elements.modelSelect || null,
        brush: elements.brush || null,
        lightButton: elements.lightButton || null,
        darkButton: elements.darkButton || null,
        eye: elements.eye || null,
        undo: elements.undo || null,
        clear: elements.clear || null,
        size: elements.size || null,
        sizeValue: elements.sizeValue || null,
        strokeCount: elements.strokeCount || null,
        hint: elements.hint || null,
        tools: elements.tools || null,
      };
      this._services = {
        displayedGeometry: need('displayedGeometry', services.displayedGeometry),
        cropGeometry: need('cropGeometry', services.cropGeometry),
        cropEditing: services.cropEditing || (() => false),
        activeCapture: need('activeCapture', services.activeCapture),
        commit: need('commit', services.commit),
        onOpticalDustReady: typeof services.onOpticalDustReady === 'function'
          ? services.onOpticalDustReady
          : null,
      };
      this._maskBuster = 0;
      this._brushActive = false;
      this._polarity = 'light'; // 'light' | 'dark'
      this._eyeOn = false;
      this._stroke = null;
      this._hover = null;
      this._spaceDown = false;
      this._bound = false;
      this._resizeObserver = null;
      this._maskController = null;
      this._maskObjectUrl = null;
      this._maskRequestGen = 0;
      this._loadedCaptureId = null;
      this._selectionBusy = false;
      this._pendingOpticalController = null;
      this._pendingOpticalKey = null;
    }

    bind() {
      if (this._bound) return this;
      this._bound = true;
      const {autoDetect, modelSelect, brush, eye, undo, clear, size, imageFrame} = this._elements;
      if (autoDetect) {
        autoDetect.addEventListener('change', async () => {
          this.state.optical_dust_detect = Boolean(autoDetect.checked);
          this._sendFeedback('toggle_auto_detect', {
            enabled: this.state.optical_dust_detect,
            optical_dust_model: this.state.optical_dust_model || 'ml',
          });
          this.sync();
          await this._commitAndRefresh();
        });
      }
      if (modelSelect) {
        modelSelect.addEventListener('change', async () => {
          this.state.optical_dust_model = modelSelect.value === 'heuristic' ? 'heuristic' : 'ml';
          this._sendFeedback('change_optical_model', {
            optical_dust_model: this.state.optical_dust_model,
          });
          this.sync();
          if (this.state.optical_dust_detect) {
            await this._commitAndRefresh();
          }
        });
      }
      if (brush) brush.addEventListener('click', () => this.toggleBrush());
      if (this._elements.lightButton) this._elements.lightButton.addEventListener('click', () => this.setPolarity('light'));
      if (this._elements.darkButton) this._elements.darkButton.addEventListener('click', () => this.setPolarity('dark'));
      if (eye) eye.addEventListener('click', () => this.toggleEye());
      if (undo) undo.addEventListener('click', () => this.undoStroke());
      if (clear) clear.addEventListener('click', () => this.clearStrokes());
      if (size) {
        size.addEventListener('input', () => {
          this._syncSizeReadout();
          this._paintStrokePreview();
        });
      }
      const dustSection = document.getElementById('dustRemovalSection');
      if (dustSection) {
        if (dustSection.open) this._eyeOn = true;
        dustSection.addEventListener('toggle', () => {
          const isOpen = Boolean(dustSection.open);
          if (!isOpen && this._brushActive) {
            this._brushActive = false;
            this._strokeCancel();
          }
          this.toggleEye(isOpen);
        });
      }
      document.addEventListener('nkcolor:selection-begin', () => {
        this._strokeCancel();
        this._selectionBusy = true;
        this.clearMask();
        this.sync();
      });
      document.addEventListener('nkcolor:preview-ready', () => {
        this._selectionBusy = false;
        this.refreshEye();
      });
      document.addEventListener('nkcolor:selection', () => {
        this._strokeCancel();
        this.clearMask();
        this.sync();
      });
      document.addEventListener('nkcolor:heal-sync', () => this.refreshEye());
      root.addEventListener('keydown', event => this._onKeyDown(event));
      root.addEventListener('keyup', event => this._onKeyUp(event));
      if (typeof root.ResizeObserver === 'function') {
        this._resizeObserver = new root.ResizeObserver(() => this._syncCanvasSize());
        this._resizeObserver.observe(imageFrame);
      }
      this._ensureLayers();
      this.sync();
      return this;
    }

    get brushActive() {
      return this._brushActive && !this._services.cropEditing();
    }

    _brushSize() {
      const value = Number(this._elements.size?.value);
      return Number.isFinite(value) && value > 0 ? value : 0.004;
    }

    _setBrushSize(value) {
      const input = this._elements.size;
      if (!input) return;
      const min = Number(input.min) || 0.001;
      const max = Number(input.max) || 0.025;
      const step = Number(input.step) || 0.001;
      const clamped = clamp(Math.round(value / step) * step, min, max);
      input.value = String(Number(clamped.toFixed(4)));
      this._syncSizeReadout();
      this._paintStrokePreview();
    }

    _syncSizeReadout() {
      if (this._elements.sizeValue) {
        this._elements.sizeValue.textContent = `${(this._brushSize() * 100).toFixed(1)}%`;
      }
    }

    toggleBrush(force) {
      this._brushActive = force === undefined ? !this._brushActive : Boolean(force);
      if (!this._brushActive) this._strokeCancel();
      this.sync();
    }

    setPolarity(polarity) {
      this._polarity = polarity === 'dark' ? 'dark' : 'light';
      this.sync();
      this._paintStrokePreview();
    }

    toggleEye(force) {
      this._eyeOn = force === undefined ? !this._eyeOn : Boolean(force);
      if (this._eyeOn) this._maskBuster += 1;
      this.sync();
    }

    clearMask() {
      this._maskRequestGen += 1;
      if (this._maskController) {
        this._maskController.abort();
        this._maskController = null;
      }
      if (this._pendingOpticalController) {
        this._pendingOpticalController.abort();
        this._pendingOpticalController = null;
      }
      this._pendingOpticalKey = null;
      if (this._maskObjectUrl) {
        try {
          root.URL?.revokeObjectURL?.(this._maskObjectUrl);
        } catch (_) {}
        this._maskObjectUrl = null;
      }
      this._loadedCaptureId = null;
      if (this._mask) {
        this._mask.style.display = 'none';
        if (typeof this._mask.removeAttribute === 'function') this._mask.removeAttribute('src');
        else this._mask.src = '';
        if (this._mask.dataset) delete this._mask.dataset.src;
      }
    }

    _hideMaskImageOnly() {
      if (!this._mask) return;
      this._mask.style.display = 'none';
      if (typeof this._mask.removeAttribute === 'function') this._mask.removeAttribute('src');
      else this._mask.src = '';
      if (this._mask.dataset) delete this._mask.dataset.src;
    }

    _applyMaskBlob(captureId, want, blob) {
      if (!this._mask) return;
      if (this._maskObjectUrl) {
        try {
          root.URL?.revokeObjectURL?.(this._maskObjectUrl);
        } catch (_) {}
        this._maskObjectUrl = null;
      }
      const nextUrl = root.URL.createObjectURL(blob);
      this._maskObjectUrl = nextUrl;
      this._loadedCaptureId = captureId;
      if (this._mask.dataset) this._mask.dataset.src = want;
      this._mask.src = nextUrl;
      this._mask.style.display = 'block';
    }

    _loadMaskUrl(captureId, want) {
      if (!this._mask) return;
      const canFetchBlob = typeof root.fetch === 'function'
        && typeof root.AbortController === 'function'
        && typeof root.URL?.createObjectURL === 'function';
      if (!canFetchBlob) {
        if (this._mask.dataset) this._mask.dataset.src = want;
        this._mask.src = want;
        this._loadedCaptureId = captureId;
        this._mask.style.display = 'block';
        return;
      }
      if (this._maskController) {
        this._maskController.abort();
        this._maskController = null;
      }
      const gen = ++this._maskRequestGen;
      const controller = new root.AbortController();
      this._maskController = controller;
      if (this._mask.dataset) this._mask.dataset.src = want;
      root.fetch(want, {signal: controller.signal, cache: 'no-store'})
        .then(response => {
          if (!response || !response.ok) return null;
          return response.blob();
        })
        .then(blob => {
          if (!blob) return;
          if (gen !== this._maskRequestGen) return;
          if (!this._eyeOn || this._services.cropEditing() || this._selectionBusy) return;
          if (this._services.activeCapture() !== captureId) return;
          this._applyMaskBlob(captureId, want, blob);
        })
        .catch(() => {})
        .finally(() => {
          if (this._maskController === controller) this._maskController = null;
        });
    }

    schedulePendingOpticalRefresh(captureId) {
      if (!captureId || !this.state.optical_dust_detect) return;
      if (captureId !== this._services.activeCapture()) return;
      const model = 'ml';
      const pendingKey = `${captureId}:${model}`;
      if (this._pendingOpticalKey === pendingKey) return;
      if (this._pendingOpticalController) {
        this._pendingOpticalController.abort();
        this._pendingOpticalController = null;
      }
      this._pendingOpticalKey = pendingKey;
      const want = `/api/library/dust-mask.jpg?id=${encodeURIComponent(captureId)}&v=${++this._maskBuster}`;
      const canAbort = typeof root.AbortController === 'function';
      const controller = canAbort ? new root.AbortController() : null;
      this._pendingOpticalController = controller;
      if (typeof root.fetch !== 'function') {
        this._pendingOpticalController = null;
        return;
      }
      root.fetch(want, controller ? {signal: controller.signal, cache: 'no-store'} : {cache: 'no-store'})
        .then(response => {
          if (!response || !response.ok) return null;
          return typeof response.blob === 'function' ? response.blob() : null;
        })
        .then(blob => {
          if (controller?.signal?.aborted) return;
          if (this._services.activeCapture() !== captureId || !this.state.optical_dust_detect) return;
          const activeModel = 'ml';
          if (`${captureId}:${activeModel}` !== pendingKey) return;
          if (blob && this._eyeOn && !this._services.cropEditing() && typeof root.URL?.createObjectURL === 'function') {
            this._ensureLayers();
            this._applyMaskBlob(captureId, want, blob);
          }
          this._services.onOpticalDustReady?.(captureId);
        })
        .catch(() => {
          if (this._pendingOpticalKey === pendingKey) this._pendingOpticalKey = null;
        })
        .finally(() => {
          if (this._pendingOpticalController === controller) this._pendingOpticalController = null;
        });
    }

    refreshEye() {
      this._maskBuster += 1;
      this.sync();
    }

    _sendFeedback(eventName, extra = {}) {
      const captureId = this._services.activeCapture();
      if (!captureId) return;
      const body = JSON.stringify({
        id: captureId,
        events: [{
          event: eventName,
          tool: 'whole_frame',
          optical_dust_detect: Boolean(this.state.optical_dust_detect),
          optical_dust_model: this.state.optical_dust_model || 'ml',
          ...extra,
        }],
      });
      try {
        fetch('/api/library/dust-feedback', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body,
          keepalive: true,
        }).catch(() => {});
      } catch (_) {}
    }

    async undoStroke() {
      if (!Array.isArray(this.state.dust_strokes) || !this.state.dust_strokes.length) return;
      const popped = this.state.dust_strokes.pop();
      this._sendFeedback('undo', {undone_strokes: [popped]});
      this.sync();
      await this._commitAndRefresh();
    }

    async clearStrokes() {
      if (!Array.isArray(this.state.dust_strokes) || !this.state.dust_strokes.length) return;
      const removed = this.state.dust_strokes.slice();
      this.state.dust_strokes = [];
      this._sendFeedback('clear_all', {removed_strokes: removed});
      this.sync();
      await this._commitAndRefresh();
    }

    async _commitAndRefresh() {
      try {
        await Promise.resolve(this._services.commit());
      } finally {
        this.refreshEye();
      }
    }

    sync() {
      this._ensureLayers();
      const {autoDetect, modelSelect, brush, lightButton, darkButton, eye, undo, clear, strokeCount, hint} = this._elements;
      if (autoDetect) autoDetect.checked = Boolean(this.state.optical_dust_detect);
      if (modelSelect) {
        modelSelect.value = 'ml';
      }
      const strokes = Array.isArray(this.state.dust_strokes) ? this.state.dust_strokes : [];
      const brushOn = this.brushActive;
      const eyeOn = this._eyeOn;
      if (brush) {
        brush.classList.toggle('active', brushOn);
        brush.setAttribute('aria-pressed', brushOn ? 'true' : 'false');
      }
      if (lightButton) {
        lightButton.classList.toggle('active', this._polarity === 'light');
        lightButton.setAttribute('aria-pressed', this._polarity === 'light' ? 'true' : 'false');
      }
      if (darkButton) {
        darkButton.classList.toggle('active', this._polarity === 'dark');
        darkButton.setAttribute('aria-pressed', this._polarity === 'dark' ? 'true' : 'false');
      }
      if (eye) {
        eye.classList.toggle('active', eyeOn);
        eye.setAttribute('aria-pressed', eyeOn ? 'true' : 'false');
      }
      if (undo) undo.disabled = strokes.length === 0;
      if (clear) clear.disabled = strokes.length === 0;
      if (strokeCount) {
        strokeCount.textContent = strokes.length
          ? `${strokes.length} stroke${strokes.length === 1 ? '' : 's'}`
          : '';
      }
      if (hint) hint.hidden = !brushOn;
      this._syncSizeReadout();

      const captureId = this._services.activeCapture();
      const showBrush = brushOn && Boolean(captureId);
      this._canvas.style.display = showBrush ? 'block' : 'none';
      this._canvas.style.pointerEvents = (showBrush && !this._spaceDown) ? 'auto' : 'none';
      if (showBrush) {
        this._syncCanvasSize();
      }

      const hasAnyDust = Boolean(this.state.optical_dust_detect) || strokes.length > 0;
      const showEye = eyeOn && Boolean(captureId) && !this._services.cropEditing() && !this._selectionBusy && hasAnyDust;
      if (!showEye) {
        this._maskRequestGen += 1;
        if (this._maskController) {
          this._maskController.abort();
          this._maskController = null;
        }
        if (this._maskObjectUrl) {
          try {
            root.URL?.revokeObjectURL?.(this._maskObjectUrl);
          } catch (_) {}
          this._maskObjectUrl = null;
        }
        this._loadedCaptureId = null;
        this._hideMaskImageOnly();
      } else {
        if (this._loadedCaptureId !== captureId) {
          this._hideMaskImageOnly();
        }
        const want = `/api/library/dust-mask.jpg?id=${encodeURIComponent(captureId)}&v=${this._maskBuster}`;
        if (!this._mask.dataset || this._mask.dataset.src !== want) {
          this._loadMaskUrl(captureId, want);
        }
      }
    }

    _ensureLayers() {
      const host = this._elements.imageFrame;
      if (!this._mask) {
        const mask = document.createElement('img');
        mask.id = 'dustMaskLayer';
        mask.className = 'dust-mask-layer';
        mask.alt = '';
        mask.draggable = false;
        host.append(mask);
        this._mask = mask;
      }
      if (!this._canvas) {
        const canvas = document.createElement('canvas');
        canvas.id = 'dustBrushLayer';
        canvas.className = 'dust-brush-layer';
        canvas.addEventListener('pointerdown', event => this._strokeStart(event));
        canvas.addEventListener('pointermove', event => this._strokeMove(event));
        canvas.addEventListener('pointerup', event => this._strokeEnd(event));
        canvas.addEventListener('pointercancel', () => this._strokeCancel());
        canvas.addEventListener('pointerleave', () => {
          this._hover = null;
          this._paintStrokePreview();
        });
        canvas.addEventListener('contextmenu', event => event.preventDefault());
        canvas.addEventListener('wheel', event => this._onWheel(event), {passive: false});
        host.append(canvas);
        this._canvas = canvas;
      }
    }

    _syncCanvasSize() {
      if (!this._canvas || this._canvas.style.display === 'none') return;
      const host = this._elements.imageFrame;
      const width = host.clientWidth || 0;
      const height = host.clientHeight || 0;
      if (width <= 0 || height <= 0) return;
      const ratio = Math.min(root.devicePixelRatio || 1, 2);
      const targetW = Math.max(1, Math.round(width * ratio));
      const targetH = Math.max(1, Math.round(height * ratio));
      if (this._canvas.width !== targetW || this._canvas.height !== targetH) {
        this._canvas.width = targetW;
        this._canvas.height = targetH;
      }
      this._paintStrokePreview();
    }

    _geometryParams() {
      const geometry = this._services.displayedGeometry() || {};
      const cropGeometry = this._services.cropGeometry() || {};
      const crop = Array.isArray(cropGeometry.real_crop) && cropGeometry.real_crop.length === 4
        ? cropGeometry.real_crop.map(Number)
        : [0, 0, 1, 1];
      const turns = ((Math.round(Number(geometry.quarter_turns) || 0) % 4) + 4) % 4;
      const sourceShape = Array.isArray(cropGeometry.source_shape) && cropGeometry.source_shape.length === 2
        ? cropGeometry.source_shape.map(Number)
        : [this._elements.imageFrame.clientHeight || 1, this._elements.imageFrame.clientWidth || 1];
      const rawH = Math.max(1, sourceShape[0]);
      const rawW = Math.max(1, sourceShape[1]);
      const sourceHeight = turns % 2 === 0 ? rawH : rawW;
      const sourceWidth = turns % 2 === 0 ? rawW : rawH;
      const outputShape = Array.isArray(cropGeometry.output_shape) && cropGeometry.output_shape.length === 2
        ? cropGeometry.output_shape.map(Number)
        : [sourceHeight, sourceWidth];
      const outputHeight = Math.max(1, outputShape[0]);
      const outputWidth = Math.max(1, outputShape[1]);
      const radians = (Number(geometry.rotation) || 0) * Math.PI / 180;
      return {
        crop,
        turns,
        rawW,
        rawH,
        sourceWidth,
        sourceHeight,
        outputWidth,
        outputHeight,
        cos: Math.cos(radians),
        sin: Math.sin(radians),
        flipH: Boolean(geometry.flip_horizontal),
        flipV: Boolean(geometry.flip_vertical),
      };
    }

    /** Exact match to nkcolor_webui/render/geometry.py:displayed_point_to_raw. */
    _displayToScan(u, v) {
      const g = this._geometryParams();
      const [left, top, right, bottom] = g.crop;
      const displayX = (left + u * (right - left)) * g.outputWidth;
      const displayY = (top + v * (bottom - top)) * g.outputHeight;
      const dx = displayX - g.outputWidth / 2;
      const dy = displayY - g.outputHeight / 2;
      let rawX = (g.cos * dx + g.sin * dy + g.sourceWidth / 2) / g.sourceWidth;
      let rawY = (-g.sin * dx + g.cos * dy + g.sourceHeight / 2) / g.sourceHeight;
      if (g.flipH) rawX = 1 - rawX;
      if (g.flipV) rawY = 1 - rawY;
      for (let k = 0; k < g.turns; k++) {
        const nx = 1 - rawY;
        const ny = rawX;
        rawX = nx;
        rawY = ny;
      }
      if (!Number.isFinite(rawX) || !Number.isFinite(rawY)) return null;
      return [clamp(rawX, 0, 1), clamp(rawY, 0, 1)];
    }

    /** Exact inverse of _displayToScan: raw scan (0..1) -> canvas pixels. */
    _scanToCanvas(sx, sy) {
      const g = this._geometryParams();
      let x = sx;
      let y = sy;
      for (let k = 0; k < g.turns; k++) {
        const nx = y;
        const ny = 1 - x;
        x = nx;
        y = ny;
      }
      if (g.flipV) y = 1 - y;
      if (g.flipH) x = 1 - x;
      const px = x * g.sourceWidth - g.sourceWidth / 2;
      const py = y * g.sourceHeight - g.sourceHeight / 2;
      const dx = g.cos * px - g.sin * py;
      const dy = g.sin * px + g.cos * py;
      const displayX = dx + g.outputWidth / 2;
      const displayY = dy + g.outputHeight / 2;
      const [left, top, right, bottom] = g.crop;
      const u = (displayX / g.outputWidth - left) / Math.max(right - left, 1e-9);
      const v = (displayY / g.outputHeight - top) / Math.max(bottom - top, 1e-9);
      if (!Number.isFinite(u) || !Number.isFinite(v)) return null;
      return [u * this._canvas.width, v * this._canvas.height];
    }

    /** Radius in canvas backing pixels matching server rasterize_strokes. */
    _radiusCanvasPx(sizeFraction) {
      const g = this._geometryParams();
      const [left, , right] = g.crop;
      const visibleOutputW = Math.max(1, (right - left) * g.outputWidth);
      const rawRadius = (sizeFraction * Math.max(g.rawW, g.rawH)) / 2;
      return Math.max(2, rawRadius * (this._canvas.width / visibleOutputW));
    }

    _eventUV(event) {
      const rect = this._canvas.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return null;
      const u = (event.clientX - rect.left) / rect.width;
      const v = (event.clientY - rect.top) / rect.height;
      if (u < 0 || v < 0 || u > 1 || v > 1) return null;
      return [u, v];
    }

    _onWheel(event) {
      if (!this.brushActive || this._spaceDown || event.ctrlKey) return;
      const scale = event.deltaMode === 1 ? 33 : (event.deltaMode === 2 ? 300 : 1);
      const dy = event.deltaY * scale;
      if (!dy) return;
      event.preventDefault();
      event.stopPropagation();
      const input = this._elements.size;
      const step = Number(input?.step) || 0.001;
      const dir = dy < 0 ? 1 : -1;
      const steps = Math.max(1, Math.round(Math.abs(dy) / 100));
      this._setBrushSize(this._brushSize() + dir * steps * step);
    }

    _onKeyDown(event) {
      if (event.code === 'Space' && this.brushActive && !this._stroke) {
        this._spaceDown = true;
        if (this._canvas) this._canvas.style.pointerEvents = 'none';
        return;
      }
      if (!this.brushActive) return;
      const tag = event.target?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (event.key === 'Escape') {
        event.preventDefault();
        this.toggleBrush(false);
      } else if (event.key === '[') {
        event.preventDefault();
        this._setBrushSize(this._brushSize() - 0.001);
      } else if (event.key === ']') {
        event.preventDefault();
        this._setBrushSize(this._brushSize() + 0.001);
      }
    }

    _onKeyUp(event) {
      if (event.code === 'Space' && this._spaceDown) {
        this._spaceDown = false;
        this.sync();
      }
    }

    _strokeStart(event) {
      if (!this.brushActive || this._spaceDown || event.altKey || event.button === 1) return;
      if (event.button !== 0 && event.button !== 2) return;
      const uv = this._eventUV(event);
      if (!uv) return;
      const point = this._displayToScan(uv[0], uv[1]);
      if (!point) return;
      event.preventDefault();
      event.stopPropagation();
      this._canvas.setPointerCapture?.(event.pointerId);
      this._hover = {u: uv[0], v: uv[1], erase: event.button === 2};
      this._stroke = {
        points: [point],
        size: this._brushSize(),
        erase: event.button === 2,
        ...(event.button !== 2 && this._polarity === 'dark' ? {polarity: 'dark'} : {}),
      };
      this._paintStrokePreview();
    }

    _strokeMove(event) {
      const uv = this._eventUV(event);
      if (uv) {
        this._hover = {u: uv[0], v: uv[1], erase: this._stroke ? this._stroke.erase : (event.buttons === 2)};
      } else {
        this._hover = null;
      }
      if (!this._stroke) {
        if (this.brushActive) this._paintStrokePreview();
        return;
      }
      if (!uv) return;
      const point = this._displayToScan(uv[0], uv[1]);
      if (!point) return;
      const points = this._stroke.points;
      const last = points[points.length - 1];
      const minStep = Math.max(this._stroke.size / 6, 1e-4);
      if (Math.hypot(point[0] - last[0], point[1] - last[1]) >= minStep) {
        points.push(point);
      }
      this._paintStrokePreview();
    }

    async _strokeEnd(event) {
      if (!this._stroke) return;
      if (event && event.pointerId !== undefined) {
        try { this._canvas.releasePointerCapture?.(event.pointerId); } catch {}
      }
      const stroke = this._stroke;
      this._stroke = null;
      if (stroke.points.length < 1) {
        this._paintStrokePreview();
        return;
      }
      if (!Array.isArray(this.state.dust_strokes)) this.state.dust_strokes = [];
      this.state.dust_strokes.push(stroke);
      this._sendFeedback(stroke.erase ? 'erase' : 'paint', {stroke});
      this.sync();
      await this._commitAndRefresh();
    }

    _strokeCancel() {
      this._stroke = null;
      this._hover = null;
      this._paintStrokePreview();
    }

    _drawPath(context, stroke, style, lineWidthScale = 1) {
      const points = stroke.points || [];
      if (!points.length) return;
      const radius = this._radiusCanvasPx(Number(stroke.size) || 0.02) * lineWidthScale;
      const mapped = [];
      for (const [sx, sy] of points) {
        const pt = this._scanToCanvas(sx, sy);
        if (pt) mapped.push(pt);
      }
      if (!mapped.length) return;
      context.save();
      context.lineCap = 'round';
      context.lineJoin = 'round';
      context.lineWidth = Math.max(2, radius * 2);
      context.strokeStyle = style;
      context.fillStyle = style;
      if (mapped.length === 1) {
        context.beginPath();
        context.arc(mapped[0][0], mapped[0][1], Math.max(1, radius), 0, 2 * Math.PI);
        context.fill();
      } else {
        context.beginPath();
        context.moveTo(mapped[0][0], mapped[0][1]);
        for (let i = 1; i < mapped.length; i++) context.lineTo(mapped[i][0], mapped[i][1]);
        context.stroke();
      }
      context.restore();
    }

    _paintStrokePreview() {
      const canvas = this._canvas;
      if (!canvas || canvas.style.display === 'none') return;
      const context = canvas.getContext('2d');
      context.clearRect(0, 0, canvas.width, canvas.height);

      // Live ephemeral stroke only while dragging; committed results show in
      // the real mask overlay once healed.
      if (this._stroke) {
        const color = this._stroke.erase
          ? 'rgba(255,90,90,0.45)'
          : (this._stroke.polarity === 'dark' ? 'rgba(64,196,255,0.45)' : 'rgba(110,255,140,0.45)');
        this._drawPath(context, this._stroke, color);
      }

      // Crisp cursor ring (scales naturally with #imageStage zoom).
      if (this._hover && this.brushActive) {
        const cx = this._hover.u * canvas.width;
        const cy = this._hover.v * canvas.height;
        const radius = this._radiusCanvasPx(this._brushSize());
        context.save();
        context.beginPath();
        context.arc(cx, cy, radius, 0, 2 * Math.PI);
        context.strokeStyle = 'rgba(0,0,0,0.75)';
        context.lineWidth = 3;
        context.stroke();
        context.strokeStyle = this._hover.erase
          ? 'rgba(255,100,100,0.95)'
          : (this._polarity === 'dark' ? 'rgba(76,195,255,0.95)' : 'rgba(120,255,150,0.95)');
        context.lineWidth = 1.5;
        context.stroke();
        context.restore();
      }
    }
  }

  root.NkcolorEditHealFeature = Object.freeze({EditHealFeature});
})(typeof globalThis !== 'undefined' ? globalThis : this);
