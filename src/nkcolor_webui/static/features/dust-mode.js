(function (global) {
  'use strict';

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  class DustModeFeature {
    constructor(options) {
      this.state = options.state;
      this.services = options.services;
      this.elements = options.elements;
      this.active = false;
      this._plan = null;
      this._tileIndex = 0;
      this._visited = new Set();
      this._tileCache = new Map();       // index -> {meta, cleanImageData, densityU16, detectedMask?, hasDetected?}
      this._inflight = new Map();        // index -> Promise
      this._current = null;              // {meta, cleanImageData, densityU16, detectedMask?, hasDetected?, mask, lightMask, darkMask}

      // Toggle vs hold states (buttons toggle; Q/C/E/F/\ hotkeys hold; Shift holds erase).
      this._polarity = 'light'; // 'light' | 'dark'
      this._maskToggle = false;
      this._maskHold = false;
      this._contrastToggle = false;
      this._contrastHold = false;
      this._sourceToggle = false;
      this._sourceHold = false;
      this._eraseHold = false;
      this._nativeCursorActive = false;
      this._lastCursorCss = '';
      this._cursorUrlCache = new Map();
      this._maskOverlayCanvas = null;
      this._maskOverlayDirty = true;
      this._mlLabel = 'ML v6';

      this._undoStack = []; // each entry: {type: 'push', count} | {type: 'replace', prevStrokes}
      this._stroke = null;
      this._cursor = null;
      this._saveTimer = null;
      this._feedbackQueue = [];
      this._feedbackTimer = null;
      this._captureId = null;
      this._onKeyDown = (e) => this._handleKeyDown(e);
      this._onKeyUp = (e) => this._handleKeyUp(e);
      this._onBlur = () => this._clearHoldStates();
      this._onResize = () => this._fitCanvasWrap();
    }

    setMlLabel(label) {
      if (typeof label === 'string' && label.trim()) {
        this._mlLabel = label.trim();
      }
    }

    _isMaskVisible() {
      return this._maskToggle || this._maskHold;
    }

    _isContrastActive() {
      return this._contrastToggle || this._contrastHold;
    }

    _isSourcePeekActive() {
      return this._sourceToggle || this._sourceHold;
    }

    bind() {
      const el = this.elements;
      if (el.openButton) {
        el.openButton.addEventListener('click', () => {
          if (this.active) this.exit();
          else this.enter();
        });
      }
      if (el.prevButton) el.prevButton.addEventListener('click', () => this.step(-1));
      if (el.nextButton) el.nextButton.addEventListener('click', () => this.step(1));
      if (el.doneButton) el.doneButton.addEventListener('click', () => this.exit());
      if (el.autoDetectCheckbox) {
        el.autoDetectCheckbox.checked = Boolean(this.state.optical_dust_detect);
        el.autoDetectCheckbox.addEventListener('change', () => {
          this.state.optical_dust_detect = Boolean(el.autoDetectCheckbox.checked);
          el.autoDetectCheckbox.blur();
          this.services.syncDustCount?.();
          this._recordFeedback('toggle_auto_detect', {enabled: this.state.optical_dust_detect});
          const isMl = (this.state.optical_dust_model || 'ml') === 'ml';
          if (this.active && this._current) {
            if (isMl && this.state.optical_dust_detect && !this._current.serverAutoMask) {
              this._tileCache.clear();
              this._inflight.clear();
              this.goToTile(this._tileIndex);
            } else {
              this._recomputeTileHeal();
              if (this.state.optical_dust_detect) this._prefetchNextTile(this._tileIndex);
            }
          }
          this._scheduleAsyncSave();
        });
      }
      if (el.modelSelect) {
        el.modelSelect.value = this.state.optical_dust_model === 'heuristic' ? 'heuristic' : 'ml';
        el.modelSelect.addEventListener('change', () => {
          this.state.optical_dust_model = el.modelSelect.value === 'heuristic' ? 'heuristic' : 'ml';
          el.modelSelect.blur();
          this.services.syncDustCount?.();
          this._recordFeedback('change_optical_model', {
            optical_dust_model: this.state.optical_dust_model,
          });
          this._tileCache.clear();
          this._inflight.clear();
          if (this.active && this._plan) {
            this.goToTile(this._tileIndex);
          }
          this._scheduleAsyncSave();
        });
      }
      if (el.lightButton) {
        el.lightButton.addEventListener('click', () => this._setPolarity('light'));
      }
      if (el.darkButton) {
        el.darkButton.addEventListener('click', () => this._setPolarity('dark'));
      }
      if (el.contrastButton) {
        el.contrastButton.addEventListener('click', () => {
          this._contrastToggle = !this._contrastToggle;
          this._syncButtonStates();
          this._renderImageCanvas();
        });
      }
      if (el.sourceButton) {
        el.sourceButton.addEventListener('click', () => {
          this._sourceToggle = !this._sourceToggle;
          this._syncButtonStates();
          this._renderImageCanvas();
        });
      }
      if (el.maskButton) {
        el.maskButton.addEventListener('click', () => {
          this._maskToggle = !this._maskToggle;
          this._syncButtonStates();
          this._renderOverlay();
        });
      }
      if (el.undoButton) {
        el.undoButton.addEventListener('click', () => this.undo());
      }
      if (el.clearButton) {
        el.clearButton.addEventListener('click', () => this.clearCurrentTile());
      }
      if (el.sizeInput) {
        el.sizeInput.addEventListener('input', () => {
          this._syncSizeLabel();
          this._refreshCursorOverlay();
        });
        el.sizeInput.addEventListener('change', () => el.sizeInput.blur());
      }
      if (el.overlayCanvas) {
        const c = el.overlayCanvas;
        c.addEventListener('pointerdown', (e) => this._pointerDown(e));
        c.addEventListener('pointermove', (e) => this._pointerMove(e));
        c.addEventListener('pointerup', (e) => this._pointerUp(e));
        c.addEventListener('pointercancel', (e) => this._pointerUp(e));
        c.addEventListener('pointerleave', () => {
          this._cursor = null;
          if (!this._nativeCursorActive) this._renderOverlay();
        });
        c.addEventListener('contextmenu', (e) => e.preventDefault());
        c.addEventListener('wheel', (e) => this._onWheel(e), {passive: false});
      }
    }

    _setPolarity(polarity) {
      this._polarity = polarity === 'dark' ? 'dark' : 'light';
      this._syncButtonStates();
      this._refreshCursorOverlay();
    }

    _refreshCursorOverlay() {
      const wasNative = this._nativeCursorActive;
      this._updateCursor();
      if (!this._nativeCursorActive || !wasNative) {
        this._renderOverlay();
      }
    }

    _syncButtonStates() {
      const el = this.elements;
      if (el.lightButton) el.lightButton.classList.toggle('active', this._polarity === 'light');
      if (el.darkButton) el.darkButton.classList.toggle('active', this._polarity === 'dark');
      if (el.maskButton) el.maskButton.classList.toggle('active', this._isMaskVisible());
      if (el.contrastButton) el.contrastButton.classList.toggle('active', this._isContrastActive());
      if (el.sourceButton) el.sourceButton.classList.toggle('active', this._isSourcePeekActive());
    }

    _updateCursor() {
      const canvas = this.elements.overlayCanvas;
      if (!canvas) {
        this._nativeCursorActive = false;
        this._lastCursorCss = '';
        return;
      }
      if (!this._current || !this._current.meta || !canvas.width) {
        if (canvas.style && this._lastCursorCss !== 'crosshair') {
          canvas.style.cursor = 'crosshair';
          this._lastCursorCss = 'crosshair';
        }
        this._nativeCursorActive = false;
        return;
      }
      const rect = typeof canvas.getBoundingClientRect === 'function'
        ? canvas.getBoundingClientRect()
        : null;
      const parentWidth = parseFloat(canvas.parentElement?.style?.width || '');
      const displayWidth = rect && rect.width > 0
        ? rect.width
        : (Number.isFinite(parentWidth) && parentWidth > 0 ? parentWidth : canvas.width);
      const cssScale = displayWidth / Math.max(1, canvas.width);
      const longEdge = Math.max(this._current.meta.full_width, this._current.meta.full_height);
      const tileRadius = Math.max(2, this._brushSize() * longEdge * 0.5);
      const cssRadius = Math.max(2, tileRadius * cssScale);
      const r = Math.max(2, Math.round(cssRadius * 2) / 2);
      const half = Math.ceil(r) + 3;
      const size = half * 2 + 1;
      const mode = (this._eraseHold || Boolean(this._stroke && this._stroke.erase))
        ? 'erase'
        : (this._polarity === 'dark' ? 'dark' : 'light');

      if (size <= 124 && typeof document !== 'undefined' && typeof document.createElement === 'function') {
        const key = `${mode}:${size}:${r}`;
        let url = this._cursorUrlCache.get(key);
        if (!url) {
          const cursorCanvas = document.createElement('canvas');
          cursorCanvas.width = size;
          cursorCanvas.height = size;
          const cctx = cursorCanvas && typeof cursorCanvas.getContext === 'function'
            ? cursorCanvas.getContext('2d')
            : null;
          if (cctx && typeof cursorCanvas.toDataURL === 'function') {
            const center = half + 0.5;
            cctx.clearRect(0, 0, size, size);
            cctx.beginPath();
            cctx.arc(center, center, r, 0, Math.PI * 2);
            cctx.lineWidth = 2.2;
            cctx.strokeStyle = 'rgba(0,0,0,0.82)';
            cctx.stroke();
            cctx.lineWidth = 1.25;
            if (mode === 'erase') {
              if (typeof cctx.setLineDash === 'function') cctx.setLineDash([4, 3]);
              cctx.strokeStyle = '#ff6b6b';
            } else if (mode === 'dark') {
              cctx.strokeStyle = '#5cc8ff';
            } else {
              cctx.strokeStyle = 'rgba(255,255,255,0.95)';
            }
            cctx.stroke();
            url = cursorCanvas.toDataURL('image/png') || '';
            if (url) {
              if (this._cursorUrlCache.size >= 64) {
                const oldest = this._cursorUrlCache.keys().next().value;
                this._cursorUrlCache.delete(oldest);
              }
              this._cursorUrlCache.set(key, url);
            }
          }
        }
        if (url) {
          const css = `url("${url}") ${half} ${half}, crosshair`;
          if (canvas.style && this._lastCursorCss !== css) {
            canvas.style.cursor = css;
            this._lastCursorCss = css;
          }
          this._nativeCursorActive = true;
          return;
        }
      }

      if (canvas.style && this._lastCursorCss !== 'crosshair') {
        canvas.style.cursor = 'crosshair';
        this._lastCursorCss = 'crosshair';
      }
      this._nativeCursorActive = false;
    }

    _ensureMaskOverlayCanvas(width, height) {
      if (!this._current || (!this._current.lightMask && !this._current.darkMask)) return null;
      if (typeof document === 'undefined' || typeof document.createElement !== 'function') return null;
      if (!this._maskOverlayCanvas) {
        const created = document.createElement('canvas');
        if (!created || typeof created.getContext !== 'function') return null;
        this._maskOverlayCanvas = created;
        this._maskOverlayDirty = true;
      this._mlLabel = 'ML v6';
      }
      const oc = this._maskOverlayCanvas;
      if (oc.width !== width || oc.height !== height) {
        oc.width = width;
        oc.height = height;
        this._maskOverlayDirty = true;
      this._mlLabel = 'ML v6';
      }
      if (this._maskOverlayDirty) {
        const octx = oc.getContext('2d');
        if (!octx || typeof octx.createImageData !== 'function') return null;
        const img = octx.createImageData(width, height);
        const d = img.data;
        const lm = this._current.lightMask;
        const dm = this._current.darkMask;
        const len = width * height;
        for (let i = 0; i < len; i++) {
          if (dm && dm[i]) {
            const p = i << 2;
            d[p] = 48;
            d[p + 1] = 176;
            d[p + 2] = 255;
            d[p + 3] = 190;
          } else if (lm && lm[i]) {
            const p = i << 2;
            d[p] = 255;
            d[p + 1] = 48;
            d[p + 2] = 48;
            d[p + 3] = 175;
          }
        }
        octx.putImageData(img, 0, 0);
        this._maskOverlayDirty = false;
      }
      return oc;
    }

    _brushSize() {
      const v = Number(this.elements.sizeInput?.value);
      return Number.isFinite(v) && v > 0 ? v : 0.004;
    }

    _setBrushSize(value) {
      const input = this.elements.sizeInput;
      if (!input) return;
      const min = Number(input.min) || 0.001;
      const max = Number(input.max) || 0.025;
      const clamped = clamp(Math.round(value * 10000) / 10000, min, max);
      input.value = String(clamped);
      const mainSize = document.getElementById('dustBrushSize');
      if (mainSize) mainSize.value = input.value;
      this._syncSizeLabel();
      this._refreshCursorOverlay();
    }

    _syncSizeLabel() {
      if (this.elements.sizeValue) {
        this.elements.sizeValue.textContent = `${(this._brushSize() * 100).toFixed(1)}%`;
      }
    }

    _clearHoldStates() {
      const hadMask = this._maskHold;
      const hadContrast = this._contrastHold;
      const hadSource = this._sourceHold;
      const hadErase = this._eraseHold;
      this._maskHold = false;
      this._contrastHold = false;
      this._sourceHold = false;
      this._eraseHold = false;
      if (hadMask || hadContrast || hadSource || hadErase) {
        this._syncButtonStates();
        const wasNative = this._nativeCursorActive;
        if (hadErase) this._updateCursor();
        if (hadContrast || hadSource) this._renderImageCanvas();
        if (hadMask || (hadErase && (!this._nativeCursorActive || !wasNative))) this._renderOverlay();
      }
    }

    async enter() {
      const captureId = this.services.activeCaptureId?.();
      if (!captureId || this.active) return;

      const mainSize = document.getElementById('dustBrushSize');
      if (mainSize && this.elements.sizeInput) {
        this.elements.sizeInput.value = mainSize.value;
      }
      this._syncSizeLabel();

      this.active = true;
      this._captureId = captureId;
      this._tileCache.clear();
      this._inflight.clear();
      this._visited.clear();
      this._undoStack = [];
      this._tileIndex = 0;
      this._tileCache.clear();
      this._inflight.clear();
      this._current = null;
      this._maskToggle = false;
      this._maskHold = false;
      this._contrastHold = false;
      this._sourceToggle = false;
      this._sourceHold = false;
      this._eraseHold = false;
      this._maskOverlayDirty = true;
      this._mlLabel = 'ML v6';
      if (this.elements.autoDetectCheckbox) {
        this.elements.autoDetectCheckbox.checked = Boolean(this.state.optical_dust_detect);
      }
      if (this.elements.modelSelect) {
        this.elements.modelSelect.value = this.state.optical_dust_model === 'heuristic' ? 'heuristic' : 'ml';
      }
      this._syncButtonStates();
      if (this.elements.openButton) this.elements.openButton.classList.add('active');
      if (this.elements.overlay) this.elements.overlay.hidden = false;
      window.addEventListener('keydown', this._onKeyDown, true);
      window.addEventListener('keyup', this._onKeyUp, true);
      window.addEventListener('blur', this._onBlur);
      window.addEventListener('resize', this._onResize);

      if (this.elements.statusText) {
        this.elements.statusText.textContent = 'Planning full-res tiles…';
      }

      try {
        const resp = await fetch('/api/library/dust-tiles/plan', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            id: captureId,
            geometry: this.state.geometry || {},
            target_size: 1000,
          }),
        });
        if (!resp.ok) throw new Error(`Plan failed (${resp.status})`);
        this._plan = await resp.json();
        this._buildMiniGrid();
        await this.goToTile(0);
      } catch (err) {
        if (this.elements.statusText) {
          this.elements.statusText.textContent = `Error: ${err.message}`;
        }
      }
    }

    _tileContext() {
      const meta = this._current?.meta;
      if (!meta) return {tile_index: this._tileIndex};
      return {
        tile_index: this._tileIndex,
        tile_row: meta.row,
        tile_col: meta.col,
        raw_rect: Array.isArray(meta.raw_rect) ? meta.raw_rect : [0, 0, 0, 0],
        tile_size: [meta.width, meta.height],
        full_size: [meta.full_width, meta.full_height],
      };
    }

    _recordFeedback(eventName, extra = {}) {
      if (!this._captureId) return;
      this._feedbackQueue.push({
        event: eventName,
        tool: 'dust_mode',
        optical_dust_detect: Boolean(this.state.optical_dust_detect),
        optical_dust_model: this.state.optical_dust_model || 'ml',
        tile_auto_detect: Boolean(this.state.optical_dust_detect),
        ...this._tileContext(),
        ...extra,
      });
      if (this._feedbackQueue.length >= 16) {
        this._flushFeedback(false);
        return;
      }
      if (!this._feedbackTimer) {
        this._feedbackTimer = setTimeout(() => {
          this._feedbackTimer = null;
          this._flushFeedback(false);
        }, 600);
      }
    }

    _flushFeedback(keepalive = false) {
      if (this._feedbackTimer) {
        clearTimeout(this._feedbackTimer);
        this._feedbackTimer = null;
      }
      if (!this._captureId || !this._feedbackQueue.length) return;
      const events = this._feedbackQueue.splice(0, this._feedbackQueue.length);
      const body = JSON.stringify({id: this._captureId, events});
      try {
        fetch('/api/library/dust-feedback', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body,
          keepalive: Boolean(keepalive),
        }).catch(() => {});
      } catch (_) {}
    }

    _recordCurrentTileDone() {
      if (!this._current) return;
      const strokes = Array.isArray(this.state.dust_strokes) ? this.state.dust_strokes : [];
      const kept = strokes.filter((s) => this._strokeIntersectsCurrentTile(s));
      this._recordFeedback('tile_done', {kept_strokes: kept});
    }

    async exit() {
      if (!this.active) return;
      this._recordCurrentTileDone();
      this._flushFeedback(true);
      this.active = false;
      window.removeEventListener('keydown', this._onKeyDown, true);
      window.removeEventListener('keyup', this._onKeyUp, true);
      window.removeEventListener('blur', this._onBlur);
      window.removeEventListener('resize', this._onResize);
      this._clearHoldStates();
      if (this.elements.overlay) this.elements.overlay.hidden = true;
      if (this.elements.openButton) this.elements.openButton.classList.remove('active');
      if (this._saveTimer) {
        clearTimeout(this._saveTimer);
        this._saveTimer = null;
      }
      this._tileCache.clear();
      this._inflight.clear();
      this._current = null;

      await this.services.onExitDustMode?.();
    }

    _buildMiniGrid() {
      const container = this.elements.miniGrid;
      if (!container || !this._plan) return;
      container.innerHTML = '';
      container.style.gridTemplateColumns = `repeat(${this._plan.cols}, 1fr)`;
      for (const tile of this._plan.tiles) {
        const cell = document.createElement('button');
        cell.type = 'button';
        cell.className = 'dust-grid-cell';
        cell.title = `Tile ${tile.index + 1} (${tile.row + 1}, ${tile.col + 1})`;
        cell.dataset.index = String(tile.index);
        cell.addEventListener('click', () => this.goToTile(tile.index));
        container.appendChild(cell);
      }
      this._updateMiniGrid();
    }

    _updateMiniGrid() {
      const container = this.elements.miniGrid;
      if (!container || !this._plan) return;
      for (const cell of container.children) {
        const idx = Number(cell.dataset.index);
        cell.classList.toggle('current', idx === this._tileIndex);
        cell.classList.toggle('visited', this._visited.has(idx));
      }
      if (this.elements.counterText) {
        this.elements.counterText.textContent = `Tile ${this._tileIndex + 1} / ${this._plan.count}`;
      }
      if (this.elements.prevButton) this.elements.prevButton.disabled = this._tileIndex <= 0;
      if (this.elements.nextButton) {
        this.elements.nextButton.disabled = this._tileIndex >= this._plan.count - 1;
      }
    }

    _editPayloadForTile() {
      return {
        curves: this.state.curves,
        density_curves: this.state.density_curves,
        matrix: this.state.matrix,
        shadow_rolloff: this.state.shadow_rolloff === true,
        analysis_rect: this.state.analysis_rect,
        cms: this.state.cms,
        highlight_recovery: this.state.highlight_recovery,
        highlight_recovery_knee: this.state.highlight_recovery_knee,
        enhancement: this.state.enhancement,
        inversion_balance: this.state.inversion_balance,
        ls5000_black: this.state.ls5000_black,
        output: this.state.output,
        geometry: this.state.geometry,
        optical_dust_detect: Boolean(this.state.optical_dust_detect),
        optical_dust_model: this.state.optical_dust_model || 'ml',
      };
    }

    async _fetchTile(index) {
      if (this._tileCache.has(index)) return this._tileCache.get(index);
      if (this._inflight.has(index)) return this._inflight.get(index);

      const promise = (async () => {
        const resp = await fetch('/api/library/dust-tiles/tile', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            id: this._captureId,
            index,
            geometry: this.state.geometry || {},
            edit: this._editPayloadForTile(),
            target_size: 1000,
          }),
        });
        if (!resp.ok) throw new Error(`Tile ${index} failed (${resp.status})`);
        const buf = await resp.arrayBuffer();
        const {
          meta,
          rgbBlob,
          densityU16,
          autoMask,
          autoMaskModel,
        } = global.DustTileEngine.parseTilePacket(buf);

        const bitmap = await createImageBitmap(rgbBlob);
        const off = document.createElement('canvas');
        off.width = meta.width;
        off.height = meta.height;
        const ctx = off.getContext('2d');
        ctx.drawImage(bitmap, 0, 0);
        bitmap.close();
        const cleanImageData = ctx.getImageData(0, 0, meta.width, meta.height);

        const entry = {
          meta,
          cleanImageData,
          densityU16,
          serverAutoMask: autoMask || null,
          autoMaskModel: autoMaskModel || 'heuristic',
        };
        this._tileCache.set(index, entry);
        if (this._tileCache.size > 8) {
          const oldest = this._tileCache.keys().next().value;
          if (oldest !== this._tileIndex) this._tileCache.delete(oldest);
        }
        return entry;
      })();

      this._inflight.set(index, promise);
      try {
        return await promise;
      } finally {
        this._inflight.delete(index);
      }
    }

    _ensureEntryDetectedMask(entry) {
      if (!entry) return {detectedMask: null, hasDetected: false};
      const model = this.state.optical_dust_model === 'heuristic' ? 'heuristic' : 'ml';
      if (!entry.detectedMask) {
        if (model === 'ml') {
          if (!entry.serverAutoMask) {
            return {detectedMask: null, hasDetected: false};
          }
          entry.detectedMask = entry.serverAutoMask;
          entry.hasDetected = entry.serverAutoMask.indexOf(1) !== -1;
        } else {
          const mask = global.DustTileEngine.detectTileMask(entry.densityU16, entry.meta);
          entry.detectedMask = mask;
          entry.hasDetected = mask.indexOf(1) !== -1;
        }
      }
      return {detectedMask: entry.detectedMask, hasDetected: Boolean(entry.hasDetected)};
    }

    _prefetchNextTile(currentIndex) {
      if (!this.active || !this._plan) return;
      const nextIdx = currentIndex + 1;
      if (nextIdx >= this._plan.count) return;
      this._fetchTile(nextIdx)
        .then((entry) => {
          if (!this.active || !this.state.optical_dust_detect || entry.detectedMask) {
            return;
          }
          // Pre-run auto-detect on the next tile ahead of time so stepping forward is instant.
          setTimeout(() => {
            if (!this.active || !this.state.optical_dust_detect || entry.detectedMask) {
              return;
            }
            this._ensureEntryDetectedMask(entry);
          }, 0);
        })
        .catch(() => {});
    }

    async goToTile(index) {
      if (!this.active || !this._plan) return;
      const clamped = clamp(index, 0, this._plan.count - 1);
      if (this._current && clamped !== this._tileIndex) {
        this._recordCurrentTileDone();
      }
      this._tileIndex = clamped;
      this._visited.add(clamped);
      this._updateMiniGrid();

      const t0 = performance.now();
      const cached = this._tileCache.has(clamped);
      if (!cached && this.elements.statusText) {
        this.elements.statusText.textContent = `Loading tile ${clamped + 1}…`;
      }

      try {
        const entry = await this._fetchTile(clamped);
        if (!this.active || this._tileIndex !== clamped) return;
        this._current = {
          ...entry,
          mask: null,
          lightMask: null,
          darkMask: null,
          healedImageData: entry.cleanImageData,
          boostedCleanData: null,
          boostedHealedData: null,
        };
        this._maskOverlayDirty = true;
      this._mlLabel = 'ML v6';
        this._sizeCanvases(entry.meta.width, entry.meta.height);
        this._updateCursor();
        const hasAuto = this.state.optical_dust_detect
          ? this._ensureEntryDetectedMask(entry).hasDetected
          : false;
        if (entry.detectedMask) {
          this._current.detectedMask = entry.detectedMask;
          this._current.hasDetected = entry.hasDetected;
        }
        this._recomputeTileHeal();
        const elapsed = (performance.now() - t0).toFixed(0);
        const autoLabel = (this.state.optical_dust_model === 'heuristic') ? 'auto' : this._mlLabel;
        if (this.elements.statusText) {
          const autoNote = hasAuto ? ` · ${autoLabel}` : '';
          this.elements.statusText.textContent =
            `${entry.meta.width}×${entry.meta.height} px · ${cached ? 'cached' : `${elapsed} ms`}${autoNote} · A/D nav · Q mask · C contrast · E orig · Shift erase · W/S size · R light/dark · Z undo · X clear`;
        }
        this._prefetchNextTile(clamped);
      } catch (err) {
        if (this.elements.statusText) {
          this.elements.statusText.textContent = `Tile error: ${err.message}`;
        }
      }
    }

    step(delta) {
      if (!this.active || !this._plan) return;
      const next = this._tileIndex + delta;
      if (next >= 0 && next < this._plan.count) {
        this.goToTile(next);
      }
    }

    _sizeCanvases(width, height) {
      const {imageCanvas, overlayCanvas} = this.elements;
      if (imageCanvas) {
        imageCanvas.width = width;
        imageCanvas.height = height;
      }
      if (overlayCanvas) {
        overlayCanvas.width = width;
        overlayCanvas.height = height;
      }
      this._fitCanvasWrap();
      const wasNative = this._nativeCursorActive;
      this._updateCursor();
      if (wasNative !== this._nativeCursorActive) this._renderOverlay();
    }

    _fitCanvasWrap() {
      const canvas = this.elements.imageCanvas;
      const wrap = canvas?.parentElement;
      const stage = wrap?.parentElement;
      if (!canvas || !wrap || !stage || !canvas.width || !canvas.height) return;
      const availW = Math.max(64, stage.clientWidth - 24);
      const availH = Math.max(64, stage.clientHeight - 24);
      const scale = Math.min(availW / canvas.width, availH / canvas.height, 1.5);
      wrap.style.width = `${Math.round(canvas.width * scale)}px`;
      wrap.style.height = `${Math.round(canvas.height * scale)}px`;
      const wasNative = this._nativeCursorActive;
      this._updateCursor();
      if (wasNative !== this._nativeCursorActive) this._renderOverlay();
    }

    _renderImageCanvas() {
      if (!this._current || !this.elements.imageCanvas) return;
      const peekSource = this._isSourcePeekActive();
      const contrastOn = this._isContrastActive();
      let shown;
      if (peekSource) {
        const clean = this._current.cleanImageData;
        if (contrastOn) {
          if (!this._current.boostedCleanData) {
            this._current.boostedCleanData = this._applyContrastBoost(clean);
          }
          shown = this._current.boostedCleanData;
        } else {
          shown = clean;
        }
      } else {
        const healed = this._current.healedImageData || this._current.cleanImageData;
        if (contrastOn) {
          if (!this._current.boostedHealedData) {
            this._current.boostedHealedData = this._applyContrastBoost(healed);
          }
          shown = this._current.boostedHealedData;
        } else {
          shown = healed;
        }
      }
      const ctx = this.elements.imageCanvas.getContext('2d');
      ctx.putImageData(shown, 0, 0);
    }

    _recomputeTileHeal() {
      if (!this._current || !this.elements.imageCanvas) return;
      const {meta, cleanImageData, densityU16} = this._current;
      const strokes = Array.isArray(this.state.dust_strokes) ? this.state.dust_strokes : [];
      const engine = global.DustTileEngine;
      const raster = engine.rasterizeTileStrokes(strokes, meta);

      let detectedMask = null;
      let hasDetected = false;
      if (this.state.optical_dust_detect) {
        const det = this._ensureEntryDetectedMask(this._current);
        detectedMask = det.detectedMask;
        hasDetected = det.hasDetected;
        const cachedEntry = this._tileCache.get(this._tileIndex);
        if (cachedEntry && !cachedEntry.detectedMask && detectedMask) {
          cachedEntry.detectedMask = detectedMask;
          cachedEntry.hasDetected = hasDetected;
        }
      }

      let mask = null;
      let lightMask = null;
      let darkMask = null;
      let displayData = cleanImageData;
      if (raster.anyLight || raster.anyDark || raster.anyRaw || hasDetected) {
        const refined = engine.refineTileMask(
          densityU16, meta, raster, undefined, undefined, undefined, detectedMask
        );
        mask = refined.mask;
        lightMask = refined.lightMask;
        darkMask = refined.darkMask;
        displayData = engine.inpaintTileRGB(cleanImageData, mask);
      }
      this._current.mask = mask;
      this._current.lightMask = lightMask;
      this._current.darkMask = darkMask;
      this._current.healedImageData = displayData;
      this._current.boostedHealedData = null;
      this._maskOverlayDirty = true;
      this._mlLabel = 'ML v6';
      this._renderImageCanvas();
      this._renderOverlay();
      if (this.elements.undoButton) {
        this.elements.undoButton.disabled = this._undoStack.length === 0 && strokes.length === 0;
      }
    }

    _applyContrastBoost(imageData) {
      const src = imageData.data;
      const hist = new Uint32Array(256);
      const total = imageData.width * imageData.height;
      for (let i = 0; i < src.length; i += 4) {
        const lum = (src[i] * 77 + src[i + 1] * 150 + src[i + 2] * 29) >> 8;
        hist[lum]++;
      }
      const loTarget = Math.max(1, Math.floor(total * 0.01));
      const hiTarget = Math.max(loTarget + 1, Math.floor(total * 0.99));
      let acc = 0, lo = 0, hi = 255;
      for (let v = 0; v < 256; v++) {
        acc += hist[v];
        if (acc >= loTarget) { lo = v; break; }
      }
      acc = 0;
      for (let v = 0; v < 256; v++) {
        acc += hist[v];
        if (acc >= hiTarget) { hi = v; break; }
      }
      const span = Math.max(8, hi - lo);
      const lut = new Uint8ClampedArray(256);
      for (let v = 0; v < 256; v++) {
        let t = (v - lo) / span;
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        t = t * t * (3 - 2 * t);
        lut[v] = Math.round(t * 255);
      }
      const out = new ImageData(imageData.width, imageData.height);
      const dst = out.data;
      for (let i = 0; i < src.length; i += 4) {
        dst[i] = lut[src[i]];
        dst[i + 1] = lut[src[i + 1]];
        dst[i + 2] = lut[src[i + 2]];
        dst[i + 3] = 255;
      }
      return out;
    }

    _renderOverlay() {
      const canvas = this.elements.overlayCanvas;
      if (!canvas || !this._current) return;
      const ctx = canvas.getContext('2d');
      const {width, height} = canvas;
      ctx.clearRect(0, 0, width, height);

      // 1. Snapped mask overlay: red for light dust, blue/cyan for dark spots.
      if (this._isMaskVisible() && (this._current.lightMask || this._current.darkMask)) {
        const cachedOverlay = this._ensureMaskOverlayCanvas(width, height);
        if (cachedOverlay && typeof ctx.drawImage === 'function') {
          ctx.drawImage(cachedOverlay, 0, 0);
        } else {
          const img = ctx.createImageData(width, height);
          const d = img.data;
          const lm = this._current.lightMask;
          const dm = this._current.darkMask;
          const len = width * height;
          for (let i = 0; i < len; i++) {
            if (dm && dm[i]) {
              const p = i << 2;
              d[p] = 48;
              d[p + 1] = 176;
              d[p + 2] = 255;
              d[p + 3] = 190;
            } else if (lm && lm[i]) {
              const p = i << 2;
              d[p] = 255;
              d[p + 1] = 48;
              d[p + 2] = 48;
              d[p + 3] = 175;
            }
          }
          ctx.putImageData(img, 0, 0);
        }
      }

      const longEdge = Math.max(this._current.meta.full_width, this._current.meta.full_height);

      // 2. Ephemeral live stroke while dragging.
      if (this._stroke && this._stroke.tilePoints.length) {
        const pts = this._stroke.tilePoints;
        const radius = Math.max(1.5, this._stroke.size * longEdge * 0.5);
        ctx.save();
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        ctx.strokeStyle = this._stroke.erase
          ? 'rgba(255,90,90,0.45)'
          : (this._stroke.polarity === 'dark' ? 'rgba(64,196,255,0.45)' : 'rgba(110,255,140,0.45)');
        ctx.fillStyle = ctx.strokeStyle;
        if (pts.length === 1) {
          ctx.beginPath();
          ctx.arc(pts[0][0], pts[0][1], radius, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.lineWidth = radius * 2;
          ctx.beginPath();
          ctx.moveTo(pts[0][0], pts[0][1]);
          for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
          ctx.stroke();
        }
        ctx.restore();
      }

      // 3. Fallback brush cursor ring for oversized brushes when native CSS cursor is inactive.
      if (!this._nativeCursorActive && this._cursor) {
        const r = Math.max(2, this._brushSize() * longEdge * 0.5);
        ctx.save();
        ctx.beginPath();
        ctx.arc(this._cursor.x, this._cursor.y, r, 0, Math.PI * 2);
        ctx.lineWidth = 2;
        ctx.strokeStyle = 'rgba(0,0,0,0.8)';
        ctx.stroke();
        ctx.lineWidth = 1.25;
        if (this._eraseHold || Boolean(this._stroke && this._stroke.erase)) {
          ctx.setLineDash([4, 3]);
          ctx.strokeStyle = '#ff6b6b';
        } else if (this._polarity === 'dark') {
          ctx.strokeStyle = '#5cc8ff';
        } else {
          ctx.strokeStyle = 'rgba(255,255,255,0.95)';
        }
        ctx.stroke();
        ctx.restore();
      }
    }

    _eventToTilePoint(event) {
      const canvas = this.elements.overlayCanvas;
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return null;
      const x = ((event.clientX - rect.left) / rect.width) * canvas.width;
      const y = ((event.clientY - rect.top) / rect.height) * canvas.height;
      return {x: clamp(x, 0, canvas.width), y: clamp(y, 0, canvas.height)};
    }

    _pointerDown(event) {
      if (!this.active || !this._current) return;
      if (event.button !== 0 && event.button !== 2) return;
      event.preventDefault();
      const pt = this._eventToTilePoint(event);
      if (!pt) return;
      const erase = event.button === 2 || event.altKey || event.shiftKey || this._eraseHold;
      const raw = false;
      const polarity = this._polarity;
      const rawPt = global.DustTileEngine.tilePixelToRawNorm(pt.x, pt.y, this._current.meta);
      this._stroke = {
        points: [rawPt],
        tilePoints: [[pt.x, pt.y]],
        size: this._brushSize(),
        erase,
        raw,
        polarity,
      };
      this._cursor = pt;
      this._updateCursor();
      this.elements.overlayCanvas.setPointerCapture(event.pointerId);
      this._renderOverlay();
    }

    _pointerMove(event) {
      if (!this.active || !this._current) return;
      const pt = this._eventToTilePoint(event);
      this._cursor = pt;
      if (this._stroke && pt) {
        const last = this._stroke.tilePoints[this._stroke.tilePoints.length - 1];
        if (!last || Math.hypot(pt.x - last[0], pt.y - last[1]) >= 2) {
          this._stroke.tilePoints.push([pt.x, pt.y]);
          this._stroke.points.push(
            global.DustTileEngine.tilePixelToRawNorm(pt.x, pt.y, this._current.meta)
          );
        }
      }
      if (!this._nativeCursorActive || this._stroke) {
        this._renderOverlay();
      }
    }

    _pointerUp(event) {
      if (!this._stroke) return;
      const finished = {
        points: this._stroke.points,
        size: this._stroke.size,
        erase: this._stroke.erase,
        ...(this._stroke.raw ? {raw: true} : {}),
        ...(!this._stroke.erase && this._stroke.polarity === 'dark' ? {polarity: 'dark'} : {}),
      };
      this._stroke = null;
      this._updateCursor();
      try {
        this.elements.overlayCanvas.releasePointerCapture(event.pointerId);
      } catch (_) {}

      if (!Array.isArray(this.state.dust_strokes)) this.state.dust_strokes = [];
      this.state.dust_strokes.push(finished);
      this._undoStack.push({type: 'push', count: 1});
      this._recordFeedback(finished.erase ? 'erase' : 'paint', {stroke: finished});
      this._recomputeTileHeal();
      this._scheduleAsyncSave();
    }

    _strokeIntersectsCurrentTile(stroke) {
      if (!this._current || !Array.isArray(stroke?.points) || !stroke.points.length) return false;
      const meta = this._current.meta;
      const longEdge = Math.max(meta.full_width, meta.full_height);
      const radius = Math.max(1.0, (Number(stroke.size) || 0.004) * longEdge * 0.5);
      for (const [rx, ry] of stroke.points) {
        const [tx, ty] = global.DustTileEngine.rawNormToTilePixel(rx, ry, meta);
        if (tx >= -radius && tx <= meta.width + radius && ty >= -radius && ty <= meta.height + radius) {
          return true;
        }
      }
      return false;
    }

    clearCurrentTile() {
      if (!this.active || !this._current) return;
      const strokes = Array.isArray(this.state.dust_strokes) ? this.state.dust_strokes : [];
      if (!strokes.length) return;
      const removedStrokes = strokes.filter((s) => this._strokeIntersectsCurrentTile(s));
      const kept = strokes.filter((s) => !this._strokeIntersectsCurrentTile(s));
      if (kept.length === strokes.length) return;
      const removed = removedStrokes.length;
      this._undoStack.push({type: 'replace', prevStrokes: strokes.slice()});
      this.state.dust_strokes = kept;
      this._recordFeedback('clear_tile', {removed_strokes: removedStrokes});
      this._recomputeTileHeal();
      this._scheduleAsyncSave();
      if (this.elements.statusText) {
        this.elements.statusText.textContent =
          `Cleared ${removed} stroke${removed === 1 ? '' : 's'} on tile ${this._tileIndex + 1} · Press Z to undo`;
      }
    }

    undo() {
      if (!Array.isArray(this.state.dust_strokes)) return;
      let undone = [];
      if (this._undoStack.length) {
        const action = this._undoStack.pop();
        if (action.type === 'replace') {
          this.state.dust_strokes = action.prevStrokes;
        } else if (action.type === 'push') {
          const n = Math.min(action.count || 1, this.state.dust_strokes.length);
          undone = this.state.dust_strokes.splice(this.state.dust_strokes.length - n, n);
        }
      } else if (this.state.dust_strokes.length) {
        undone = [this.state.dust_strokes.pop()];
      } else {
        return;
      }
      this._recordFeedback('undo', {undone_strokes: undone});
      this._recomputeTileHeal();
      this._scheduleAsyncSave();
    }

    _scheduleAsyncSave() {
      this.services.syncDustCount?.();
      if (this._saveTimer) clearTimeout(this._saveTimer);
      this._saveTimer = setTimeout(() => {
        this._saveTimer = null;
        this.services.saveStrokesAsync?.();
      }, 350);
    }

    _isTextInput(target) {
      return Boolean(
        target
        && (target.tagName === 'TEXTAREA'
          || target.tagName === 'SELECT'
          || (target.tagName === 'INPUT' && target.type !== 'range' && target.type !== 'checkbox' && target.type !== 'button'))
      );
    }

    _onWheel(event) {
      if (!this.active) return;
      const scale = event.deltaMode === 1 ? 33 : (event.deltaMode === 2 ? 300 : 1);
      const dy = event.deltaY * scale;
      if (!dy) return;
      event.preventDefault();
      event.stopPropagation();
      this._setBrushSize(this._brushSize() * Math.pow(1.15, -dy / 100));
    }

    _handleKeyDown(event) {
      if (!this.active || this._isTextInput(event.target)) return;
      const key = event.key.toLowerCase();

      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) this.exit();
      } else if (key === 'd' || event.key === 'ArrowRight' || event.key === ' ') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) this.step(1);
      } else if (key === 'a' || event.key === 'ArrowLeft') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) this.step(-1);
      } else if (key === 'q') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat && !this._maskHold) {
          this._maskHold = true;
          this._syncButtonStates();
          this._renderOverlay();
        }
      } else if (key === 'c') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat && !this._contrastHold) {
          this._contrastHold = true;
          this._syncButtonStates();
          this._renderImageCanvas();
        }
      } else if (key === 'e' || key === 'f' || event.key === '\\') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat && !this._sourceHold) {
          this._sourceHold = true;
          this._syncButtonStates();
          this._renderImageCanvas();
        }
      } else if (event.key === 'Shift') {
        if (!event.repeat && !this._eraseHold) {
          this._eraseHold = true;
          this._refreshCursorOverlay();
        }
      } else if (key === 'z') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) this.undo();
      } else if (key === 'x') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) this.clearCurrentTile();
      } else if (key === 'w' || event.key === ']') {
        event.preventDefault();
        event.stopPropagation();
        this._setBrushSize(this._brushSize() * 1.35);
      } else if (key === 's' || event.key === '[') {
        event.preventDefault();
        event.stopPropagation();
        this._setBrushSize(this._brushSize() / 1.35);
      } else if (key === 'r') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) this._setPolarity(this._polarity === 'light' ? 'dark' : 'light');
      } else if (event.key === '/') {
        event.preventDefault();
        event.stopPropagation();
      }
    }

    _handleKeyUp(event) {
      if (!this.active) return;
      const key = event.key.toLowerCase();
      if (key === 'q' && this._maskHold) {
        this._maskHold = false;
        this._syncButtonStates();
        this._renderOverlay();
      } else if (key === 'c' && this._contrastHold) {
        this._contrastHold = false;
        this._syncButtonStates();
        this._renderImageCanvas();
      } else if ((key === 'e' || key === 'f' || event.key === '\\') && this._sourceHold) {
        this._sourceHold = false;
        this._syncButtonStates();
        this._renderImageCanvas();
      } else if (event.key === 'Shift' && this._eraseHold) {
        this._eraseHold = false;
        this._refreshCursorOverlay();
      }
    }
  }

  global.DustModeFeature = DustModeFeature;
})(window);
