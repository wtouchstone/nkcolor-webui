(function (root) {
  'use strict';

  const glyphs = root.NkcolorGlyphs;

  const noAction = () => {};
  const resolvedFalse = async () => false;

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditGeometryFeature ${name} must be a function.`);
    }
    return value;
  }

  // Input types that take letters and digits
  const TEXT_INPUT_TYPES = Object.freeze(['text', 'search', 'email', 'url', 'password', 'tel']);

  function acceptsTypedText(target) {
    if (!target?.closest) return false;
    if (target.closest('textarea,[contenteditable="true"],[contenteditable=""]')) return true;
    const input = target.closest('input');
    if (!input) return false;
    return TEXT_INPUT_TYPES.includes(String(input.type || 'text').toLowerCase());
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function requireElement(value, name) {
    if (!value || typeof value.addEventListener !== 'function') {
      throw new TypeError(`EditGeometryFeature needs the ${name} element.`);
    }
    return value;
  }

  function requireComponent(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`EditGeometryFeature needs the ${name} component.`);
    }
    return value;
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function defaultCleanGeometry(value) {
    const result = clone(value);
    delete result.debug_crop;
    return result;
  }

  function same(first, second) {
    return JSON.stringify(first) === JSON.stringify(second);
  }

  // The server rule: Auto crop applies unless a manual crop replaced it.
  function autoCropActive(geometry) {
    return Boolean(geometry?.autocrop) && !geometry?.crop_modified;
  }

  function clamp(value, low, high) {
    return Math.max(low, Math.min(high, Number(value) || 0));
  }

  function validBounds(value) {
    if (!value || !Number.isFinite(value.left) || !Number.isFinite(value.top)
      || !Number.isFinite(value.width) || !Number.isFinite(value.height)) {
      return {left: 0, top: 0, width: 1, height: 1};
    }
    return {
      left: value.left,
      top: value.top,
      width: Math.max(1, value.width),
      height: Math.max(1, value.height),
    };
  }

  function validCrop(value, fallback = [0, 0, 1, 1]) {
    return Array.isArray(value) && value.length === 4
      ? value.map(Number) : fallback.slice();
  }

  const EDGE = 1e-9;

  function cropInside(crop, bounds) {
    return crop[0] >= bounds[0] - EDGE && crop[1] >= bounds[1] - EDGE
      && crop[2] <= bounds[2] + EDGE && crop[3] <= bounds[3] + EDGE;
  }

  /** `crop` moved inside `bounds`: no larger than the bounds, then shifted
  in. A crop that already fits does not change. */
  function cropFitted(crop, bounds) {
    const width = Math.min(crop[2] - crop[0], bounds[2] - bounds[0]);
    const height = Math.min(crop[3] - crop[1], bounds[3] - bounds[1]);
    const left = Math.max(bounds[0], Math.min(crop[0], bounds[2] - width));
    const top = Math.max(bounds[1], Math.min(crop[1], bounds[3] - height));
    return [left, top, left + width, top + height];
  }

  class EditGeometryFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('EditGeometryFeature options must be an object.');
      }
      if (!options.state || typeof options.state !== 'object' || !options.state.geometry) {
        throw new TypeError('EditGeometryFeature needs edit state with geometry.');
      }
      this.state = options.state;
      const elements = options.elements || {};
      this.elements = {
        sidebar: requireElement(elements.sidebar, 'sidebar'),
        section: requireElement(elements.section, 'crop section'),
        viewer: requireElement(elements.viewer, 'viewer'),
        overlay: requireElement(elements.overlay, 'overlay'),
        autocrop: requireElement(elements.autocrop, 'auto crop control'),
        autocropBuffer: requireElement(elements.autocropBuffer, 'auto crop buffer control'),
        rotationValue: requireElement(elements.rotationValue, 'rotation value control'),
        rotationDown: requireElement(elements.rotationDown, 'rotation down button'),
        rotationUp: requireElement(elements.rotationUp, 'rotation up button'),
        rotateCcw: requireElement(elements.rotateCcw, 'counterclockwise button'),
        rotateCw: requireElement(elements.rotateCw, 'clockwise button'),
        flipHorizontal: requireElement(elements.flipHorizontal, 'horizontal flip button'),
        flipVertical: requireElement(elements.flipVertical, 'vertical flip button'),
        guidedLevel: requireElement(elements.guidedLevel, 'guided level button'),
        applyLevel: requireElement(elements.applyLevel, 'apply level button'),
        levelStatus: requireElement(elements.levelStatus, 'level status'),
        acceptCrop: requireElement(elements.acceptCrop, 'apply crop button'),
        resetGeometry: requireElement(elements.resetGeometry, 'reset crop button'),
      };

      const components = options.components || {};
      this._RectangleTool = requireComponent(components.RectangleTool, 'RectangleTool');
      this._createCropRectangleAdapter = requireComponent(
        components.createCropRectangleAdapter,
        'crop rectangle adapter',
      );
      this._ScrubNumber = requireComponent(components.ScrubNumber, 'ScrubNumber');

      const services = options.services || {};
      this.services = Object.freeze({
        isAvailable: optionalFunction(services.isAvailable, 'services.isAvailable', () => true),
        activeId: optionalFunction(services.activeId, 'services.activeId', () => null),
        imageBounds: optionalFunction(
          services.imageBounds,
          'services.imageBounds',
          () => ({left: 0, top: 0, width: 1, height: 1}),
        ),
        relayout: optionalFunction(services.relayout, 'services.relayout'),
        setZoomMode: optionalFunction(services.setZoomMode, 'services.setZoomMode'),
        getZoomMode: optionalFunction(services.getZoomMode, 'services.getZoomMode', () => 'fit'),
        enterCropMode: optionalFunction(services.enterCropMode, 'services.enterCropMode'),
        cancelRender: optionalFunction(services.cancelRender, 'services.cancelRender'),
        loadFullPreview: optionalFunction(
          services.loadFullPreview,
          'services.loadFullPreview',
          resolvedFalse,
        ),
        requestGeometry: optionalFunction(
          services.requestGeometry,
          'services.requestGeometry',
          async () => null,
        ),
        computeGeometry: optionalFunction(
          services.computeGeometry,
          'services.computeGeometry',
          () => null,
        ),
        acceptGeometry: optionalFunction(services.acceptGeometry, 'services.acceptGeometry'),
        // Told the new quarter turns after a turn or a reset, so the owner of
        // the image's scan frame can keep one orientation for the frame.
        quarterTurnsChanged: optionalFunction(
          services.quarterTurnsChanged,
          'services.quarterTurnsChanged',
        ),
        requestLevel: optionalFunction(
          services.requestLevel,
          'services.requestLevel',
          async () => ({correction: 0, counts: {horizontal: 0, vertical: 0}}),
        ),
        commit: optionalFunction(services.commit, 'services.commit', resolvedFalse),
        setLabel: optionalFunction(services.setLabel, 'services.setLabel'),
        setError: optionalFunction(services.setError, 'services.setError'),
        onPreview: optionalFunction(services.onPreview, 'services.onPreview'),
        onDraft: optionalFunction(services.onDraft, 'services.onDraft'),
        onEditing: optionalFunction(services.onEditing, 'services.onEditing'),
        editShortcut: optionalFunction(services.editShortcut, 'services.editShortcut', () => true),
      });
      this._cleanGeometry = optionalFunction(
        options.cleanGeometry,
        'cleanGeometry',
        defaultCleanGeometry,
      );
      this._committedGeometry = optionalFunction(
        options.committedGeometry,
        'committedGeometry',
        key => key === this.activeKey ? this.state.geometry : null,
      );

      this.activeKey = options.activeKey || null;
      this.sourceQuarterTurns = Number(options.sourceQuarterTurns) || 0;
      this.cropGeometry = options.cropGeometry ? clone(options.cropGeometry) : null;
      // Unapplied crop work per image. It lives only in this page: the
      // shared state does not carry it, so a refresh returns every image to
      // its applied crop (user direction, 2026-12-07: "do not apply
      // unapplied crop work on refresh. it should revert to what it was
      // before").
      this.drafts = clone(options.drafts || {});
      this.draft = null;
      this.cropEditing = false;
      this.levelMode = null;
      this.levelStart = null;
      this.pendingGuide = null;
      this.levelGuides = [];
      this.overlayDrag = null;
      this._bound = false;
      this._disposed = false;
      this._listeners = [];
      this._cropTool = null;
      this._rotationScrub = null;
      this._requestGeneration = 0;
      this._requestActive = false;
      this._requestPending = false;
      this._levelGeneration = 0;
      this._finishPromise = null;
      this._finishQueued = null;
    }

    get hasDraft() {
      return Boolean(this.draft || Object.keys(this.drafts).length);
    }

    get activeGesture() {
      return Boolean(this._cropTool?.active || this.overlayDrag);
    }

    interactionSnapshot() {
      return Object.freeze({
        hasCurrentDraft: Boolean(this.draft),
        activeGesture: this.activeGesture,
        levelMode: this.levelMode,
      });
    }

    _listen(element, name, callback, options) {
      element.addEventListener(name, callback, options);
      this._listeners.push([element, name, callback, options]);
    }

    bind() {
      if (this._disposed || this._bound) return this;
      this._bound = true;
      const e = this.elements;
      this._cropTool = new this._RectangleTool({
        surface: e.overlay,
        adapter: this._createCropRectangleAdapter({
          // The level tool owns the pointer while a guide is drawn. Without
          // this the crop rectangle also receives the same pointer down and
          // the guide drag moves the crop.
          enabled: () => !this.levelMode,
          movementBounds: () => this.cropGeometry?.movement_crop || [0, 0, 1, 1],
          constrainRotation: rotation => this._allowedRotation(this.displayedGeometry(), rotation),
          point: event => ({
            normalized: this._normalizedPoint(this._overlayPoint(event)),
            screen: [event.clientX, event.clientY],
          }),
          bounds: (_state, surfaceBox) => {
            const bounds = this._imageBounds();
            return {
              left: surfaceBox.left + bounds.left,
              top: surfaceBox.top + bounds.top,
              width: bounds.width,
              height: bounds.height,
            };
          },
        }),
        read: () => {
          const geometry = this.displayedGeometry();
          return {
            rect: this.displayedCrop().slice(),
            rotation: geometry.rotation,
            autocrop: geometry.autocrop,
            crop_modified: geometry.crop_modified,
          };
        },
        write: (value, details) => this._writeCrop(value, details),
      });
      this._rotationScrub = new this._ScrubNumber(e.rotationValue, {
        get: () => this.displayedGeometry().rotation,
        valueAt: (start, dx) => start + dx * .05,
        set: value => this.setRotation(value),
      });

      this._listen(e.rotationDown, 'click', () => this.setRotation(this.displayedGeometry().rotation - .5));
      this._listen(e.rotationUp, 'click', () => this.setRotation(this.displayedGeometry().rotation + .5));
      this._listen(e.rotationValue, 'input', () => {
        const value = Number(e.rotationValue.value);
        if (Number.isFinite(value)) this.setRotation(value);
      });
      this._listen(e.rotationValue, 'change', () => {
        const value = Number(e.rotationValue.value);
        if (Number.isFinite(value)) this.setRotation(value);
        else e.rotationValue.value = this.displayedGeometry().rotation.toFixed(2);
      });
      this._listen(e.rotationValue, 'dblclick', () => this.setRotation(0));
      this._listen(e.rotateCcw, 'click', () => this.quarterTurn('ccw'));
      this._listen(e.rotateCw, 'click', () => this.quarterTurn('cw'));
      this._listen(e.flipHorizontal, 'click', () => this.flip('horizontal'));
      this._listen(e.flipVertical, 'click', () => this.flip('vertical'));
      this._listen(e.autocrop, 'change', () => {
        const geometry = this.beginDraft();
        geometry.autocrop = e.autocrop.checked;
        geometry.crop_modified = false;
        this.previewDraft('autocrop');
      });
      this._listen(e.autocropBuffer, 'change', () => {
        const geometry = this.beginDraft();
        // The box's min and max do not stop a typed value. A buffer outside
        // 0 to 1000 failed the geometry check, so Apply and every UI-state
        // save failed without a message (crop fuzzing, 2026-12-06).
        geometry.autocrop_buffer = clamp(e.autocropBuffer.value, 0, 1000);
        if (geometry.autocrop) geometry.crop_modified = false;
        this.previewDraft('autocrop-buffer');
      });
      this._listen(e.section, 'toggle', () => {
        if (e.section.open) this.open();
        else this.finish('section-close');
      });
      this._listen(e.acceptCrop, 'click', () => {
        if (e.section.open) e.section.open = false;
        else this.finish('apply');
      });
      this._listen(e.resetGeometry, 'click', () => this.reset());
      for (const button of e.section.querySelectorAll('button')) {
        this._listen(button, 'click', () => root.queueMicrotask(() => button.blur()));
      }
      this._listen(e.guidedLevel, 'click', () => this.setLevelMode(this.levelMode ? null : 'draw'));
      this._listen(e.applyLevel, 'click', () => this.applyLevel());
      this._listen(e.overlay, 'pointerdown', event => this._overlayPointerDown(event));
      this._listen(e.overlay, 'pointermove', event => this._overlayPointerMove(event));
      this._listen(e.overlay, 'pointerup', event => this._finishOverlayDrag(event));
      this._listen(e.overlay, 'pointercancel', event => this._cancelOverlayDrag(event));
      this._listen(e.overlay, 'lostpointercapture', event => this._cancelOverlayDrag(event));
      this._listen(root, 'keydown', event => this._gestureKey(event), true);
      this._listen(root, 'keydown', event => this._keyDown(event));
      this.sync();
      return this;
    }

    select(options = {}) {
      if (this._disposed) return false;
      this.saveCurrentDraft();
      ++this._requestGeneration;
      ++this._levelGeneration;
      this._requestPending = false;
      this.activeKey = options.key || null;
      if (options.geometry) this.state.geometry = clone(options.geometry);
      this.sourceQuarterTurns = Number(options.sourceQuarterTurns) || 0;
      this.cropGeometry = options.cropGeometry ? clone(options.cropGeometry) : null;
      this.draft = this.activeKey && this.drafts[this.activeKey]
        ? clone(this.drafts[this.activeKey]) : null;
      this.overlayDrag = null;
      this.levelStart = null;
      this.pendingGuide = null;
      // A kept draft (pending work on an image the user comes back to) is
      // shown with crop data for its own geometry. The data passed in is
      // for the applied geometry (crop fuzzing, 2026-12-06: a pending
      // quarter turn showed the applied crop).
      if (this.draft) this.updateCropGeometry();
      this.sync();
      return true;
    }

    clearSelection() {
      this.saveCurrentDraft();
      ++this._requestGeneration;
      ++this._levelGeneration;
      this._requestPending = false;
      this.activeKey = null;
      this.draft = null;
      this.cropGeometry = null;
      this.cropEditing = false;
      this.overlayDrag = null;
      this.levelStart = null;
      this.pendingGuide = null;
      this.levelGuides = [];
      this.elements.viewer.classList.remove('crop-editing');
      this.services.onEditing(false);
      this.draw();
    }

    snapshotDrafts() {
      this.saveCurrentDraft();
      return clone(this.drafts);
    }

    displayedGeometry() {
      return this.draft || this.state.geometry;
    }

    displayedCrop() {
      const geometry = this.displayedGeometry();
      if (!this.draft) return validCrop(this.cropGeometry?.real_crop, geometry.crop);
      if (autoCropActive(geometry)) {
        return validCrop(this.cropGeometry?.safe_crop || this.cropGeometry?.real_crop, geometry.crop);
      }
      return validCrop(geometry.crop);
    }

    beginDraft() {
      if (!this.draft) {
        const saved = this.activeKey ? this.drafts[this.activeKey] : null;
        this.draft = clone(saved || this.state.geometry);
      }
      this.draft.debug_crop = true;
      return this.draft;
    }

    saveCurrentDraft() {
      if (!this.activeKey || !this.draft) return false;
      const clean = this._clean(this.draft);
      const committed = this._clean(this._committedGeometry(this.activeKey) || this.state.geometry);
      if (same(clean, committed)) delete this.drafts[this.activeKey];
      else this.drafts[this.activeKey] = clean;
      this.services.onDraft({key: this.activeKey, geometry: clone(clean)});
      return true;
    }

    sync() {
      if (this._disposed) return false;
      const e = this.elements;
      const geometry = this.displayedGeometry();
      // The box shows whether the auto crop is in effect. A manual crop
      // replaces it even when an older saved edit keeps the flag.
      e.autocrop.checked = autoCropActive(geometry);
      e.autocropBuffer.value = String(Number(geometry.autocrop_buffer) || 0);
      e.rotationValue.value = (Number(geometry.rotation) || 0).toFixed(2);
      e.flipHorizontal.classList.toggle('active', Boolean(geometry.flip_horizontal));
      e.flipVertical.classList.toggle('active', Boolean(geometry.flip_vertical));
      this.draw();
      return true;
    }

    setCropGeometry(value) {
      this.cropGeometry = value ? clone(value) : null;
      // The preview asks for the applied geometry. With a draft, show the
      // crop for the draft's geometry from the same detected frame.
      if (this.draft) this.updateCropGeometry();
      this.services.acceptGeometry(this.cropGeometry ? clone(this.cropGeometry) : null);
      this.draw();
    }

    /** Recompute the detected frame and the safe crop for the draft now.

    The image transform and the overlay must move together. A network answer
    arrives after the next animation frame, so the browser repeats the
    server's calculation while the user drags. */
    updateCropGeometry() {
      let local = this._metadata(this.displayedGeometry());
      if (!local) return false;
      // A manual crop stays inside the area the rotation leaves
      // (`movement_crop`). A crop outside it drew where nothing renders,
      // broke the next drag, and failed Apply and the UI-state save (crop
      // fuzzing, 2026-12-06). Turning Auto crop off at an angle, a quarter
      // turn or a flip can leave the crop outside; it moves in here.
      const geometry = this.draft;
      if (geometry && !autoCropActive(geometry) && Array.isArray(local.movement_crop)) {
        const crop = validCrop(geometry.crop);
        if (!cropInside(crop, local.movement_crop)) {
          geometry.crop = cropFitted(crop, local.movement_crop);
          local = this._metadata(geometry) || local;
        }
      }
      this.cropGeometry = local;
      return true;
    }

    _metadata(geometry) {
      return this.services.computeGeometry({
        geometry: this._clean(geometry),
        key: this.activeKey,
        current: this.cropGeometry,
      });
    }

    /** Fine rotation is never blocked by the current crop rectangle
    (PRODUCT_REQUIREMENTS, 2026-12-09). Instead, `updateCropGeometry()`
    confines the crop bounds to the rotated detected crop (when "Use detected
    crop" is checked) or to the rotated image area (`movement_crop`). */
    _allowedRotation(_geometry, value) {
      return clamp(value, -45, 45);
    }

    previewDraft(reason = 'geometry') {
      const geometry = this.beginDraft();
      this.updateCropGeometry();
      this.saveCurrentDraft();
      this.sync();
      this.services.relayout();
      this.services.onPreview({reason, key: this.activeKey, geometry: this._clean(geometry)});
      this.queueGeometry();
    }

    setRotation(value) {
      const geometry = this.beginDraft();
      geometry.rotation = this._allowedRotation(geometry, value);
      this.previewDraft('rotation');
      return geometry.rotation;
    }

    _transformCrop(kind) {
      const geometry = this.beginDraft();
      // An auto crop follows the detected frame, which turns and flips with
      // the image. Only a manual crop moves here. Freezing the auto crop
      // here turned Auto crop off while its box stayed ticked (user report,
      // 2026-10-30: auto crop forgotten after [ and ]).
      if (autoCropActive(geometry)) return geometry;
      if (!geometry.crop_modified) {
        geometry.crop = this.displayedCrop().slice();
        geometry.crop_modified = true;
      }
      const [left, top, right, bottom] = geometry.crop;
      if (kind === 'ccw') geometry.crop = [top, 1 - right, bottom, 1 - left];
      else if (kind === 'cw') geometry.crop = [1 - bottom, left, 1 - top, right];
      else if (kind === 'horizontal') geometry.crop = [1 - right, top, 1 - left, bottom];
      else if (kind === 'vertical') geometry.crop = [left, 1 - bottom, right, 1 - top];
      return geometry;
    }

    quarterTurn(kind) {
      if (!['ccw', 'cw'].includes(kind)) return false;
      const geometry = this._transformCrop(kind);
      geometry.quarter_turns = (Number(geometry.quarter_turns) + (kind === 'ccw' ? 1 : 3)) % 4;
      this.levelGuides = [];
      this.previewDraft(`quarter-turn-${kind}`);
      this.services.quarterTurnsChanged(geometry.quarter_turns);
      return true;
    }

    flip(kind) {
      if (!['horizontal', 'vertical'].includes(kind)) return false;
      const geometry = this._transformCrop(kind);
      const field = kind === 'horizontal' ? 'flip_horizontal' : 'flip_vertical';
      geometry[field] = !geometry[field];
      this.levelGuides = [];
      this.previewDraft(`flip-${kind}`);
      return true;
    }

    reset() {
      const geometry = this.beginDraft();
      geometry.crop = [0, 0, 1, 1];
      geometry.crop_modified = false;
      geometry.quarter_turns = this.sourceQuarterTurns;
      geometry.flip_horizontal = false;
      geometry.flip_vertical = false;
      geometry.rotation = 0;
      this.levelGuides = [];
      this.setLevelMode(null);
      this.previewDraft('reset');
      this.services.quarterTurnsChanged(geometry.quarter_turns);
    }

    async open() {
      if (this._disposed || !this.services.isAvailable()) return false;
      const identity = this._identity();
      this.services.cancelRender();
      this.state.geometry.debug_crop = true;
      this.beginDraft();
      this.cropEditing = true;
      this.services.onEditing(true);
      this.elements.viewer.classList.add('crop-editing');
      // Immediately uncrop, fit at 80%, and center any uncropped source already
      // on screen so slow full-preview loads never leave a cropped/zoomed view.
      this.services.setZoomMode('crop-fit');
      this.services.enterCropMode();
      this.services.setLabel('Preparing full-resolution crop preview');
      const loaded = await this.services.loadFullPreview({original: false, preserveView: false});
      if (this.cropEditing && identity === this._identity()) {
        if (loaded !== false) {
          this.services.setZoomMode('crop-fit');
          this.services.enterCropMode();
          this.services.setLabel('Full-resolution crop preview');
          return true;
        }
        return false;
      }
      return false;
    }

    /**
     * Commit the drafts. One commit runs at a time.
     *
     * A commit takes the drafts when it starts. A draft made while it runs,
     * such as a second fast [ or ] press, gets the next commit. A call with
     * no new draft joins the running commit. (User report, 2026-10-30: fast
     * rotations stayed drafts and were never saved.)
     */
    async finish(reason = 'apply') {
      if (this._finishQueued) return this._finishQueued;
      if (!this._finishPromise) return this._startFinish(reason);
      if (!this.hasDraft) return this._finishPromise;
      const queued = this._finishPromise.catch(() => false).then(() => {
        this._finishQueued = null;
        return this._startFinish(reason);
      });
      this._finishQueued = queued;
      return queued;
    }

    _startFinish(reason) {
      const promise = this._finish(reason).finally(() => {
        if (this._finishPromise === promise) this._finishPromise = null;
      });
      this._finishPromise = promise;
      return promise;
    }

    async _finish(reason) {
      // The open crop tool shows the whole uncropped image
      const leavingCropView = this.cropEditing;
      this.saveCurrentDraft();
      const changes = Object.entries(this.drafts).map(([key, geometry]) => ({
        key,
        geometry: this._clean(geometry),
      }));
      const active = changes.find(change => change.key === this.activeKey);
      if (active) this.state.geometry = clone(active.geometry);
      this.drafts = {};
      this.draft = null;
      this.state.geometry.debug_crop = false;
      // A guide belongs to the open crop tool. Leaving the tool discards every
      // guide that the user did not apply.
      this.levelGuides = [];
      this.overlayDrag = null;
      this.levelStart = null;
      this.setLevelMode(null);
      this.cropEditing = false;
      this.services.onEditing(false);
      if (this.services.getZoomMode() === 'crop-fit') this.services.setZoomMode('fit');
      this.elements.viewer.classList.remove('crop-editing');
      this.sync();
      this.services.relayout();
      if (!changes.length) {
        if (leavingCropView) await this.services.loadFullPreview({original: false, preserveView: true});
        return false;
      }
      const changed = await this.services.commit({changes, activeKey: this.activeKey, reason});
      // A commit with nothing new does not render, so the whole uncropped
      // image stayed on screen after Apply (user report, 2026-10-30)
      if (changed === false && leavingCropView) {
        await this.services.loadFullPreview({original: false, preserveView: true});
      }
      return true;
    }

    queueGeometry() {
      if (this._disposed) return;
      ++this._requestGeneration;
      this._requestPending = true;
      this._runGeometryRequest();
    }

    async _runGeometryRequest() {
      if (this._requestActive || !this._requestPending) return;
      this._requestPending = false;
      const generation = this._requestGeneration;
      const identity = this._identity();
      const geometry = this._clean(this.displayedGeometry());
      this._requestActive = true;
      try {
        const result = await this.services.requestGeometry({
          geometry,
          key: this.activeKey,
          captureId: this.services.activeId(),
        });
        if (result && generation === this._requestGeneration && identity === this._identity()) {
          this.setCropGeometry(result);
        }
      } catch (error) {
        if (generation === this._requestGeneration && identity === this._identity()) {
          this.services.setError(error instanceof Error ? error.message : String(error));
        }
      } finally {
        this._requestActive = false;
        if (this._requestPending) this._runGeometryRequest();
      }
    }

    _setLevelStatus(message) {
      const text = String(message || '');
      this.elements.levelStatus.textContent = text;
      this.elements.levelStatus.classList?.toggle('hidden', !text);
    }

    setLevelMode(mode) {
      this.levelMode = mode;
      this.levelStart = null;
      this.pendingGuide = null;
      this.elements.guidedLevel.classList.toggle('active', Boolean(mode));
      this._setLevelStatus(
        mode
          ? 'Draw a horizontal or vertical guide on the image.'
          : this.levelGuides.length ? this._guideSummary() : '',
      );
      this.draw();
    }

    async applyLevel() {
      const generation = ++this._levelGeneration;
      const identity = this._identity();
      const bounds = this._imageBounds();
      const lines = this.levelGuides.map(guide => this._displayGuideLine(guide.line, bounds));
      try {
        const answer = await this.services.requestLevel({
          mode: 'guided',
          lines,
          center_x: bounds.left + bounds.width / 2,
          key: this.activeKey,
          captureId: this.services.activeId(),
        });
        if (generation !== this._levelGeneration || identity !== this._identity()) return false;
        this.levelGuides = [];
        this.setLevelMode(null);
        const counts = answer.counts || {horizontal: 0, vertical: 0};
        const used = `${counts.horizontal} horizontal, ${counts.vertical} vertical`;
        const correction = Number(answer.correction) || 0;
        this.setRotation(this.displayedGeometry().rotation + correction);
        this._setLevelStatus(`Guide correction (${used}) ${correction >= 0 ? '+' : ''}${correction.toFixed(2)}°.`);
        return true;
      } catch (error) {
        if (generation === this._levelGeneration && identity === this._identity()) {
          this._setLevelStatus(error instanceof Error ? error.message : String(error));
        }
        return false;
      }
    }

    draw() {
      const overlay = this.elements.overlay;
      const box = overlay.getBoundingClientRect();
      overlay.setAttribute('viewBox', `0 0 ${Math.max(1, box.width)} ${Math.max(1, box.height)}`);
      overlay.replaceChildren();
      if (this.elements.section.open && this.cropGeometry) {
        const bounds = this._imageBounds();
        const crop = this.displayedCrop();
        if (this.cropGeometry.detected_polygon) {
          overlay.append(this._cropPolygon(this.cropGeometry.detected_polygon, 'detected', bounds));
        }
        if (crop) {
          overlay.append(this._cropRectangle(crop, 'real', bounds));
          this._cropGrid(overlay, crop, bounds);
        }
        this._cropControls(overlay, bounds);
      }
      // Guides are part of the open crop tool. A closed tool draws none.
      if (this.elements.section.open) {
        this.levelGuides.forEach((guide, index) => this._guideControls(overlay, guide, index));
      }
      if (this.pendingGuide && this.elements.section.open) {
        overlay.append(this._lineElement(
          this.pendingGuide,
          this._guideDirection(this.pendingGuide),
          true,
        ));
      }
      overlay.classList.toggle('active', this.elements.section.open || Boolean(this.levelMode));
      overlay.classList.toggle('drawing', Boolean(this.levelMode));
    }

    _writeCrop(value, details) {
      const geometry = this.beginDraft();
      if (details.kind === 'rotate') {
        if (!autoCropActive(geometry) && Array.isArray(value.rect)) {
          // Fit from the pre-drag manual crop at each rotation step so
          // dragging out and back (or cancelling with Escape) restores the
          // crop instead of leaving it shrunk to the widest angle passed.
          geometry.crop = value.rect.slice();
        }
        geometry.rotation = this._allowedRotation(geometry, value.rotation);
        this.previewDraft('rotation-gesture');
        return;
      }
      geometry.crop = value.rect.slice();
      geometry.autocrop = value.autocrop;
      geometry.crop_modified = value.crop_modified;
      this.elements.autocrop.checked = autoCropActive(geometry);
      this.updateCropGeometry();
      this.draw();
    }

    _identity() {
      return `${this.activeKey || ''}\u0000${this.services.activeId() || ''}`;
    }

    _clean(value) {
      return clone(this._cleanGeometry(clone(value)));
    }

    _imageBounds() {
      return validBounds(this.services.imageBounds());
    }

    _overlayPoint(event) {
      const box = this.elements.overlay.getBoundingClientRect();
      return [event.clientX - box.left, event.clientY - box.top];
    }

    _normalizedPoint(point) {
      const bounds = this._imageBounds();
      return [
        clamp((point[0] - bounds.left) / bounds.width, 0, 1),
        clamp((point[1] - bounds.top) / bounds.height, 0, 1),
      ];
    }

    /** The guide end `point` (overlay pixels), moved back along the line
    from `anchor` (normalized, inside the image) to the image edge when it
    lies outside. The guide keeps its angle. Clamping x and y on their own
    turned the line (user report, 2026-12-05). */
    _guideEnd(anchor, point) {
      const bounds = this._imageBounds();
      const end = [
        (point[0] - bounds.left) / bounds.width,
        (point[1] - bounds.top) / bounds.height,
      ];
      let share = 1;
      for (const axis of [0, 1]) {
        const step = end[axis] - anchor[axis];
        if (end[axis] > 1) share = Math.min(share, (1 - anchor[axis]) / step);
        if (end[axis] < 0) share = Math.min(share, -anchor[axis] / step);
      }
      share = Math.max(0, share);
      return [0, 1].map(axis => clamp(anchor[axis] + share * (end[axis] - anchor[axis]), 0, 1));
    }

    _svg(name, attributes = {}) {
      const item = root.document.createElementNS('http://www.w3.org/2000/svg', name);
      for (const [key, value] of Object.entries(attributes)) item.setAttribute(key, value);
      return item;
    }

    _guideDirection(line) {
      return Math.abs(line[2] - line[0]) >= Math.abs(line[3] - line[1])
        ? 'horizontal' : 'vertical';
    }

    _lineElement(line, kind, pending = false) {
      return this._svg('line', {
        x1: line[0],
        y1: line[1],
        x2: line[2],
        y2: line[3],
        class: `level-guide ${kind}${pending ? ' pending' : ''}`,
      });
    }

    _displayGuideLine(line, bounds = this._imageBounds()) {
      return [
        bounds.left + line[0] * bounds.width,
        bounds.top + line[1] * bounds.height,
        bounds.left + line[2] * bounds.width,
        bounds.top + line[3] * bounds.height,
      ];
    }

    _cropPolygon(points, kind, bounds) {
      return this._svg('polygon', {
        points: points.map(point => (
          `${bounds.left + point[0] * bounds.width},${bounds.top + point[1] * bounds.height}`
        )).join(' '),
        class: `crop-${kind}`,
      });
    }

    _cropRectangle(rect, kind, bounds) {
      return this._cropPolygon([
        [rect[0], rect[1]],
        [rect[2], rect[1]],
        [rect[2], rect[3]],
        [rect[0], rect[3]],
      ], kind, bounds);
    }

    _cropControls(overlay, bounds) {
      if (!this.cropGeometry) return;
      const [left, top, right, bottom] = this.displayedCrop();
      const centerX = (left + right) / 2;
      const centerY = (top + bottom) / 2;
      const corners = {nw: [left, top], ne: [right, top], se: [right, bottom], sw: [left, bottom]};
      const points = {...corners, n: [centerX, top], e: [right, centerY], s: [centerX, bottom], w: [left, centerY]};
      const move = this._svg('rect', {
        x: bounds.left + left * bounds.width,
        y: bounds.top + top * bounds.height,
        width: (right - left) * bounds.width,
        height: (bottom - top) * bounds.height,
        class: 'crop-move-area',
      });
      move.dataset.cropMove = '1';
      overlay.append(move);
      const edges = {
        n: [left, top, right, top],
        e: [right, top, right, bottom],
        s: [left, bottom, right, bottom],
        w: [left, top, left, bottom],
      };
      for (const [name, line] of Object.entries(edges)) {
        const zone = this._svg('line', {
          x1: bounds.left + line[0] * bounds.width,
          y1: bounds.top + line[1] * bounds.height,
          x2: bounds.left + line[2] * bounds.width,
          y2: bounds.top + line[3] * bounds.height,
          class: `crop-edge-zone crop-edge-${name}`,
        });
        zone.dataset.cropHandle = name;
        overlay.append(zone);
      }
      for (const point of Object.values(corners)) {
        const zone = this._svg('circle', {
          cx: bounds.left + point[0] * bounds.width,
          cy: bounds.top + point[1] * bounds.height,
          r: 18,
          class: 'crop-corner-rotate-zone',
        });
        zone.dataset.cropRotation = '1';
        overlay.append(zone);
      }
      for (const [name, point] of Object.entries(points)) {
        const handle = this._svg('circle', {
          cx: bounds.left + point[0] * bounds.width,
          cy: bounds.top + point[1] * bounds.height,
          r: 6,
          class: 'crop-handle',
        });
        handle.dataset.cropHandle = name;
        overlay.append(handle);
      }
      const cropTop = bounds.top + top * bounds.height;
      const screenX = bounds.left + centerX * bounds.width;
      const screenY = cropTop - 31;
      overlay.append(this._svg('line', {
        x1: screenX,
        y1: cropTop,
        x2: screenX,
        y2: screenY,
        class: 'crop-rotation-stem',
      }));
      const rotation = this._svg('circle', {
        cx: screenX,
        cy: screenY,
        r: 10,
        class: 'crop-rotation-handle',
      });
      rotation.dataset.cropRotation = '1';
      overlay.append(rotation);
      // The same drawn glyph the buttons use, scaled from its 24-unit box.
      const size = 13;
      const icon = this._svg('path', {
        d: glyphs.path('rotateRight'),
        class: 'crop-rotation-icon',
        transform: `translate(${screenX - size / 2} ${screenY - size / 2}) `
          + `scale(${size / 24})`,
      });
      overlay.append(icon);
    }

    _cropGrid(overlay, rect, bounds) {
      const [left, top, right, bottom] = rect;
      for (let step = 1; step < 12; step += 1) {
        const fraction = step / 12;
        const kind = step === 6 ? 'half' : step === 4 || step === 8 ? 'third' : 'minor';
        const x = bounds.left + (left + (right - left) * fraction) * bounds.width;
        const y = bounds.top + (top + (bottom - top) * fraction) * bounds.height;
        overlay.append(this._svg('line', {
          x1: x,
          y1: bounds.top + top * bounds.height,
          x2: x,
          y2: bounds.top + bottom * bounds.height,
          class: `crop-grid-line ${kind}`,
        }));
        overlay.append(this._svg('line', {
          x1: bounds.left + left * bounds.width,
          y1: y,
          x2: bounds.left + right * bounds.width,
          y2: y,
          class: `crop-grid-line ${kind}`,
        }));
      }
    }

    _guideControls(overlay, guide, index) {
      const line = this._displayGuideLine(guide.line);
      const kind = this._guideDirection(line);
      overlay.append(this._lineElement(line, kind));
      for (const end of [0, 1]) {
        const handle = this._svg('circle', {
          cx: line[end * 2],
          cy: line[end * 2 + 1],
          r: 6,
          class: `guide-handle ${kind}`,
        });
        handle.dataset.guideIndex = index;
        handle.dataset.guideEnd = end;
        overlay.append(handle);
      }
      const x = (line[0] + line[2]) / 2;
      const y = (line[1] + line[3]) / 2;
      const group = this._svg('g', {class: 'guide-delete'});
      group.dataset.guideDelete = index;
      group.append(this._svg('circle', {cx: x, cy: y, r: 9}));
      const text = this._svg('text', {x, y: y + 4, 'text-anchor': 'middle'});
      text.textContent = glyphs.text('close');
      group.append(text);
      overlay.append(group);
    }

    _guideSummary() {
      const counts = {horizontal: 0, vertical: 0};
      this.levelGuides.forEach(guide => {
        counts[this._guideDirection(this._displayGuideLine(guide.line))] += 1;
      });
      return `${counts.horizontal} horizontal and ${counts.vertical} vertical guide${this.levelGuides.length === 1 ? '' : 's'} ready.`;
    }

    _overlayPointerDown(event) {
      const point = this._overlayPoint(event);
      const target = event.target;
      const deleteNode = target.closest?.('[data-guide-delete]');
      if (deleteNode) {
        this.levelGuides.splice(Number(deleteNode.dataset.guideDelete), 1);
        this._setLevelStatus(this.levelGuides.length ? this._guideSummary() : '');
        this.draw();
        event.stopPropagation();
        event.preventDefault();
        return;
      }
      if (target.dataset?.guideIndex !== undefined) {
        this.overlayDrag = {
          type: 'guide',
          index: Number(target.dataset.guideIndex),
          end: Number(target.dataset.guideEnd),
          pointerId: event.pointerId,
        };
      } else if (this.levelMode) {
        const bounds = this._imageBounds();
        if (point[0] < bounds.left || point[0] > bounds.left + bounds.width
          || point[1] < bounds.top || point[1] > bounds.top + bounds.height) return;
        this.levelStart = point;
        this.pendingGuide = [...point, ...point];
        this.overlayDrag = {type: 'new-guide', pointerId: event.pointerId};
      } else return;
      try { this.elements.overlay.setPointerCapture(event.pointerId); } catch (_error) {}
      this.draw();
      event.stopPropagation();
      event.preventDefault();
    }

    _overlayPointerMove(event) {
      if (!this.overlayDrag || event.pointerId !== this.overlayDrag.pointerId) return;
      const point = this._overlayPoint(event);
      if (this.overlayDrag.type === 'guide') {
        const guide = this.levelGuides[this.overlayDrag.index];
        if (!guide) return;
        const other = this.overlayDrag.end ? 0 : 2;
        const [x, y] = this._guideEnd(guide.line.slice(other, other + 2), point);
        guide.line[this.overlayDrag.end * 2] = x;
        guide.line[this.overlayDrag.end * 2 + 1] = y;
        this._setLevelStatus(this._guideSummary());
        this.draw();
      } else if (this.overlayDrag.type === 'new-guide') {
        const start = this._normalizedPoint(this.levelStart);
        const end = this._displayGuideLine([...start, ...this._guideEnd(start, point)]);
        this.pendingGuide = [...this.levelStart, ...end.slice(2)];
        this.draw();
      }
    }

    _finishOverlayDrag(event) {
      if (!this.overlayDrag || event?.pointerId !== undefined
        && event.pointerId !== this.overlayDrag.pointerId) return;
      const type = this.overlayDrag.type;
      this.overlayDrag = null;
      if (type === 'new-guide' && this.pendingGuide) {
        const displayLine = this.pendingGuide.slice();
        const length = Math.hypot(
          displayLine[2] - displayLine[0],
          displayLine[3] - displayLine[1],
        );
        if (length >= 10) {
          const first = this._normalizedPoint(displayLine.slice(0, 2));
          const second = this._guideEnd(first, displayLine.slice(2, 4));
          this.levelGuides.push({line: [...first, ...second]});
        }
        this.levelStart = null;
        this.pendingGuide = null;
        this._setLevelStatus(
          this.levelGuides.length ? this._guideSummary() : 'The guide was too short.',
        );
        this.draw();
      }
    }

    _cancelOverlayDrag(event) {
      if (!this.overlayDrag || event?.pointerId !== undefined
        && event.pointerId !== this.overlayDrag.pointerId) return;
      const drag = this.overlayDrag;
      this.overlayDrag = null;
      if (drag.type === 'new-guide') {
        this.levelStart = null;
        this.pendingGuide = null;
        this.draw();
      }
    }

    /** While a crop drag or a guide drag is under way, keys do not act on
    the crop. Enter applied mid-drag and the rest of the drag made a new
    draft; a quarter turn mid-drag put the crop back at its old place on
    the turned image (crop fuzzing, 2026-12-06). Escape cancels the drag.
    Keys with Command or Control stay with the browser. */
    _gestureKey(event) {
      if (!this.activeGesture || event.metaKey || event.ctrlKey) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      if (event.key !== 'Escape') return;
      if (this._cropTool?.active) this._cropTool.cancel();
      else this._cancelOverlayDrag(null);
    }

    _keyDown(event) {
      const target = event.target;
      if (event.key === 'Enter' && this.elements.section.open) {
        if (target?.closest?.('input,select,textarea,[contenteditable="true"]')) return;
        event.preventDefault();
        this.elements.acceptCrop.click();
        return;
      }
      if (event.repeat || !['[', ']'].includes(event.key)) return;
      // Only a box that takes typed text keeps the keys. A button, a list, a
      // check box, a slider and a number box rotate (user direction,
      // 2026-12-04: "anything except a text box which accepts alphanumeric").
      if (acceptsTypedText(target)) return;
      if (!this.services.editShortcut(event)) return;
      if (!this.services.isAvailable()) return;
      event.preventDefault();
      this.quarterTurn(event.key === '[' ? 'ccw' : 'cw');
      if (!this.elements.section.open) this.finish('shortcut');
    }

    dispose() {
      if (this._disposed) return false;
      this._disposed = true;
      ++this._requestGeneration;
      ++this._levelGeneration;
      if (this._cropTool) this._cropTool.destroy();
      if (this._rotationScrub) this._rotationScrub.destroy();
      for (const [element, name, callback, options] of this._listeners) {
        element.removeEventListener(name, callback, options);
      }
      this._listeners = [];
      this.overlayDrag = null;
      return true;
    }
  }

  root.NkcolorEditGeometryFeature = Object.freeze({EditGeometryFeature});
})(globalThis);
