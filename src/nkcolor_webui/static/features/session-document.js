(function (root) {
  'use strict';

  function clone(value) {
    if (value === undefined) return undefined;
    return JSON.parse(JSON.stringify(value));
  }

  function requireObject(value, name) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`SessionDocumentSection needs ${name}.`);
    }
    return value;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`SessionDocumentSection needs ${name}.`);
    }
    return value;
  }

  function optionalFunction(value, name) {
    if (value === undefined) return () => {};
    return requireFunction(value, name);
  }

  function serviceGroup(value, name, methods) {
    const source = requireObject(value, `${name} services`);
    const result = {};
    for (const method of methods) {
      result[method] = requireFunction(source[method], `${name}.${method}`);
    }
    return Object.freeze(result);
  }

  class SessionDocumentSection {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('SessionDocumentSection options must be an object.');
      }
      this._schema = options.schema;
      const savedEdits = requireObject(options.savedEdits, 'saved edit state');
      requireObject(savedEdits.state, 'savedEdits.state');
      this._savedEdits = savedEdits;
      for (const method of [
        'saveCurrent',
        'snapshot',
        'serializeFrameEdits',
        'replaceAll',
        'restoreDocument',
      ]) requireFunction(savedEdits[method], `savedEdits.${method}`);
      this._geometry = serviceGroup(options.geometry, 'geometry', [
        'activeContext',
        'select',
      ]);
      this._scanner = serviceGroup(options.scanner, 'scanner', [
        'snapshot',
        'normalize',
        'applyControls',
        'mergeFrames',
        'setFrames',
      ]);
      this._frames = serviceGroup(options.frames, 'frames', ['read', 'render']);
      this._preferences = serviceGroup(options.preferences, 'preferences', [
        'read',
        'normalize',
        'write',
        'apply',
      ]);
      this._precalibration = {
        ...serviceGroup(options.precalibration, 'precalibration', [
          'clearDensityHistory',
        ]),
        syncPresetSelection: optionalFunction(
          options.precalibration?.syncPresetSelection,
          'precalibration.syncPresetSelection',
        ),
      };
      this._editor = serviceGroup(options.editor, 'editor', [
        'syncControls',
        'layout',
        'drawGuides',
        'available',
        'settle',
      ]);
      this._publish = optionalFunction(options.publish, 'publish');
      this._pendingScanner = null;
    }

    get pendingScanner() {
      return clone(this._pendingScanner);
    }

    snapshot() {
      this._savedEdits.saveCurrent();
      const edit = this._savedEdits.snapshot();
      const result = {
        schema: this._schema,
        edit,
        pre_calibration: {
          curves: clone(edit.curves),
          ...(edit.density_curves ? {density_curves: clone(edit.density_curves)} : {}),
          matrix: clone(edit.matrix),
          ...('shadow_rolloff' in edit ? {shadow_rolloff: edit.shadow_rolloff === true} : {}),
        },
        frame_edits: this._savedEdits.serializeFrameEdits(),
        scanner: this._scanner.snapshot(),
        scan_frames: this._frames.read().map(item => root.NkcolorFrameStatus.shared(item)),
        preferences: this._preferences.read(),
      };
      return clone(result);
    }

    async apply(saved = {}, envelope = {}) {
      const before = JSON.stringify(this._savedEdits.state);
      try {
        if (saved.frame_edits) this._savedEdits.replaceAll(clone(saved.frame_edits));
        if (saved.preferences) {
          const preferences = this._preferences.normalize(clone(saved.preferences));
          this._preferences.write(clone(preferences));
          this._preferences.apply(clone(preferences));
        }
        if (saved.edit && this._savedEdits.restoreDocument(clone(saved.edit))) {
          this._precalibration.clearDensityHistory();
        }
        this._precalibration.syncPresetSelection();
        if (this._savedEdits.activeKey) {
          const context = this._geometry.activeContext();
          if (context) this._geometry.select(context);
        }
        this._pendingScanner = this._scanner.normalize(clone(saved.scanner), saved.schema);
        if (Array.isArray(saved.scan_frames)) {
          const job = envelope?.job;
          const keepFreshDiscovery = saved.scan_frames.length === 0
            && job?.kind === 'thumbnail'
            && job?.state === 'complete'
            && Array.isArray(job?.result?.frames)
            && job.result.frames.length > 0
            && this._frames.read().length > 0;
          if (!keepFreshDiscovery) {
            this._scanner.setFrames(this._scanner.mergeFrames(clone(saved.scan_frames)));
          }
        }
        this._scanner.applyControls(clone(this._pendingScanner));
        this._editor.syncControls();
        this._editor.layout();
        this._editor.drawGuides();
        this._frames.render();
      } finally {
        this._pendingScanner = null;
      }
      this._publish(envelope.job || null);
      const changed = before !== JSON.stringify(this._savedEdits.state);
      // The render is not awaited. The page ignores saves while it applies
      // shared state, and a render takes seconds. Edits made during it were
      // lost (user report, 2026-10-30).
      if (this._editor.available() && changed) {
        Promise.resolve(this._editor.settle()).catch(() => {});
      }
      return changed;
    }
  }

  root.NkcolorSessionDocument = Object.freeze({SessionDocumentSection});
})(typeof globalThis === 'undefined' ? this : globalThis);
