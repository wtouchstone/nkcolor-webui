(() => {
  'use strict';

  const glyphs = globalThis.NkcolorGlyphs;

  const MODE_CLASSES = Object.freeze({
    scan: 'scan-frame-card',
    edit: 'edit-frame-card',
    precal: 'precalibration-card',
  });

  function noAction() {}

  function defaultLoadImage(image, source) {
    if (image.localName === 'img') image.src = source;
  }

  function defaultCreateMedia(kind) {
    return document.createElement(kind === 'canvas' ? 'canvas' : 'img');
  }

  function mediaKind(image) {
    const kind = text(image?.kind || 'image').toLowerCase();
    if (kind === 'image' || kind === 'img') return 'image';
    if (kind === 'canvas') return 'canvas';
    throw new RangeError('FrameCard media kind must be image or canvas.');
  }

  function createModeAdapter(mode, options = {}) {
    if (!Object.prototype.hasOwnProperty.call(MODE_CLASSES, mode)) {
      throw new RangeError('FrameCard mode must be scan, edit, or precal.');
    }
    for (const name of ['action', 'createMedia', 'loadImage', 'releaseImage', 'dispose']) {
      if (options[name] !== undefined && typeof options[name] !== 'function') {
        throw new TypeError(`FrameCard ${name} must be a function.`);
      }
    }
    return Object.freeze({
      mode,
      className: MODE_CLASSES[mode],
      action: options.action || noAction,
      createMedia: options.createMedia || defaultCreateMedia,
      loadImage: options.loadImage || defaultLoadImage,
      releaseImage: options.releaseImage || noAction,
      dispose: options.dispose || noAction,
    });
  }

  function createScanModeAdapter(options) {
    return createModeAdapter('scan', options);
  }

  function createEditModeAdapter(options) {
    return createModeAdapter('edit', options);
  }

  function createPrecalModeAdapter(options) {
    return createModeAdapter('precal', options);
  }

  function text(value) {
    return value === undefined || value === null ? '' : String(value);
  }

  class FrameCard {
    constructor(adapter, item, context = {}) {
      if (!adapter || !Object.prototype.hasOwnProperty.call(MODE_CLASSES, adapter.mode)) {
        throw new TypeError('FrameCard needs a mode adapter.');
      }
      if (!item || typeof item !== 'object' || !text(item.key)) {
        throw new TypeError('FrameCard item needs a key.');
      }
      this.adapter = adapter;
      this.item = item;
      this.context = context;
      this.key = text(item.key);
      this.disposed = false;
      this._image = null;
      this._imageSource = null;
      this._imageUpdateKey = null;
      this._imageKind = null;
      this._placeholder = null;
      this._queuePointerId = null;
      this._queueKeyboardActive = false;

      this.element = document.createElement('article');
      this.element.dataset.listKey = this.key;
      this.element.dataset.frameMode = adapter.mode;
      this._createStructure();
      this.update(item, context);
    }

    _createStructure() {
      if (this.adapter.mode === 'scan') {
        this._mediaHost = document.createElement('div');
        this._mediaHost.className = 'scan-frame-image';
        this._status = document.createElement('span');
        this._status.className = 'scan-frame-state';
        this._status.dataset.frameRole = 'status';
        this._mediaHost.append(this._status);
        this._mediaHost.onclick = event => {
          if (!this.disposed && this.item.imageInteractive) {
            this._action('activate', null, event);
          }
        };
        this.element.append(this._mediaHost);
        this._createScanControls();
      } else {
        this._mediaHost = this.element;
        this._caption = document.createElement('span');
        this._caption.dataset.frameRole = 'caption';
        this.element.append(this._caption);
        this._warning = document.createElement('span');
        this._warning.className = 'nikon-warning';
        this._warning.dataset.frameRole = 'warning';
        glyphs.render(this._warning, 'warning');
        this._warning.hidden = true;
        this.element.append(this._warning);
        this._createLightToggle();
        if (this.adapter.mode === 'edit') this._createEditSelector();
        this.element.onclick = event => {
          if (
            !this.disposed
            && this.item.interactive
            && !event.target.closest('[data-frame-action]')
          ) {
            this._action('activate', null, event);
          }
        };
        this.element.onkeydown = event => {
          if (
            !this.disposed
            && this.item.interactive
            && event.target === this.element
            && (event.key === 'Enter' || event.key === ' ')
          ) {
            event.preventDefault();
            this._action('activate', null, event);
          }
        };
      }

      if (this.adapter.mode !== 'precal') {
        this.element.oncontextmenu = event => {
          if (
            this.disposed
            || (this.adapter.mode !== 'scan' && !this.item.interactive)
          ) return;
          event.preventDefault();
          this._action('context', null, event);
        };
      }
    }

    /**
     * The roll analysis badges in the caption bar: whether the frame shows a
     * color chart, and its detected or chosen light. Each is a toggle.
     */
    _createLightToggle() {
      this._badges = document.createElement('div');
      this._badges.className = 'frame-badges';
      this._badges.hidden = true;
      this._chart = this._badgeButton('frame-chart', 'toggle-chart', 'chart');
      this._light = this._badgeButton('frame-light', 'toggle-light', 'light');
      this._badges.append(this._chart, this._light);
      this.element.append(this._badges);
    }

    _badgeButton(className, action, field) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `frame-badge ${className}`;
      button.dataset.frameAction = action;
      button.hidden = true;
      button.onclick = event => {
        event.stopPropagation();
        if (!this.disposed && this.item[field]) this._action(action, null, event);
      };
      return button;
    }

    _updateBadge(button, badge, data) {
      button.hidden = !badge;
      if (!badge) return;
      if (button.dataset.glyph !== badge.glyph) glyphs.render(button, badge.glyph);
      for (const [key, value] of Object.entries(data)) button.dataset[key] = text(value);
      button.classList.toggle('marked', Boolean(badge.marked));
      button.title = text(badge.title);
      button.setAttribute('aria-label', text(badge.title));
    }

    _updateLight(item) {
      const {light, chart} = item;
      this._badges.hidden = !light && !chart;
      this.element.classList.toggle('has-light', Boolean(light || chart));
      this._updateBadge(this._light, light, {light: light?.light});
      this._updateBadge(this._chart, chart, {chart: chart?.chart});
    }

    _createEditSelector() {
      this._selector = document.createElement('button');
      this._selector.type = 'button';
      this._selector.className = 'edit-frame-select';
      this._selector.dataset.frameAction = 'toggle-selection';
      this._selector.onclick = event => {
        event.stopPropagation();
        if (!this.disposed && this._isSelectable(this.item)) {
          this._action('toggle-selection', null, event);
        }
      };
      this.element.append(this._selector);
    }

    _createScanControls() {
      const controls = document.createElement('div');
      controls.className = 'scan-frame-controls';

      this._queue = document.createElement('input');
      this._queue.type = 'checkbox';
      this._queue.title = 'Include in scan';
      this._queue.dataset.frameControl = 'queue';
      this._queue.onchange = event => {
        if (!this.disposed) this._action('queue', this._queue.checked, event);
      };
      this._queue.onpointerdown = event => {
        if (this.disposed || event.button !== 0 || this._queuePointerId !== null) return;
        this._queuePointerId = event.pointerId;
        this._queue.setPointerCapture(event.pointerId);
        this._action('queue-begin', null, event);
      };
      this._queue.onpointerup = event => this._finishQueuePointer(event);
      this._queue.onpointercancel = event => this._finishQueuePointer(event);
      this._queue.onlostpointercapture = event => this._finishQueuePointer(event);
      this._queue.onkeydown = event => {
        if (
          !this.disposed
          && !this._queueKeyboardActive
          && (event.key === 'Enter' || event.key === ' ')
        ) {
          this._queueKeyboardActive = true;
          this._action('queue-begin', null, event);
        }
      };
      this._queue.onkeyup = event => {
        if (
          !this.disposed
          && this._queueKeyboardActive
          && (event.key === 'Enter' || event.key === ' ')
        ) {
          this._queueKeyboardActive = false;
          this._action('queue-end', null, event);
        }
      };
      this._queue.onblur = event => {
        if (!this.disposed && this._queueKeyboardActive) {
          this._queueKeyboardActive = false;
          this._action('queue-end', null, event);
        }
      };

      this._offset = document.createElement('input');
      this._offset.type = 'text';
      this._offset.inputMode = 'decimal';
      this._offset.className = 'frame-offset-scrub';
      this._offset.title = (
        'Frame offset adjustment in millimetres. nkscan centers the full frame after metering.'
      );
      this._offset.dataset.frameControl = 'offset';
      this._offset.onfocus = event => {
        if (!this.disposed) this._action('offset-begin', this._offset.value, event);
      };
      this._offset.oninput = event => {
        if (!this.disposed) this._action('offset-input', this._offset.value, event);
      };
      this._offset.onchange = event => {
        if (!this.disposed) this._action('offset-change', this._offset.value, event);
      };
      this._offset.onblur = event => {
        if (!this.disposed) this._action('offset-blur', this._offset.value, event);
      };
      this._offset.onkeydown = event => {
        if (!this.disposed && event.key === 'Enter') {
          event.preventDefault();
          this._offset.blur();
        }
      };
      const offsetControl = document.createElement('span');
      offsetControl.className = 'frame-offset-control';
      offsetControl.append(this._offset);

      this._scanIndex = document.createElement('input');
      this._scanIndex.type = 'number';
      this._scanIndex.min = '0';
      this._scanIndex.step = '1';
      this._scanIndex.inputMode = 'numeric';
      this._scanIndex.className = 'scan-index-input';
      this._scanIndex.title = 'Output file index';
      this._scanIndex.dataset.frameControl = 'scan-index';
      this._scanIndex.onchange = event => {
        if (!this.disposed) this._action('scan-index-change', this._scanIndex.value, event);
      };
      this._scanIndex.onkeydown = event => {
        if (!this.disposed && event.key === 'Enter') this._scanIndex.blur();
      };

      const rotate = document.createElement('span');
      rotate.className = 'scan-frame-rotate';
      this._rotateLeft = this._glyphButton('rotate-left', 'rotateLeft', 'Rotate frame left');
      this._rotateRight = this._glyphButton('rotate-right', 'rotateRight', 'Rotate frame right');
      rotate.append(this._rotateLeft, this._rotateRight);
      this._focus = this._glyphButton('autofocus', 'autofocus', 'Autofocus this frame');
      this._preview = this._glyphButton('preview', 'preview', 'Preview frame');
      // The buttons travel together. A narrow card moves the whole group to a
      // second line instead of pushing it past the card edge.
      const actions = document.createElement('span');
      actions.className = 'scan-frame-actions';
      actions.append(rotate, this._focus, this._preview);
      controls.append(offsetControl, actions);
      // One bar keeps the queue box and the index box on the same line,
      // whatever height each control takes.
      this._queue.className = 'scan-frame-queue';
      this._scanIndex.classList.add('scan-frame-index');
      const topBar = document.createElement('div');
      topBar.className = 'scan-frame-topbar';
      topBar.append(this._queue, this._scanIndex);
      this._mediaHost.append(topBar);
      this.element.append(controls);
    }

    /** An action button that shows one shared glyph instead of a word. */
    _glyphButton(action, glyph, title) {
      const button = this._actionButton(action, '', title);
      button.classList.add('icon-button');
      button.setAttribute('aria-label', title);
      glyphs.render(button, glyph);
      return button;
    }

    _actionButton(action, label, title) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.title = title;
      button.dataset.frameAction = action;
      button.onclick = event => {
        event.stopPropagation();
        if (!this.disposed) this._action(action, null, event);
      };
      return button;
    }

    _action(name, value, event) {
      this.adapter.action(name, this.item, value, event, this.context, this);
    }

    _isSelectable(item) {
      return item.selectable === undefined
        ? Boolean(item.interactive)
        : Boolean(item.selectable);
    }

    _finishQueuePointer(event) {
      if (this._queuePointerId === null) return;
      if (event?.pointerId !== undefined && event.pointerId !== this._queuePointerId) return;
      const pointerId = this._queuePointerId;
      this._queuePointerId = null;
      if (
        event?.type !== 'lostpointercapture'
        && this._queue.hasPointerCapture(pointerId)
      ) {
        this._queue.releasePointerCapture(pointerId);
      }
      if (!this.disposed) this._action('queue-end', null, event);
    }

    _className(item) {
      const names = [this.adapter.className];
      if (item.active) names.push('active');
      if (this.adapter.mode === 'scan' && item.queued) names.push('selected');
      if (this.adapter.mode === 'edit' && item.selected) names.push('batch-selected');
      if (item.preparing) names.push('preparing');
      if (item.unreadable) names.push('unreadable');
      for (const name of Array.isArray(item.classes) ? item.classes : []) {
        if (name && !names.includes(String(name))) names.push(String(name));
      }
      return names.join(' ');
    }

    _releaseImage() {
      if (this._image === null) return;
      this.adapter.releaseImage(this._image, this.item, this.context, this);
      this._image.remove();
      this._image = null;
      this._imageSource = null;
      this._imageUpdateKey = null;
      this._imageKind = null;
    }

    _updateMedia(item, options = {}) {
      const image = item.image;
      const kind = image ? mediaKind(image) : null;
      const hasMedia = image && (
        (image.source !== undefined && image.source !== null) || kind === 'canvas'
      );
      if (hasMedia) {
        if (this._placeholder !== null) {
          this._placeholder.remove();
          this._placeholder = null;
        }
        if (this._image !== null && this._imageKind !== kind) this._releaseImage();
        if (this._image === null) {
          this._image = this.adapter.createMedia(kind, item, this.context, this);
          if (!(this._image instanceof Element)) {
            throw new TypeError('FrameCard createMedia must return an element.');
          }
          this._imageKind = kind;
          if (kind === 'image') this._image.decoding = 'async';
          this._image.dataset.frameRole = 'image';
          this._mediaHost.insertBefore(
            this._image,
            this.adapter.mode === 'scan' ? this._status : this._caption,
          );
        }
        if (kind === 'image') {
          this._image.alt = text(image.alt);
        } else {
          this._image.setAttribute('role', 'img');
          this._image.setAttribute('aria-label', text(image.alt));
        }
        const updateKey = image.version === undefined ? image.source : image.version;
        const forceCanvas = Boolean(options.forceCanvas) && kind === 'canvas';
        if (
          forceCanvas
          || this._imageUpdateKey !== updateKey
          || this._imageSource !== image.source
        ) {
          this._imageSource = image.source;
          this._imageUpdateKey = updateKey;
          this.adapter.loadImage(
            this._image,
            image.source,
            item,
            this.context,
            this,
          );
        }
        return;
      }

      this._releaseImage();
      if (item.placeholder) {
        if (this._placeholder === null) {
          this._placeholder = document.createElement('div');
          this._placeholder.dataset.frameRole = 'placeholder';
          this._mediaHost.insertBefore(
            this._placeholder,
            this.adapter.mode === 'scan' ? this._status : this._caption,
          );
        }
        this._placeholder.className = text(item.placeholder.className);
        this._placeholder.textContent = text(item.placeholder.text);
      } else if (this._placeholder !== null) {
        this._placeholder.remove();
        this._placeholder = null;
      }
    }

    update(item, context = this.context, options = {}) {
      if (this.disposed) throw new Error('Cannot update a disposed FrameCard.');
      if (!item || typeof item !== 'object' || text(item.key) !== this.key) {
        throw new Error('FrameCard updates must keep the same key.');
      }
      this.item = item;
      this.context = context;
      this.element.className = this._className(item);
      this.element.dataset.listKey = this.key;
      if (item.captureId === undefined || item.captureId === null) {
        delete this.element.dataset.captureId;
      } else {
        this.element.dataset.captureId = text(item.captureId);
      }
      this.element.tabIndex = item.interactive ? 0 : -1;
      this._updateMedia(item, options);

      if (this.adapter.mode === 'scan') {
        this._status.textContent = text(item.status);
        this._queue.checked = Boolean(item.queued);
        this._queue.setAttribute(
          'aria-label',
          `Include frame ${text(item.frame)} in scan`,
        );
        if (document.activeElement !== this._offset) {
          this._offset.value = text(item.offset === undefined ? 0 : item.offset);
        }
        if (document.activeElement !== this._scanIndex) {
          this._scanIndex.value = text(item.scanIndex === undefined ? item.frame : item.scanIndex);
        }
        this._scanIndex.setAttribute('aria-label', `Output index for frame ${text(item.frame)}`);
        this._offset.setAttribute(
          'aria-label',
          `Frame offset adjustment for frame ${text(item.frame)}${item.offsetUnit ? ` in ${text(item.offsetUnit)}` : ''}`,
        );
        const unit = text(item.offsetUnit);
        this._offset.title = (
          `Frame ${text(item.frame)} offset along the film`
          + `${unit ? ` in ${unit}` : ''}`
          + '. nkscan centers the full frame after metering.'
        );
        this._status.title = (
          `Frame ${text(item.frame)} state: ${text(item.status) || 'unknown'}`
        );
        this._queue.title = `Include frame ${text(item.frame)} in the next scan`;
        // An unchecked frame takes no number (user direction, 2026-10-30).
        this._scanIndex.disabled = Boolean(item.scanIndexDisabled);
        this._scanIndex.title = item.scanIndexDisabled
          ? ''
          : `Output file index for frame ${text(item.frame)}`;
        this._rotateLeft.title = `Rotate frame ${text(item.frame)} left`;
        this._rotateRight.title = `Rotate frame ${text(item.frame)} right`;
        this._focus.title = `Run autofocus on frame ${text(item.frame)}`;
        this._preview.title = `Scan a quick preview of frame ${text(item.frame)}`;
        this._rotateLeft.setAttribute(
          'aria-label',
          `Rotate frame ${text(item.frame)} left`,
        );
        this._rotateRight.setAttribute(
          'aria-label',
          `Rotate frame ${text(item.frame)} right`,
        );
        this._preview.disabled = Boolean(item.previewDisabled);
        this._preview.setAttribute('aria-label', `Preview frame ${text(item.frame)}`);
        this._focus.disabled = Boolean(item.focusDisabled);
        this._focus.setAttribute('aria-label', `Autofocus frame ${text(item.frame)}`);
      } else {
        this._caption.textContent = text(item.caption);
        this._caption.title = text(item.title || item.warning);
        const warning = text(item.warning);
        this._warning.hidden = !warning;
        this._warning.title = warning;
        this._warning.setAttribute('aria-label', warning);
        this._updateLight(item);
        if (this._selector) {
          const selectable = this._isSelectable(item);
          this._selector.hidden = !selectable;
          this._selector.disabled = !selectable;
          this._selector.classList.toggle('selected', Boolean(item.selected));
          this._selector.title = item.selected
            ? 'Remove from selection'
            : 'Add to selection';
          this._selector.setAttribute('aria-label', this._selector.title);
          this._selector.setAttribute('aria-pressed', String(Boolean(item.selected)));
        }
      }
      return this.element;
    }

    dispose() {
      if (this.disposed) return;
      this._finishQueuePointer();
      if (this._queueKeyboardActive) {
        this._queueKeyboardActive = false;
        this._action('queue-end', null, null);
      }
      this.disposed = true;
      this._releaseImage();
      this.adapter.dispose(this.item, this.context, this);
      this.element.remove();
    }
  }

  globalThis.NkcolorFrameCard = Object.freeze({
    FrameCard,
    createModeAdapter,
    createScanModeAdapter,
    createEditModeAdapter,
    createPrecalModeAdapter,
  });
})();
