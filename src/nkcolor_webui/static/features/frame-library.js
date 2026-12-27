(function (root) {
  'use strict';

  const glyphs = root.NkcolorGlyphs;
  const evidence = root.NkcolorNikonEvidence;
  const frameStatus = root.NkcolorFrameStatus;

  function noAction() {}

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`FrameLibraryFeature ${name} must be a function.`);
    }
    return value;
  }

  function finiteInteger(value, fallback, minimum, name) {
    const number = value === undefined ? fallback : Number(value);
    if (!Number.isInteger(number) || number < minimum) {
      throw new RangeError(`FrameLibraryFeature ${name} must be an integer of at least ${minimum}.`);
    }
    return number;
  }

  // JSON text with the keys of every object in sorted order. The server sends
  // edits with sorted keys and the page writes them in its own order. With
  // the key order in the hash, an unchanged edit got a new thumbnail address
  // each time a frame was opened or the shared state came back, and every
  // thumbnail loaded again (Windows drive, 2026-11-18).
  function sortedJson(value) {
    if (Array.isArray(value)) return `[${value.map(sortedJson).join(',')}]`;
    if (value && typeof value === 'object') {
      const keys = Object.keys(value).filter(key => value[key] !== undefined).sort();
      return `{${keys.map(key => `${JSON.stringify(key)}:${sortedJson(value[key])}`).join(',')}}`;
    }
    return value === undefined ? 'null' : JSON.stringify(value);
  }

  function stableHash(value) {
    const text = sortedJson(value);
    let hash = 2166136261;
    for (let index = 0; index < text.length; index += 1) {
      hash ^= text.charCodeAt(index);
      hash = Math.imul(hash, 16777619);
    }
    return (hash >>> 0).toString(36);
  }

  function immediateVisibility() {
    return {observe: (_element, action) => { action(); return noAction; }};
  }

  class ThumbnailPipeline {
    constructor(options = {}) {
      const components = options.components || {};
      this._ImageThumbnail = requireFunction(components.ImageThumbnail, 'ImageThumbnail');
      const ThumbnailBlobLoader = requireFunction(
        components.ThumbnailBlobLoader,
        'ThumbnailBlobLoader',
      );
      const ObjectUrlStore = requireFunction(components.ObjectUrlStore, 'ObjectUrlStore');
      const loadBlob = requireFunction(options.loadBlob, 'thumbnail loadBlob');
      this._concurrency = finiteInteger(options.concurrency, 4, 1, 'thumbnail concurrency');
      this._maxEntries = finiteInteger(options.maxEntries, 256, 0, 'thumbnail cache entries');
      this._maxBytes = finiteInteger(
        options.maxBytes,
        256 * 1024 * 1024,
        0,
        'thumbnail cache bytes',
      );
      this._controllers = new WeakMap();
      this._sources = new WeakMap();
      this._retries = new WeakMap();
      this._retryTimers = new Map();
      this._images = new Set();
      this._sequence = 0;
      this._disposed = false;
      this._visibilityActions = new Map();
      this._observer = null;
      this._useGeometryFallback = options.createIntersectionObserver === undefined
        && options.visibility === undefined
        && typeof root.IntersectionObserver === 'function';
      this._visibilityFrame = null;
      this._visibilityScrollListener = null;
      this._visibilityResizeListener = null;
      this._visibilityMarginPx = 600;
      this._retryDelaysMs = [400, 1200, 2500];
      this._isIdle = typeof options.isIdle === 'function' ? options.isIdle : (() => true);
      this._idleDelayMs = finiteInteger(options.idleDelayMs, 350, 0, 'thumbnail idle delay');
      this._idleStepMs = finiteInteger(options.idleStepMs, 80, 0, 'thumbnail idle step');
      this._idleTimer = null;
      this._objectUrls = options.objectUrls || new ObjectUrlStore(options.urlApi || root.URL);
      this._visibility = options.visibility || this._createVisibility(options);
      this._loader = new ThumbnailBlobLoader({
        concurrency: this._concurrency,
        maxEntries: this._maxEntries,
        maxBytes: this._maxBytes,
        loadBlob: (source, loadOptions) => Promise.resolve()
          .then(() => loadBlob(source, loadOptions))
          .finally(() => {
            if (!this._disposed && this._useGeometryFallback) {
              this._scheduleIdleBackfill(this._idleStepMs);
            }
          }),
        createAbortController: options.createAbortController,
      });
      this._onError = typeof options.onError === 'function' ? options.onError : noAction;
      if (this._useGeometryFallback) this._bindVisibilityListeners();
    }

    get active() { return this._loader.active; }
    get queued() { return this._loader.queued; }
    get cachedEntries() { return this._loader.cachedEntries; }
    get cachedBytes() { return this._loader.cachedBytes; }
    get disposed() { return this._disposed; }

    _bindVisibilityListeners() {
      const schedule = () => this._scheduleVisibilityCheck();
      this._visibilityScrollListener = schedule;
      this._visibilityResizeListener = schedule;
      root.document?.addEventListener?.('scroll', this._visibilityScrollListener, {
        capture: true,
        passive: true,
      });
      root.addEventListener?.('resize', this._visibilityResizeListener, {passive: true});
    }

    _unbindVisibilityListeners() {
      if (this._visibilityFrame !== null && typeof root.cancelAnimationFrame === 'function') {
        root.cancelAnimationFrame(this._visibilityFrame);
      }
      this._visibilityFrame = null;
      if (this._visibilityScrollListener) {
        root.document?.removeEventListener?.('scroll', this._visibilityScrollListener, true);
        this._visibilityScrollListener = null;
      }
      if (this._visibilityResizeListener) {
        root.removeEventListener?.('resize', this._visibilityResizeListener);
        this._visibilityResizeListener = null;
      }
    }

    _scheduleVisibilityCheck() {
      if (this._disposed || !this._useGeometryFallback) return;
      if (!this._visibilityActions.size && !this._hasErroredImages()) return;
      if (this._visibilityFrame !== null) return;
      if (typeof root.requestAnimationFrame !== 'function') {
        this.checkVisibility();
        return;
      }
      this._visibilityFrame = root.requestAnimationFrame(() => {
        this._visibilityFrame = null;
        this.checkVisibility();
      });
    }

    _hasErroredImages() {
      for (const image of this._images) {
        const controller = this._controllers.get(image);
        if (controller && controller.error !== null) return true;
      }
      return false;
    }

    _isElementWithinMargin(element, marginPx) {
      if (!element || !element.isConnected || typeof element.getBoundingClientRect !== 'function') {
        return false;
      }
      let rect = element.getBoundingClientRect();
      // In WebKit/Safari, an unloaded <img> with inline height: 100% inside a
      // height: auto card can report 0 height before its image loads; fall
      // back to the card's own box so IntersectionObserver misses never strand
      // sidebar thumbnails.
      if ((rect.width <= 0 || rect.height <= 0) && element.parentElement?.getBoundingClientRect) {
        const parentRect = element.parentElement.getBoundingClientRect();
        if (parentRect.width > 0 && parentRect.height > 0) rect = parentRect;
      }
      if (rect.width <= 0 && rect.height <= 0) return false;
      const viewHeight = Number(root.innerHeight) || 0;
      const viewWidth = Number(root.innerWidth) || 0;
      if (viewHeight > 0 && (rect.bottom < -marginPx || rect.top > viewHeight + marginPx)) {
        return false;
      }
      if (viewWidth > 0 && (rect.right < -marginPx || rect.left > viewWidth + marginPx)) {
        return false;
      }
      const getStyle = typeof root.getComputedStyle === 'function' ? root.getComputedStyle : null;
      let ancestor = element.parentElement;
      while (ancestor && ancestor !== root.document?.body && ancestor !== root.document?.documentElement) {
        const style = getStyle ? getStyle(ancestor) : null;
        if (style) {
          if (style.display === 'none' || style.visibility === 'hidden') return false;
          const clipsY = style.overflowY === 'auto' || style.overflowY === 'scroll'
            || style.overflowY === 'overlay' || style.overflowY === 'hidden';
          const clipsX = style.overflowX === 'auto' || style.overflowX === 'scroll'
            || style.overflowX === 'overlay' || style.overflowX === 'hidden';
          if (clipsY || clipsX) {
            const box = ancestor.getBoundingClientRect();
            if (box.width <= 0 && box.height <= 0) return false;
            if (clipsY && (rect.bottom < box.top - marginPx || rect.top > box.bottom + marginPx)) {
              return false;
            }
            if (clipsX && (rect.right < box.left - marginPx || rect.left > box.right + marginPx)) {
              return false;
            }
          }
        }
        ancestor = ancestor.parentElement;
      }
      return true;
    }

    _clearIdleTimer() {
      if (this._idleTimer !== null) {
        root.clearTimeout(this._idleTimer);
        this._idleTimer = null;
      }
    }

    _scheduleIdleBackfill(delayMs = this._idleDelayMs) {
      if (this._disposed || !this._useGeometryFallback) return;
      if (!this._visibilityActions.size && !this._hasErroredImages()) return;
      if (this._idleTimer !== null) return;
      this._idleTimer = root.setTimeout(() => {
        this._idleTimer = null;
        this._runIdleBackfill();
      }, Math.max(0, Number(delayMs) || 0));
    }

    notifyIdle() {
      if (this._disposed || !this._useGeometryFallback) return false;
      if (!this._visibilityActions.size && !this._hasErroredImages()) return false;
      this._scheduleIdleBackfill(this._idleStepMs);
      return true;
    }

    _elementScrollDistance(element) {
      if (!element || !element.isConnected || typeof element.getBoundingClientRect !== 'function') {
        return null;
      }
      const getStyle = typeof root.getComputedStyle === 'function' ? root.getComputedStyle : null;
      let ancestor = element.parentElement;
      let containerBox = null;
      while (ancestor && ancestor !== root.document?.body && ancestor !== root.document?.documentElement) {
        const style = getStyle ? getStyle(ancestor) : null;
        if (style) {
          if (style.display === 'none' || style.visibility === 'hidden') return null;
          if (
            !containerBox
            && (style.overflowY === 'auto' || style.overflowY === 'scroll'
              || style.overflowY === 'overlay')
          ) {
            const box = ancestor.getBoundingClientRect();
            if (box.width > 0 || box.height > 0) containerBox = box;
          }
        }
        ancestor = ancestor.parentElement;
      }
      let rect = element.getBoundingClientRect();
      if ((rect.width <= 0 || rect.height <= 0) && element.parentElement?.getBoundingClientRect) {
        const parentRect = element.parentElement.getBoundingClientRect();
        if (parentRect.width > 0 || parentRect.height > 0) rect = parentRect;
      }
      if (rect.width <= 0 && rect.height <= 0) return null;
      const top = containerBox ? containerBox.top : 0;
      const bottom = containerBox ? containerBox.bottom : (Number(root.innerHeight) || 0);
      if (rect.bottom < top) return top - rect.bottom;
      if (rect.top > bottom) return rect.top - bottom;
      return 0;
    }

    _pickNextIdleElement() {
      let bestRendered = null;
      let bestDistance = Infinity;
      let firstConnected = null;
      for (const element of this._visibilityActions.keys()) {
        if (!element?.isConnected) continue;
        if (!firstConnected) firstConnected = element;
        const distance = this._elementScrollDistance(element);
        if (distance !== null && distance < bestDistance) {
          bestDistance = distance;
          bestRendered = element;
        }
      }
      return bestRendered || firstConnected;
    }

    _runIdleBackfill() {
      if (this._disposed || !this._useGeometryFallback) return false;
      if (!this._visibilityActions.size && !this._hasErroredImages()) return false;
      // Visible thumbnails always take priority over off-screen backfill.
      this.checkVisibility();
      if (this._loader.active > 0 || this._loader.queued > 0) return false;
      if (!this._isIdle()) {
        this._scheduleIdleBackfill(this._idleDelayMs);
        return false;
      }
      const next = this._pickNextIdleElement();
      if (next) {
        const action = this._visibilityActions.get(next);
        this._visibilityActions.delete(next);
        this._observer?.unobserve(next);
        if (action) action();
        if (this._loader.active === 0 && this._loader.queued === 0) {
          this._scheduleIdleBackfill(this._idleStepMs);
        }
        return true;
      }
      for (const image of Array.from(this._images)) {
        if (!image?.isConnected) continue;
        const controller = this._controllers.get(image);
        const sources = this._sources.get(image);
        if (!controller || controller.error === null || !sources || this._retryTimers.has(image)) {
          continue;
        }
        this._retries.set(image, 0);
        controller.setSources(sources);
        return true;
      }
      return false;
    }

    checkVisibility(marginPx = this._visibilityMarginPx) {
      if (this._disposed || !this._useGeometryFallback) return 0;
      let triggered = 0;
      for (const [element, action] of Array.from(this._visibilityActions.entries())) {
        if (!this._visibilityActions.has(element)) continue;
        if (!this._isElementWithinMargin(element, marginPx)) continue;
        this._visibilityActions.delete(element);
        this._observer?.unobserve(element);
        triggered += 1;
        if (action) action();
      }
      for (const image of Array.from(this._images)) {
        const controller = this._controllers.get(image);
        const sources = this._sources.get(image);
        if (!controller || controller.error === null || !sources || this._retryTimers.has(image)) {
          continue;
        }
        if (!this._isElementWithinMargin(image, marginPx)) continue;
        this._retries.set(image, 0);
        controller.setSources(sources);
        triggered += 1;
      }
      if (this._visibilityActions.size > 0 || this._hasErroredImages()) {
        this._scheduleIdleBackfill(this._idleDelayMs);
      }
      return triggered;
    }

    _clearRetryTimer(image) {
      const timer = this._retryTimers.get(image);
      if (timer !== undefined) {
        root.clearTimeout(timer);
        this._retryTimers.delete(image);
      }
    }

    _handleImageError(error, image) {
      this._onError(error, image);
      if (this._disposed || error?.name === 'AbortError') return;
      const controller = this._controllers.get(image);
      const sources = this._sources.get(image);
      if (!controller || !sources || controller.error === null) return;
      const attempt = this._retries.get(image) || 0;
      if (attempt >= this._retryDelaysMs.length) return;
      this._clearRetryTimer(image);
      this._retries.set(image, attempt + 1);
      const delay = this._retryDelaysMs[attempt];
      const timer = root.setTimeout(() => {
        this._retryTimers.delete(image);
        if (this._disposed) return;
        const current = this._controllers.get(image);
        const currentSources = this._sources.get(image);
        if (!current || !currentSources || current.error === null) return;
        current.setSources(currentSources);
        this._scheduleVisibilityCheck();
      }, delay);
      this._retryTimers.set(image, timer);
    }

    _createVisibility(options) {
      const createObserver = options.createIntersectionObserver === undefined
        ? (typeof root.IntersectionObserver === 'function'
          ? callback => new root.IntersectionObserver(callback, {rootMargin: '600px'})
          : null)
        : options.createIntersectionObserver;
      if (createObserver === null) return immediateVisibility();
      requireFunction(createObserver, 'createIntersectionObserver');
      this._observer = createObserver(entries => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          const action = this._visibilityActions.get(entry.target);
          this._visibilityActions.delete(entry.target);
          this._observer.unobserve(entry.target);
          if (action) action();
        }
      });
      if (!this._observer || typeof this._observer.observe !== 'function'
          || typeof this._observer.unobserve !== 'function') {
        throw new TypeError('FrameLibraryFeature thumbnail observer is invalid.');
      }
      return {
        observe: (element, action) => {
          this._visibilityActions.set(element, action);
          this._observer.observe(element);
          this._scheduleVisibilityCheck();
          return () => {
            this._observer.unobserve(element);
            this._visibilityActions.delete(element);
          };
        },
      };
    }

    _controller(image) {
      let controller = this._controllers.get(image);
      if (controller) return controller;
      controller = new this._ImageThumbnail({
        element: image,
        key: `frame-library-thumbnail:${++this._sequence}`,
        visibility: this._visibility,
        loading: this._loader,
        objectUrls: this._objectUrls,
        onError: error => this._handleImageError(error, image),
      });
      this._controllers.set(image, controller);
      this._images.add(image);
      return controller;
    }

    load(image, sources) {
      if (this._disposed) return false;
      this._clearRetryTimer(image);
      this._retries.set(image, 0);
      this._sources.set(image, sources);
      const primary = typeof sources === 'string'
        ? sources
        : sources?.scan || sources?.preview || sources?.framing || sources?.fallback || '';
      if (primary) image.dataset.thumbnailUrl = primary;
      else delete image.dataset.thumbnailUrl;
      this._controller(image).setSources(sources);
      this._scheduleVisibilityCheck();
      return true;
    }

    whenVisible(element, action) {
      if (this._disposed) return noAction;
      requireFunction(action, 'thumbnail visibility action');
      return this._visibility.observe(element, action);
    }

    release(image) {
      this._clearRetryTimer(image);
      this._retries.delete(image);
      this._sources.delete(image);
      const controller = this._controllers.get(image);
      if (!controller) return false;
      this._observer?.unobserve(image);
      this._visibilityActions.delete(image);
      controller.dispose();
      this._controllers.delete(image);
      this._images.delete(image);
      delete image.dataset.thumbnailUrl;
      return true;
    }

    invalidate(source) {
      if (!source || typeof source !== 'string') return false;
      return this._loader.delete(source);
    }

    setMemoryLimit(memoryLimitMb) {
      const megabytes = Number(memoryLimitMb);
      if (!Number.isFinite(megabytes) || megabytes < 0) {
        throw new RangeError('FrameLibraryFeature memory limit must be non-negative.');
      }
      this._maxBytes = Math.floor(Math.max(16, megabytes * 0.2) * 1024 * 1024);
      this._loader.setLimits({maxEntries: this._maxEntries, maxBytes: this._maxBytes});
      return this._maxBytes;
    }

    setLimits(options = {}) {
      if (options.maxEntries !== undefined) {
        this._maxEntries = finiteInteger(options.maxEntries, this._maxEntries, 0, 'thumbnail cache entries');
      }
      if (options.maxBytes !== undefined) {
        this._maxBytes = finiteInteger(options.maxBytes, this._maxBytes, 0, 'thumbnail cache bytes');
      }
      this._loader.setLimits({maxEntries: this._maxEntries, maxBytes: this._maxBytes});
    }

    dispose() {
      if (this._disposed) return;
      this._disposed = true;
      this._clearIdleTimer();
      this._unbindVisibilityListeners();
      for (const timer of this._retryTimers.values()) root.clearTimeout(timer);
      this._retryTimers.clear();
      for (const image of Array.from(this._images)) this.release(image);
      this._observer?.disconnect?.();
      this._visibilityActions.clear();
      this._loader.close('frame library disposed');
      this._objectUrls.clear();
    }
  }

  function defaultEditKey(item) {
    return item?.id ? `capture:${item.id}` : '';
  }

  function libraryModel(value = {}) {
    return {
      scanFrames: Array.isArray(value.scanFrames) ? value.scanFrames : [],
      libraryItems: Array.isArray(value.libraryItems) ? value.libraryItems : [],
      activeCaptureId: value.activeCaptureId || null,
      editorAvailable: Boolean(value.editorAvailable),
      thumbnailState: value.thumbnailState || {},
    };
  }

  class FrameLibraryFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      if (!elements.editList) throw new TypeError('FrameLibraryFeature needs the Edit list.');
      const components = options.components || {};
      this._FrameCard = requireFunction(components.FrameCard, 'FrameCard');
      this._KeyedList = requireFunction(components.KeyedList, 'KeyedList');
      this._createEditModeAdapter = requireFunction(
        components.createEditModeAdapter,
        'createEditModeAdapter',
      );
      const thumbnails = options.thumbnails || {};
      this._loadThumbnail = requireFunction(thumbnails.load, 'thumbnails.load').bind(thumbnails);
      this._releaseThumbnail = requireFunction(
        thumbnails.release,
        'thumbnails.release',
      ).bind(thumbnails);
      this._invalidateThumbnail = typeof thumbnails.invalidate === 'function'
        ? thumbnails.invalidate.bind(thumbnails)
        : noAction;
      this._checkThumbnailVisibility = typeof thumbnails.checkVisibility === 'function'
        ? thumbnails.checkVisibility.bind(thumbnails)
        : noAction;
      this._readEdit = typeof options.readEdit === 'function' ? options.readEdit : (() => ({}));
      this._readPrecalibration = typeof options.readPrecalibration === 'function'
        ? options.readPrecalibration
        : (() => ({}));
      this._editKey = typeof options.editKey === 'function' ? options.editKey : defaultEditKey;
      // Thumbnails are cached by URL for a year, and the server's thumbnail
      // versions restart with every server. The server identity keeps a new
      // server from showing images that an older one rendered (user report,
      // 2026-10-30: thumbnails differed from the preview and flipped back).
      this._readServerId = typeof options.readServerId === 'function'
        ? options.readServerId
        : (() => '');
      this._actions = options.actions || {};
      // The roll analysis owns each frame's light; this list only shows it.
      const light = options.light || {};
      this._frameLight = typeof light.read === 'function' ? light.read : (() => null);
      this._toggleFrameLight = typeof light.toggle === 'function' ? light.toggle : noAction;
      for (const name of ['activate', 'preview', 'scan', 'remove', 'selectionChanged']) {
        if (this._actions[name] !== undefined && typeof this._actions[name] !== 'function') {
          throw new TypeError(`FrameLibraryFeature actions.${name} must be a function.`);
        }
      }
      const media = options.media || {};
      for (const name of ['create', 'loadFraming', 'release']) {
        if (media[name] !== undefined && typeof media[name] !== 'function') {
          throw new TypeError(`FrameLibraryFeature media.${name} must be a function.`);
        }
      }
      this._elements = elements;
      this._document = options.document || root.document;
      this._window = options.window || root;
      this._media = media;
      this._model = libraryModel();
      this._selection = new Set();
      this._batchEdits = false;
      this._thumbnailOverrides = new Map();
      this._thumbnailInvalidations = new Map();
      this._captureSources = new Map();
      this._controllers = new Map();
      this._forceCanvasMedia = false;
      this._signature = '';
      this._contextTarget = null;
      // The image that Delete removes: the one the card shows (2026-11-18)
      this._contextCapture = null;
      this._disposed = false;
      this._bound = false;

      this._adapter = this._createEditModeAdapter({
        createMedia: (kind, item) => this._createMedia(kind, item),
        loadImage: (element, source, item) => this._loadMedia(element, source, item),
        releaseImage: element => this._releaseMedia(element),
        action: (name, item, _value, event) => this._cardAction(name, item, event),
      });
      this._list = new this._KeyedList(elements.editList, {
        key: view => view.key,
        create: view => this._createListNode(view),
        update: (node, view) => this._updateListNode(node, view),
        dispose: (_node, _view, key) => this._disposeListNode(key),
        scrollContainers: () => [
          elements.editList,
          elements.editList.parentElement,
          elements.editPanel,
        ].filter(Boolean),
      });
      this.bind();
    }

    get batchEdits() { return this._batchEdits; }
    get size() { return this._controllers.size; }
    get selection() { return new Set(this._selection); }

    card(key) {
      return this._controllers.get(String(key)) || null;
    }

    revealCapture(captureId) {
      if (this._disposed || captureId === undefined || captureId === null) return false;
      const wanted = String(captureId);
      const controller = Array.from(this._controllers.values()).find(
        candidate => String(candidate.item?.captureId ?? '') === wanted,
      );
      const rail = this._elements.editList.parentElement;
      if (!controller || !rail) return false;
      const railBounds = rail.getBoundingClientRect();
      const cardBounds = controller.element.getBoundingClientRect();
      if (railBounds.height <= 0 || cardBounds.height <= 0) return false;
      if (cardBounds.top < railBounds.top) {
        rail.scrollTop += cardBounds.top - railBounds.top;
      } else if (cardBounds.bottom > railBounds.bottom) {
        rail.scrollTop += cardBounds.bottom - railBounds.bottom;
      }
      this._checkThumbnailVisibility();
      return true;
    }

    bind() {
      if (this._bound) return;
      this._bound = true;
      if (this._elements.selectAllButton) {
        this._elements.selectAllButton.onclick = () => this.toggleSelectAll();
      }
      if (this._elements.batchToggle) {
        this._elements.batchToggle.onchange = () => {
          this.setBatchEdits(this._elements.batchToggle.checked);
        };
      }
      if (this._elements.contextMenu) {
        this._elements.contextMenu.onclick = event => {
          const button = event.target.closest('[data-frame-action]');
          if (!button || button.disabled || !this._contextTarget) return;
          const target = this._contextTarget;
          const capture = this._contextCapture;
          const action = button.dataset.frameAction;
          this.closeContextMenu();
          if (action === 'preview') this._actions.preview?.(target);
          else if (action === 'scan') this._actions.scan?.(target);
          // Delete removes the image the card shows. The scanner frame with
          // the same number can hold no scan or a different one (user report,
          // 2026-11-18: "i deleted one and nothing happened").
          else if (action === 'delete' && capture) this._actions.remove?.(capture);
        };
        this._onWindowPointer = event => {
          if (!event.target.closest?.('#' + this._elements.contextMenu.id)) this.closeContextMenu();
        };
        this._onWindowClose = () => this.closeContextMenu();
        this._window.addEventListener('pointerdown', this._onWindowPointer, true);
        this._window.addEventListener('blur', this._onWindowClose);
        this._window.addEventListener('resize', this._onWindowClose);
      }
    }

    _frameCapture(frame) {
      for (const field of ['scan_capture_id', 'preview_capture_id']) {
        const id = frame?.[field];
        if (!id) continue;
        const capture = this._model.libraryItems.find(item => item.id === id);
        if (capture) return capture;
      }
      return null;
    }

    _scannedCapture(frame) {
      const id = frame?.scan_capture_id;
      return id ? this._model.libraryItems.find(item => item.id === id) || null : null;
    }

    frameCapture(frame) {
      return this._frameCapture(frame);
    }

    thumbnailVersion(item, view = {}) {
      return stableHash({
        precalibration: this._readPrecalibration(this._model),
        edit: this._readEdit(item, this._model),
        cacheReady: Boolean(item?.cache_ready),
        thumbnailVersion: Number(item?.thumbnail_version) || 0,
        // A rescan keeps the frame's ID; its pixels' hash changes (2026-12-02)
        scanHash: String(item?.scan_hash || ''),
        invalidation: this._thumbnailInvalidations.get(item?.id) || 0,
        server: String(this._readServerId() || ''),
        ...(typeof view.nikonBalance === 'boolean' ? {nikonBalance: view.nikonBalance} : {}),
      });
    }

    /** ``view.nikonBalance`` (true or false) sets Nikon's balance for this
     * thumbnail over the frame's own setting: the Pre-calibration preview
     * (2026-11-27). Without it the thumbnail uses the saved edit. */
    thumbnailSource(item, view = {}) {
      const version = this.thumbnailVersion(item, view);
      const override = this._thumbnailOverrides.get(item.id);
      if (override && override.version === version) return override.source;
      if (override && typeof view.nikonBalance === 'boolean') {
        const edit = this._readEdit(item, this._model);
        const itemNikonBalance = edit?.inversion_balance?.nikon !== false;
        if (view.nikonBalance === itemNikonBalance && override.version === this.thumbnailVersion(item)) {
          return override.source;
        }
      }
      const endpoint = item.cache_error ? 'thumb.jpg' : 'edited-thumb.jpg';
      const balance = endpoint === 'edited-thumb.jpg' && typeof view.nikonBalance === 'boolean'
        ? `&nikon_balance=${view.nikonBalance ? 1 : 0}` : '';
      const source = `/api/library/${endpoint}?id=${encodeURIComponent(item.id)}&v=${version}${balance}`;
      if (!balance) this._captureSources.set(item.id, source);
      return source;
    }

    setCaptureThumbnail(captureId, source, version = null) {
      if (!captureId || !source) return false;
      const item = this._model.libraryItems.find(candidate => candidate.id === captureId);
      if (!item) return false;
      this._thumbnailOverrides.set(captureId, {
        source,
        version: version || this.thumbnailVersion(item),
      });
      this._signature = '';
      return true;
    }

    invalidateCapture(captureId) {
      if (!captureId) return false;
      const oldSource = this._captureSources.get(captureId);
      if (oldSource) this._invalidateThumbnail(oldSource);
      this._captureSources.delete(captureId);
      this._thumbnailOverrides.delete(captureId);
      this._thumbnailInvalidations.set(
        captureId,
        (this._thumbnailInvalidations.get(captureId) || 0) + 1,
      );
      this._signature = '';
      return true;
    }

    _frameState(frame) {
      return frameStatus.text(frame);
    }

    _captureView(item, logical = null, key = null) {
      const unreadable = item.process === 'unreadable';
      const preparing = !unreadable && (item.process === 'pending' || !item.cache_ready);
      const problem = evidence.captureProblem(item).text;
      // A scanned frame on the current strip shows its strip number, then its
      // file name (user direction, 2026-12-04: "put (1) at the beginning then
      // the full name"). A preview has no file of its own yet.
      const name = logical
        ? (item.preview ? `Frame ${logical.frame}` : `(${logical.frame}) ${item.name}`)
        : item.name;
      const interactive = !preparing && !unreadable;
      const view = {
        key: key || `capture:${item.id}`,
        captureId: item.id,
        sourceItem: item,
        captureItem: item,
        contextItem: logical || item,
        frame: logical?.frame,
        active: item.id === this._model.activeCaptureId,
        interactive,
        selectable: interactive,
        selected: this._selection.has(this._editKey(item)),
        preparing,
        unreadable,
        warning: problem && item.process !== 'pending' ? problem : '',
        title: problem || '',
        light: this._frameLight(item),
        caption: logical
          ? `${name} · ${this._frameState(logical)}`
          : preparing
            ? `${name} · Preparing`
            : unreadable
              ? `${name} · ${item.warning || 'Could not open'}`
              : item.cache_error
                ? `${name} · Preview fallback`
                : name,
      };
      if (preparing || unreadable) {
        view.placeholder = {
          text: glyphs.text(preparing ? 'pending' : 'warning'),
          className: `edit-frame-placeholder ${preparing ? 'preparing' : 'unreadable'}`,
        };
      } else {
        view.image = {source: this.thumbnailSource(item), alt: ''};
      }
      return view;
    }

    _pendingView(frame) {
      const view = {
        key: `frame:${frame.index}`,
        sourceItem: frame,
        contextItem: frame,
        frame: frame.frame,
        interactive: true,
        selectable: false,
        caption: `Frame ${frame.frame} · ${this._frameState(frame)}`,
      };
      if (frame.hasThumbnail) {
        view.image = {
          kind: 'canvas',
          alt: `Frame ${frame.frame}`,
          version: `${frame.thumbnailVersion}:${frame.offset}:${frame.quarterTurns || 0}`,
        };
      } else {
        view.placeholder = {text: String(frame.frame), className: 'edit-frame-placeholder'};
      }
      return view;
    }

    _views() {
      const shown = new Set();
      const views = [];
      for (const frame of this._model.scanFrames) {
        const capture = this._frameCapture(frame);
        if (capture) {
          views.push(this._captureView(capture, frame, `frame:${frame.index}`));
          if (frame.scan_capture_id) shown.add(frame.scan_capture_id);
          if (frame.preview_capture_id) shown.add(frame.preview_capture_id);
        } else {
          views.push(this._pendingView(frame));
        }
      }
      for (const item of this._model.libraryItems) {
        if (!shown.has(item.id)) views.push(this._captureView(item));
      }
      if (!views.length) {
        views.push({key: 'empty', empty: true, text: 'Open a folder or scan frames to begin.'});
      }
      return views;
    }

    precalibrationEntries() {
      const shown = new Set();
      const entries = [];
      for (const frame of this._model.scanFrames) {
        const capture = this._frameCapture(frame);
        if (!capture) continue;
        entries.push({key: `frame:${frame.index}`, capture, logicalFrame: frame});
        if (frame.scan_capture_id) shown.add(frame.scan_capture_id);
        if (frame.preview_capture_id) shown.add(frame.preview_capture_id);
      }
      for (const capture of this._model.libraryItems) {
        if (!shown.has(capture.id)) {
          entries.push({key: `capture:${capture.id}`, capture, logicalFrame: null});
        }
      }
      return entries;
    }

    _createMedia(kind, item) {
      if (this._media.create) return this._media.create(kind, item);
      return this._document.createElement(kind === 'canvas' ? 'canvas' : 'img');
    }

    _loadMedia(element, source, item) {
      if (item.image?.kind === 'canvas') {
        if (this._media.loadFraming) this._media.loadFraming(element, item.sourceItem);
        return;
      }
      this._loadThumbnail(element, source);
    }

    _releaseMedia(element) {
      if (element.localName === 'img') this._releaseThumbnail(element);
      this._media.release?.(element);
    }

    _createListNode(view) {
      if (view.empty) {
        const empty = this._document.createElement('div');
        empty.className = 'edit-frame-empty';
        empty.dataset.listKey = view.key;
        empty.textContent = view.text;
        return empty;
      }
      const controller = new this._FrameCard(this._adapter, view);
      this._controllers.set(view.key, controller);
      return controller.element;
    }

    _updateListNode(node, view) {
      if (view.empty) {
        node.textContent = view.text;
        return node;
      }
      const controller = this._controllers.get(view.key);
      if (!controller) throw new Error(`FrameLibraryFeature lost card ${view.key}.`);
      controller.update(view, undefined, {forceCanvas: this._forceCanvasMedia});
      return node;
    }

    _disposeListNode(key) {
      const controller = this._controllers.get(key);
      if (!controller) return;
      this._controllers.delete(key);
      controller.dispose();
    }

    _cardAction(name, view, event) {
      if (name === 'activate') {
        if (view.captureItem) this._actions.activate?.(view.captureItem, event);
        else this._actions.unavailable?.(view.sourceItem, event);
      } else if (name === 'toggle-selection' && view.captureItem) {
        this.toggleSelection(view.captureItem);
      } else if (name === 'toggle-light' && view.captureItem) {
        this._toggleFrameLight(view.captureItem);
      } else if (name === 'context') {
        this.openContextMenu(event, view.contextItem);
      }
    }

    _physicalFrame(item) {
      if (Number.isInteger(item?.index)) {
        return this._model.scanFrames.find(frame => frame.index === item.index) || null;
      }
      if (Number.isInteger(item?.frame)) {
        return this._model.scanFrames.find(frame => frame.frame === item.frame + 1) || null;
      }
      return null;
    }

    openContextMenu(event, item) {
      const menu = this._elements.contextMenu;
      if (!menu) return false;
      event?.preventDefault?.();
      const physical = this._physicalFrame(item);
      this._contextTarget = physical || item;
      const actual = item?.id && !item.preview ? item : this._scannedCapture(physical || item);
      this._contextCapture = actual || null;
      for (const button of menu.querySelectorAll('button')) {
        const action = button.dataset.frameAction;
        button.disabled = action === 'delete' ? !actual : !physical;
      }
      const x = Number(event?.clientX) || 0;
      const y = Number(event?.clientY) || 0;
      menu.style.left = `${Math.min(x, this._window.innerWidth - 170)}px`;
      menu.style.top = `${Math.min(y, this._window.innerHeight - 120)}px`;
      menu.classList.remove('hidden');
      return true;
    }

    closeContextMenu() {
      if (!this._elements.contextMenu) return;
      this._elements.contextMenu.classList.add('hidden');
      this._contextTarget = null;
      this._contextCapture = null;
    }

    selectableCaptures() {
      return this._model.libraryItems.filter(
        item => item.process !== 'pending' && item.process !== 'unreadable',
      );
    }

    selectedCaptures() {
      return this.selectableCaptures().filter(item => this._selection.has(this._editKey(item)));
    }

    toggleSelection(item) {
      const key = this._editKey(item);
      if (!key) return false;
      if (this._selection.has(key)) this._selection.delete(key);
      else this._selection.add(key);
      this._signature = '';
      this.renderEdit();
      this._updateSelectionBar();
      this._selectionChanged();
      return true;
    }

    toggleSelectAll() {
      const items = this.selectableCaptures();
      const allSelected = items.length && items.every(item => this._selection.has(this._editKey(item)));
      this._selection = allSelected ? new Set() : new Set(items.map(item => this._editKey(item)));
      this._signature = '';
      this.renderEdit();
      this._updateSelectionBar();
      this._selectionChanged();
    }

    setBatchEdits(enabled) {
      this._batchEdits = Boolean(enabled);
      if (this._batchEdits && this._model.activeCaptureId) {
        const active = this._model.libraryItems.find(item => item.id === this._model.activeCaptureId);
        if (active) this._selection.add(this._editKey(active));
      }
      if (this.selectedCaptures().length < 2) this._batchEdits = false;
      this._signature = '';
      this.renderEdit();
      this._updateSelectionBar();
      this._selectionChanged();
      return this._batchEdits;
    }

    _selectionChanged() {
      this._actions.selectionChanged?.({
        selected: this.selectedCaptures(),
        batchEdits: this._batchEdits,
      });
    }

    _updateSelectionBar() {
      const count = this.selectedCaptures().length;
      const all = this.selectableCaptures();
      this._elements.selectionBar?.classList.toggle('hidden', count === 0);
      if (this._elements.selectionCount) {
        this._elements.selectionCount.textContent = `${count} selected`;
      }
      if (this._elements.selectAllButton) {
        this._elements.selectAllButton.textContent = count && count === all.length
          ? 'Clear all'
          : 'Select all';
      }
      if (count < 2) this._batchEdits = false;
      if (this._elements.batchToggle) {
        this._elements.batchToggle.checked = this._batchEdits;
        this._elements.batchToggle.disabled = count < 2;
        this._elements.batchToggle.closest('label')?.classList.toggle('active', this._batchEdits);
      }
    }

    _renderSignature() {
      const frames = this._model.scanFrames.map(frame => ({
        index: frame.index,
        frame: frame.frame,
        queued: frame.queued,
        hasThumbnail: frame.hasThumbnail,
        preview_capture_id: frame.preview_capture_id,
        scan_capture_id: frame.scan_capture_id,
        state: frame.state,
        version: frame.version,
        thumbnailVersion: frame.thumbnailVersion,
        offset: frame.offset,
        quarterTurns: frame.quarterTurns,
      }));
      const versions = this._model.libraryItems.map(item => [item.id, this.thumbnailVersion(item)]);
      return JSON.stringify({
        frames,
        library: this._model.libraryItems,
        active: this._model.activeCaptureId,
        selection: Array.from(this._selection).sort(),
        batch: this._batchEdits,
        versions,
      });
    }

    update(model = {}, options = {}) {
      if (this._disposed) return false;
      this._model = libraryModel(model);
      if (model.selection instanceof Set || Array.isArray(model.selection)) {
        this._selection = new Set(model.selection);
      }
      if (model.batchEdits !== undefined) this._batchEdits = Boolean(model.batchEdits);
      const signature = this._renderSignature();
      if (!options.force && signature === this._signature) return false;
      this._signature = signature;
      this._forceCanvasMedia = Boolean(options.force);
      try {
        this.renderEdit();
      } finally {
        this._forceCanvasMedia = false;
      }
      this._updateSelectionBar();
      return true;
    }

    renderEdit() {
      if (this._disposed) return false;
      this._list.set(this._views());
      this._checkThumbnailVisibility();
      return true;
    }

    dispose() {
      if (this._disposed) return;
      this._disposed = true;
      this.closeContextMenu();
      this._list.clear();
      if (this._elements.selectAllButton) this._elements.selectAllButton.onclick = null;
      if (this._elements.batchToggle) this._elements.batchToggle.onchange = null;
      if (this._elements.contextMenu) this._elements.contextMenu.onclick = null;
      if (this._onWindowPointer) {
        this._window.removeEventListener('pointerdown', this._onWindowPointer, true);
        this._window.removeEventListener('blur', this._onWindowClose);
        this._window.removeEventListener('resize', this._onWindowClose);
      }
      this._controllers.clear();
      this._selection.clear();
      this._thumbnailOverrides.clear();
      this._thumbnailInvalidations.clear();
      this._captureSources.clear();
    }
  }

  root.NkcolorFrameLibraryFeature = Object.freeze({
    FrameLibraryFeature,
    ThumbnailPipeline,
    stableHash,
  });
})(globalThis);
