(function (root) {
  'use strict';

  const RGB_CHANNELS = Object.freeze(['red', 'green', 'blue']);
  const DOCUMENT_KEYS = Object.freeze([
    'curves',
    // The same curves in density above film base, when known (2026-11-18)
    'density_curves',
    'matrix',
    'shadow_rolloff',
    'light',
    'analysis_rect',
    'output',
    'grading_set',
    'enhancement',
    'infrared_dust',
    'optical_dust_detect',
    'optical_dust_model',
    'dust_strokes',
    'inversion_balance',
    'banding_correction',
    'fringe_correction',
    'ls5000_black',
    'geometry',
  ]);
  // The fields that belong to one frame. The other document fields
  // (density curves, matrix, shadow colour roll-off, light) are shared by the roll.
  const FRAME_KEYS = Object.freeze([
    'analysis_rect', 'output', 'grading_set', 'enhancement', 'infrared_dust', 'optical_dust_detect', 'optical_dust_model', 'dust_strokes',
    'inversion_balance', 'banding_correction', 'fringe_correction', 'ls5000_black', 'geometry',
  ]);

  function clone(value) {
    if (value === undefined) return undefined;
    return JSON.parse(JSON.stringify(value));
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`SavedEditState needs ${name}.`);
    }
    return value;
  }

  function mergeDefaults(defaults, saved) {
    if (Array.isArray(defaults)) {
      return Array.isArray(saved) ? clone(saved) : clone(defaults);
    }
    if (defaults && typeof defaults === 'object') {
      const result = {};
      for (const [key, value] of Object.entries(defaults)) {
        result[key] = mergeDefaults(
          value,
          saved && typeof saved === 'object' ? saved[key] : undefined,
        );
      }
      if (saved && typeof saved === 'object') {
        for (const [key, value] of Object.entries(saved)) {
          if (!(key in result)) result[key] = clone(value);
        }
      }
      return result;
    }
    return saved === undefined || saved === null ? defaults : saved;
  }

  function migrateHueCurve(edit) {
    const hue = edit?.output?.lch?.hue;
    if (!Array.isArray(hue)) return edit;
    if (
      hue.length === 2
      && hue[0]?.[0] === 0
      && hue[0]?.[1] === 0
      && hue[1]?.[0] === 1
      && hue[1]?.[1] === 1
    ) edit.output.lch.hue = [];
    else edit.output.lch.hue = globalThis.NkcolorHueCurve.normalizeHueCurve(hue);
    return edit;
  }

  class SavedEditState {
    constructor(options = {}) {
      if (!options.state || typeof options.state !== 'object' || Array.isArray(options.state)) {
        throw new TypeError('SavedEditState needs a state object.');
      }
      this.state = options.state;
      this._defaults = requireFunction(options.defaults, 'a defaults function');
      this._mergeDefaults = options.mergeDefaults || mergeDefaults;
      this._migrate = options.migrate || migrateHueCurve;
      this._cleanGeometry = requireFunction(options.cleanGeometry, 'a geometry cleaner');
      this._debugCrop = options.debugCrop || (() => false);
      for (const [name, service] of [
        ['mergeDefaults', this._mergeDefaults],
        ['migrate', this._migrate],
        ['debugCrop', this._debugCrop],
      ]) requireFunction(service, name);
      this._frameEdits = {};
      this._activeKey = null;
      this._selection = new Set();
      this._batchEnabled = false;
      this.replaceAll(options.frameEdits);
    }

    get activeKey() {
      return this._activeKey;
    }

    get batchEnabled() {
      return this._batchEnabled;
    }

    get selection() {
      return new Set(this._selection);
    }

    keyFor(item) {
      if (item?.id) return `capture:${item.id}`;
      if (Number.isInteger(item?.frame)) return `pending-frame:${item.frame}`;
      return null;
    }

    setActive(value) {
      const key = value && typeof value === 'object' ? this.keyFor(value) : value;
      if (key !== null && key !== undefined && typeof key !== 'string') {
        throw new TypeError('SavedEditState active key must be a string or null.');
      }
      this._activeKey = key || null;
      return this._activeKey;
    }

    setSelection(keys, batchEnabled = this._batchEnabled) {
      if (!keys || typeof keys[Symbol.iterator] !== 'function') {
        throw new TypeError('SavedEditState selection must be iterable.');
      }
      this._selection = new Set(keys);
      this._batchEnabled = Boolean(batchEnabled);
      return this.selection;
    }

    /**
     * The geometry a save writes for `key`.
     *
     * Geometry has one writer: `commitGeometries`, the crop and rotation path.
     * The live `state.geometry` is only a working copy, and a shared-state
     * answer that started before a crop commit can put an older crop back into
     * it. Every other save (color, tone, pre-calibration, the shared-state
     * snapshot) therefore keeps the stored geometry. Only a frame with no
     * stored geometry yet takes the working copy, which is how it starts.
     */
    _ownedGeometry(key) {
      const live = {...this.state.geometry};
      delete live.debug_crop;
      const stored = key ? this._frameEdits[key]?.geometry : undefined;
      if (!stored) return clone(live);
      const geometry = clone(stored);
      if (geometry.quarter_turns === undefined && key === this._activeKey
        && live.quarter_turns !== undefined) {
        geometry.quarter_turns = live.quarter_turns;
      }
      return geometry;
    }

    snapshot() {
      const geometry = this._ownedGeometry(this._activeKey);
      return clone({
        curves: this.state.curves,
        ...(this.state.density_curves ? {density_curves: this.state.density_curves} : {}),
        matrix: this.state.matrix,
        shadow_rolloff: this.state.shadow_rolloff === true,
        analysis_rect: this.state.analysis_rect,
        output: this.state.output,
        grading_set: this.state.grading_set,
        cms: this.state.cms,
        highlight_recovery: this.state.highlight_recovery,
        ...(Number.isFinite(Number(this.state.highlight_recovery_knee)) && Math.abs(Number(this.state.highlight_recovery_knee) - 0.90) > 1e-6
          ? {highlight_recovery_knee: Math.max(0.50, Math.min(0.95, Number(this.state.highlight_recovery_knee)))}
          : {}),
        enhancement: this.state.enhancement,
        infrared_dust: this.state.infrared_dust,
        ...(this.state.optical_dust_detect === true ? {optical_dust_detect: true} : {}),
        ...(this.state.optical_dust_model && this.state.optical_dust_model !== 'ml'
          ? {optical_dust_model: this.state.optical_dust_model} : {}),
        ...(Array.isArray(this.state.dust_strokes) && this.state.dust_strokes.length
          ? {dust_strokes: this.state.dust_strokes} : {}),
        inversion_balance: this.state.inversion_balance,
        banding_correction: this.state.banding_correction,
        fringe_correction: this.state.fringe_correction,
        ls5000_black: this.state.ls5000_black,
        geometry,
      });
    }

    frameSnapshot() {
      const result = this.snapshot();
      delete result.curves;
      delete result.density_curves;
      delete result.matrix;
      delete result.shadow_rolloff;
      return result;
    }

    saveCurrent() {
      if (!this._activeKey) return false;
      this._frameEdits[this._activeKey] = this.frameSnapshot();
      return true;
    }

    restore(saved, cmsDefault, quarterTurns = 0) {
      const source = this.complete(saved);
      for (const key of FRAME_KEYS) this.state[key] = clone(source[key]);
      if (saved?.geometry?.quarter_turns === undefined) {
        this.state.geometry.quarter_turns = quarterTurns;
      }
      this.state.geometry.debug_crop = Boolean(this._debugCrop());
      this.state.cms = saved && saved.cms !== undefined ? Boolean(saved.cms) : Boolean(cmsDefault);
      this.state.highlight_recovery = Boolean(source.highlight_recovery);
      const restoredKnee = Number(saved?.highlight_recovery_knee);
      this.state.highlight_recovery_knee = Number.isFinite(restoredKnee) ? Math.max(0.50, Math.min(0.95, restoredKnee)) : 0.90;
      return this.state;
    }

    /**
     * Make `value` the open frame.
     *
     * The live state holds one frame's edits. When the open frame changes,
     * the old frame keeps its live edits and the new frame's saved edits
     * come into the live state. Setting the key alone would let the next
     * save write one frame's edits over another's. (User report,
     * 2026-10-30: edits reset when the user changed images.)
     */
    activate(value, cmsDefault, quarterTurns = 0) {
      const key = value && typeof value === 'object' ? this.keyFor(value) : (value || null);
      if (key === this._activeKey) return false;
      this.saveCurrent();
      this.setActive(key);
      if (this._activeKey) this.restore(this.read(this._activeKey), cmsDefault, quarterTurns);
      return true;
    }

    /**
     * Take a shared document into the live state.
     *
     * The document's frame fields are a copy of the frame that its writer
     * had open, and a restarted server keeps none of them. With a frame
     * open, the frame fields therefore come from that frame's own saved
     * edit. Without one, the live frame fields stay as they are.
     */
    restoreDocument(saved) {
      const beforeDensity = JSON.stringify([this.state.curves, this.state.density_curves]);
      const live = clone({
        ...Object.fromEntries(FRAME_KEYS.map(key => [key, this.state[key]])),
        cms: this.state.cms,
        highlight_recovery: this.state.highlight_recovery,
        highlight_recovery_knee: this.state.highlight_recovery_knee ?? 0.90,
      });
      const source = this.complete(saved);
      for (const key of DOCUMENT_KEYS) this.state[key] = clone(source[key]);
      // A folder without saved analyzed density curves must clear any previous
      // roll's density_curves so manual edits do not bleed across folders.
      if (!saved || typeof saved !== 'object' || !('density_curves' in saved) || !saved.density_curves) {
        this.state.density_curves = null;
      }
      // Always true or false: a page with it unset and a page with false
      // never matched the saved state, so one of them saved again on every
      // change (Windows trace, 2026-11-18: 577 identical saves in a minute)
      this.state.shadow_rolloff = source.shadow_rolloff === true;
      this.state.cms = Boolean(source.cms);
      this.state.highlight_recovery = Boolean(source.highlight_recovery);
      const docKnee = Number(saved?.highlight_recovery_knee);
      this.state.highlight_recovery_knee = Number.isFinite(docKnee) ? Math.max(0.50, Math.min(0.95, docKnee)) : 0.90;
      if (this._activeKey) {
        const own = this._frameEdits[this._activeKey];
        const frame = own ? this.complete(own) : live;
        for (const key of FRAME_KEYS) this.state[key] = clone(frame[key]);
        if (own && own.geometry?.quarter_turns === undefined && live.geometry?.quarter_turns !== undefined) {
          this.state.geometry.quarter_turns = live.geometry.quarter_turns;
        }
        this.state.cms = Boolean(own && own.cms !== undefined ? own.cms : live.cms);
        this.state.highlight_recovery = Boolean(frame.highlight_recovery);
        const frameKnee = Number(own ? own.highlight_recovery_knee : live.highlight_recovery_knee);
        this.state.highlight_recovery_knee = Number.isFinite(frameKnee) ? Math.max(0.50, Math.min(0.95, frameKnee)) : 0.90;
      }
      this.state.geometry.debug_crop = Boolean(this._debugCrop());
      return beforeDensity !== JSON.stringify([this.state.curves, this.state.density_curves]);
    }

    commitBatch() {
      if (!this._activeKey) return false;
      const snapshot = this.frameSnapshot();
      this._frameEdits[this._activeKey] = clone(snapshot);
      if (this._batchEnabled) {
        // A batch edit copies color and tone. Each frame keeps its own crop.
        for (const key of this._selection) {
          this._frameEdits[key] = {...clone(snapshot), geometry: this._ownedGeometry(key)};
        }
      }
      return true;
    }

    read(key) {
      return clone(this._frameEdits[key]);
    }

    write(key, value) {
      if (!key) throw new TypeError('SavedEditState write needs a key.');
      this._frameEdits[key] = clone(value);
      return this.read(key);
    }

    replaceAll(saved = {}) {
      if (!saved || typeof saved !== 'object' || Array.isArray(saved)) {
        throw new TypeError('SavedEditState frame edits must be an object.');
      }
      this._frameEdits = clone(saved);
      return this.serializeFrameEdits();
    }

    complete(saved) {
      return clone(this._migrate(this._mergeDefaults(this._defaults(), saved)));
    }

    geometry(key) {
      return clone(this.complete(this._frameEdits[key]).geometry);
    }

    commitGeometries(changes) {
      if (!Array.isArray(changes)) {
        throw new TypeError('SavedEditState geometry changes must be an array.');
      }
      const changedKeys = [];
      for (const change of changes) {
        const key = change?.key;
        if (!key) throw new TypeError('SavedEditState geometry change needs a key.');
        const edit = this.complete(this._frameEdits[key]);
        edit.geometry = clone(this._cleanGeometry(clone(change.geometry)));
        delete edit.curves;
        delete edit.density_curves;
        delete edit.matrix;
        delete edit.shadow_rolloff;
        if (JSON.stringify(this._frameEdits[key]?.geometry) !== JSON.stringify(edit.geometry)) {
          changedKeys.push(key);
        }
        this._frameEdits[key] = clone(edit);
        // The working copy follows the stored geometry it was committed as.
        if (key === this._activeKey) {
          this.state.geometry = {...clone(edit.geometry), debug_crop: Boolean(this._debugCrop())};
        }
      }
      return changedKeys;
    }

    serializeFrameEdits() {
      return clone(this._frameEdits);
    }
  }

  root.NkcolorSavedEditState = Object.freeze({
    SavedEditState,
    mergeDefaults,
    migrateHueCurve,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
