(function (root) {
  'use strict';

  function noAction() {}

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`ScanFrameListFeature ${name} must be a function.`);
    }
    return value;
  }

  class ScanFrameListFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      if (!elements.grid) throw new TypeError('ScanFrameListFeature needs the frame grid.');
      if (!elements.summary) throw new TypeError('ScanFrameListFeature needs the frame summary.');
      const components = options.components || {};
      this._FrameCard = requireFunction(components.FrameCard, 'FrameCard');
      this._KeyedList = requireFunction(components.KeyedList, 'KeyedList');
      this._createScanModeAdapter = requireFunction(
        components.createScanModeAdapter,
        'createScanModeAdapter',
      );
      this._ScrubNumber = requireFunction(components.ScrubNumber, 'ScrubNumber');
      const frames = options.frames || {};
      this._listFrames = requireFunction(frames.list, 'frames.list');
      this._createView = requireFunction(frames.view, 'frames.view');
      this._resolveFrame = requireFunction(frames.resolve, 'frames.resolve');
      this._clampOffset = requireFunction(frames.clampOffset, 'frames.clampOffset');
      this._formatOffset = frames.formatOffset || (value => String(Number(value) || 0));
      this._parseOffset = frames.parseOffset || (value => Number(value));
      this._offsetDragStep = Number(frames.offsetDragStep) || 1;
      this._offsetUnit = String(frames.offsetUnit || '');
      for (const [name, service] of [
        ['frames.formatOffset', this._formatOffset],
        ['frames.parseOffset', this._parseOffset],
      ]) {
        if (typeof service !== 'function') throw new TypeError(`ScanFrameListFeature ${name} must be a function.`);
      }
      if (options.notify !== undefined && typeof options.notify !== 'function') {
        throw new TypeError('ScanFrameListFeature notify must be a function.');
      }
      const media = options.media || {};
      for (const name of ['create', 'load', 'release', 'dispose']) {
        if (media[name] !== undefined && typeof media[name] !== 'function') {
          throw new TypeError(`ScanFrameListFeature media.${name} must be a function.`);
        }
      }
      this._elements = elements;
      this._notifyCallback = options.notify || noAction;
      this._defer = options.defer || ((callback, delay) => root.setTimeout(callback, delay));
      this._cancelDeferred = options.cancelDeferred || (handle => root.clearTimeout(handle));
      this._now = options.now || (() => Date.now());
      this._controllers = new Map();
      this._scrubs = new WeakMap();
      this._activeControls = new Set();
      this._endTimers = new Set();
      this._renderPending = false;
      this._forceCanvasMedia = false;
      this._lastQueueAnchor = null;
      this._disposed = false;

      const adapterOptions = {
        action: (...arguments_) => this._action(...arguments_),
        dispose: (...arguments_) => this._disposeCard(...arguments_),
      };
      if (media.create) adapterOptions.createMedia = media.create;
      if (media.load) adapterOptions.loadImage = media.load;
      if (media.release) adapterOptions.releaseImage = media.release;
      this._mediaDispose = media.dispose || noAction;
      this._isScannerConnected = typeof options.isScannerConnected === 'function'
        ? options.isScannerConnected
        : () => true;
      this._adapter = this._createScanModeAdapter(adapterOptions);
      this._list = new this._KeyedList(elements.grid, {
        key: view => view.key,
        create: view => this._createListNode(view),
        update: (node, view) => this._updateListNode(node, view),
        dispose: (_node, _view, key) => this._disposeListNode(key),
        scrollContainers: () => [elements.grid, elements.grid.parentElement].filter(Boolean),
      });
    }

    get active() {
      return this._activeControls.size > 0;
    }

    get pending() {
      return this._renderPending;
    }

    get size() {
      return this._controllers.size;
    }

    card(key) {
      return this._controllers.get(String(key)) || null;
    }

    _notify(type, detail) {
      return this._notifyCallback(type, detail, this);
    }

    _model(item) {
      return this._resolveFrame(item);
    }

    _controlKey(kind, frame) {
      return `${kind}:${frame}`;
    }

    beginControl(kind, frame) {
      const key = this._controlKey(kind, frame);
      if (this._activeControls.has(key)) return false;
      this._activeControls.add(key);
      this._notify('control-begin', {kind, frame});
      return true;
    }

    endControl(kind, frame) {
      const key = this._controlKey(kind, frame);
      if (!this._activeControls.delete(key)) return false;
      this._notify('control-end', {kind, frame, renderPending: this._renderPending});
      if (!this.active && this._renderPending) {
        this._renderPending = false;
        this.render();
      }
      return true;
    }

    _deferControlEnd(kind, frame) {
      let handle = null;
      let finished = false;
      handle = this._defer(() => {
        finished = true;
        this._endTimers.delete(handle);
        if (!this._disposed) this.endControl(kind, frame);
      }, 0);
      if (!finished) this._endTimers.add(handle);
    }

    _view(model) {
      return {
        ...this._createView(model),
        offset: this._formatOffset(model.offset),
        offsetUnit: this._offsetUnit,
      };
    }

    _update(controller, model) {
      controller.update(this._view(model));
    }

    _readOffset(controller, model, value, source) {
      const number = this._parseOffset(value);
      if (Number.isFinite(number)) model.offset = this._clampOffset(model, number);
      const input = controller.element.querySelector('[data-frame-control="offset"]');
      input.value = this._formatOffset(model.offset);
      this._update(controller, model);
      this._notify('offset-input', {
        frame: model.frame,
        model,
        controller,
        value: Number(input.value) || 0,
        source,
      });
      return model;
    }

    _commitOffset(controller, reason) {
      const model = this._model(controller.item);
      const input = controller.element.querySelector('[data-frame-control="offset"]');
      const before = model.offset;
      if (String(input.value) !== this._formatOffset(before)) {
        this._readOffset(controller, model, input.value, reason);
      } else {
        input.value = this._formatOffset(before);
      }
      model.version = this._now();
      this._update(controller, model);
      this._notify('offset-commit', {
        frame: model.frame,
        model,
        controller,
        reason,
        before,
        after: model.offset,
        value: Number(input.value) || 0,
      });
    }

    _commitScanIndex(controller, value) {
      const model = this._model(controller.item);
      const parsed = Number(value);
      if (Number.isFinite(parsed) && parsed >= 0) model.scanIndex = Math.trunc(parsed);
      const input = controller.element.querySelector('[data-frame-control="scan-index"]');
      input.value = String(model.scanIndex === undefined ? model.frame : model.scanIndex);
      model.version = this._now();
      this._update(controller, model);
      this._notify('scan-index-change', {frame: model.frame, model, controller, value: model.scanIndex});
    }

    _action(name, item, value, event, _context, controller) {
      if (this._disposed) return;
      const model = this._model(item);
      const frame = model.frame;
      if (name === 'context') {
        this._notify('context', {frame, model, event});
      } else if (name === 'preview') {
        this._notify('preview', {frame, model, event});
      } else if (name === 'autofocus') {
        this._notify('autofocus', {frame, model, event});
      } else if (name === 'rotate-left' || name === 'rotate-right') {
        this._notify('rotate', {
          frame,
          model,
          delta: name === 'rotate-left' ? 1 : -1,
          event,
        });
      } else if (name === 'queue-begin') {
        const kind = event?.type === 'keydown' ? 'queue-keyboard' : 'queue';
        this.beginControl(kind, frame);
      } else if (name === 'queue') {
        const before = model.queued;
        const changed = this._applyQueueToggle(model, Boolean(value), Boolean(event?.shiftKey));
        this.renderSummary();
        this._notify('queue-change', {
          frame,
          model,
          controller,
          before,
          after: model.queued,
          changedCount: changed,
          event,
        });
      } else if (name === 'queue-end') {
        const kind = event?.type === 'keyup' ? 'queue-keyboard' : 'queue';
        this._deferControlEnd(kind, frame);
      } else if (name === 'offset-begin') {
        this.beginControl('offset', frame);
      } else if (name === 'offset-input') {
        this._readOffset(controller, model, value, 'input');
      } else if (name === 'offset-change') {
        this._commitOffset(controller, 'change');
      } else if (name === 'offset-blur') {
        this._commitOffset(controller, 'blur');
        this.endControl('offset', frame);
      } else if (name === 'scan-index-change') {
        this._commitScanIndex(controller, value);
      }
    }

    _bindController(controller) {
      if (this._scrubs.has(controller)) return;
      const input = controller.element.querySelector('[data-frame-control="offset"]');
      controller.element.onpointerenter = () => {
        const model = this._model(controller.item);
        this._notify('rotation-target', {frame: model.frame, model});
      };
      controller.element.onfocusin = controller.element.onpointerenter;
      const scrub = new this._ScrubNumber(input, {
        get: () => Number(input.value) || 0,
        valueAt: (start, delta) => start + delta * this._offsetDragStep,
        set: value => {
          if (this._disposed) return;
          const model = this._model(controller.item);
          this._readOffset(controller, model, value, 'scrub');
        },
        begin: () => {
          if (this._disposed) return;
          const model = this._model(controller.item);
          this.beginControl('offset-pointer', model.frame);
        },
        finish: (moved, cancelled) => {
          if (this._disposed) return;
          const model = this._model(controller.item);
          if (moved) this._commitOffset(controller, cancelled ? 'cancel' : 'drag');
          this.endControl('offset-pointer', model.frame);
        },
      });
      this._scrubs.set(controller, scrub);
      controller.element.addEventListener('click', event => {
        if (this._disposed) return;
        const target = event.target;
        if (target?.closest?.('button, input, select, textarea, label, a, [data-frame-control]')) {
          return;
        }
        const model = this._model(controller.item);
        const before = Boolean(model.queued);
        const changed = this._applyQueueToggle(model, !before, Boolean(event.shiftKey));
        this.renderSummary();
        this._notify('queue-change', {
          frame: model.frame,
          model,
          controller,
          before,
          after: model.queued,
          changedCount: changed,
          event,
        });
      });
    }

    _applyQueueToggle(targetModel, nextQueued, useRange) {
      const frames = this._listFrames();
      if (useRange && this._lastQueueAnchor) {
        const anchorIndex = frames.findIndex(item => item.frame === this._lastQueueAnchor.frame);
        const targetIndex = frames.findIndex(item => item.frame === targetModel.frame);
        if (anchorIndex !== -1 && targetIndex !== -1) {
          const start = Math.min(anchorIndex, targetIndex);
          const end = Math.max(anchorIndex, targetIndex);
          const value = Boolean(this._lastQueueAnchor.queued);
          for (let index = start; index <= end; index += 1) {
            const entry = frames[index];
            entry.queued = value;
            const entryController = this._controllers.get(`frame:${entry.index ?? index}`);
            if (entryController) this._update(entryController, entry);
          }
          this._lastQueueAnchor = {frame: targetModel.frame, queued: value};
          return end - start + 1;
        }
      }
      targetModel.queued = Boolean(nextQueued);
      const controller = this._controllers.get(`frame:${targetModel.index ?? frames.indexOf(targetModel)}`);
      if (controller) this._update(controller, targetModel);
      this._lastQueueAnchor = {frame: targetModel.frame, queued: targetModel.queued};
      return 1;
    }

    _disposeCard(item, context, controller) {
      const scrub = this._scrubs.get(controller);
      if (scrub) scrub.destroy();
      this._scrubs.delete(controller);
      this._mediaDispose(item, context, controller);
    }

    renderSummary() {
      const frames = this._listFrames();
      this._elements.summary.textContent = frames.length
        ? `${frames.length} frame${frames.length === 1 ? '' : 's'} · `
          + `${frames.filter(item => item.queued).length} queued`
        : '';
      this._notify('summary', {count: frames.length, queued: frames.filter(item => item.queued).length});
      return this._elements.summary.textContent;
    }

    _emptyCard() {
      const doc = this._elements.grid.ownerDocument;
      const connected = Boolean(this._isScannerConnected());
      if (!connected) {
        const empty = doc.createElement('div');
        empty.className = 'scan-frame-empty scan-frame-empty-disconnected';
        empty.dataset.listKey = 'empty';
        empty.dataset.renderKey = 'empty-disconnected';
        empty.dataset.connected = 'false';
        empty.textContent = 'No scanner detected';
        return empty;
      }
      const empty = doc.createElement('button');
      empty.type = 'button';
      empty.className = 'scan-frame-empty';
      empty.dataset.listKey = 'empty';
      empty.dataset.renderKey = 'empty-connected';
      empty.dataset.connected = 'true';
      const icon = doc.createElement('span');
      icon.className = 'scan-frame-empty-icon';
      icon.setAttribute('aria-hidden', 'true');
      icon.dataset.glyph = 'plus';
      globalThis.NkcolorGlyphs?.render(icon, 'plus');
      const label = doc.createElement('span');
      label.className = 'scan-frame-empty-text';
      label.textContent = 'Get thumbnails to begin';
      empty.append(icon, label);
      empty.addEventListener('click', event => {
        if (this._disposed) return;
        this._notify('discover', {event});
      });
      return empty;
    }

    _createListNode(view) {
      if (view.empty) return this._emptyCard();
      const key = String(view.key);
      const controller = new this._FrameCard(this._adapter, view);
      this._controllers.set(key, controller);
      this._bindController(controller);
      return controller.element;
    }

    _updateListNode(node, view) {
      if (view.empty) {
        const connected = String(Boolean(this._isScannerConnected()));
        if (node.dataset.connected !== connected) {
          const replacement = this._emptyCard();
          node.replaceWith(replacement);
          return replacement;
        }
        return node;
      }
      const controller = this._controllers.get(String(view.key));
      if (!controller) throw new Error(`ScanFrameListFeature lost card ${view.key}.`);
      controller.update(view, undefined, {forceCanvas: this._forceCanvasMedia});
      return node;
    }

    _disposeListNode(key) {
      const controller = this._controllers.get(String(key));
      if (!controller) return;
      this._controllers.delete(String(key));
      controller.dispose();
    }

    render(options = {}) {
      if (this._disposed) return false;
      if (this.active) {
        this._renderPending = true;
        this._notify('render-deferred', {active: Array.from(this._activeControls)});
        return false;
      }
      this._renderPending = false;
      const frames = this._listFrames();
      if (!Array.isArray(frames)) {
        throw new TypeError('ScanFrameListFeature frames.list must return an array.');
      }
      const views = frames.map(model => this._view(model));
      this._forceCanvasMedia = Boolean(options.force);
      try {
        this._list.set(views.length ? views : [{key: 'empty', empty: true}]);
      } finally {
        this._forceCanvasMedia = false;
      }
      this.renderSummary();
      return true;
    }

    dispose() {
      if (this._disposed) return;
      this._disposed = true;
      for (const handle of this._endTimers) this._cancelDeferred(handle);
      this._endTimers.clear();
      this._list.clear();
      this._controllers.clear();
      this._activeControls.clear();
      this._renderPending = false;
    }
  }

  class ScannerActivityView {
    constructor(options = {}) {
      const elements = options.elements || {};
      for (const name of ['root', 'dot', 'text', 'progressBar', 'taskList']) {
        if (!elements[name]) throw new TypeError(`ScannerActivityView needs the ${name} element.`);
      }
      if (options.eta !== undefined && typeof options.eta !== 'function') {
        throw new TypeError('ScannerActivityView eta must be a function.');
      }
      this._elements = elements;
      this._eta = options.eta || (() => '');
      this._document = elements.root.ownerDocument;
    }

    render(job = {}, connected = false) {
      const items = Array.isArray(job.items) ? job.items : [];
      const activeItem = items.find(item => (
        item.state === 'starting' || item.state === 'scanning' || item.state === 'processing'
      ));
      const queued = items.filter(item => item.state === 'queued');
      const failed = job.state === 'failed';
      const busy = (
        job.state === 'queued'
        || job.state === 'starting'
        || job.state === 'scanning'
        || job.state === 'processing'
        || Boolean(activeItem)
      );
      let label = connected ? 'Scanner ready' : 'No scanner';
      if (activeItem) {
        label = activeItem.frame === 'strip'
          ? (activeItem.phase || activeItem.state)
          : `Frame ${activeItem.frame} · ${activeItem.phase || activeItem.state}`
            + this._eta(activeItem);
      } else if (busy) {
        label = job.state;
      } else if (failed) {
        label = 'Scanner stopped';
      } else if (job.state === 'complete') {
        label = 'Scan complete';
      }
      this._elements.text.textContent = label;
      this._elements.dot.className = (
        `scanner-activity-dot ${failed ? 'failed' : busy ? 'busy' : connected ? 'ready' : ''}`
      );
      const track = this._elements.progressBar.parentElement;
      const progress = activeItem && Number.isFinite(activeItem.progress)
        ? activeItem.progress
        : null;
      track.classList.toggle('indeterminate', busy && progress === null);
      this._elements.progressBar.style.width = progress === null
        ? '0%'
        : `${Math.round(progress * 100)}%`;

      this._elements.taskList.replaceChildren();
      if (!items.length) {
        const empty = this._document.createElement('span');
        empty.textContent = job.error || 'No scanner work is queued.';
        this._elements.taskList.append(empty);
      } else {
        const activeItems = [];
        const queuedItems = [];
        const completedItems = [];
        for (const item of items) {
          if (item.state === 'complete') completedItems.push(item);
          else if (item.state === 'queued') queuedItems.push(item);
          else activeItems.push(item);
        }
        const renderItemRow = item => {
          const row = this._document.createElement('div');
          row.className = 'scanner-task';
          if (item.state === 'failed') row.classList.add('failed');
          const name = this._document.createElement('span');
          name.textContent = item.frame === 'strip' ? 'Frame detection' : `Frame ${item.frame}`;
          const status = this._document.createElement('span');
          const phase = item.phase || item.processing_phase || item.state;
          const times = Object.entries(item.processing_times || {})
            .map(([key, value]) => `${key} ${(value / 1000).toFixed(2)}s`)
            .join(' · ');
          status.textContent = phase;
          if (Number.isFinite(item.progress)) {
            status.textContent += ` · ${Math.round(item.progress * 100)}%`;
          }
          status.textContent += this._eta(item);
          if (times) {
            status.title = times;
            // A step keeps its time on its own line when the row wraps
            status.textContent += ` · ${times.replace(/(\S) (\d)/g, '$1\u00a0$2')}`;
          }
          row.append(name, status);
          this._elements.taskList.append(row);
        };
        for (const item of activeItems) renderItemRow(item);
        for (const item of queuedItems) renderItemRow(item);
        if (completedItems.length) {
          const row = this._document.createElement('div');
          row.className = 'scanner-task';
          const name = this._document.createElement('span');
          name.textContent = 'Completed';
          const status = this._document.createElement('span');
          status.textContent = completedItems.length === 1
            ? (completedItems[0].frame === 'strip' ? 'Frame detection' : `Frame ${completedItems[0].frame}`)
            : `${completedItems.length} frames`;
          status.title = completedItems
            .map(item => (item.frame === 'strip' ? 'Frame detection' : `Frame ${item.frame}`))
            .join(', ');
          row.append(name, status);
          this._elements.taskList.append(row);
        }
      }
      this._elements.root.classList.toggle('has-queue', queued.length > 0);
      return Object.freeze({
        active: Boolean(activeItem),
        busy,
        failed,
        queued: queued.length,
      });
    }
  }

  root.NkcolorScanFramesFeature = Object.freeze({
    ScanFrameListFeature,
    ScannerActivityView,
  });
})(globalThis);
