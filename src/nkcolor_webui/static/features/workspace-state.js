(function (root) {
  'use strict';

  const SECTIONS = Object.freeze({
    project: 'project',
    scannerJob: 'scannerJob',
    exportFormats: 'exportFormats',
    preferences: 'preferences',
  });
  const SECTION_NAMES = Object.freeze(Object.values(SECTIONS));
  const SECTION_SET = new Set(SECTION_NAMES);
  const hasOwn = (value, name) => Object.prototype.hasOwnProperty.call(value, name);

  function requireFunction(value, name) {
    if (typeof value !== 'function') throw new TypeError(`${name} must be a function`);
    return value;
  }

  function requirePlainObject(value, name) {
    if (value === null || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`${name} must be an object`);
    }
    const prototype = Object.getPrototypeOf(value);
    if (prototype !== null && prototype !== Object.prototype) {
      throw new TypeError(`${name} must be a plain object`);
    }
    return value;
  }

  function clone(value, seen = new Map()) {
    if (value === null || typeof value !== 'object') return value;
    if (seen.has(value)) throw new TypeError('Workspace state must not contain cycles');
    seen.set(value, true);
    let result;
    if (Array.isArray(value)) {
      result = value.map(item => clone(item, seen));
    } else {
      requirePlainObject(value, 'Workspace state');
      result = {};
      for (const [key, item] of Object.entries(value)) result[key] = clone(item, seen);
    }
    seen.delete(value);
    return result;
  }

  function freeze(value) {
    if (value === null || typeof value !== 'object' || Object.isFrozen(value)) return value;
    for (const item of Object.values(value)) freeze(item);
    return Object.freeze(value);
  }

  function projectState(value, fallback = {path: '', library: []}) {
    const input = requirePlainObject(value, 'Project state');
    const path = hasOwn(input, 'path') ? input.path : fallback.path;
    const library = hasOwn(input, 'library') ? input.library : fallback.library;
    if (typeof path !== 'string') throw new TypeError('Project path must be a string');
    if (!Array.isArray(library)) throw new TypeError('Project library must be an array');
    return {path, library: clone(library)};
  }

  function scannerJobState(value) {
    if (value === null) return null;
    return clone(requirePlainObject(value, 'Scanner job'));
  }

  function exportFormatsState(value) {
    return clone(requirePlainObject(value, 'Export formats'));
  }

  class WorkspaceStateController {
    constructor(options = {}) {
      const config = requirePlainObject(options, 'WorkspaceStateController options');
      const components = requirePlainObject(config.components || {}, 'WorkspaceStateController components');
      const AppStore = requireFunction(components.AppStore, 'WorkspaceStateController AppStore');
      const initial = requirePlainObject(config.initial || {}, 'WorkspaceStateController initial state');

      this._normalizePreferences = config.normalizePreferences === undefined
        ? value => value
        : requireFunction(config.normalizePreferences, 'WorkspaceStateController preference normalizer');
      this._subscriptions = new Set();
      this.disposed = false;

      this.store = new AppStore({
        project: projectState(initial.project || {}),
        scannerJob: scannerJobState(initial.scannerJob === undefined ? null : initial.scannerJob),
        exportFormats: exportFormatsState(initial.exportFormats || {}),
        preferences: this._preferencesState(initial.preferences || {}),
      });
    }

    _preferencesState(value) {
      const input = clone(requirePlainObject(value, 'Preferences'));
      const normalized = this._normalizePreferences(input);
      return clone(requirePlainObject(normalized, 'Normalized preferences'));
    }

    _set(section, value) {
      if (this.disposed) return false;
      this.store.set(section, value);
      return true;
    }

    getProject() {
      return clone(this.store.get(SECTIONS.project));
    }

    setProject(value) {
      const current = this.store.get(SECTIONS.project);
      return this._set(SECTIONS.project, projectState(value, current));
    }

    setProjectPath(path) {
      return this.setProject({path});
    }

    setLibrary(library) {
      if (!Array.isArray(library)) throw new TypeError('Project library must be an array');
      return this.setProject({library});
    }

    getScannerJob() {
      return clone(this.store.get(SECTIONS.scannerJob));
    }

    setScannerJob(value) {
      return this._set(SECTIONS.scannerJob, scannerJobState(value));
    }

    getExportFormats() {
      return clone(this.store.get(SECTIONS.exportFormats));
    }

    setExportFormats(value) {
      return this._set(SECTIONS.exportFormats, exportFormatsState(value));
    }

    getPreferences() {
      return clone(this.store.get(SECTIONS.preferences));
    }

    setPreferences(value) {
      return this._set(SECTIONS.preferences, this._preferencesState(value));
    }

    snapshot() {
      return {
        project: this.getProject(),
        scannerJob: this.getScannerJob(),
        exportFormats: this.getExportFormats(),
        preferences: this.getPreferences(),
      };
    }

    subscribe(section, listener, options = {}) {
      if (this.disposed) throw new Error('WorkspaceStateController is disposed.');
      if (!SECTION_SET.has(section)) {
        throw new RangeError(`Unknown WorkspaceStateController section: ${String(section)}`);
      }
      requireFunction(listener, 'WorkspaceStateController listener');
      const stopStore = this.store.subscribe(section, (next, previous, details) => {
        listener(freeze(clone(next)), freeze(clone(previous)), freeze(clone(details)));
      }, options);
      let active = true;
      const stop = () => {
        if (!active) return;
        active = false;
        this._subscriptions.delete(stop);
        stopStore();
      };
      this._subscriptions.add(stop);
      return stop;
    }

    subscribeProject(listener, options) {
      return this.subscribe(SECTIONS.project, listener, options);
    }

    subscribeScannerJob(listener, options) {
      return this.subscribe(SECTIONS.scannerJob, listener, options);
    }

    subscribeExportFormats(listener, options) {
      return this.subscribe(SECTIONS.exportFormats, listener, options);
    }

    subscribePreferences(listener, options) {
      return this.subscribe(SECTIONS.preferences, listener, options);
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      for (const stop of Array.from(this._subscriptions)) stop();
      this._subscriptions.clear();
    }
  }

  root.NkcolorWorkspaceState = Object.freeze({WorkspaceStateController, SECTIONS});
})(typeof globalThis === 'undefined' ? this : globalThis);
