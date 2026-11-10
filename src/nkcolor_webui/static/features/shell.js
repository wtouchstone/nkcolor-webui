(function (root) {
  'use strict';

  const TAB_ORDER = Object.freeze(['scan', 'precalibration', 'edit', 'export']);
  const RAIL_MIN = 140;
  const RAIL_MAX = 420;
  const RAIL_STORAGE_KEY = 'nkcolor-edit-rail-width';

  function noAction() {}

  function requiredFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`ShellFeature needs the ${name} function.`);
    }
    return value;
  }

  function clampRailWidth(value) {
    const width = Number(value);
    if (!Number.isFinite(width)) return null;
    return Math.round(Math.max(RAIL_MIN, Math.min(RAIL_MAX, width)));
  }

  function isVisible(element) {
    if (!element?.isConnected) return false;
    return element.getClientRects().length > 0;
  }

  class ShellFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const documentObject = options.document || root.document;
      const windowObject = options.window || root;
      const required = [
        'body', 'root', 'mainLayout', 'tabs', 'panels', 'editRail', 'editRailResize',
        'fullscreenViewer', 'followSession', 'workActivityText', 'workActivityDot',
        'workProgressBar', 'workTaskList', 'debugLogSection', 'debugLog',
        'copyDebugLog', 'downloadDebugLog', 'clearDebugLog',
      ];
      for (const name of required) {
        if (!elements[name]) throw new TypeError(`ShellFeature needs the ${name} element.`);
      }
      const tabs = Array.from(elements.tabs);
      const names = tabs.map(tab => tab.dataset.tab);
      if (JSON.stringify(names) !== JSON.stringify(TAB_ORDER)) {
        throw new Error('Shell tabs must be ordered Scan, Pre-calibration, Edit, Export.');
      }
      for (const name of TAB_ORDER) {
        if (!elements.panels[name]) {
          throw new TypeError(`ShellFeature needs the ${name} panel.`);
        }
      }
      if (!documentObject || !windowObject) {
        throw new TypeError('ShellFeature needs a document and window.');
      }
      const workspaces = options.workspaces || {};
      for (const name of TAB_ORDER) {
        if (workspaces[name] !== undefined && typeof workspaces[name]?.setActive !== 'function') {
          throw new TypeError(`ShellFeature workspace ${name} needs setActive().`);
        }
      }
      const layout = options.layout || {};
      this._relayout = requiredFunction(layout.relayout || noAction, 'layout.relayout');
      this._request = requiredFunction(options.request || (async () => ({})), 'request');
      this._serializeEmpty = requiredFunction(options.serializeEmpty || (() => ({})), 'serializeEmpty');
      this._serializeWorkFailure = requiredFunction(
        options.serializeWorkFailure || (value => ({...value})),
        'serializeWorkFailure',
      );
      this._glyphs = options.glyphs || root.NkcolorGlyphs;
      this._storage = options.localStorage || root.localStorage;
      this._notifyCallback = options.notify || noAction;
      if (typeof this._notifyCallback !== 'function') {
        throw new TypeError('ShellFeature notify must be a function.');
      }
      this._document = documentObject;
      this._window = windowObject;
      this._elements = {...elements, tabs};
      this._workspaces = workspaces;
      // A tab can be switched off by a preference (Pre-calibration, 2026-11-09)
      this._isTabAvailable = typeof options.isTabAvailable === 'function'
        ? options.isTabAvailable
        : () => true;
      this._preserve = Array.from(options.preserve || [
        elements.editRail,
        ...Object.values(elements.panels),
      ]).filter(Boolean);
      this._cleanupActions = Array.from(options.cleanup || []);
      for (const action of this._cleanupActions) requiredFunction(action, 'cleanup action');
      this._flushSession = requiredFunction(options.flushSession || noAction, 'flushSession');
      this._defer = options.defer || (callback => windowObject.requestAnimationFrame(callback));
      this._cancelDeferred = options.cancelDeferred
        || (handle => windowObject.cancelAnimationFrame(handle));
      this._setInterval = options.setInterval || ((callback, delay) => windowObject.setInterval(callback, delay));
      this._clearInterval = options.clearInterval || (handle => windowObject.clearInterval(handle));
      const fullscreen = options.fullscreen || {};
      this._enterFullscreen = fullscreen.enter || (() => elements.root.requestFullscreen());
      this._exitFullscreen = fullscreen.exit || (() => documentObject.exitFullscreen());
      this._isFullscreen = fullscreen.isActive || (() => Boolean(documentObject.fullscreenElement));
      this._debugPollMs = Number(options.debugPollMs) > 0 ? Number(options.debugPollMs) : 1000;
      this._downloadDebugLog = options.downloadDebugLog || (() => {
        const link = documentObject.createElement('a');
        link.href = '/api/debug-log.txt';
        link.download = 'nkcolor-debug.log';
        documentObject.body.append(link);
        link.click();
        link.remove();
      });
      this._activeTab = TAB_ORDER.includes(options.initialTab) ? options.initialTab : 'scan';
      this._following = options.initialFollowing === undefined ? true : Boolean(options.initialFollowing);
      this._viewerOnly = Boolean(options.initialViewerOnly);
      this._listeners = [];
      this._activationVersion = 0;
      this._layoutHandle = null;
      this._railDrag = null;
      this._debugPollHandle = null;
      this._debugRequestVersion = 0;
      this._debugRequestActive = false;
      this._workListSignature = '';
      this._pageCleaned = false;
      this._bound = false;
      this._disposed = false;
    }

    get activeTab() {
      return this._activeTab;
    }

    get following() {
      return this._following;
    }

    get viewerOnly() {
      return this._viewerOnly;
    }

    _notify(type, detail = {}) {
      return this._notifyCallback(type, detail, this);
    }

    _safe(action, scope) {
      try {
        Promise.resolve(action()).catch(error => this._notify('error', {error, scope}));
      } catch (error) {
        this._notify('error', {error, scope});
      }
    }

    _listen(element, type, listener, options) {
      element.addEventListener(type, listener, options);
      this._listeners.push([element, type, listener, options]);
    }

    _captureViewState() {
      const active = this._document.activeElement;
      return {
        active,
        scroll: this._preserve.map(element => [element, element.scrollLeft, element.scrollTop]),
      };
    }

    _restoreViewState(snapshot, selectedTab) {
      for (const [element, left, top] of snapshot.scroll) {
        element.scrollLeft = left;
        element.scrollTop = top;
      }
      if (snapshot.active?.isConnected && isVisible(snapshot.active)) {
        if (this._document.activeElement !== snapshot.active) {
          snapshot.active.focus({preventScroll: true});
        }
      } else if (selectedTab) {
        selectedTab.focus({preventScroll: true});
      }
    }

    _applyActiveTab(name) {
      const snapshot = this._captureViewState();
      let selected = null;
      for (const tab of this._elements.tabs) {
        const active = tab.dataset.tab === name;
        tab.classList.toggle('active', active);
        tab.setAttribute('aria-selected', String(active));
        tab.tabIndex = active ? 0 : -1;
        if (active) selected = tab;
      }
      for (const tabName of TAB_ORDER) {
        const active = tabName === name;
        this._elements.panels[tabName].classList.toggle('active', active);
        this._elements.mainLayout.classList.toggle(`${tabName}-mode`, active);
        const workspace = this._workspaces[tabName];
        if (workspace) workspace.setActive(active);
      }
      this._restoreViewState(snapshot, selected);
      return selected;
    }

    async activate(name, options = {}) {
      if (!TAB_ORDER.includes(name)) throw new RangeError(`Unknown shell tab: ${name}`);
      if (this._disposed) return {name, stale: true};
      // A switched-off tab opens Edit instead
      if (!this._isTabAvailable(name)) name = 'edit';
      const version = ++this._activationVersion;
      this._activeTab = name;
      const selected = this._applyActiveTab(name);
      if (options.focusTab) selected?.focus({preventScroll: true});
      this._notify('activate', {name, version});
      const workspace = this._workspaces[name];
      if (workspace?.activate) await workspace.activate({name, version});
      const stale = this._disposed || version !== this._activationVersion || name !== this._activeTab;
      if (!stale) this._notify('activated', {name, version});
      return {name, version, stale};
    }

    _tabKeydown(event) {
      const current = this._elements.tabs.indexOf(event.currentTarget);
      let target = null;
      if (event.key === 'ArrowRight') target = (current + 1) % TAB_ORDER.length;
      else if (event.key === 'ArrowLeft') target = (current - 1 + TAB_ORDER.length) % TAB_ORDER.length;
      else if (event.key === 'Home') target = 0;
      else if (event.key === 'End') target = TAB_ORDER.length - 1;
      if (target === null) return;
      // Step over switched-off tabs in the arrow direction
      const step = event.key === 'ArrowLeft' || event.key === 'End' ? -1 : 1;
      for (let tries = 0; tries < TAB_ORDER.length && !this._isTabAvailable(TAB_ORDER[target]); tries += 1) {
        target = (target + step + TAB_ORDER.length) % TAB_ORDER.length;
      }
      event.preventDefault();
      this._safe(() => this.activate(TAB_ORDER[target], {focusTab: true}), 'tab');
    }

    // A layout keeps the view: nothing here centres the image. Only the user,
    // crop, and zoom move the Edit viewport (user rule, 2026-11-03). A new
    // render's image load and a window resize used to centre it, so every
    // edit sent the view back to the middle.
    _queueLayout() {
      if (this._disposed) return;
      if (this._layoutHandle !== null) this._cancelDeferred(this._layoutHandle);
      this._layoutHandle = this._defer(() => {
        this._layoutHandle = null;
        if (this._disposed) return;
        this._relayout();
      });
    }

    setViewerOnly(active) {
      this._viewerOnly = Boolean(active);
      const button = this._elements.fullscreenViewer;
      this._elements.body.classList.toggle('viewer-only', this._viewerOnly);
      button.classList.toggle('active', this._viewerOnly);
      button.setAttribute('aria-pressed', String(this._viewerOnly));
      button.title = this._viewerOnly ? 'Exit clean viewer' : 'Show only the viewer';
      this._queueLayout();
      this._notify('viewer-only', {active: this._viewerOnly});
      return this._viewerOnly;
    }

    async _toggleViewerOnly() {
      const active = this.setViewerOnly(!this._viewerOnly);
      try {
        if (active && !this._isFullscreen()) await this._enterFullscreen();
        else if (!active && this._isFullscreen()) await this._exitFullscreen();
      } catch (error) {
        this._notify('fullscreen-error', {error});
      }
    }

    setFollowing(value) {
      this._following = Boolean(value);
      const button = this._elements.followSession;
      button.classList.toggle('active', this._following);
      button.setAttribute('aria-pressed', String(this._following));
      button.textContent = this._following ? 'Following' : 'Follow session';
      this._notify('following', {active: this._following});
      return this._following;
    }

    _setRailWidth(value, save = false) {
      const width = clampRailWidth(value);
      if (width === null) return null;
      this._elements.root.style.setProperty('--edit-rail-width', `${width}px`);
      const resize = this._elements.editRailResize;
      resize.setAttribute('aria-valuenow', String(width));
      if (save) {
        try {
          this._storage?.setItem(RAIL_STORAGE_KEY, String(width));
        } catch {}
      }
      this._relayout();
      return width;
    }

    _beginRailDrag(event) {
      if (event.button !== 0) return;
      const width = clampRailWidth(this._elements.editRail.getBoundingClientRect().width) || RAIL_MIN;
      this._railDrag = {x: event.clientX, width, current: width, pointerId: event.pointerId};
      try {
        this._elements.editRailResize.setPointerCapture(event.pointerId);
      } catch {}
      this._elements.editRailResize.classList.add('active');
      event.preventDefault();
    }

    _moveRail(event) {
      if (!this._railDrag || event.pointerId !== this._railDrag.pointerId) return;
      const width = this._setRailWidth(this._railDrag.width + event.clientX - this._railDrag.x);
      if (width !== null) this._railDrag.current = width;
    }

    _finishRailDrag(event) {
      if (!this._railDrag) return;
      if (event.pointerId !== undefined && event.pointerId !== this._railDrag.pointerId) return;
      const width = this._railDrag.current;
      this._railDrag = null;
      this._elements.editRailResize.classList.remove('active');
      this._setRailWidth(width, true);
    }

    _railKeydown(event) {
      const savedStyle = parseFloat(
        this._elements.root.style.getPropertyValue('--edit-rail-width'),
      );
      const current = clampRailWidth(
        Number.isFinite(savedStyle)
          ? savedStyle
          : this._elements.editRail.getBoundingClientRect().width,
      ) || RAIL_MIN;
      let next = null;
      if (event.key === 'ArrowLeft') next = current - 10;
      else if (event.key === 'ArrowRight') next = current + 10;
      else if (event.key === 'Home') next = RAIL_MIN;
      else if (event.key === 'End') next = RAIL_MAX;
      if (next === null) return;
      event.preventDefault();
      this._setRailWidth(next, true);
    }

    renderWork(work = {}) {
      const active = work.active || [];
      const queued = work.queued || [];
      const failed = work.failed || [];
      const current = active[0];
      const lastFailure = failed.at(-1);
      const busy = active.length > 0 || queued.length > 0;
      this._elements.workActivityText.textContent = current
        ? current.name
        : queued.length ? `Waiting · ${queued[0].name}`
          : lastFailure ? `Failed · ${lastFailure.name}` : 'Software ready';
      this._elements.workActivityDot.className = `scanner-activity-dot ${
        busy ? 'busy' : lastFailure ? 'failed' : 'ready'
      }`;
      const progress = current && Number.isFinite(current.progress) ? current.progress : null;
      const track = this._elements.workProgressBar.parentElement;
      track.classList.toggle('indeterminate', Boolean(current) && progress === null);
      this._elements.workProgressBar.style.width = progress === null
        ? '0%'
        : `${Math.round(progress * 100)}%`;
      const rows = [...active, ...queued].map((item, index) => ({
        name: item.name,
        status: index < active.length
          ? Number.isFinite(item.progress) ? `Now · ${Math.round(item.progress * 100)}%` : 'Now'
          : `Next · ${Math.round(item.wait_ms || 0)} ms`,
      }));
      // Show the newest failure first. A failure stays until the same work
      // succeeds, it ages out on the server, or the user dismisses it.
      const failures = [...failed].reverse().map(item => ({
        id: item.id,
        name: item.name,
        status: `Failed · ${item.error}`,
      }));
      // The status poll calls this often. Rebuild the list only when its
      // content changes, so a dismiss button is not replaced under a click.
      const signature = JSON.stringify([rows, failures]);
      if (signature === this._workListSignature) return;
      this._workListSignature = signature;
      const list = this._elements.workTaskList;
      list.replaceChildren();
      if (!rows.length && !failures.length) {
        const empty = this._document.createElement('span');
        empty.textContent = 'No software work is queued.';
        list.append(empty);
        return;
      }
      for (const item of rows) {
        const row = this._document.createElement('div');
        row.className = 'scanner-task';
        const name = this._document.createElement('span');
        name.textContent = item.name;
        const status = this._document.createElement('span');
        status.textContent = item.status;
        row.append(name, status);
        list.append(row);
      }
      for (const item of failures) {
        const row = this._document.createElement('div');
        row.className = 'scanner-task failed';
        row.dataset.failureId = item.id;
        const name = this._document.createElement('span');
        name.textContent = item.name;
        const status = this._document.createElement('span');
        status.className = 'scanner-task-status';
        status.textContent = item.status;
        const dismiss = this._document.createElement('button');
        dismiss.type = 'button';
        dismiss.className = 'icon-button scanner-task-dismiss';
        dismiss.setAttribute('aria-label', 'Dismiss');
        this._glyphs.render(dismiss, 'close');
        dismiss.addEventListener('click', () => {
          this._safe(() => this.dismissWorkFailure(item.id), 'dismiss-work-failure');
        });
        row.append(name, status, dismiss);
        list.append(row);
      }
      if (failures.length > 1) {
        const row = this._document.createElement('div');
        row.className = 'scanner-task-actions';
        const clear = this._document.createElement('button');
        clear.type = 'button';
        clear.className = 'scanner-task-clear';
        clear.textContent = 'Dismiss all';
        clear.addEventListener('click', () => {
          this._safe(() => this.clearWorkFailures(), 'clear-work-failures');
        });
        row.append(clear);
        list.append(row);
      }
    }

    async dismissWorkFailure(id) {
      if (this._disposed) return null;
      const result = await this._request('/api/work/failures/dismiss', this._serializeWorkFailure({id}));
      if (!this._disposed && result?.work) this.renderWork(result.work);
      return result;
    }

    async clearWorkFailures() {
      if (this._disposed) return null;
      const result = await this._request('/api/work/failures/clear', this._serializeEmpty({}));
      if (!this._disposed && result?.work) this.renderWork(result.work);
      return result;
    }

    renderDebugLog(data = {}) {
      const header = data.server_log_path ? `Server log: ${data.server_log_path}\n\n` : '';
      this._elements.debugLog.textContent = header + (data.lines || []).join('\n');
      this._elements.debugLog.scrollTop = this._elements.debugLog.scrollHeight;
    }

    async refreshDebugLog(options = {}) {
      if (this._disposed || this._debugRequestActive) return false;
      if (!options.force && !this._elements.debugLogSection.open) return false;
      const version = ++this._debugRequestVersion;
      this._debugRequestActive = true;
      try {
        const result = await this._request('/api/debug-log');
        if (this._disposed || version !== this._debugRequestVersion) return false;
        this.renderDebugLog(result);
        return true;
      } catch (error) {
        if (!this._disposed && version === this._debugRequestVersion) {
          this._elements.debugLog.textContent = error.message;
        }
        return false;
      } finally {
        if (version === this._debugRequestVersion) this._debugRequestActive = false;
      }
    }

    async _copyDebugLog() {
      const text = this._elements.debugLog.textContent;
      try {
        await this._window.navigator.clipboard.writeText(text);
      } catch {
        const area = this._document.createElement('textarea');
        area.value = text;
        this._document.body.append(area);
        area.select();
        this._document.execCommand('copy');
        area.remove();
      }
    }

    async _clearDebugLog() {
      ++this._debugRequestVersion;
      this._debugRequestActive = false;
      await this._request('/api/debug-log/clear', this._serializeEmpty({}));
      return this.refreshDebugLog({force: true});
    }

    _pageCleanup() {
      if (this._pageCleaned) return;
      this._pageCleaned = true;
      this._flushSession();
      for (const action of this._cleanupActions) action();
      this._notify('cleanup', {});
    }

    bind() {
      if (this._bound || this._disposed) return this;
      this._bound = true;
      const elements = this._elements;
      const nav = elements.tabs[0].parentElement;
      nav?.setAttribute('role', 'tablist');
      for (const tab of elements.tabs) {
        tab.setAttribute('role', 'tab');
        this._listen(tab, 'click', () => this._safe(() => this.activate(tab.dataset.tab), 'tab'));
        this._listen(tab, 'keydown', event => this._tabKeydown(event));
      }
      this._applyActiveTab(this._activeTab);
      this.setFollowing(this._following);
      this.setViewerOnly(this._viewerOnly);

      let saved = null;
      try {
        saved = clampRailWidth(this._storage?.getItem(RAIL_STORAGE_KEY));
      } catch {}
      if (saved !== null) this._setRailWidth(saved);
      elements.editRailResize.setAttribute('role', 'separator');
      elements.editRailResize.setAttribute('aria-orientation', 'vertical');
      elements.editRailResize.setAttribute('aria-valuemin', String(RAIL_MIN));
      elements.editRailResize.setAttribute('aria-valuemax', String(RAIL_MAX));
      if (!elements.editRailResize.hasAttribute('tabindex')) elements.editRailResize.tabIndex = 0;
      this._listen(elements.editRailResize, 'pointerdown', event => this._beginRailDrag(event));
      this._listen(elements.editRailResize, 'pointermove', event => this._moveRail(event));
      this._listen(elements.editRailResize, 'pointerup', event => this._finishRailDrag(event));
      this._listen(elements.editRailResize, 'pointercancel', event => this._finishRailDrag(event));
      this._listen(elements.editRailResize, 'lostpointercapture', event => this._finishRailDrag(event));
      this._listen(elements.editRailResize, 'keydown', event => this._railKeydown(event));

      this._listen(elements.fullscreenViewer, 'click', () => {
        this._safe(() => this._toggleViewerOnly(), 'viewer-only');
      });
      this._listen(this._document, 'fullscreenchange', () => {
        if (!this._isFullscreen() && this._viewerOnly) this.setViewerOnly(false);
      });
      this._listen(elements.followSession, 'click', () => this.setFollowing(!this._following));
      this._listen(this._window, 'resize', () => this._queueLayout());
      if (elements.preview) this._listen(elements.preview, 'load', () => this._queueLayout());

      this._listen(elements.debugLogSection, 'toggle', () => {
        if (elements.debugLogSection.open) {
          this._safe(() => this.refreshDebugLog(), 'debug-log');
        }
      });
      this._listen(elements.copyDebugLog, 'click', () => {
        this._safe(() => this._copyDebugLog(), 'copy-debug-log');
      });
      this._listen(elements.downloadDebugLog, 'click', () => this._downloadDebugLog());
      this._listen(elements.clearDebugLog, 'click', () => {
        this._safe(() => this._clearDebugLog(), 'clear-debug-log');
      });
      this._debugPollHandle = this._setInterval(() => {
        this._safe(() => this.refreshDebugLog(), 'debug-log');
      }, this._debugPollMs);
      this._listen(this._window, 'pagehide', () => this._pageCleanup());
      return this;
    }

    dispose() {
      if (this._disposed) return;
      this._disposed = true;
      ++this._activationVersion;
      ++this._debugRequestVersion;
      for (const [element, type, listener, options] of this._listeners) {
        element.removeEventListener(type, listener, options);
      }
      this._listeners = [];
      if (this._layoutHandle !== null) this._cancelDeferred(this._layoutHandle);
      this._layoutHandle = null;
      if (this._debugPollHandle !== null) this._clearInterval(this._debugPollHandle);
      this._debugPollHandle = null;
      this._railDrag = null;
      this._elements.editRailResize.classList.remove('active');
      this._debugRequestActive = false;
      this._pageCleanup();
      this._bound = false;
    }
  }

  root.NkcolorShellFeature = Object.freeze({
    TAB_ORDER,
    RAIL_MIN,
    RAIL_MAX,
    RAIL_STORAGE_KEY,
    clampRailWidth,
    ShellFeature,
  });
})(globalThis);
