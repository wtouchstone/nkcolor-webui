(function (root) {
  'use strict';

  const glyphs = root.NkcolorGlyphs;

  const hotkeyModule = root.NkcolorHotkeysFeature;
  const HOTKEY_CATALOG = hotkeyModule ? hotkeyModule.HOTKEY_CATALOG : Object.freeze([]);
  const chordLabel = hotkeyModule ? hotkeyModule.chordLabel : (value => String(value || 'None'));
  const chordFor = hotkeyModule ? hotkeyModule.chordFor : (() => '');

  //: How a newly opened image fills the image window.
  const OPEN_ZOOM_VALUES = Object.freeze(['buffer', 'fit']);
  //: The Edit histogram's height: log of the pixel count, or the count.
  const HISTOGRAM_SCALES = Object.freeze(['log', 'linear']);

  const DEFAULTS = Object.freeze({
    editPreviewPixels: 1800,
    openZoom: 'buffer',
    // The histogram is not a module: it is always first in the Edit bar
    // (user direction, 2026-11-04) and stays in view when the bar scrolls.
    // Preferences can show or hide it (user direction, 2026-11-18).
    showHistogram: true,
    histogramScale: 'log',
    hotkeys: Object.freeze({}),
    modules: Object.freeze([
      'crop-rotate',
      'quick-tones',
      'curves',
      'color-balance',
      'lch',
    ]),
    quickActions: Object.freeze(['rotate-ccw', 'rotate-cw', 'auto-black']),
    // Edit settings that every newly scanned image starts with. The two
    // LS-5000 black settings change only LS-8000 scans (2026-11-10).
    defaults: Object.freeze({
      highlightRecovery: false,
      bandingCorrection: true,
      ls5000BlackClip: false,
      ls5000ChannelMix: false,
      lensCorrection: false,
      autocrop: true,
      autocropBuffer: 0,
    }),
    // Pre-calibration is experimental and off by default: the release is
    // "nikonscan but headless" (user direction, 2026-11-09).
    experimental: Object.freeze({precalibration: false}),
  });

  const DEFAULT_MODULES = Object.freeze([
    Object.freeze(['crop-rotate', 'Crop and rotate']),
    Object.freeze(['quick-tones', 'Tone']),
    Object.freeze(['curves', 'Curves']),
    Object.freeze(['color-balance', 'Color balance']),
    Object.freeze(['lch', 'LCH Editor']),
    Object.freeze(['basic-adjustments', 'HSL']),
    Object.freeze(['color-grading', 'Color grading']),
  ]);

  const DEFAULT_QUICK_ACTIONS = Object.freeze([
    Object.freeze(['rotate-ccw', 'Rotate counterclockwise']),
    Object.freeze(['rotate-cw', 'Rotate clockwise']),
    Object.freeze(['auto-black', 'Auto black']),
  ]);

  function clone(value) {
    if (Array.isArray(value)) return value.map(clone);
    if (value && typeof value === 'object') {
      return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, clone(item)]));
    }
    return value;
  }

  function mergeDefaults(defaults, saved) {
    if (Array.isArray(defaults)) {
      return Array.isArray(saved) ? clone(saved) : clone(defaults);
    }
    if (defaults && typeof defaults === 'object') {
      const result = {};
      const source = saved && typeof saved === 'object' ? saved : null;
      for (const [key, value] of Object.entries(defaults)) {
        result[key] = mergeDefaults(value, source ? source[key] : undefined);
      }
      if (source) {
        for (const [key, value] of Object.entries(source)) {
          if (!Object.prototype.hasOwnProperty.call(result, key)) result[key] = clone(value);
        }
      }
      return result;
    }
    return saved === undefined || saved === null ? defaults : saved;
  }

  function catalogIds(catalog) {
    if (!Array.isArray(catalog)) throw new TypeError('Preferences catalog must be an array.');
    return catalog.map(entry => String(entry[0]));
  }

  function uniqueAllowed(values, allowed) {
    if (!Array.isArray(values)) return [];
    return Array.from(new Set(values.map(String).filter(value => allowed.has(value))));
  }

  function normalizedLimit(value, fallback, minimum, maximum) {
    return Math.max(minimum, Math.min(maximum, Number(value) || fallback));
  }

  //: Keep only the chords that change a known shortcut.
  function normalizedHotkeys(value, catalog) {
    const known = new Set(catalog.map(entry => String(entry[0])));
    const defaults = new Map(catalog.map(entry => [String(entry[0]), String(entry[2])]));
    const result = {};
    if (!value || typeof value !== 'object' || Array.isArray(value)) return result;
    for (const [id, chord] of Object.entries(value)) {
      if (!known.has(id)) continue;
      const text = typeof chord === 'string' ? chord : '';
      if (text === defaults.get(id)) continue;
      result[id] = text;
    }
    return result;
  }

  function normalizePreferences(value, options = {}) {
    const defaults = options.defaults || DEFAULTS;
    const modules = options.modules || DEFAULT_MODULES;
    const quickActions = options.quickActions || DEFAULT_QUICK_ACTIONS;
    const merged = mergeDefaults(defaults, value || {});
    merged.editPreviewPixels = normalizedLimit(merged.editPreviewPixels, 1800, 600, 2400);
    merged.openZoom = OPEN_ZOOM_VALUES.includes(merged.openZoom) ? merged.openZoom : 'buffer';
    merged.showHistogram = merged.showHistogram !== false;
    merged.histogramScale = HISTOGRAM_SCALES.includes(merged.histogramScale) ? merged.histogramScale : 'log';
    merged.defaults = {
      highlightRecovery: merged.defaults?.highlightRecovery === true,
      bandingCorrection: merged.defaults?.bandingCorrection !== false,
      ls5000BlackClip: merged.defaults?.ls5000BlackClip === true,
      ls5000ChannelMix: merged.defaults?.ls5000ChannelMix === true,
      lensCorrection: merged.defaults?.lensCorrection === true,
      autocrop: merged.defaults?.autocrop !== false,
      autocropBuffer: normalizedLimit(merged.defaults?.autocropBuffer, 0, 0, 1000),
    };
    merged.experimental = {precalibration: merged.experimental?.precalibration === true};
    merged.hotkeys = normalizedHotkeys(merged.hotkeys, options.hotkeys || HOTKEY_CATALOG);
    delete merged.memoryLimitMb;
    merged.modules = uniqueAllowed(merged.modules, new Set(catalogIds(modules)));
    merged.quickActions = uniqueAllowed(
      merged.quickActions,
      new Set(catalogIds(quickActions)),
    );
    return merged;
  }

  function orderedModuleIds(preferences, modules = DEFAULT_MODULES) {
    const available = catalogIds(modules);
    const allowed = new Set(available);
    const selected = uniqueAllowed(preferences?.modules, allowed);
    return selected.concat(available.filter(id => !selected.includes(id)));
  }

  function preferenceRow(document, id, label, checked, moveable) {
    const row = document.createElement('div');
    row.className = 'preference-row';
    row.dataset.preferenceId = id;
    const toggle = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.checked = checked;
    toggle.append(input, document.createTextNode(label));
    row.append(toggle);
    if (moveable) {
      const actions = document.createElement('span');
      const up = document.createElement('button');
      const down = document.createElement('button');
      up.type = 'button';
      down.type = 'button';
      up.textContent = glyphs.text('moveUp');
      down.textContent = glyphs.text('moveDown');
      up.title = `Move ${label} up`;
      down.title = `Move ${label} down`;
      up.dataset.preferenceMove = 'up';
      down.dataset.preferenceMove = 'down';
      actions.append(up, down);
      row.append(actions);
    }
    return row;
  }

  function resolvedChords(preferences, catalog) {
    const result = {};
    for (const [id, , chord] of catalog) result[id] = chord;
    const saved = preferences && preferences.hotkeys;
    if (saved && typeof saved === 'object') {
      for (const [id, chord] of Object.entries(saved)) {
        if (Object.prototype.hasOwnProperty.call(result, id)) result[id] = String(chord || '');
      }
    }
    return result;
  }

  //: One editable shortcut. The field records the next key the user presses.
  function hotkeyRow(document, id, label, chord) {
    const row = document.createElement('div');
    row.className = 'preference-row hotkey-row';
    row.dataset.hotkeyId = id;
    row.dataset.hotkeyChord = chord || '';
    const name = document.createElement('span');
    name.textContent = label;
    const field = document.createElement('button');
    field.type = 'button';
    field.className = 'hotkey-field';
    field.textContent = chordLabel(chord);
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.className = 'hotkey-clear';
    clear.textContent = 'Clear';
    clear.title = `Remove the ${label} shortcut`;
    const stop = () => {
      field.classList.remove('recording');
      field.textContent = chordLabel(row.dataset.hotkeyChord);
    };
    field.addEventListener('click', () => {
      field.classList.add('recording');
      field.textContent = 'Press a key';
      field.focus();
    });
    field.addEventListener('blur', stop);
    field.addEventListener('keydown', event => {
      if (!field.classList.contains('recording')) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.key === 'Escape') return stop();
      const next = chordFor(event);
      if (!next) return;
      row.dataset.hotkeyChord = next;
      stop();
    });
    clear.addEventListener('click', () => {
      row.dataset.hotkeyChord = '';
      stop();
    });
    const actions = document.createElement('span');
    actions.append(field, clear);
    row.append(name, actions);
    return row;
  }

  function quickActionButton(document, spec, run) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.quickAction = spec.id;
    if (spec.glyph) {
      button.classList.add('icon-button');
      glyphs.render(button, spec.glyph);
    } else button.textContent = spec.label || '';
    button.title = spec.title || spec.label || '';
    button.setAttribute('aria-label', button.title);
    button.addEventListener('click', run);
    return button;
  }

  function orderAtTail(parent, elements) {
    if (!parent || !elements.length) return false;
    const managed = new Set(elements);
    const current = Array.from(parent.children);
    const expected = current.filter(element => !managed.has(element)).concat(elements);
    if (
      current.length === expected.length
      && current.every((element, index) => element === expected[index])
    ) return false;
    for (const element of elements) parent.append(element);
    return true;
  }

  // Preview speed readout: one row per setting, server against this device.
  const PERFORMANCE_ROWS = Object.freeze({
    precal: 'Frame thumbnails',
    precalCms: 'Frame thumbnails, Nikon CMS',
    editor: 'Edit previews',
    editorCms: 'Edit previews, Nikon CMS',
  });

  function milliseconds(value) {
    return typeof value === 'number' && Number.isFinite(value) ? `${Math.round(value)} ms` : '';
  }

  function megabytes(value) {
    return typeof value === 'number' && Number.isFinite(value) ? `${(value / 1048576).toFixed(1)} MB` : '';
  }

  function renderPerformanceReadout(table, rows) {
    if (!table) return;
    const document = table.ownerDocument;
    const cell = (tag, main, detail = '') => {
      const node = document.createElement(tag);
      node.textContent = main;
      if (detail) {
        const small = document.createElement('small');
        small.textContent = detail;
        node.append(document.createElement('br'), small);
      }
      return node;
    };
    const head = document.createElement('tr');
    head.append(cell('th', ''), cell('th', 'Server'), cell('th', 'This device'), cell('th', 'In use'));
    const body = rows.map(row => {
      const line = document.createElement('tr');
      line.dataset.area = row.area;
      if (!row.measured) {
        line.append(cell('th', PERFORMANCE_ROWS[row.area]), cell('td', 'Not measured yet'), cell('td', ''), cell('td', ''));
        return line;
      }
      const server = row.server, device = row.device;
      const serverDetail = [
        server.computeMs !== null ? `${milliseconds(server.computeMs)} compute` : '',
        server.transferMs !== null ? `${milliseconds(server.transferMs)} transfer` : '',
        megabytes(server.bytes),
      ].filter(Boolean).join(', ');
      const deviceDetail = [
        device.computeMs !== null ? `${milliseconds(device.computeMs)} compute` : '',
        device.downloadMs !== null ? `first download ${milliseconds(device.downloadMs)}` : '',
        megabytes(device.downloadBytes),
      ].filter(Boolean).join(', ');
      const inUse = row.inUse === 'client' ? 'This device' : 'Server';
      line.append(
        cell('th', PERFORMANCE_ROWS[row.area]),
        cell('td', milliseconds(server.totalMs), serverDetail),
        cell('td', milliseconds(device.totalMs), deviceDetail),
        cell('td', inUse, row.exact === false ? 'Browser output differs' : ''),
      );
      return line;
    });
    table.replaceChildren(head, ...body);
  }

  class PreferencesFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const required = [
        ['dialog', 'dialog'],
        ['previewPixels', 'preview pixels'],
        ['moduleList', 'module list'],
        ['quickList', 'quick action list'],
        ['saveButton', 'save button'],
      ];
      for (const [key, label] of required) {
        if (!elements[key]) throw new TypeError(`PreferencesFeature needs the ${label} element.`);
      }
      if (options.onSave !== undefined && typeof options.onSave !== 'function') {
        throw new TypeError('PreferencesFeature onSave must be a function.');
      }
      this._elements = elements;
      this._document = elements.dialog.ownerDocument;
      this._defaults = options.defaults || DEFAULTS;
      this._modules = options.modules || DEFAULT_MODULES;
      this._quickActions = options.quickActions || DEFAULT_QUICK_ACTIONS;
      this._hotkeys = options.hotkeys || HOTKEY_CATALOG;
      catalogIds(this._modules);
      catalogIds(this._quickActions);
      this._onSave = options.onSave || (() => {});
      this._isAvailable = options.isAvailable === undefined
        ? () => true
        : (() => {
          if (typeof options.isAvailable !== 'function') {
            throw new TypeError('PreferencesFeature isAvailable must be a function.');
          }
          return options.isAvailable;
        })();
      this._openButtons = Array.from(elements.openButtons || []);
      this._editPanel = elements.editPanel || null;
      this._quickActionsHost = elements.quickActionsHost || null;
      this._histogram = elements.histogram || null;
      this._colorSection = elements.colorSection || null;
      this._moduleRoots = Array.from(elements.moduleRoots || []);
      this._topModuleRoots = Array.from(elements.topModuleRoots || []);
      this._quickActionSpecs = new Map(
        Array.from(options.quickActionSpecs || []).map(spec => [String(spec.id), spec]),
      );
      this._quickButtons = new Map();
      this._preferences = normalizePreferences(null, this._normalizationOptions());
      this._disposed = false;
      this._moduleClick = event => this._moveRow(event);
      this._saveClick = () => this.save();
      this._openClick = () => this.open();
      elements.moduleList.addEventListener('click', this._moduleClick);
      elements.saveButton.addEventListener('click', this._saveClick);
      for (const button of this._openButtons) button.addEventListener('click', this._openClick);
    }

    get preferences() {
      return clone(this._preferences);
    }

    _normalizationOptions() {
      return {
        defaults: this._defaults,
        modules: this._modules,
        quickActions: this._quickActions,
        hotkeys: this._hotkeys,
      };
    }

    _moveRow(event) {
      const button = event.target.closest('[data-preference-move]');
      if (!button || !this._elements.moduleList.contains(button)) return;
      const row = button.closest('[data-preference-id]');
      if (!row) return;
      if (button.dataset.preferenceMove === 'up') {
        const before = row.previousElementSibling;
        if (before) row.parentElement.insertBefore(row, before);
      } else if (button.dataset.preferenceMove === 'down') {
        const after = row.nextElementSibling;
        if (after) row.parentElement.insertBefore(after, row);
      }
    }

    _selected(list) {
      return Array.from(list.children)
        .filter(row => row.querySelector('input')?.checked)
        .map(row => row.dataset.preferenceId);
    }

    render(value = this._preferences) {
      if (this._disposed) throw new Error('Cannot render a disposed PreferencesFeature.');
      this._preferences = normalizePreferences(value, this._normalizationOptions());
      const elements = this._elements;
      elements.previewPixels.value = String(this._preferences.editPreviewPixels);
      if (elements.openZoom) elements.openZoom.value = String(this._preferences.openZoom);
      if (elements.showHistogram) elements.showHistogram.checked = this._preferences.showHistogram;
      if (elements.defaultHighlightRecovery) {
        elements.defaultHighlightRecovery.checked = this._preferences.defaults.highlightRecovery;
      }
      if (elements.defaultBandingCorrection) {
        elements.defaultBandingCorrection.checked = this._preferences.defaults.bandingCorrection;
      }
      if (elements.defaultLs5000BlackClip) {
        elements.defaultLs5000BlackClip.checked = this._preferences.defaults.ls5000BlackClip;
      }
      if (elements.defaultLs5000ChannelMix) {
        elements.defaultLs5000ChannelMix.checked = this._preferences.defaults.ls5000ChannelMix;
      }
      if (elements.defaultLensCorrection) {
        elements.defaultLensCorrection.checked = this._preferences.defaults.lensCorrection;
      }
      if (elements.defaultAutocrop) {
        elements.defaultAutocrop.checked = this._preferences.defaults.autocrop;
      }
      if (elements.defaultAutocropBuffer) {
        elements.defaultAutocropBuffer.value = String(this._preferences.defaults.autocropBuffer);
      }
      if (elements.experimentalPrecalibration) {
        elements.experimentalPrecalibration.checked = this._preferences.experimental.precalibration;
      }
      this._renderHotkeys();

      const labels = new Map(this._modules);
      elements.moduleList.replaceChildren();
      for (const id of orderedModuleIds(this._preferences, this._modules)) {
        elements.moduleList.append(preferenceRow(
          this._document,
          id,
          labels.get(id),
          this._preferences.modules.includes(id),
          true,
        ));
      }

      elements.quickList.replaceChildren();
      for (const [id, label] of this._quickActions) {
        elements.quickList.append(preferenceRow(
          this._document,
          id,
          label,
          this._preferences.quickActions.includes(id),
          false,
        ));
      }
      return this.preferences;
    }

    _renderHotkeys() {
      const list = this._elements.hotkeyList;
      if (!list) return false;
      const active = resolvedChords(this._preferences, this._hotkeys);
      list.replaceChildren();
      for (const [id, label] of this._hotkeys) {
        list.append(hotkeyRow(this._document, id, label, active[id]));
      }
      return true;
    }

    _readHotkeys() {
      const list = this._elements.hotkeyList;
      if (!list) return this._preferences.hotkeys;
      const result = {};
      for (const row of Array.from(list.children)) {
        const id = row.dataset.hotkeyId;
        if (!id) continue;
        result[id] = String(row.dataset.hotkeyChord || '');
      }
      return result;
    }

    _quickActionButton(spec) {
      let entry = this._quickButtons.get(spec.id);
      if (entry) return entry.button;
      const listener = () => {
        spec.run();
        entry.button.blur();
      };
      const button = quickActionButton(this._document, spec, listener);
      entry = {button, listener};
      this._quickButtons.set(spec.id, entry);
      return button;
    }

    apply(value = this._preferences, context = {}) {
      if (this._disposed) throw new Error('Cannot apply a disposed PreferencesFeature.');
      this._preferences = normalizePreferences(value, this._normalizationOptions());
      const selected = new Set(this._preferences.modules);
      const order = orderedModuleIds(this._preferences, this._modules);
      for (const element of this._moduleRoots) {
        element.classList.toggle('module-hidden', !selected.has(element.dataset.controlModule));
      }
      if (this._colorSection) {
        const nested = this._moduleRoots.filter(
          element => element.parentElement === this._colorSection,
        );
        orderAtTail(this._colorSection, nested.sort((first, second) => (
          order.indexOf(first.dataset.controlModule)
          - order.indexOf(second.dataset.controlModule)
        )));
      }
      if (this._editPanel && this._topModuleRoots.length) {
        const nested = this._colorSection
          ? this._moduleRoots.filter(element => element.parentElement === this._colorSection)
          : [];
        const rank = element => (
          element === this._colorSection
            ? Math.min(...nested.map(item => order.indexOf(item.dataset.controlModule)))
            : order.indexOf(element.dataset.controlModule)
        );
        orderAtTail(this._editPanel, this._topModuleRoots
          .slice()
          .sort((first, second) => rank(first) - rank(second)));
      }
      if (this._quickActionsHost) {
        const available = context.available === undefined
          ? Boolean(this._isAvailable())
          : Boolean(context.available);
        const buttons = [];
        for (const id of this._preferences.quickActions) {
          const spec = this._quickActionSpecs.get(id);
          if (!spec || typeof spec.run !== 'function') continue;
          const button = this._quickActionButton(spec);
          button.disabled = !available;
          buttons.push(button);
        }
        this._quickActionsHost.replaceChildren(...buttons);
        this._quickActionsHost.classList.toggle('hidden', buttons.length === 0);
        if (this._editPanel) this._editPanel.prepend(this._quickActionsHost);
      }
      // Always first, above the quick actions and everything else
      if (this._editPanel && this._histogram) this._editPanel.prepend(this._histogram);
      this._histogram?.classList.toggle('hidden', !this._preferences.showHistogram);
      return this.preferences;
    }

    open(value = this._preferences) {
      const rendered = this.render(value);
      this._elements.fileMenu?.classList.add('hidden');
      this._elements.dialog.showModal();
      return rendered;
    }

    save() {
      if (this._disposed) throw new Error('Cannot save a disposed PreferencesFeature.');
      this._preferences = normalizePreferences({
        editPreviewPixels: this._elements.previewPixels.value,
        openZoom: this._elements.openZoom
          ? this._elements.openZoom.value
          : this._preferences.openZoom,
        showHistogram: this._elements.showHistogram
          ? this._elements.showHistogram.checked
          : this._preferences.showHistogram,
        // Set by the button on the histogram, not in this dialog
        histogramScale: this._preferences.histogramScale,
        defaults: {
          highlightRecovery: this._elements.defaultHighlightRecovery
            ? this._elements.defaultHighlightRecovery.checked
            : this._preferences.defaults.highlightRecovery,
          bandingCorrection: this._elements.defaultBandingCorrection
            ? this._elements.defaultBandingCorrection.checked
            : this._preferences.defaults.bandingCorrection,
          ls5000BlackClip: this._elements.defaultLs5000BlackClip
            ? this._elements.defaultLs5000BlackClip.checked
            : this._preferences.defaults.ls5000BlackClip,
          ls5000ChannelMix: this._elements.defaultLs5000ChannelMix
            ? this._elements.defaultLs5000ChannelMix.checked
            : this._preferences.defaults.ls5000ChannelMix,
          lensCorrection: this._elements.defaultLensCorrection
            ? this._elements.defaultLensCorrection.checked
            : this._preferences.defaults.lensCorrection,
          autocrop: this._elements.defaultAutocrop
            ? this._elements.defaultAutocrop.checked
            : this._preferences.defaults.autocrop,
          autocropBuffer: this._elements.defaultAutocropBuffer
            ? this._elements.defaultAutocropBuffer.value
            : this._preferences.defaults.autocropBuffer,
        },
        experimental: {
          precalibration: this._elements.experimentalPrecalibration
            ? this._elements.experimentalPrecalibration.checked
            : this._preferences.experimental.precalibration,
        },
        hotkeys: this._readHotkeys(),
        modules: this._selected(this._elements.moduleList),
        quickActions: this._selected(this._elements.quickList),
      }, this._normalizationOptions());
      const saved = this.preferences;
      this.apply(saved);
      this._onSave(saved);
      this._elements.dialog.close();
      return this.preferences;
    }

    dispose() {
      if (this._disposed) return;
      this._disposed = true;
      this._elements.moduleList.removeEventListener('click', this._moduleClick);
      this._elements.saveButton.removeEventListener('click', this._saveClick);
      for (const button of this._openButtons) button.removeEventListener('click', this._openClick);
      for (const {button, listener} of this._quickButtons.values()) {
        button.removeEventListener('click', listener);
      }
      this._quickButtons.clear();
    }
  }

  root.NkcolorPreferencesFeature = Object.freeze({
    DEFAULTS,
    DEFAULT_MODULES,
    DEFAULT_QUICK_ACTIONS,
    OPEN_ZOOM_VALUES,
    HISTOGRAM_SCALES,
    PreferencesFeature,
    normalizePreferences,
    renderPerformanceReadout,
    orderedModuleIds,
  });
})(globalThis);
