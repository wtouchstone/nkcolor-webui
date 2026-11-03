(function (root) {
  'use strict';

  const BACKGROUNDS = Object.freeze({
    white: '#fff',
    middle: '#808080',
    // Neutral greys with no blue cast (user direction, 2026-10-09).
    dark: '#2c2c2c',
    black: '#000',
  });

  const clampZoom = value => Math.max(0.01, Math.min(8, Number(value) || 0.01));

  //: Part of the window that stays empty around a newly opened image.
  const FIT_BUFFER_SCALE = 0.85;
  //: The crop tool opens smaller so its controls stay outside the image.
  const CROP_FIT_SCALE = 0.8;
  const ZOOM_MODES = Object.freeze(['fit', 'fit-buffer', 'crop-fit', 'custom']);

  function transformedSize(width, height, geometry = {}) {
    const quarterTurns = ((Math.round(Number(geometry.quarter_turns) || 0) % 4) + 4) % 4;
    const orientedWidth = quarterTurns % 2 ? height : width;
    const orientedHeight = quarterTurns % 2 ? width : height;
    const radians = (Number(geometry.rotation) || 0) * Math.PI / 180;
    const cosine = Math.abs(Math.cos(radians));
    const sine = Math.abs(Math.sin(radians));
    return [
      Math.ceil(orientedWidth * cosine + orientedHeight * sine),
      Math.ceil(orientedWidth * sine + orientedHeight * cosine),
    ];
  }

  function normalizedGeometry(value = {}) {
    return {
      quarter_turns: ((Math.round(Number(value.quarter_turns) || 0) % 4) + 4) % 4,
      flip_horizontal: !!value.flip_horizontal,
      flip_vertical: !!value.flip_vertical,
      rotation: Number(value.rotation) || 0,
    };
  }

  // Full-resolution image pixels for each pixel of the delivered image. A fast
  // preview carries a value above one. Zoom then means the same thing for a
  // fast preview and for the full-detail image.
  function normalizedDetail(value) {
    const detail = Number(value);
    return Number.isFinite(detail) && detail > 0 ? detail : 1;
  }

  // What decides the frame's shape on screen, apart from the source's pixel
  // size. A replacement picture with the same key shows the same region.
  function sizeKey(geometry, cropEditing) {
    return `${geometry.quarter_turns}|${geometry.flip_horizontal}|${geometry.flip_vertical}|${geometry.rotation}|${cropEditing}`;
  }

  function normalizedCrop(value) {
    if (!Array.isArray(value) || value.length !== 4) return [0, 0, 1, 1];
    return value.map(Number);
  }

  class ImageViewport {
    constructor(options = {}) {
      for (const name of ['viewer', 'stage', 'frame', 'image']) {
        if (!options[name]) throw new TypeError(`ImageViewport ${name} is required`);
      }
      this.viewer = options.viewer;
      this.stage = options.stage;
      this.frame = options.frame;
      this.image = options.image;
      this.layers = Array.from(options.layers || []);
      this.onLayout = options.onLayout || (() => {});
      this.onChange = options.onChange || (() => {});
      this.canPan = options.canPan || (() => true);
      this.zoomMode = 'fit';
      this.zoomScale = 1;
      this.displayScale = 1;
      this.source = null;
      this.cropEditing = false;
      this.viewFrame = {left: 0, top: 0, width: 1, height: 1};
      this.lastViewport = {width: 0, height: 0};
      this.panDrag = null;
      // The view: the point of the frame at the middle of the viewer, as a
      // fraction of the frame. It is the only record of the position. Every
      // layout puts it back, and only the user (pan, scroll, zoom, fit) and
      // crop change it (user rule, 2026-11-03). Scroll offsets alone are not
      // enough: they are screen pixels of whatever picture is shown, and the
      // browser clamps them whenever the stage shrinks.
      this._view = null;
      // The scroll offsets last written or read, to tell the user's own
      // scrolling apart from ours.
      this._written = null;
      // Custom zoom: the frame's on-screen width for the region shown, so a
      // replacement picture of another pixel size keeps the image's size.
      this._sizeLock = null;
      this.layoutCount = 0;
      this.destroyed = false;
      this.handlers = Object.freeze({
        wheel: event => this.wheel(event),
        pointerdown: event => this.beginPan(event),
        pointermove: event => this.movePan(event),
        pointerup: event => this.endPan(event),
        pointercancel: event => this.endPan(event),
        lostpointercapture: event => this.endPan(event),
      });
      this.viewer.addEventListener('wheel', this.handlers.wheel, {passive: false});
      for (const name of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'lostpointercapture']) {
        this.viewer.addEventListener(name, this.handlers[name]);
      }
    }

    setSource(source, options = {}) {
      const width = Number(source?.width);
      const height = Number(source?.height);
      if (!Number.isFinite(width) || width <= 0 || !Number.isFinite(height) || height <= 0) {
        throw new RangeError('ImageViewport source needs positive width and height');
      }
      const next = {
        width,
        height,
        mode: source.mode === 'source' ? 'source' : 'display',
        geometry: normalizedGeometry(source.geometry),
        crop: normalizedCrop(source.crop),
        detail: normalizedDetail(source.detail),
      };
      const fresh = !this.source
        || this.viewFrame.width <= 1
        || options.center === true
        || (options.center === undefined && !options.preserveView);
      if (fresh) {
        // A different image: it opens centred, at its own size.
        this.source = next;
        this._view = null;
        this._sizeLock = null;
        this.layout({resize: true});
        this.center();
        return this.snapshot();
      }
      // The same image again (a re-render, a rebuild, a fast or full picture):
      // the layout keeps the view.
      this.source = next;
      this.layout({resize: Boolean(options.resize)});
      return this.snapshot();
    }

    setGeometry(geometry, crop = this.source?.crop) {
      if (!this.source) return this.snapshot();
      this.source = {
        ...this.source,
        geometry: normalizedGeometry(geometry),
        crop: normalizedCrop(crop),
      };
      return this.relayout({resize: true});
    }

    /**
     * Lay the frame out for the current source and put the view back.
     *
     * ``resize`` is set by a zoom or a crop or geometry change, which may
     * change the image's size on screen. Any other layout (a new render, a
     * rebuild, a picture of another pixel size, a window resize) keeps the
     * view: the same point stays at the middle and, in custom zoom, the image
     * keeps its size.
     */
    layout(options = {}) {
      if (!this.source || this.destroyed) return this.snapshot();
      const viewportWidth = this.viewer.clientWidth;
      const viewportHeight = this.viewer.clientHeight;
      if (!viewportWidth || !viewportHeight) return this.snapshot();
      this._readUserScroll();
      const {width, height, mode, geometry} = this.source;
      const detail = normalizedDetail(this.source.detail);
      let outputWidth = width;
      let outputHeight = height;
      let crop = [0, 0, 1, 1];
      if (mode === 'source') {
        [outputWidth, outputHeight] = transformedSize(width, height, geometry);
        if (!this.cropEditing) crop = this.source.crop;
      }
      const framePixelsWidth = Math.max(1, (crop[2] - crop[0]) * outputWidth * detail);
      const framePixelsHeight = Math.max(1, (crop[3] - crop[1]) * outputHeight * detail);
      const key = sizeKey(geometry, this.cropEditing);
      if (
        !options.resize
        && this.zoomMode === 'custom'
        && this._sizeLock
        && this._sizeLock.key === key
      ) {
        this.zoomScale = clampZoom(this._sizeLock.frameWidth / framePixelsWidth);
      }
      const fitScale = Math.min(
        viewportWidth / framePixelsWidth,
        viewportHeight / framePixelsHeight,
      );
      this.displayScale = this.zoomMode === 'fit'
        ? fitScale
        : this.zoomMode === 'fit-buffer'
          ? fitScale * FIT_BUFFER_SCALE
          : this.zoomMode === 'crop-fit' ? fitScale * CROP_FIT_SCALE : this.zoomScale;
      const frameWidth = framePixelsWidth * this.displayScale;
      const frameHeight = framePixelsHeight * this.displayScale;
      const marginX = viewportWidth / 2;
      const marginY = viewportHeight / 2;
      this.stage.style.width = `${frameWidth + viewportWidth}px`;
      this.stage.style.height = `${frameHeight + viewportHeight}px`;
      this.stage.style.margin = '0px';
      this.viewFrame = {left: marginX, top: marginY, width: frameWidth, height: frameHeight};
      Object.assign(this.frame.style, {
        left: `${marginX}px`,
        top: `${marginY}px`,
        width: `${frameWidth}px`,
        height: `${frameHeight}px`,
      });
      const imageLayers = [this.image, ...this.layers];
      if (mode === 'source') {
        const layerScale = this.displayScale * detail;
        const fullWidth = outputWidth * layerScale;
        const fullHeight = outputHeight * layerScale;
        const imageWidth = width * layerScale;
        const imageHeight = height * layerScale;
        const transform = `rotate(${geometry.rotation}deg) scale(${geometry.flip_horizontal ? -1 : 1},${geometry.flip_vertical ? -1 : 1}) rotate(${-90 * geometry.quarter_turns}deg)`;
        for (const layer of imageLayers) Object.assign(layer.style, {
          width: `${imageWidth}px`,
          height: `${imageHeight}px`,
          left: `${-crop[0] * fullWidth + (fullWidth - imageWidth) / 2}px`,
          top: `${-crop[1] * fullHeight + (fullHeight - imageHeight) / 2}px`,
          transform,
          transformOrigin: 'center',
        });
      } else {
        for (const layer of imageLayers) Object.assign(layer.style, {
          width: `${frameWidth}px`,
          height: `${frameHeight}px`,
          left: '0px',
          top: '0px',
          transform: 'none',
          transformOrigin: 'center',
        });
      }
      this._sizeLock = {key, frameWidth};
      this.layoutCount += 1;
      this.lastViewport = {width: viewportWidth, height: viewportHeight};
      if (this._view) this._writeView();
      const snapshot = this.snapshot();
      this.onLayout(snapshot);
      return snapshot;
    }

    center() {
      this._view = {x: 0.5, y: 0.5};
      this._writeView();
      return this.normalizedCenter();
    }

    // Put the stored view on screen.
    _writeView() {
      const frame = this.viewFrame;
      this.viewer.scrollLeft = frame.left + this._view.x * frame.width - this.viewer.clientWidth / 2;
      this.viewer.scrollTop = frame.top + this._view.y * frame.height - this.viewer.clientHeight / 2;
      this._written = {left: this.viewer.scrollLeft, top: this.viewer.scrollTop};
    }

    // Take the view from the scroll offsets after the user moved them.
    _captureView() {
      this._view = this.normalizedCenter();
      this._written = {left: this.viewer.scrollLeft, top: this.viewer.scrollTop};
    }

    // The user may have scrolled since the last write (scroll bars, keys, a
    // test). Take that as the view, measured on the frame it was made on,
    // unless the offsets could be the browser's clamp after the viewer grew.
    _readUserScroll() {
      if (!this._view || !this._written) return;
      const left = this.viewer.scrollLeft;
      const top = this.viewer.scrollTop;
      if (Math.abs(left - this._written.left) <= 1 && Math.abs(top - this._written.top) <= 1) return;
      const width = this.lastViewport.width || this.viewer.clientWidth;
      const height = this.lastViewport.height || this.viewer.clientHeight;
      if (width !== this.viewer.clientWidth || height !== this.viewer.clientHeight) {
        const maxLeft = this.viewer.scrollWidth - this.viewer.clientWidth;
        const maxTop = this.viewer.scrollHeight - this.viewer.clientHeight;
        if (left >= maxLeft - 1 || top >= maxTop - 1) return;
      }
      this._view = this.normalizedCenter(width / 2, height / 2);
      this._written = {left, top};
    }

    normalizedCenter(anchorX = this.viewer.clientWidth / 2, anchorY = this.viewer.clientHeight / 2) {
      const frame = this.viewFrame;
      return {
        x: (this.viewer.scrollLeft + anchorX - frame.left) / Math.max(1, frame.width),
        y: (this.viewer.scrollTop + anchorY - frame.top) / Math.max(1, frame.height),
      };
    }

    restoreCenter(center, anchorX = this.viewer.clientWidth / 2, anchorY = this.viewer.clientHeight / 2) {
      const frame = this.viewFrame;
      this.viewer.scrollLeft = frame.left + center.x * frame.width - anchorX;
      this.viewer.scrollTop = frame.top + center.y * frame.height - anchorY;
      this._captureView();
    }

    // The layout itself keeps the view, so a relayout is a layout.
    relayout(options = {}) {
      if (!this.source) return this.snapshot();
      this.layout(options);
      return this.snapshot();
    }

    setZoom(value, anchorX = null, anchorY = null) {
      if (!this.source) return this.snapshot();
      const x = anchorX === null ? this.viewer.clientWidth / 2 : anchorX;
      const y = anchorY === null ? this.viewer.clientHeight / 2 : anchorY;
      this._readUserScroll();
      const center = this.normalizedCenter(x, y);
      this.zoomMode = 'custom';
      this.zoomScale = clampZoom(value);
      this.layout({resize: true});
      this.restoreCenter(center, x, y);
      this.onChange(this.snapshot());
      return this.snapshot();
    }

    setZoomPreset(value) {
      if (value === 'fit') return this.fit();
      const scale = Number(value);
      if (![1, 2, 4].includes(scale)) throw new RangeError('ImageViewport zoom preset must be Fit, 100%, 200%, or 400%');
      return this.setZoom(scale);
    }

    fit() {
      this.zoomMode = 'fit';
      this.layout({resize: true});
      this.center();
      this.onChange(this.snapshot());
      return this.snapshot();
    }

    enterCropMode() {
      this.cropEditing = true;
      this.zoomMode = 'crop-fit';
      this.viewer.classList.add('crop-editing');
      this.layout({resize: true});
      this.center();
      this.onChange(this.snapshot());
      return this.snapshot();
    }

    exitCropMode() {
      this.cropEditing = false;
      if (this.zoomMode === 'crop-fit') this.zoomMode = 'fit';
      this.viewer.classList.remove('crop-editing');
      return this.relayout({resize: true});
    }

    setBackground(name) {
      const selected = Object.prototype.hasOwnProperty.call(BACKGROUNDS, name) ? name : 'black';
      this.background = selected;
      this.viewer.style.setProperty('--viewer-bg', BACKGROUNDS[selected]);
      this.onChange(this.snapshot());
      return selected;
    }

    wheel(event) {
      if (!this.source) return;
      event.preventDefault();
      const box = this.viewer.getBoundingClientRect();
      const zoom = event.ctrlKey
        || event.deltaMode !== 0
        || Math.abs(event.deltaX) < 1 && Math.abs(event.deltaY) >= 40;
      if (zoom) {
        this.setZoom(
          this.displayScale * Math.exp(-event.deltaY * (event.ctrlKey ? 0.012 : 0.0025)),
          event.clientX - box.left,
          event.clientY - box.top,
        );
      } else {
        this.viewer.scrollLeft += event.deltaX;
        this.viewer.scrollTop += event.deltaY;
        this._captureView();
      }
    }

    beginPan(event) {
      if (event.button !== 0 || this.panDrag || !this.canPan(event)) return;
      this.panDrag = {
        pointerId: event.pointerId,
        x: event.clientX,
        y: event.clientY,
        left: this.viewer.scrollLeft,
        top: this.viewer.scrollTop,
      };
      try { this.viewer.setPointerCapture(event.pointerId); } catch {}
      this.viewer.classList.add('panning');
      event.preventDefault();
    }

    movePan(event) {
      const drag = this.panDrag;
      if (!drag || event.pointerId !== drag.pointerId) return;
      this.viewer.scrollLeft = drag.left - (event.clientX - drag.x);
      this.viewer.scrollTop = drag.top - (event.clientY - drag.y);
      this._captureView();
    }

    endPan(event) {
      const drag = this.panDrag;
      if (!drag || event?.pointerId !== undefined && event.pointerId !== drag.pointerId) return;
      this.panDrag = null;
      this.viewer.classList.remove('panning');
      try {
        if (this.viewer.hasPointerCapture(drag.pointerId)) this.viewer.releasePointerCapture(drag.pointerId);
      } catch {}
    }

    // Drop the view, so the next source opens centred.
    forgetView() {
      this._view = null;
      this._written = null;
      this._sizeLock = null;
    }

    snapshot() {
      return Object.freeze({
        zoomMode: this.zoomMode,
        zoomScale: this.zoomScale,
        displayScale: this.displayScale,
        cropEditing: this.cropEditing,
        background: this.background || 'black',
        frame: Object.freeze({...this.viewFrame}),
      });
    }

    destroy() {
      if (this.destroyed) return;
      this.endPan();
      this.viewer.removeEventListener('wheel', this.handlers.wheel, {passive: false});
      for (const name of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'lostpointercapture']) {
        this.viewer.removeEventListener(name, this.handlers[name]);
      }
      this.destroyed = true;
    }
  }

  root.NkcolorImageViewport = Object.freeze({
    ImageViewport,
    VIEWPORT_BACKGROUNDS: BACKGROUNDS,
    ZOOM_MODES,
    FIT_BUFFER_SCALE,
    CROP_FIT_SCALE,
    transformedSize,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
