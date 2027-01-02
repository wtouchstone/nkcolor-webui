(function (root) {
  'use strict';

  const BACKGROUND_STORAGE_KEY = 'nkcolor-viewer-background';

  function noAction() {}

  function requireElement(value, name) {
    if (!value || typeof value.addEventListener !== 'function') {
      throw new TypeError(`EditViewportFeature needs the ${name} element.`);
    }
    return value;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditViewportFeature needs a ${name} function.`);
    }
    return value;
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function elementList(value, name) {
    const result = Array.from(value || []);
    for (const element of result) requireElement(element, name);
    return result;
  }

  function promiseSafe(value) {
    if (value && typeof value.catch === 'function') value.catch(noAction);
    return value;
  }

  class EditViewportFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('EditViewportFeature options must be an object.');
      }
      const elements = options.elements || {};
      this.elements = Object.freeze({
        viewer: requireElement(elements.viewer, 'viewer'),
        stage: requireElement(elements.stage, 'stage'),
        frame: requireElement(elements.frame, 'frame'),
        preview: requireElement(elements.preview, 'preview image'),
        liveLayer: requireElement(elements.liveLayer, 'live layer'),
        zoomValue: requireElement(elements.zoomValue, 'zoom value'),
        zoomOut: requireElement(elements.zoomOut, 'zoom out button'),
        zoomIn: requireElement(elements.zoomIn, 'zoom in button'),
        zoomButtons: elementList(elements.zoomButtons, 'zoom preset button'),
        backgroundButtons: elementList(elements.backgroundButtons, 'background button'),
        showOriginal: elements.showOriginal || null,
      });

      const components = options.components || {};
      const ImageViewport = requireFunction(components.ImageViewport, 'ImageViewport component');
      const services = options.services || {};
      this.services = Object.freeze({
        displayedGeometry: requireFunction(services.displayedGeometry, 'displayedGeometry'),
        cropGeometry: requireFunction(services.cropGeometry, 'cropGeometry'),
        sourceMode: requireFunction(services.sourceMode, 'sourceMode'),
        cropEditing: requireFunction(services.cropEditing, 'cropEditing'),
        gestureBlocked: requireFunction(services.gestureBlocked, 'gestureBlocked'),
        isAvailable: requireFunction(services.isAvailable, 'isAvailable'),
        sourceDetail: optionalFunction(services.sourceDetail, 'sourceDetail', () => 1),
        scheduleState: optionalFunction(services.scheduleState, 'scheduleState'),
        redrawGuides: optionalFunction(services.redrawGuides, 'redrawGuides'),
        showOriginal: requireFunction(services.showOriginal, 'showOriginal'),
        restoreSettled: requireFunction(services.restoreSettled, 'restoreSettled'),
        imageIdentity: optionalFunction(services.imageIdentity, 'imageIdentity', () => null),
      });

      this.bound = false;
      this.disposed = false;
      this._shownIdentity = undefined;
      // Zoom mode for the next image that is shown for the first time.
      this._openZoomMode = null;
      this._originalHeld = false;
      this._gestureStartZoom = 1;
      this._listeners = [];
      this._zoomHandlers = new Map();
      this._backgroundHandlers = new Map();
      this._viewport = new ImageViewport({
        viewer: this.elements.viewer,
        stage: this.elements.stage,
        frame: this.elements.frame,
        image: this.elements.preview,
        layers: [this.elements.liveLayer],
        canPan: event => !this.services.gestureBlocked(event),
        onLayout: snapshot => this._acceptLayout(snapshot),
        onChange: snapshot => {
          this._acceptState(snapshot);
          this.services.scheduleState(snapshot);
        },
      });

      this._handlers = Object.freeze({
        zoomOut: () => this.setZoom(this.displayScale / 1.25),
        zoomIn: () => this.setZoom(this.displayScale * 1.25),
        gestureStart: event => this._gestureStart(event),
        gestureChange: event => this._gestureChange(event),
        gestureEnd: event => event.preventDefault(),
        originalDown: event => this._beginOriginal(event),
        originalUp: event => this._endOriginal(event),
        originalLeave: event => {
          if (event.buttons) this._endOriginal(event);
        },
      });

      this.bind();
      this.setBackground(this._savedBackground());
      this._updateZoomControls();
    }

    get zoomMode() {
      return this._viewport.zoomMode;
    }

    get zoomScale() {
      return this._viewport.zoomScale;
    }

    get displayScale() {
      return this._viewport.displayScale;
    }

    get frameState() {
      return {...this._viewport.viewFrame};
    }

    get background() {
      return this._viewport.background || 'black';
    }

    get layoutCount() {
      return this._viewport.layoutCount;
    }

    get hasSource() {
      return Boolean(this._viewport.source);
    }

    get source() {
      return this._viewport.source;
    }

    bind() {
      if (this.disposed || this.bound) return false;
      this.bound = true;
      this._listen(this.elements.zoomOut, 'click', this._handlers.zoomOut);
      this._listen(this.elements.zoomIn, 'click', this._handlers.zoomIn);
      for (const button of this.elements.zoomButtons) {
        const handler = () => (
          button.dataset.zoom === 'fit'
            ? this.fit()
            : this.setZoom(Number(button.dataset.zoom))
        );
        this._zoomHandlers.set(button, handler);
        this._listen(button, 'click', handler);
      }
      for (const button of this.elements.backgroundButtons) {
        const handler = () => this.setBackground(button.dataset.background);
        this._backgroundHandlers.set(button, handler);
        this._listen(button, 'click', handler);
      }
      this._listen(this.elements.viewer, 'gesturestart', this._handlers.gestureStart, {passive: false});
      this._listen(this.elements.viewer, 'gesturechange', this._handlers.gestureChange, {passive: false});
      this._listen(this.elements.viewer, 'gestureend', this._handlers.gestureEnd, {passive: false});
      if (this.elements.showOriginal) {
        this._listen(this.elements.showOriginal, 'pointerdown', this._handlers.originalDown);
        this._listen(this.elements.showOriginal, 'pointerup', this._handlers.originalUp);
        this._listen(this.elements.showOriginal, 'pointerleave', this._handlers.originalLeave);
      }
      return true;
    }

    /**
     * Whether the image about to be shown differs from the one on screen.
     *
     * The view (zoom and position) belongs to the image. It is set once, when
     * an image is first shown, and no edit, re-render, or rebuild of that same
     * image may move it. Every path that puts pixels on screen comes through
     * here, so one rule holds for all of them.
     */
    _claimImage() {
      const identity = this.services.imageIdentity();
      if (identity === this._shownIdentity) return false;
      this._shownIdentity = identity;
      // The opening zoom belongs to the first showing of an image. Opening the
      // same image again (after a rebuild, a state sync) keeps the user's zoom.
      if (this._openZoomMode) this._viewport.zoomMode = this._openZoomMode;
      return true;
    }

    /**
     * Lay out the current picture. The view stays where the user left it
     * (ImageViewport keeps it); only a newly shown image is centred.
     * ``resize`` marks a crop or geometry change, which may change the
     * image's size on screen.
     */
    layout(options = {}) {
      if (this.disposed) return this.snapshot();
      const source = this._currentSource();
      if (!source || !this.elements.viewer.clientWidth || !this.elements.viewer.clientHeight) {
        return this.snapshot();
      }
      this._viewport.cropEditing = Boolean(this.services.cropEditing());
      return this._viewport.setSource(source, {
        center: this._claimImage(),
        resize: Boolean(options.resize),
      });
    }

    relayout(options = {}) {
      return this.layout(options);
    }

    center() {
      if (this.disposed || !this._viewport.source) return null;
      return this._viewport.center();
    }

    setZoom(value, anchorX = null, anchorY = null) {
      if (this.disposed) return this.snapshot();
      if (!this._viewport.source) this.layout();
      return this._viewport.setZoom(value, anchorX, anchorY);
    }

    fit() {
      if (this.disposed) return this.snapshot();
      if (!this._viewport.source) this.layout();
      return this._viewport.fit();
    }

    setZoomMode(value) {
      if (this.disposed) return this.zoomMode;
      if (!['fit', 'fit-buffer', 'crop-fit', 'custom'].includes(value)) {
        throw new RangeError('EditViewportFeature zoom mode is invalid.');
      }
      this._viewport.zoomMode = value;
      this._updateZoomControls();
      return value;
    }

    // The zoom mode an image opens with. It applies when an image is shown
    // for the first time, never to the image already on screen.
    setOpenZoomMode(value) {
      if (this.disposed) return this._openZoomMode;
      if (!['fit', 'fit-buffer'].includes(value)) {
        throw new RangeError('EditViewportFeature open zoom mode is invalid.');
      }
      this._openZoomMode = value;
      return value;
    }

    setBackground(name) {
      if (this.disposed) return this.background;
      const selected = this._viewport.setBackground(name);
      for (const button of this.elements.backgroundButtons) {
        button.classList.toggle('active', button.dataset.background === selected);
      }
      try { root.localStorage.setItem(BACKGROUND_STORAGE_KEY, selected); } catch {}
      return selected;
    }

    hoveredPoint(event) {
      if (this.disposed || !this.services.isAvailable() || !this.hasSource) return null;
      if (!this._currentSource()) return null;
      const frame = this._viewport.viewFrame;
      if (frame.width <= 0 || frame.height <= 0) return null;
      const box = this.elements.viewer.getBoundingClientRect();
      const x = (
        event.clientX - box.left + this.elements.viewer.scrollLeft - frame.left
      ) / frame.width;
      const y = (
        event.clientY - box.top + this.elements.viewer.scrollTop - frame.top
      ) / frame.height;
      return x >= 0 && x <= 1 && y >= 0 && y <= 1 ? [x, y] : null;
    }

    setSource(source, options = {}) {
      if (this.disposed) return this.snapshot();
      const wasCropEditing = Boolean(this._viewport.cropEditing);
      const cropEditing = Boolean(this.services.cropEditing());
      this._viewport.cropEditing = cropEditing;
      const fresh = this._claimImage();
      const cropToggled = wasCropEditing !== cropEditing;
      const center = fresh || cropToggled || options.center === true;
      const resize = Boolean(options.resize) || cropToggled;
      return this._viewport.setSource(source, {
        ...options,
        preserveView: !center,
        center,
        resize,
      });
    }

    setGeometry(geometry, crop) {
      if (this.disposed) return this.snapshot();
      return this._viewport.setGeometry(geometry, crop);
    }

    enterCropMode() {
      if (this.disposed) return this.snapshot();
      const source = this._currentSource();
      if (source) {
        this._viewport.source = {
          ...source,
          crop: [0, 0, 1, 1],
        };
      }
      return this._viewport.enterCropMode();
    }

    exitCropMode() {
      if (this.disposed) return this.snapshot();
      return this._viewport.exitCropMode();
    }

    normalizedCenter(anchorX, anchorY) {
      return this._viewport.normalizedCenter(anchorX, anchorY);
    }

    restoreCenter(center, anchorX, anchorY) {
      return this._viewport.restoreCenter(center, anchorX, anchorY);
    }

    snapshot() {
      return this._viewport.snapshot();
    }

    clear() {
      if (this.disposed) return false;
      this._shownIdentity = undefined;
      this._viewport.endPan();
      this._viewport.forgetView();
      this._viewport.source = null;
      this._viewport.zoomMode = 'fit';
      this._viewport.zoomScale = 1;
      this._viewport.displayScale = 1;
      this._viewport.cropEditing = false;
      this._viewport.viewFrame = {left: 0, top: 0, width: 1, height: 1};
      this._viewport.lastViewport = {width: 0, height: 0};
      this.elements.viewer.classList.remove('crop-editing', 'panning');
      for (const property of ['width', 'height', 'margin']) {
        this.elements.stage.style.removeProperty(property);
      }
      for (const element of [this.elements.frame, this.elements.preview, this.elements.liveLayer]) {
        for (const property of [
          'left', 'top', 'width', 'height', 'transform', 'transform-origin',
        ]) element.style.removeProperty(property);
      }
      this._updateZoomControls();
      this.services.redrawGuides(this.snapshot());
      return true;
    }

    dispose() {
      if (this.disposed) return;
      if (this._originalHeld) this._endOriginal();
      for (const {element, name, callback, options} of this._listeners) {
        element.removeEventListener(name, callback, options);
      }
      this._listeners.length = 0;
      this._zoomHandlers.clear();
      this._backgroundHandlers.clear();
      this.bound = false;
      this._viewport.destroy();
      this.disposed = true;
    }

    _listen(element, name, callback, options) {
      element.addEventListener(name, callback, options);
      this._listeners.push({element, name, callback, options});
    }

    _currentSource() {
      const sourceMode = this.services.sourceMode();
      const client = sourceMode === 'client';
      const width = Number(client ? this.elements.liveLayer.width : this.elements.preview.naturalWidth);
      const height = Number(client ? this.elements.liveLayer.height : this.elements.preview.naturalHeight);
      if (!Number.isFinite(width) || width <= 0 || !Number.isFinite(height) || height <= 0) {
        return null;
      }
      const cropEditing = Boolean(this.services.cropEditing());
      const cropGeometry = this.services.cropGeometry();
      const geometry = this.services.displayedGeometry();
      return {
        width,
        height,
        mode: sourceMode === 'raw' || client ? 'source' : 'display',
        geometry,
        detail: this.services.sourceDetail(width, height, geometry),
        crop: (sourceMode === 'raw' || client) && !cropEditing && cropGeometry?.real_crop
          ? cropGeometry.real_crop
          : [0, 0, 1, 1],
      };
    }

    _acceptLayout(snapshot) {
      this._acceptState(snapshot);
      this.services.redrawGuides(snapshot);
    }

    _acceptState(_snapshot) {
      this._updateZoomControls();
    }

    _updateZoomControls() {
      const mode = this.zoomMode;
      const scale = this.displayScale;
      for (const button of this.elements.zoomButtons) {
        const value = button.dataset.zoom;
        button.disabled = false;
        button.classList.toggle(
          'active',
          value === 'fit'
            ? mode === 'fit'
            : mode === 'custom' && Math.abs(scale - Number(value)) < 0.01,
        );
      }
      this.elements.zoomValue.textContent = mode === 'fit'
        ? `Fit · ${Math.round(scale * 100)}%`
        : mode === 'fit-buffer'
          ? `Fit with buffer · ${Math.round(scale * 100)}%`
          : mode === 'crop-fit'
            ? `80% Fit · ${Math.round(scale * 100)}%`
            : `${Math.round(scale * 100)}%`;
    }

    _savedBackground() {
      try { return root.localStorage.getItem(BACKGROUND_STORAGE_KEY) || 'black'; } catch {}
      return 'black';
    }

    _gestureStart(event) {
      this._gestureStartZoom = this.displayScale;
      event.preventDefault();
    }

    _gestureChange(event) {
      const box = this.elements.viewer.getBoundingClientRect();
      this.setZoom(
        this._gestureStartZoom * Number(event.scale || 1),
        event.clientX - box.left,
        event.clientY - box.top,
      );
      event.preventDefault();
    }

    _beginOriginal(_event) {
      if (this._originalHeld || !this.services.isAvailable()) return;
      this._originalHeld = true;
      promiseSafe(this.services.showOriginal());
    }

    _endOriginal(_event) {
      if (!this._originalHeld) return;
      this._originalHeld = false;
      promiseSafe(this.services.restoreSettled());
    }
  }

  root.NkcolorEditViewportFeature = Object.freeze({
    EditViewportFeature,
    BACKGROUND_STORAGE_KEY,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
