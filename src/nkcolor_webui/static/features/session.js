(function (root) {
  'use strict';

  const noAction = () => {};
  const falseValue = () => false;
  // A hidden page polls the shared state this rarely (2026-11-12 profile:
  // each open page's polls cost the server about a fifth of a core).
  const HIDDEN_POLL_DELAY = 5000;

  function requireFunction(value, name) {
    if (typeof value !== 'function') throw new TypeError(`SessionFeature needs ${name}.`);
    return value;
  }

  function optionalFunction(value, name, fallback = noAction) {
    if (value === undefined) return fallback;
    return requireFunction(value, name);
  }

  function clone(value) {
    if (value === undefined) return undefined;
    return JSON.parse(JSON.stringify(value));
  }

  function sparseFrameEditsPair(baseState, nextState, hasRevision) {
    const baseOut = clone(baseState);
    const nextOut = clone(nextState);
    if (!hasRevision) return {base_state: baseOut, state: nextOut};
    const baseFrames = baseOut && typeof baseOut === 'object' ? baseOut.frame_edits : null;
    const nextFrames = nextOut && typeof nextOut === 'object' ? nextOut.frame_edits : null;
    if (
      !baseFrames || typeof baseFrames !== 'object' || Array.isArray(baseFrames)
      || !nextFrames || typeof nextFrames !== 'object' || Array.isArray(nextFrames)
    ) {
      return {base_state: baseOut, state: nextOut};
    }
    const diffBase = {};
    const diffNext = {};
    const keys = new Set([...Object.keys(baseFrames), ...Object.keys(nextFrames)]);
    for (const key of keys) {
      const inBase = Object.prototype.hasOwnProperty.call(baseFrames, key);
      const inNext = Object.prototype.hasOwnProperty.call(nextFrames, key);
      if (inBase && inNext && JSON.stringify(baseFrames[key]) === JSON.stringify(nextFrames[key])) {
        continue;
      }
      if (inBase) diffBase[key] = baseFrames[key];
      if (inNext) diffNext[key] = nextFrames[key];
    }
    baseOut.frame_edits = diffBase;
    nextOut.frame_edits = diffNext;
    return {base_state: baseOut, state: nextOut};
  }

  function plainObject(value, name) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`${name} must be an object.`);
    }
    return value;
  }

  function normalizedSections(value) {
    plainObject(value, 'SessionFeature sections');
    const result = [];
    for (const [name, source] of Object.entries(value)) {
      const section = plainObject(source, `SessionFeature ${name} section`);
      result.push(Object.freeze({
        name,
        snapshot: requireFunction(section.snapshot, `${name}.snapshot`),
        apply: requireFunction(section.apply, `${name}.apply`),
        observe: optionalFunction(section.observe, `${name}.observe`),
      }));
    }
    if (!result.length) throw new TypeError('SessionFeature needs at least one section.');
    return Object.freeze(result);
  }

  function defaultSchedule(callback, delay) {
    const timer = root.setTimeout(callback, delay);
    return () => root.clearTimeout(timer);
  }

  class SessionFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('SessionFeature options must be an object.');
      }
      this.request = requireFunction(options.request, 'a request function');
      this.serializeUpdate = requireFunction(options.serializeUpdate, 'an update serializer');
      this.clientId = String(options.clientId || '');
      if (!this.clientId) throw new TypeError('SessionFeature needs a client id.');
      this.sections = normalizedSections(options.sections);

      const guards = options.guards || {};
      this.guards = Object.freeze({
        hasGeometryDraft: optionalFunction(
          guards.hasGeometryDraft,
          'guards.hasGeometryDraft',
          falseValue,
        ),
        hasPrecalibrationDrag: optionalFunction(
          guards.hasPrecalibrationDrag,
          'guards.hasPrecalibrationDrag',
          falseValue,
        ),
        hasColorInteraction: optionalFunction(
          guards.hasColorInteraction,
          'guards.hasColorInteraction',
          falseValue,
        ),
        hasScanQueueAction: optionalFunction(
          guards.hasScanQueueAction,
          'guards.hasScanQueueAction',
          falseValue,
        ),
      });
      const activity = options.activity || {};
      this.activity = Object.freeze({
        renderWork: optionalFunction(activity.renderWork, 'activity.renderWork'),
        renderServerRender: optionalFunction(
          activity.renderServerRender,
          'activity.renderServerRender',
        ),
      });
      this.report = optionalFunction(options.report, 'a report function');
      this.reportError = requireFunction(options.reportError, 'an error reporter');
      this.schedule = optionalFunction(options.schedule, 'a schedule function', defaultSchedule);
      this.sendBeacon = options.sendBeacon || (
        root.navigator && typeof root.navigator.sendBeacon === 'function'
          ? root.navigator.sendBeacon.bind(root.navigator)
          : null
      );
      if (this.sendBeacon !== null && typeof this.sendBeacon !== 'function') {
        throw new TypeError('SessionFeature sendBeacon must be a function.');
      }
      this.saveDelay = Number.isFinite(Number(options.saveDelay)) ? Number(options.saveDelay) : 80;
      this.pollDelay = Number.isFinite(Number(options.pollDelay)) ? Number(options.pollDelay) : 750;

      this.serverId = '';
      this.revision = -1;
      this.dirty = false;
      this.hydrated = false;
      this.applying = false;
      this.change = 0;
      this.disposed = false;
      this._lastState = {};
      this._saveCancel = null;
      this._saving = null;
      this._followUp = null;
      this._saveDeferred = false;
      this._pollCancel = null;
      this._polling = false;
    }

    get lastState() {
      return clone(this._lastState);
    }

    snapshot() {
      const result = {};
      for (const section of this.sections) {
        const fragment = section.snapshot();
        if (fragment === undefined || fragment === null) continue;
        plainObject(fragment, `SessionFeature ${section.name} snapshot`);
        for (const [key, value] of Object.entries(fragment)) {
          if (Object.prototype.hasOwnProperty.call(result, key)) {
            throw new Error(`SessionFeature snapshot key has two owners: ${key}`);
          }
          result[key] = clone(value);
        }
      }
      return result;
    }

    async hydrate(options = {}) {
      if (this.disposed) return false;
      const force = Boolean(options && options.force);
      if (force) {
        this._cancelSave();
        this.dirty = false;
        this._saveDeferred = false;
      }
      try {
        const envelope = await this.request('/api/ui-state');
        return await this.apply(envelope);
      } catch (error) {
        this.reportError(error, 'hydrate');
        return false;
      } finally {
        this.hydrated = true;
      }
    }

    scheduleSave() {
      if (this.disposed || this.applying || !this.hydrated || this.revision < 0) return false;
      this.dirty = true;
      this.change += 1;
      this._cancelSave();
      this._saveCancel = this._schedule(() => {
        this._saveCancel = null;
        this.saveNow();
      }, this.saveDelay);
      return true;
    }

    /**
     * Send the page's state now. One save is in flight per window: a save
     * asked for while one runs waits for it, and all such asks share one
     * follow-up save. Saves at 0.5-1.5 s each overlapped on the Windows
     * server and held the browser's few connections to it, so thumbnails
     * waited (user report, 2026-12-05: "thumbnails are stuck").
     */
    saveNow() {
      if (this._saving) {
        this._cancelSave();
        if (!this._followUp) {
          this._followUp = this._saving.then(() => {
            this._followUp = null;
            return this._startSave();
          });
        }
        return this._followUp;
      }
      return this._startSave();
    }

    /**
     * Send the page's state and wait for the server to hold it.
     * Answers true when the server has everything; false when the save
     * failed or could not start. Export uses this: it sends image ids only,
     * so the server must hold the final edits first.
     */
    async flush() {
      if (this.disposed) return false;
      this._saveFailed = false;
      await this.saveNow();
      // A save asked for during an earlier one shares one follow-up; wait for it.
      if (this._followUp) await this._followUp;
      return !this._saveFailed && !this._saveDeferred && !this.disposed;
    }

    _startSave() {
      const saving = this._saveOnce().finally(() => {
        if (this._saving === saving) this._saving = null;
      });
      this._saving = saving;
      return saving;
    }

    async _saveOnce() {
      if (this.disposed) return false;
      if (this.applying || this.revision < 0) {
        // A poll's async observe() or apply() is in progress, or this page
        // has not synced a baseline revision from the current server yet
        // (for example after server.changed while guarded). Never post an
        // empty base_state over live server state (2026-12-15 bug).
        this._saveDeferred = true;
        return false;
      }
      this._saveDeferred = false;
      this._cancelSave();
      const version = this.change;
      const state = this.snapshot();
      if (JSON.stringify(state) === JSON.stringify(this._lastState)) {
        if (version === this.change) this.dirty = false;
        return false;
      }
      const pair = sparseFrameEditsPair(this._lastState, state, this.revision > 0);
      const payload = this.serializeUpdate({
        server_id: this.serverId,
        author: this.clientId,
        base_revision: this.revision,
        base_state: pair.base_state,
        state: pair.state,
      });
      try {
        const envelope = await this.request('/api/ui-state', payload);
        if (version === this.change) this.dirty = false;
        await this.apply(envelope);
        return true;
      } catch (error) {
        this._saveFailed = true;
        this.reportError(error, 'save');
        return false;
      }
    }

    async apply(envelope) {
      if (this.disposed || !envelope) return 'ignored';
      plainObject(envelope, 'SessionFeature envelope');
      try {
        if (Object.prototype.hasOwnProperty.call(envelope, 'render')) {
          this.activity.renderServerRender(envelope.render);
        }
        if (Object.prototype.hasOwnProperty.call(envelope, 'work')) {
          this.activity.renderWork(envelope.work);
        }
        const incomingServerId = String(envelope.server_id || '');
        if (incomingServerId && this.serverId && incomingServerId !== this.serverId) {
          const previous = this.serverId;
          this.revision = -1;
          this._lastState = {};
          this.dirty = false;
          this._saveDeferred = false;
          this.change += 1;
          this.report('server.changed', {previous, current: incomingServerId});
        }
        if (incomingServerId) this.serverId = incomingServerId;
        const context = this._context();
        this.applying = true;
        try {
          for (const section of this.sections) await section.observe(envelope, context);
        } finally {
          this.applying = false;
        }
        const incomingRevision = Number(envelope.revision);
        if (incomingRevision !== this.revision) {
          this.report('state.received', {
            server_id: this.serverId,
            revision: incomingRevision,
            previous: this.revision,
            author: envelope.author,
            dirty: this.dirty,
            scan_queue_local: context.scanQueueLocal,
          });
        }
        if (!Number.isFinite(incomingRevision) || incomingRevision <= this.revision) return 'stale';
        const saved = envelope.state;
        if (!saved) {
          this.revision = incomingRevision;
          return 'metadata';
        }
        plainObject(saved, 'SessionFeature shared state');
        // This page's own write, made on the revision that the page already
        // has, holds nothing that the page does not have. The page may have
        // newer edits since it sent the write, so it keeps its own state.
        // (User report, 2026-10-30: edits dropped on changing images. Each
        // save answer was applied over the page.)
        if (envelope.author === this.clientId && incomingRevision === this.revision + 1) {
          this.revision = incomingRevision;
          this._lastState = clone(saved);
          return 'self';
        }
        const savedText = JSON.stringify(saved);
        if (envelope.author === this.clientId && savedText === JSON.stringify(this.snapshot())) {
          this.revision = incomingRevision;
          this._lastState = clone(saved);
          return 'self';
        }
        // A guarded state is not applied, so it is not the common base. Keep
        // the revision and the base. The next poll applies it, and a save
        // merges against the state this page really has. 2026-10-28: a
        // guarded server state held a new scan's orientation; the page's next
        // save read it as deleted.
        if (
          this.dirty
          || context.geometryDraft
          || context.precalibrationDrag
          || context.colorInteraction
        ) {
          return 'guarded';
        }
        this.revision = incomingRevision;

        this.applying = true;
        try {
          for (const section of this.sections) {
            await section.apply(clone(saved), envelope, context);
          }
          this._lastState = clone(saved);
        } catch (error) {
          this.reportError(error, 'apply');
          throw error;
        } finally {
          this.applying = false;
        }
        return 'applied';
      } finally {
        if (this._saveDeferred && !this.disposed && !this.applying && this.dirty && !this._saveCancel) {
          this._saveDeferred = false;
          this._saveCancel = this._schedule(() => {
            this._saveCancel = null;
            this.saveNow();
          }, 0);
        }
      }
    }

    startPolling() {
      if (this.disposed || this._polling) return false;
      this._polling = true;
      if (root.document && typeof root.document.addEventListener === 'function') {
        this._onVisible = () => {
          // A page that comes back into view asks at once
          if (this._hidden() || !this._polling || !this._pollCancel) return;
          this._pollCancel();
          this._pollCancel = null;
          this._poll();
        };
        root.document.addEventListener('visibilitychange', this._onVisible);
      }
      this._poll();
      return true;
    }

    stopPolling() {
      if (!this._polling) return false;
      this._polling = false;
      if (this._pollCancel) this._pollCancel();
      this._pollCancel = null;
      if (this._onVisible && root.document && typeof root.document.removeEventListener === 'function') {
        root.document.removeEventListener('visibilitychange', this._onVisible);
      }
      this._onVisible = null;
      return true;
    }

    cancelPendingSave() {
      const pending = Boolean(this._saveCancel);
      this._cancelSave();
      return pending;
    }

    flushOnPageHide() {
      if (this.disposed || !this.hydrated || this.revision < 0 || !this.sendBeacon) return false;
      this._cancelSave();
      const pair = sparseFrameEditsPair(this._lastState, this.snapshot(), this.revision > 0);
      const payload = this.serializeUpdate({
        server_id: this.serverId,
        author: this.clientId,
        base_revision: this.revision,
        base_state: pair.base_state,
        state: pair.state,
      });
      const body = new root.Blob([JSON.stringify(payload)], {type: 'application/json'});
      return Boolean(this.sendBeacon('/api/ui-state', body));
    }

    dispose() {
      if (this.disposed) return;
      this.stopPolling();
      this._cancelSave();
      this.disposed = true;
    }

    async _poll() {
      if (!this._polling || this.disposed) return;
      try {
        // The server leaves out the state of a revision this page has: the
        // page ignores it, and it was most of each poll's cost (2026-11-12).
        const known = this.serverId && this.revision >= 0
          ? `?server_id=${encodeURIComponent(this.serverId)}&revision=${encodeURIComponent(String(this.revision))}`
          : '';
        const envelope = await this.request(`/api/ui-state${known}`);
        await this.apply(envelope);
      } catch (error) {
        this.reportError(error, 'poll');
      } finally {
        if (this._polling && !this.disposed) {
          this._pollCancel = this._schedule(() => {
            this._pollCancel = null;
            this._poll();
          }, this._hidden() ? Math.max(this.pollDelay, HIDDEN_POLL_DELAY) : this.pollDelay);
        }
      }
    }

    _hidden() {
      return Boolean(root.document && root.document.hidden);
    }

    _context() {
      return Object.freeze({
        geometryDraft: Boolean(this.guards.hasGeometryDraft()),
        precalibrationDrag: Boolean(this.guards.hasPrecalibrationDrag()),
        colorInteraction: Boolean(this.guards.hasColorInteraction()),
        scanQueueLocal: Boolean(this.guards.hasScanQueueAction()),
        dirty: this.dirty,
        applying: this.applying,
      });
    }

    _schedule(callback, delay) {
      const result = this.schedule(callback, delay);
      if (typeof result === 'function') return result;
      return result === undefined ? noAction : () => root.clearTimeout(result);
    }

    _cancelSave() {
      if (!this._saveCancel) return;
      const cancel = this._saveCancel;
      this._saveCancel = null;
      cancel();
    }
  }

  root.NkcolorSessionFeature = Object.freeze({SessionFeature});
})(typeof globalThis === 'undefined' ? this : globalThis);
