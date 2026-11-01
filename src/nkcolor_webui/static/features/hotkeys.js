(function (root) {
  'use strict';

  // Each entry is [id, label, default chord, context]. The context tells the
  // feature when the shortcut is allowed to run:
  //   'always'  - any tab
  //   'edit'    - the Edit workspace is open and an image is available
  //   'color'   - the Edit workspace is open and the Color section is open
  const HOTKEY_CATALOG = Object.freeze([
    Object.freeze(['tab-scan', 'Scan tab', 'alt+1', 'always']),
    Object.freeze(['tab-precalibration', 'Pre-calibration tab', 'alt+2', 'always']),
    Object.freeze(['tab-edit', 'Edit tab', 'alt+3', 'always']),
    Object.freeze(['tab-export', 'Export tab', 'alt+4', 'always']),
    Object.freeze(['crop-rotate', 'Crop and rotate', 'c', 'edit']),
    Object.freeze(['zoom-fit', 'Fit the image', 'f', 'edit']),
    Object.freeze(['zoom-100', 'Zoom to 100%', 'z', 'edit']),
    Object.freeze(['full-detail', 'Full detail and fast preview', 'd', 'edit']),
    Object.freeze(['raw-negative', 'Raw negative view', 'n', 'edit']),
    Object.freeze(['highlight-recovery', 'Recover clipped highlights', 'h', 'edit']),
    Object.freeze(['background-cycle', 'Next image background', 'b', 'edit']),
    Object.freeze(['curve-rgb', 'RGB curve', 'ctrl+backquote', 'color']),
    Object.freeze(['curve-red', 'Red curve', 'ctrl+1', 'color']),
    Object.freeze(['curve-green', 'Green curve', 'ctrl+2', 'color']),
    Object.freeze(['curve-blue', 'Blue curve', 'ctrl+3', 'color']),
  ]);

  const KEY_NAMES = Object.freeze({
    '`': 'backquote',
    ' ': 'space',
  });

  const MODIFIER_KEYS = Object.freeze(['Control', 'Meta', 'Alt', 'Shift']);

  function catalogIds(catalog) {
    return catalog.map(entry => String(entry[0]));
  }

  function normalizedKey(key) {
    if (typeof key !== 'string' || !key) return '';
    if (MODIFIER_KEYS.includes(key)) return '';
    if (Object.prototype.hasOwnProperty.call(KEY_NAMES, key)) return KEY_NAMES[key];
    return key.toLowerCase();
  }

  /** Return the stored text for one keyboard event, or an empty string. */
  function chordFor(event) {
    const key = normalizedKey(event && event.key);
    if (!key) return '';
    const parts = [];
    if (event.ctrlKey) parts.push('ctrl');
    if (event.metaKey) parts.push('meta');
    if (event.altKey) parts.push('alt');
    if (event.shiftKey) parts.push('shift');
    parts.push(key);
    return parts.join('+');
  }

  /** Return the text that the Preferences dialog shows for one chord. */
  function chordLabel(chord) {
    if (!chord) return 'None';
    return String(chord).split('+').map(part => {
      if (part === 'ctrl') return 'Ctrl';
      if (part === 'meta') return 'Cmd';
      if (part === 'alt') return 'Alt';
      if (part === 'shift') return 'Shift';
      if (part === 'backquote') return '`';
      if (part === 'space') return 'Space';
      return part.length === 1 ? part.toUpperCase() : part.charAt(0).toUpperCase() + part.slice(1);
    }).join(' + ');
  }

  /** Return the complete chord map from the defaults and the saved changes. */
  function resolveHotkeys(saved, catalog = HOTKEY_CATALOG) {
    const result = {};
    for (const [id, , chord] of catalog) result[id] = chord;
    if (saved && typeof saved === 'object' && !Array.isArray(saved)) {
      const allowed = new Set(catalogIds(catalog));
      for (const [id, chord] of Object.entries(saved)) {
        if (!allowed.has(id)) continue;
        result[id] = typeof chord === 'string' ? chord : '';
      }
    }
    return result;
  }

  function editableTarget(target) {
    return Boolean(target && typeof target.closest === 'function'
      && target.closest('input,select,textarea,[contenteditable="true"]'));
  }

  class HotkeysFeature {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('HotkeysFeature options must be an object.');
      }
      const target = options.target || root;
      if (!target || typeof target.addEventListener !== 'function') {
        throw new TypeError('HotkeysFeature needs a keyboard event target.');
      }
      this._target = target;
      this._catalog = options.catalog || HOTKEY_CATALOG;
      this._actions = new Map();
      for (const action of options.actions || []) {
        if (!action || typeof action.run !== 'function') {
          throw new TypeError('Each HotkeysFeature action needs a run function.');
        }
        this._actions.set(String(action.id), action);
      }
      const contexts = options.contexts || {};
      this._contexts = {
        edit: typeof contexts.edit === 'function' ? contexts.edit : () => true,
        color: typeof contexts.color === 'function' ? contexts.color : () => true,
      };
      this._chords = resolveHotkeys(null, this._catalog);
      this._disposed = false;
      this._bound = false;
      this._keyDown = event => this.handle(event);
    }

    get chords() {
      return {...this._chords};
    }

    bind() {
      if (this._disposed || this._bound) return false;
      this._bound = true;
      this._target.addEventListener('keydown', this._keyDown);
      return true;
    }

    /** Replace the active chords with the saved Preferences values. */
    apply(preferences) {
      if (this._disposed) return this.chords;
      this._chords = resolveHotkeys(preferences && preferences.hotkeys, this._catalog);
      return this.chords;
    }

    allowed(context) {
      if (context === 'edit') return Boolean(this._contexts.edit());
      if (context === 'color') return Boolean(this._contexts.color());
      return true;
    }

    /** Run the action for one keyboard event. Return the action id or null. */
    handle(event) {
      if (this._disposed || !event || event.defaultPrevented || event.repeat) return null;
      const chord = chordFor(event);
      if (!chord) return null;
      const plain = !event.ctrlKey && !event.metaKey && !event.altKey;
      if (plain && editableTarget(event.target)) return null;
      for (const [id, , , context] of this._catalog) {
        if (this._chords[id] !== chord) continue;
        const action = this._actions.get(id);
        if (!action) return null;
        if (!this.allowed(context)) return null;
        event.preventDefault();
        action.run();
        return id;
      }
      return null;
    }

    dispose() {
      if (this._disposed) return;
      this._disposed = true;
      if (this._bound) this._target.removeEventListener('keydown', this._keyDown);
      this._bound = false;
      this._actions.clear();
    }
  }

  root.NkcolorHotkeysFeature = Object.freeze({
    HOTKEY_CATALOG,
    HotkeysFeature,
    chordFor,
    chordLabel,
    resolveHotkeys,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
