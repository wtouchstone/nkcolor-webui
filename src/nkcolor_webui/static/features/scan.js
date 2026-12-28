(function (root) {
  'use strict';
  const SAMPLE_CHOICES = [1, 2, 4, 8, 16];

  // Wording approved by the user (2026-10-09).
  const CALIBRATE_HELP = 'Calibrate light source, for correcting streaking along film travel direction';
  const CALIBRATE_UNAVAILABLE = 'This scanner does not offer calibration.';
  const CALIBRATING = 'Calibrating scanner';
  // Toggle label from the user (2026-11-04). The two reasons wait for copy approval.
  const FULL_WIDTH_UNAVAILABLE = 'This scanner cannot read past the holder opening.';
  const FULL_WIDTH_SMALL_FORMAT = 'Choose a 120 format, or From holder.';
  const SMALL_FORMATS = Object.freeze(['135', 'half', 'IX240', '16']);
  const MEDIUM_FORMATS = Object.freeze(['645', '66', '67', '68', '69']);
  // The label of the empty format value, as index.html writes it
  const FROM_HOLDER_LABEL = 'From holder';

  const ACTIVE_JOB_STATES = Object.freeze(['queued', 'starting', 'scanning', 'processing', 'cancelling']);

  /**
   * Output indexes for a strip (user direction, 2026-10-30): the first
   * checked frame gets the starting index and each later checked frame the
   * next one, so an unchecked frame skips no number. Unchecked frames get
   * numbers after the last checked frame; the card does not show them, and a
   * single scan of one cannot take a checked frame's name.
   */
  function sequenceScanIndexes(queued, start) {
    const first = Math.max(0, Math.trunc(Number(start) || 0));
    const flags = Array.from(queued, Boolean);
    let next = first;
    const result = flags.map(flag => (flag ? next++ : null));
    return result.map(value => (value === null ? next++ : value));
  }
  const SHARED_CONTROL_IDS = Object.freeze([
    'device',
    'scanFolder',
    'namePrefix',
    'startingIndex',
    'nameDigits',
    'nameSuffix',
    'film',
    'format',
    'dpi',
    'previewDpi',
    'overscan',
    'fullWidth',
    'samples',
    'superfine',
    'irDustRemoval',
    'dustQuality',
    'opticalCaptureIr',
    'scanOpticalDust',
    'whiteBalance',
    'lockAe',
    'meter',
    'nikonMeter',
    'focusMode',
    'focusX',
    'focusY',
    'focusPosition',
    'forceAutofocus',
    'exposureR',
    'exposureG',
    'exposureB',
    'lockPipeline',
    'ejectAfterScan',
  ]);
  const SCAN_PRESET_EXCLUDED = Object.freeze([
    'device', 'scanFolder', 'namePrefix', 'startingIndex', 'nameDigits', 'nameSuffix',
    'ejectAfterScan',
  ]);

  function identity(value) {
    return value;
  }

  function noAction() {}

  function requireApplicationFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`ScanApplicationState needs a ${name} service.`);
    }
    return value;
  }

  function formatEta(value) {
    const seconds = Math.max(0, Math.ceil(Number(value) || 0));
    if (seconds < 60) return `${seconds}s`;
    const minutes = Math.floor(seconds / 60);
    const rest = seconds % 60;
    if (minutes < 60) return `${minutes}m ${rest}s`;
    const hours = Math.floor(minutes / 60);
    return `${hours}h ${minutes % 60}m`;
  }

  function scanEta(item) {
    return item && item.phase === 'scan' && Number.isFinite(item.eta_seconds)
      ? ` · ${formatEta(item.eta_seconds)}`
      : '';
  }

  class ScanApplicationState {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('ScanApplicationState options must be an object.');
      }
      const runtime = options.runtime || {};
      this.runtime = Object.freeze({
        read: requireApplicationFunction(runtime.read, 'runtime.read'),
        write: requireApplicationFunction(runtime.write, 'runtime.write'),
      });
      const elements = options.elements || {};
      if (!elements.connection || !('textContent' in elements.connection)) {
        throw new TypeError('ScanApplicationState needs the connection element.');
      }
      this.connection = elements.connection;
      const services = options.services || {};
      this.services = Object.freeze(Object.fromEntries([
        'publishJob',
        'syncFeatureJob',
        'setDirectScanner',
        'clearFramingStrip',
        'clearEditor',
        'renderFrames',
        'renderActivity',
      ].map(name => [name, requireApplicationFunction(services[name], name)])));
      this._mediaError = '';
    }

    syncJob(job = {}) {
      this.services.publishJob(job);
      return this.services.syncFeatureJob(job);
    }

    applyMediaStatus(detail = {}) {
      const result = detail.result || {};
      if (!result.error && this._mediaError) {
        if (this.connection.textContent === this._mediaError) this.connection.textContent = '';
        this._mediaError = '';
      }
      if (result.media_loaded !== false) return false;
      const current = this.runtime.read() || {};
      const scanFrames = Array.isArray(current.scanFrames) ? current.scanFrames : [];
      const libraryItems = Array.isArray(current.libraryItems) ? current.libraryItems : [];
      const hadTemporary = Boolean(
        scanFrames.length || libraryItems.some(item => item?.preview),
      );
      this.runtime.write({scanFrames: []});
      this.services.clearFramingStrip();
      const editorAvailable = Boolean(result.editor);
      this.runtime.write({
        libraryItems: result.library || libraryItems.filter(item => !item?.preview),
        activeCaptureId: result.active_capture_id || null,
        editorAvailable,
      });
      if (!editorAvailable) this.services.clearEditor();
      if (hadTemporary || detail.previous !== false) this.services.renderFrames(true);
      return true;
    }

    applyMediaError(detail = {}) {
      this._mediaError = detail.message || '';
      this.connection.textContent = this._mediaError;
      return this.connection.textContent;
    }

    applyStatus(status = {}) {
      const current = this.runtime.read() || {};
      const wasConnected = Boolean(current.scannerConnected);
      const directScanner = Boolean(status.direct_scanner);
      this.runtime.write({directScanner});
      this.services.setDirectScanner(directScanner);
      const scannerConnected = (status.devices || []).length > 0;
      const dustDrivers = status.dust_drivers || current.dustDrivers;
      this.runtime.write({scannerConnected, dustDrivers});
      this.services.renderActivity(status.job || {});
      // The frame lists show Scan frames only while a scanner is connected
      let render = wasConnected !== scannerConnected;
      if (
        Array.isArray(status.library)
        && JSON.stringify(status.library) !== JSON.stringify(current.libraryItems)
      ) {
        this.runtime.write({libraryItems: status.library});
        render = true;
      }
      if (render) this.services.renderFrames(true);
      return {directScanner, scannerConnected, dustDrivers};
    }
  }

  class ScanFeature {
    constructor(options = {}) {
      if (!options.controls || typeof options.controls !== 'object') {
        throw new TypeError('ScanFeature needs scanner controls.');
      }
      if (typeof options.request !== 'function') {
        throw new TypeError('ScanFeature needs a request function.');
      }
      const frames = options.frames || {};
      for (const name of ['list', 'requestItem', 'tableItem']) {
        if (typeof frames[name] !== 'function') {
          throw new TypeError(`ScanFeature frames.${name} must be a function.`);
        }
      }
      const serializers = options.serializers || {};
      for (const name of ['settings', 'capabilities', 'empty', 'savePreset']) {
        if (serializers[name] !== undefined && typeof serializers[name] !== 'function') {
          throw new TypeError(`ScanFeature serializer ${name} must be a function.`);
        }
      }
      if (options.notify !== undefined && typeof options.notify !== 'function') {
        throw new TypeError('ScanFeature notify must be a function.');
      }
      this._controls = options.controls;
      this._request = options.request;
      this._frames = frames;
      this._serializers = {
        settings: serializers.settings || identity,
        capabilities: serializers.capabilities || identity,
        empty: serializers.empty || identity,
        savePreset: serializers.savePreset || identity,
      };
      this._notifyCallback = options.notify || noAction;
      this._getCms = typeof options.getCms === 'function' ? options.getCms : () => false;
      this._schedule = options.schedule || ((callback, delay) => root.setTimeout(callback, delay));
      this._cancelSchedule = options.cancelSchedule || (handle => root.clearTimeout(handle));
      this._mediaPollDelay = Number.isFinite(Number(options.mediaPollDelay))
        ? Number(options.mediaPollDelay)
        : 1000;
      this._ScrubNumber = options.ScrubNumber || options.components?.ScrubNumber || null;
      if (this._ScrubNumber !== null && typeof this._ScrubNumber !== 'function') {
        throw new TypeError('ScanFeature ScrubNumber must be a constructor.');
      }
      this._promptName = options.promptName || (message => root.prompt(message));
      this._confirmOverwrite = options.confirmOverwrite || (message => root.confirm(message));
      this._normalizeSettings = options.normalizeSettings || identity;
      this._getScannerAddressDpi = typeof options.getScannerAddressDpi === 'function'
        ? options.getScannerAddressDpi
        : () => 4000;
      this._scheduleState = options.scheduleState || noAction;
      for (const [name, service] of [
        ['promptName', this._promptName],
        ['normalizeSettings', this._normalizeSettings],
        ['scheduleState', this._scheduleState],
        ['confirmOverwrite', this._confirmOverwrite],
      ]) {
        if (typeof service !== 'function') {
          throw new TypeError(`ScanFeature ${name} must be a function.`);
        }
      }
      this._model = '';
      this._framing = '';
      this._exposureRange = [1, 0x3ffffff];
      this._nkscanDustAvailable = true;
      this._directScanner = false;
      this._connected = false;
      this._refreshingDevices = false;
      this._pollTimer = null;
      this._pollPromise = null;
      this._mediaPollTimer = null;
      this._mediaPollPromise = null;
      this._mediaPollPromiseGeneration = -1;
      this._mediaPollGeneration = 0;
      this._mediaPolling = false;
      this._lastMediaLoaded = null;
      this._lastJobLog = [];
      this._bound = false;
      this._disposed = false;
      this._listeners = [];
      this._scrubNumbers = [];
      this._presetValues = [];
      // The formats the loaded holder accepts, once nkscan has reported them
      this._holderFormats = null;
      this._holderFormatKey = '';
      this._nameIndexTouched = false;
      this._nameSuggestionGeneration = 0;
      // The starting index and the frames of the last renumbering.
      this._numberedStart = null;
      this._numberedFrames = new WeakSet();
      this._overwriteExisting = false;
      this._autofocusOffered = true;
      this._fullWidthOffered = false;
      this._monochromeMeter = false;
      this._focusRange = [0, 65535];
    }

    get model() {
      return this._model;
    }

    get exposureRange() {
      return this._exposureRange.slice();
    }

    get connected() {
      return this._connected;
    }

    get directScanner() {
      return this._directScanner;
    }

    get mediaLoaded() {
      return this._lastMediaLoaded;
    }

    setDirectScanner(value) {
      this._directScanner = Boolean(value);
      return this._directScanner;
    }

    setMediaLoaded(value) {
      this._lastMediaLoaded = value === null || value === undefined ? null : Boolean(value);
      return this._lastMediaLoaded;
    }

    _control(name) {
      const control = this._controls[name];
      if (!control) throw new TypeError(`ScanFeature needs the ${name} control.`);
      return control;
    }

    _notify(type, detail) {
      return this._notifyCallback(type, detail, this);
    }

    _listen(element, type, listener) {
      if (!element) return;
      element.addEventListener(type, listener);
      this._listeners.push([element, type, listener]);
    }

    _safe(action, scope) {
      Promise.resolve()
        .then(action)
        .catch(error => this._fail(error, scope));
    }

    _fail(error, scope) {
      const message = error instanceof Error ? error.message : String(error);
      if (this._controls.scannerStatus) this._controls.scannerStatus.textContent = message;
      if (scope === 'discover' && this._controls.scanWorkspaceStatus) {
        this._controls.scanWorkspaceStatus.textContent = message;
      }
      this._notify('error', {scope, error, message});
      return null;
    }

    snapshot() {
      const scanner = {};
      for (const id of SHARED_CONTROL_IDS) {
        const element = this._controls[id];
        if (!element) continue;
        scanner[id] = element.type === 'checkbox' ? element.checked : element.value;
      }
      return scanner;
    }

    _nameSettings() {
      const value = (name, fallback = '') => this._controls[name] ? this._controls[name].value : fallback;
      return {
        scan_folder: String(value('scanFolder')).trim(),
        name_prefix: String(value('namePrefix', 'Scan (')),
        name_digits: Math.max(1, Math.min(9, Math.trunc(Number(value('nameDigits', 3)) || 3))),
        name_suffix: String(value('nameSuffix', ')')),
      };
    }

    _renderNameExample() {
      const settings = this._nameSettings();
      const index = Math.max(0, Math.trunc(Number(this._controls.startingIndex?.value) || 0));
      const example = `${settings.name_prefix}${String(index).padStart(settings.name_digits, '0')}${settings.name_suffix}.tiff`;
      if (this._controls.nameExample) this._controls.nameExample.textContent = `Example: ${example}`;
      return example;
    }

    /** Show the name controls after shared state wrote them. */
    syncNameControls() {
      this.syncFrameNumbers();
      return this;
    }

    // This feature owns the frame output indexes. Every renumbering is this
    // method. It replaces an index typed on one card, as the starting index
    // and the check boxes rule the numbering (user direction, 2026-10-30).
    _renumberFrames() {
      if (!this._controls.startingIndex) return [];
      const start = Math.max(0, Math.trunc(Number(this._controls.startingIndex?.value) || 0));
      const frames = this._frames.list();
      const indexes = sequenceScanIndexes(frames.map(item => item.queued), start);
      let changed = false;
      frames.forEach((item, index) => {
        const next = indexes[index];
        if (item.scanIndex !== next) changed = true;
        item.scanIndex = next;
      });
      this._numberedStart = start;
      this._numberedFrames = new WeakSet(frames);
      this._renderNameExample();
      if (!changed) return frames;
      this._scheduleState();
      this._notify('names-renumbered', {startingIndex: start, frames});
      return frames;
    }

    /** Renumber the strip after a frame is checked or unchecked. */
    renumberFrames() {
      return this._renumberFrames();
    }

    /**
     * Renumber after a change made outside the sidebar: shared state from the
     * server or another page set the starting index, or the frame list holds
     * a frame this page has not numbered (a new strip, a reloaded page whose
     * frames are all checked again, a frame that a scanner job added). With
     * neither change, every frame keeps its index, so an index typed on one
     * card stays until the next renumbering. (User report, 2026-11-10: the
     * sidebar index changed and the frame cards kept the old indexes.)
     */
    syncFrameNumbers() {
      if (!this._controls.startingIndex) return [];
      const start = Math.max(0, Math.trunc(Number(this._controls.startingIndex.value) || 0));
      const frames = this._frames.list();
      if (start !== this._numberedStart || frames.some(item => !this._numberedFrames.has(item))) {
        return this._renumberFrames();
      }
      this._renderNameExample();
      return frames;
    }

    async refreshNameSuggestion() {
      const generation = ++this._nameSuggestionGeneration;
      const result = await this._request('/api/scanner/name-suggestion', this._nameSettings());
      if (generation !== this._nameSuggestionGeneration) return result;
      if (!this._nameIndexTouched && result && Number.isFinite(Number(result.starting_index))) {
        if (this._controls.startingIndex) this._controls.startingIndex.value = String(Math.max(0, Math.trunc(Number(result.starting_index))));
        this._renumberFrames();
      }
      this._renderNameExample();
      return result;
    }

    _overscanRawUnits() {
      if (!this._controls.overscan) return 0;
      const millimetres = Math.max(0, Math.min(2, Number(this._control('overscan').value) || 0));
      const dpi = Number(this._getScannerAddressDpi());
      return Math.round(millimetres * (Number.isFinite(dpi) && dpi > 0 ? dpi : 4000) / 25.4);
    }

    settings(selectedFrames = null) {
      const exposures = ['R', 'G', 'B'].map(name => {
        const value = this._control(`exposure${name}`).value;
        return value === '' ? null : Number(value);
      });
      const allFrames = this._frames.list();
      if (!Array.isArray(allFrames)) throw new TypeError('ScanFeature frames.list must return an array.');
      const selected = selectedFrames === null
        ? allFrames.filter(item => item.queued)
        : selectedFrames;
      if (!Array.isArray(selected)) throw new TypeError('Selected scanner frames must be an array.');
      const currentFormat = this._control('format').value;
      const formatMatchesDiscovery = !this._discoveredFormat || this._discoveredFormat === currentFormat;
      const frameTableItems = formatMatchesDiscovery
        ? allFrames
            .map(item => this._frames.tableItem(item))
            .filter(item => item && item.rect !== undefined && item.rect !== null)
        : [];
      return {
        ui_scanner: this.snapshot(),
        device: this._control('device').value,
        scanner_model: this._model,
        scan_folder: this._control('scanFolder').value.trim(),
        name_prefix: this._controls.namePrefix?.value ?? 'Scan (',
        name_digits: Math.max(1, Math.min(9, Math.trunc(Number(this._controls.nameDigits?.value) || 3))),
        name_suffix: this._controls.nameSuffix?.value ?? ')',
        starting_index: Math.max(0, Math.trunc(Number(this._controls.startingIndex?.value) || 0)),
        overwrite_existing: this._overwriteExisting,
        film: this._control('film').value,
        format: this._control('format').value,
        frame_items: selected.map(item => this._frames.requestItem(item)),
        frame_table_items: frameTableItems,
        dpi: Number(this._control('dpi').value),
        preview_dpi: Number(this._control('previewDpi').value),
        overscan: this._overscanRawUnits(),
        full_width: this.syncFullWidthControl(),
        samples: Number(this._control('samples').value) || 1,
        superfine: this._control('superfine').checked,
        ir_dust_removal: this._control('irDustRemoval').value,
        dust_quality: this._control('dustQuality').value,
        optical_dust_detect: this._control('irDustRemoval').value === 'optical_ml'
          || Boolean(this._controls.scanOpticalDust?.checked),
        optical_capture_ir: this._control('irDustRemoval').value === 'optical_ml'
          && Boolean(this._controls.opticalCaptureIr?.checked),
        white_balance: this._control('whiteBalance').value,
        lock_ae: this._control('lockAe').checked,
        meter: this._control('meter').checked,
        nikon_meter: this._control('nikonMeter').checked,
        focus_mode: this._control('focusMode').value,
        focus: [
          Number(this._control('focusX').value),
          Number(this._control('focusY').value),
        ],
        focus_position: Number(this._control('focusPosition').value),
        force_autofocus: this._control('forceAutofocus').checked,
        exposures: exposures.every(value => Number.isFinite(value) && value >= 1)
          ? exposures
          : null,
        nikon_pipeline: this._control('lockPipeline').checked,
        no_eject: !this._control('ejectAfterScan').checked,
        cms: Boolean(this._getCms()),
      };
    }

    _sliderFromExposure(value) {
      const [low, high] = this._exposureRange;
      return Math.round(
        1000 * (Math.log(Math.max(low, Math.min(high, value))) - Math.log(low))
        / (Math.log(high) - Math.log(low)),
      );
    }

    _exposureFromSlider(position) {
      const [low, high] = this._exposureRange;
      const amount = Number(position) / 1000;
      return Math.round(Math.exp(Math.log(low) + amount * (Math.log(high) - Math.log(low))));
    }

    _syncExposure(name) {
      const input = this._control(`exposure${name}`);
      const slider = this._control(`exposure${name}Slider`);
      if (input.value) slider.value = String(this._sliderFromExposure(Number(input.value)));
    }

    syncExposureControls() {
      for (const name of ['R', 'G', 'B']) this._syncExposure(name);
      return this;
    }

    _bindExposure(name) {
      const input = this._control(`exposure${name}`);
      const slider = this._control(`exposure${name}Slider`);
      this._listen(slider, 'input', () => {
        input.value = String(this._exposureFromSlider(Number(slider.value)));
      });
      this._listen(input, 'input', () => this._syncExposure(name));
      this._listen(input, 'change', () => {
        if (!input.value) return;
        const [low, high] = this._exposureRange;
        const value = Math.round(Math.max(low, Math.min(high, Number(input.value) || low)));
        input.value = String(value);
        slider.value = String(this._sliderFromExposure(value));
      });
      const reset = event => {
        input.value = '';
        slider.value = '500';
        this._scheduleState();
        event.preventDefault();
      };
      this._listen(slider, 'dblclick', reset);
      // A double-click on the slider's label resets it too (2026-10-29).
      for (const label of Array.from(slider.labels || [])) {
        this._listen(label, 'dblclick', event => {
          reset(event);
          root.getSelection?.()?.removeAllRanges();
        });
      }
      if (!this._ScrubNumber) return;
      this._scrubNumbers.push(new this._ScrubNumber(input, {
        get: () => input.value
          ? Number(input.value)
          : this._exposureFromSlider(Number(slider.value)),
        valueAt: (start, dx) => {
          const [low, high] = this._exposureRange;
          return Math.round(Math.max(low, Math.min(high, start * Math.pow(2, dx / 120))));
        },
        set: value => {
          input.value = String(value);
          slider.value = String(this._sliderFromExposure(value));
        },
      }));
    }

    setExposureRange(range) {
      if (!Array.isArray(range) || range.length !== 2) return this.exposureRange;
      this._exposureRange = [Math.max(1, Number(range[0])), Math.max(2, Number(range[1]))];
      for (const name of ['R', 'G', 'B']) {
        const input = this._control(`exposure${name}`);
        const slider = this._control(`exposure${name}Slider`);
        input.min = String(this._exposureRange[0]);
        input.max = String(this._exposureRange[1]);
        const value = input.value
          ? Number(input.value)
          : Math.sqrt(this._exposureRange[0] * this._exposureRange[1]);
        slider.value = String(this._sliderFromExposure(value));
      }
      return this.exposureRange;
    }

    scanPresetSnapshot() {
      const excluded = new Set(SCAN_PRESET_EXCLUDED);
      return Object.fromEntries(
        Object.entries(this.snapshot()).filter(([name]) => !excluded.has(name)),
      );
    }

    async loadPresets(selected = '') {
      const data = await this._request('/api/scan-presets');
      this._presetValues = Array.isArray(data.presets) ? data.presets : [];
      const select = this._control('scanPreset');
      const document = select.ownerDocument;
      const first = document.createElement('option');
      first.value = '';
      first.textContent = 'Saved scan settings';
      const options = [first];
      for (const preset of this._presetValues) {
        const option = document.createElement('option');
        option.value = preset.id;
        option.textContent = preset.name;
        options.push(option);
      }
      select.replaceChildren(...options);
      select.value = selected;
      return data;
    }

    async applyPreset(id = this._control('scanPreset').value) {
      const preset = this._presetValues.find(item => item.id === id);
      if (!preset) return null;
      const excluded = new Set(SCAN_PRESET_EXCLUDED);
      const saved = Object.fromEntries(
        Object.entries(preset.settings || {}).filter(([name]) => !excluded.has(name)),
      );
      const normalized = this._normalizeSettings({...this.snapshot(), ...saved});
      for (const name of SHARED_CONTROL_IDS) {
        if (excluded.has(name) || normalized[name] === undefined) continue;
        const element = this._controls[name];
        if (!element) continue;
        if (element.type === 'checkbox') element.checked = Boolean(normalized[name]);
        else element.value = normalized[name];
      }
      this.syncExposureControls();
      this.syncFocusControls();
      await this.loadCapabilities();
      this._scheduleState();
      this._control('scannerStatus').textContent = `Loaded ${preset.name}.`;
      return preset;
    }

    async savePreset() {
      const name = this._promptName('Name these scan settings');
      if (!name) return null;
      const payload = this._serializers.savePreset({name, settings: this.scanPresetSnapshot()});
      const saved = await this._request('/api/scan-presets', payload);
      await this.loadPresets(saved.id);
      this._control('scannerStatus').textContent = `Saved ${saved.name}.`;
      return saved;
    }

    /**
     * The Nikon negative meter sets each channel's exposure by Nikon's own
     * rule, and nkscan then ignores the white-balance choice. Grey it out so
     * the screen does not offer a setting that changes nothing.
     */
    syncWhiteBalanceControl() {
      const control = this._controls.whiteBalance;
      const meter = this._controls.nikonMeter;
      if (!control || !meter) return;
      const film = this._controls.film ? String(this._controls.film.value) : 'negative';
      // Black and white negatives get Nikon's meter on the LS-50 and LS-5000
      const nikonFilm = film === 'negative' || (film === 'mono' && this._monochromeMeter);
      const metered = meter.checked && !meter.disabled && nikonFilm;
      control.disabled = metered;
      control.title = metered
        ? 'The Nikon negative meter sets each channel\'s exposure, so white balance has no effect. Turn the meter off to choose it.'
        : 'How the scanner sets the red, green, and blue exposures.';
    }

    syncDustControls() {
      this.syncWhiteBalanceControl();
      // Every film type may use infrared dust removal. Dye black and white
      // films (XP2 Super) pass infrared as colour negative does (user
      // direction, 2026-12-05).
      const mode = this._control('irDustRemoval').value;
      this._control('dustSettings').classList.toggle('hidden', mode !== 'during_scan');
      if (this._controls.opticalDustSettings) {
        this._controls.opticalDustSettings.classList.toggle('hidden', mode !== 'optical_ml');
      }
    }

    syncPipelineWarning() {
      const warning = this._controls.lockPipelineWarning;
      const pipeline = this._controls.lockPipeline;
      if (!warning || !pipeline) return;
      warning.classList.toggle('hidden', Boolean(pipeline.checked));
    }

    _clampFocusPosition() {
      const control = this._controls.focusPosition;
      if (!control) return 0;
      const [low, high] = this._focusRange;
      const value = Math.max(low, Math.min(high, Number(control.value) || 0));
      control.value = String(value);
      return value;
    }

    /** Say why a focus mode is unavailable. A silent change is worse. */
    focusModeNotice() {
      const mode = this._control('focusMode').value;
      if (this._autofocusOffered) return '';
      if (mode === 'position') {
        return 'This scanner reports no autofocus. The scan drives the lens to '
          + 'the position below.';
      }
      return 'This scanner reports no autofocus, so this scan cannot run. '
        + 'Choose Lens position, or reconnect the scanner.';
    }

    syncFocusControls() {
      const mode = this._control('focusMode').value;
      const positioned = mode === 'position';
      this._control('focusPointControls').classList.toggle('hidden', mode !== 'point');
      this._control('focusPositionControl').classList.toggle('hidden', !positioned);
      this._control('forceAutofocus').disabled = positioned;
      if (positioned) this._control('forceAutofocus').checked = false;
      const help = this._controls.focusModeHelp;
      if (help) {
        const notice = this.focusModeNotice();
        help.textContent = notice;
        help.classList.toggle('hidden', !notice);
      }
      this.syncDustControls();
    }

    syncOverscanControls(framing = null) {
      if (!this._controls.overscan) return true;
      if (framing !== null && framing !== undefined) this._framing = String(framing);
      const control = this._control('overscan');
      control.min = '0';
      control.max = '2';
      control.step = '0.1';
      const perforation = this._framing.toLowerCase() === 'perforation';
      const film = this._controls.film ? String(this._controls.film.value) : 'negative';
      const unsupportedFilm = film !== 'negative';
      const format = this._controls.format ? String(this._controls.format.value) : '';
      const unsupportedFormat = !MEDIUM_FORMATS.includes(format);
      control.disabled = perforation || unsupportedFilm || unsupportedFormat;
      if (perforation || unsupportedFilm || unsupportedFormat) control.value = '0';
      else {
        const value = Number(control.value);
        if (!Number.isFinite(value) || value < 0) control.value = '0';
        else if (value > 2) control.value = '2';
      }
      return !control.disabled;
    }

    // Scan 120 with film border: the whole sensor width, past the holder
    // opening. Offered where nkscan reports a wider read than the opening
    syncFullWidthControl(caps = null) {
      const control = this._controls.fullWidth;
      if (!control) return false;
      if (caps) this._fullWidthOffered = Number(caps.full_width) > Number(caps.x_boundary);
      const format = this._controls.format ? String(this._controls.format.value) : '';
      const smallFormat = SMALL_FORMATS.includes(format);
      control.disabled = !this._fullWidthOffered || smallFormat;
      const label = control.closest('label') || control;
      label.title = !this._fullWidthOffered ? FULL_WIDTH_UNAVAILABLE : smallFormat ? FULL_WIDTH_SMALL_FORMAT : '';
      return !control.disabled && control.checked;
    }

    /**
     * Offer only the film formats that the loaded holder or adapter accepts,
     * as nkscan reports them. A holder that takes one format (an SA-21, an
     * MA-21, an FH-835) fixes it: the list holds that format alone and
     * replaces the saved choice. Where the framing takes no format and the
     * holder fixes none, the list holds the empty value alone. Without a
     * report the list stays as it is.
     */
    applyHolderFormats(formats) {
      const select = this._controls.format;
      if (!select || select.tagName !== 'SELECT' || !formats || typeof formats !== 'object') return null;
      const fixed = formats.fixed ? String(formats.fixed) : '';
      const choices = Array.isArray(formats.choices)
        ? formats.choices.map(value => String(value)).filter(Boolean)
        : [];
      // A fixed format wins also where the framing takes none (an MA-21
      // holds one 35mm slide in a mount; user report, 2026-12-04)
      let values;
      if (fixed) values = [fixed];
      else if (formats.used === false) values = [''];
      else if (choices.length) values = choices;
      else return null;
      const key = values.join('|');
      const before = String(select.value);
      if (key !== this._holderFormatKey) {
        const document = select.ownerDocument;
        select.replaceChildren(...values.map(value => {
          const option = document.createElement('option');
          option.value = value;
          option.textContent = value || FROM_HOLDER_LABEL;
          return option;
        }));
        this._holderFormatKey = key;
        // A new list selects its first entry: keep the earlier choice where
        // the holder accepts it
        if (values.includes(before)) select.value = before;
      }
      this._holderFormats = Object.freeze(values);
      select.disabled = values.length === 1;
      return this.syncFilmFormat(before);
    }

    /**
     * Put the format on one the holder accepts, after anything wrote it.
     * `before` is the value before a new list replaced the old one.
     */
    syncFilmFormat(before = null) {
      const select = this._controls.format;
      const values = this._holderFormats;
      if (!select || !values) return select ? String(select.value) : null;
      const previous = before === null ? String(select.value) : before;
      if (!values.includes(String(select.value))) select.value = values[0];
      if (String(select.value) !== previous) {
        this.syncFullWidthControl();
        this.syncOverscanControls();
        this._scheduleState();
      }
      return String(select.value);
    }

    populateDevices(devices) {
      const available = Array.isArray(devices) ? devices : [];
      // The server answered with no scanner: poll less often until one appears
      this._noScanners = available.length === 0;
      const select = this._control('device');
      const current = select.value;
      select.replaceChildren();
      if (!available.length) {
        const option = select.ownerDocument.createElement('option');
        option.value = '';
        option.textContent = 'No scanners connected';
        option.disabled = true;
        option.selected = true;
        select.append(option);
        this._connected = false;
        return '';
      }
      for (const item of available) {
        const option = select.ownerDocument.createElement('option');
        option.value = item.location;
        option.textContent = item.name;
        select.append(option);
      }
      select.value = available.some(item => item.location === current)
        ? current
        : available[0].location;
      this._connected = true;
      return select.value;
    }

    applyCapabilities(capabilities) {
      const caps = capabilities || {};
      this._model = String(caps.product || caps.model || '');
      this.syncOverscanControls(caps.framing);
      this.syncFullWidthControl(caps);
      const exactNikon = Boolean(caps.exact_nikon);
      const nikonCms = Boolean(caps.nikon_cms);
      const nikonMeter = Boolean(caps.nikon_negative_meter);
      this._monochromeMeter = Boolean(caps.nikon_monochrome_meter);
      this._notify('cms-availability', nikonCms);

      const pipeline = this._control('lockPipeline');
      pipeline.disabled = !exactNikon;
      pipeline.title = exactNikon
        ? ''
        : `Exact Nikon reconstruction is not verified for ${this._model}.`;
      if (!exactNikon) pipeline.checked = false;
      this.syncPipelineWarning();

      const meter = this._control('nikonMeter');
      meter.disabled = !nikonMeter;
      meter.title = nikonMeter
        ? ''
        : `The Nikon negative meter is not available for ${this._model}.`;
      if (!nikonMeter) meter.checked = false;
      this.syncWhiteBalanceControl();

      this._nkscanDustAvailable = Boolean(caps.nkscan_dust);
      const dustOption = Array.from(this._control('irDustRemoval').options)
        .find(item => item.value === 'during_scan');
      if (dustOption) {
        dustOption.disabled = !this._nkscanDustAvailable;
        dustOption.title = this._nkscanDustAvailable
          ? ''
          : 'No verified nkscan dust profile exists for this scanner.';
      }
      if (!this._nkscanDustAvailable && this._control('irDustRemoval').value === 'during_scan') {
        this._control('irDustRemoval').value = 'after_scan';
      }

      if (caps.holder_formats) this.applyHolderFormats(caps.holder_formats);
      this.setExposureRange(caps.exposure_range);
      const dpiRange = Array.isArray(caps.x_dpi_range) ? caps.x_dpi_range : [1, caps.optical_dpi];
      const minimumDpi = Number(dpiRange[0]);
      const maximumDpi = Number(dpiRange[1]);
      const opticalDpi = Number(caps.optical_dpi);
      const dpi = this._control('dpi');
      const dpiValue = Number(dpi.value);
      dpi.min = String(minimumDpi);
      dpi.max = String(maximumDpi);
      if (!Number.isFinite(dpiValue) || dpiValue < minimumDpi || dpiValue > maximumDpi) {
        dpi.value = String(opticalDpi);
      }

      const previewDpi = this._control('previewDpi');
      const previewValue = Number(previewDpi.value);
      previewDpi.min = String(minimumDpi);
      previewDpi.max = String(opticalDpi);
      if (!Number.isFinite(previewValue) || previewValue < minimumDpi || previewValue > opticalDpi) {
        previewDpi.value = String(Math.max(minimumDpi, Math.min(opticalDpi, 500)));
      }

      // Nikon Scan offers 1, 2, 4, 8 and 16 readings of a line. Offer the
      // ones the unit can read and fall back to one reading for any other value.
      const samples = this._control('samples');
      for (const option of samples.options || []) {
        option.disabled = Number(option.value) > caps.max_samples;
      }
      const sampleValue = Number(samples.value);
      if (!SAMPLE_CHOICES.includes(sampleValue) || sampleValue > caps.max_samples) {
        samples.value = '1';
      }
      this._control('superfine').disabled = !caps.multi_line;
      this._control('ejectButton').disabled = !caps.eject;
      this._syncCalibrate(caps);

      for (const option of this._control('focusMode').options) {
        if (option.value === 'default' || option.value === 'point') {
          option.disabled = !caps.autofocus;
        }
      }
      // Never rewrite the saved focus mode from a capability read. A wrong
      // read once would save Lens position, and every later scan would use a
      // fixed lens with no autofocus command and no message.
      this._autofocusOffered = Boolean(caps.autofocus);
      const focusRange = Array.isArray(caps.focus_range) ? caps.focus_range : [0, 65535];
      this._focusRange = [Number(focusRange[0]) || 0, Number(focusRange[1]) || 65535];
      this._control('focusPosition').min = String(this._focusRange[0]);
      this._control('focusPosition').max = String(this._focusRange[1]);
      this._clampFocusPosition();
      this.syncFocusControls();

      const name = caps.model || caps.product;
      const note = exactNikon ? '' : ' · pixel-only conversion';
      this._control('scannerStatus').textContent = (
        `${name} · ${caps.framing} framing · ${caps.optical_dpi} dpi${note}`
      );
      const state = Object.freeze({
        model: this._model,
        exactNikon,
        nikonCms,
        nikonMeter,
        nkscanDustAvailable: this._nkscanDustAvailable,
        capabilities: caps,
      });
      this._notify('capabilities', state);
      const maxFrames = Number(caps.max_frames);
      const xBoundary = Number(caps.x_boundary);
      const yBoundary = Number(caps.y_boundary);
      const adapterKey = maxFrames === 1 && xBoundary > 0 && yBoundary > 0
        ? `${this._model}:${caps.framing || ''}:${xBoundary}x${yBoundary}`
        : '';
      if (adapterKey && (adapterKey !== this._lastSingleAdapterKey || this._frames.list().length === 0)) {
        this._lastSingleAdapterKey = adapterKey;
        this._notify('single-frame-ready', {
          id: `single-adapter:${adapterKey}`,
          frames: [[0, 0, yBoundary, xBoundary]],
          thumbnail: false,
          default_offsets: [0],
          thumbnail_bounds: null,
          thumbnail_frames: null,
        });
      } else if (!adapterKey) {
        this._lastSingleAdapterKey = '';
      }
      return state;
    }

    async loadCapabilities() {
      const device = this._control('device').value;
      if (!device) return null;
      const payload = this._serializers.capabilities({device});
      const capabilities = await this._request('/api/scanner/capabilities', payload);
      this.applyCapabilities(capabilities);
      return capabilities;
    }

    async refreshDevices() {
      if (this._refreshingDevices) return null;
      this._refreshingDevices = true;
      try {
        const status = await this._request('/api/status');
        this.setDirectScanner(status.direct_scanner);
        this.populateDevices(status.devices || []);
        this._notify('status', status);
        if (this._directScanner && this._control('device').value) {
          await this.loadCapabilities();
        }
        return status;
      } finally {
        this._refreshingDevices = false;
      }
    }

    syncJob(job = {}) {
      if (Array.isArray(job.log)) {
        this._lastJobLog = job.log.map(line => String(line));
        this._control('scanLog').textContent = this._lastJobLog.join('\n');
      }
      this._notify('job', job);
      const active = (job.items || []).find(item => ACTIVE_JOB_STATES.includes(item.state));
      if (active) {
        this._control('scannerStatus').textContent = (
          active.frame === 'strip'
            ? (active.phase || 'Getting thumbnails')
            : `Frame ${active.frame} · ${active.phase || active.state}${scanEta(active)}`
        );
      } else if (job.transient && job.state === 'complete') {
        this._control('scannerStatus').textContent = this._lastJobLog.at(-1)
          || 'Scanner work complete.';
      } else if (job.state === 'failed') {
        this._control('scannerStatus').textContent = job.error || 'Scanner stopped.';
      }
      return job;
    }

    // Show a job another feature started, and poll it until it ends.
    followJob(job = {}) {
      this.syncJob(job);
      this._scheduleJobPoll(0);
      return job;
    }

    _scheduleJobPoll(delay) {
      if (this._disposed) return;
      if (this._pollTimer !== null) this._cancelSchedule(this._pollTimer);
      this._pollTimer = this._schedule(() => {
        this._pollTimer = null;
        return this.pollJob().catch(error => this._fail(error, 'job'));
      }, delay);
    }

    async _pollJobOnce() {
      const job = await this._request('/api/scanner/job');
      this.syncJob(job);
      if (ACTIVE_JOB_STATES.includes(job.state)) {
        this._scheduleJobPoll(800);
        return job;
      }
      if (job.state === 'failed') {
        this._control('scannerStatus').textContent = job.error || 'Scanner stopped.';
      } else {
        this._control('scannerStatus').textContent = (job.log || []).at(-1)
          || 'Scanner work complete.';
      }
      if (job.state === 'complete' && job.kind === 'thumbnail') {
        // A new strip continues the series in the scan folder, even after a
        // hand-entered index (user direction, 2026-10-28).
        this._nameIndexTouched = false;
        this._safe(() => this.refreshNameSuggestion(), 'name-suggestion');
      }
      const status = await this._request('/api/status');
      this._notify('status', status);
      if (
        job.state === 'complete'
        && job.kind === 'scan'
        && this._control('ejectAfterScan').checked
      ) {
        this._notify('clear-frames', {job, status});
      }
      return job;
    }

    pollJob() {
      if (this._disposed) return Promise.resolve(null);
      if (this._pollPromise) {
        // A poll that started before new work began can report the old,
        // finished job and stop polling. Poll once more after it, so the new
        // job is followed (user report, 2026-10-30: banding calibration
        // stayed on "Calibrating…").
        this._pollAgain = true;
        return this._pollPromise;
      }
      this._pollPromise = this._pollJobOnce().finally(() => {
        this._pollPromise = null;
        if (this._pollAgain) {
          this._pollAgain = false;
          this._scheduleJobPoll(0);
        }
      });
      return this._pollPromise;
    }

    _scheduleMediaPoll(generation) {
      if (
        this._disposed
        || !this._mediaPolling
        || generation !== this._mediaPollGeneration
      ) return false;
      if (this._mediaPollTimer !== null) this._cancelSchedule(this._mediaPollTimer);
      let handle = null;
      // A hidden page asks for the film status rarely (2026-11-12 profile)
      // No scanner connected: look for one every 10 s, not every second (2026-11-18)
      const base = this._noScanners === true ? Math.max(this._mediaPollDelay, 10000) : this._mediaPollDelay;
      const delay = root.document && root.document.hidden ? Math.max(base, 5000) : base;
      handle = this._schedule(() => {
        if (this._mediaPollTimer === handle) this._mediaPollTimer = null;
        if (
          this._disposed
          || !this._mediaPolling
          || generation !== this._mediaPollGeneration
        ) return null;
        return this.pollMediaStatus();
      }, delay);
      this._mediaPollTimer = handle;
      return true;
    }

    async _pollMediaStatusOnce(generation) {
      if (!this._directScanner) return null;
      try {
        const previousDevice = this._control('device').value;
        const device = encodeURIComponent(previousDevice);
        const result = await this._request(`/api/scanner/status?device=${device}`);
        if (this._disposed || generation !== this._mediaPollGeneration) return null;
        if (Array.isArray(result.devices)) {
          const selectedDevice = this.populateDevices(result.devices);
          if (selectedDevice && selectedDevice !== previousDevice) {
            await this.loadCapabilities();
            if (this._disposed || generation !== this._mediaPollGeneration) return null;
          }
        }
        if (result.job) this.syncJob(result.job);
        if (result.capabilities) this.applyCapabilities(result.capabilities);
        else if (result.holder_formats) this.applyHolderFormats(result.holder_formats);
        if (result.error) {
          this._notify('media-error', {message: String(result.error)});
        }
        const previous = this._lastMediaLoaded;
        const media = result.media_loaded;
        if (media === false && previous !== false) {
          this._control('scannerStatus').textContent = 'No film is loaded.';
        } else if (media === true && previous === false) {
          this._control('scannerStatus').textContent = 'Film is loaded. Get thumbnails to find frames.';
        }
        if (media !== null && media !== undefined) this._lastMediaLoaded = Boolean(media);
        this._notify('media-status', {
          result,
          previous,
          current: this._lastMediaLoaded,
        });
        return result;
      } catch (error) {
        if (this._disposed || generation !== this._mediaPollGeneration) return null;
        const message = error instanceof Error ? error.message : String(error);
        if (!message.toLowerCase().includes('busy')) {
          this._notify('media-error', {error, message});
        }
        return null;
      }
    }

    pollMediaStatus() {
      if (this._disposed) return Promise.resolve(null);
      const generation = this._mediaPollGeneration;
      if (
        this._mediaPollPromise
        && this._mediaPollPromiseGeneration === generation
      ) return this._mediaPollPromise;
      const operation = this._pollMediaStatusOnce(generation).finally(() => {
        if (this._mediaPollPromise === operation) {
          this._mediaPollPromise = null;
          this._mediaPollPromiseGeneration = -1;
        }
        this._scheduleMediaPoll(generation);
      });
      this._mediaPollPromise = operation;
      this._mediaPollPromiseGeneration = generation;
      return operation;
    }

    startMediaPolling() {
      if (this._disposed || this._mediaPolling) return false;
      this._mediaPolling = true;
      this._mediaPollGeneration += 1;
      this.pollMediaStatus();
      return true;
    }

    stopMediaPolling() {
      const active = this._mediaPolling;
      this._mediaPolling = false;
      this._mediaPollGeneration += 1;
      if (this._mediaPollTimer !== null) {
        this._cancelSchedule(this._mediaPollTimer);
        this._mediaPollTimer = null;
      }
      return active;
    }

    async discover() {
      this._control('scanWorkspaceStatus').textContent = 'Getting thumbnails…';
      this._notify('activity', {
        state: 'scanning',
        items: [{frame: 'strip', state: 'scanning', phase: 'opening scanner', progress: null}],
      });
      const payload = this._serializers.settings(this.settings());
      this._discoveredFormat = this._control('format').value || null;
      const job = await this._request('/api/scanner/discover', payload);
      this.syncJob(job);
      this._scheduleJobPoll(0);
      return job;
    }

    async scan(selectedFrames = null) {
      let settings = this.settings(selectedFrames);
      if (!settings.frame_items.length) throw new Error('Select at least one frame.');
      let payload = this._serializers.settings(settings);
      let job;
      try {
        job = await this._request('/api/scanner/scan', payload);
      } catch (error) {
        const collisions = error?.status === 409 && (error.payload?.filenames || error.payload?.collisions || []);
        if (!collisions.length) throw error;
        const names = collisions.map(item => typeof item === 'string' ? item : item.name || item.filename).filter(Boolean);
        const answer = this._confirmOverwrite(`These files already exist:\n${names.join('\n')}\n\nOverwrite them?`);
        if (!answer) return null;
        this._overwriteExisting = true;
        settings = this.settings(selectedFrames);
        payload = this._serializers.settings(settings);
        try { job = await this._request('/api/scanner/scan', payload); } finally { this._overwriteExisting = false; }
      }
      this._notify('submitted', {
        frames: settings.frame_items.map(item => item.frame),
        job,
      });
      this.syncJob(job);
      this._scheduleJobPoll(0);
      return job;
    }

    cancel() {
      return this._request('/api/scanner/cancel', this._serializers.empty({}));
    }

    // Nikon Scan's Calibrate. Enabled only where the scanner offers it.
    _syncCalibrate(caps) {
      const button = this._controls.calibrateButton;
      if (!button) return;
      const available = Boolean(caps?.calibrate);
      button.disabled = !available;
      button.title = available ? CALIBRATE_HELP : CALIBRATE_UNAVAILABLE;
    }

    async calibrate() {
      const button = this._controls.calibrateButton;
      const status = this._control('scannerStatus');
      if (button) button.disabled = true;
      status.textContent = CALIBRATING;
      try {
        const payload = this._serializers.settings(this.settings());
        const result = await this._request('/api/scanner/calibrate', payload);
        await this._notify('shared-state', result);
        status.textContent = result.message;
        return result;
      } finally {
        if (button) button.disabled = false;
      }
    }

    async eject() {
      const payload = this._serializers.settings(this.settings());
      const result = await this._request('/api/scanner/eject', payload);
      await this._notify('shared-state', result);
      this._control('scannerStatus').textContent = result.message;
      return result;
    }

    bind() {
      if (this._bound || this._disposed) return this;
      this._bound = true;
      this._listen(this._controls.thumbnailButton, 'click', () => {
        this._safe(() => this.discover(), 'discover');
      });
      this._listen(this._controls.scanButton, 'click', () => {
        this._safe(() => this.scan(), 'scan');
      });
      this._listen(this._controls.cancelButton, 'click', () => {
        this._safe(() => this.cancel(), 'cancel');
      });
      this._listen(this._controls.ejectButton, 'click', () => {
        this._safe(() => this.eject(), 'eject');
      });
      if (this._controls.calibrateButton) {
        this._listen(this._controls.calibrateButton, 'click', () => {
          this._safe(() => this.calibrate(), 'calibrate');
        });
      }
      this._listen(this._controls.device, 'pointerdown', () => {
        this._safe(() => this.refreshDevices(), 'devices');
      });
      this._listen(this._controls.device, 'focus', () => {
        this._safe(() => this.refreshDevices(), 'devices');
      });
      this._listen(this._controls.device, 'change', () => {
        this._safe(() => this.loadCapabilities(), 'capabilities');
      });
      this._listen(this._controls.focusMode, 'change', () => this.syncFocusControls());
      for (const id of ['namePrefix', 'nameDigits', 'nameSuffix', 'scanFolder']) {
        this._listen(this._controls[id], 'change', () => {
          this._nameIndexTouched = false;
          this._renderNameExample();
          if (id === 'scanFolder') {
            this._safe(
              () => this._request('/api/scanner/scan-folder', {
                path: this._controls.scanFolder.value.trim(),
              }),
              'scan-folder',
            );
          }
          this._safe(() => this.refreshNameSuggestion(), 'name-suggestion');
          this._scheduleState();
        });
        this._listen(this._controls[id], 'input', () => {
          this._renderNameExample();
          if (id === 'namePrefix' || id === 'nameDigits' || id === 'nameSuffix') this._nameIndexTouched = false;
        });
      }
      this._listen(this._controls.startingIndex, 'input', () => {
        this._nameIndexTouched = true;
        this._renumberFrames();
      });
      this._listen(this._controls.startingIndex, 'change', () => {
        this._nameIndexTouched = true;
        this._renumberFrames();
      });
      this._listen(this._controls.film, 'change', () => {
        this.syncDustControls();
        this.syncOverscanControls();
      });
      if (this._controls.format) {
        this._listen(this._controls.format, 'change', () => {
          this.syncFullWidthControl();
          this.syncOverscanControls();
          this._scheduleState();
        });
      }
      this._listen(this._controls.irDustRemoval, 'change', () => this.syncDustControls());
      if (this._controls.lockPipeline) {
        this._listen(this._controls.lockPipeline, 'change', () => this.syncPipelineWarning());
      }
      if (this._controls.nikonMeter) {
        this._listen(this._controls.nikonMeter, 'change', () => this.syncWhiteBalanceControl());
      }
      for (const name of ['R', 'G', 'B']) this._bindExposure(name);
      this._listen(this._controls.scanPreset, 'change', () => {
        this._safe(() => this.applyPreset(), 'scan-preset');
      });
      this._listen(this._controls.saveScanPreset, 'click', () => {
        this._safe(() => this.savePreset(), 'scan-preset');
      });
      this.syncOverscanControls();
      this.syncFullWidthControl();
      this.syncFocusControls();
      this.syncPipelineWarning();
      if (this._controls.nameExample && this._controls.startingIndex) this._renderNameExample();
      return this;
    }

    dispose() {
      if (this._disposed) return;
      this.stopMediaPolling();
      this._disposed = true;
      if (this._pollTimer !== null) {
        this._cancelSchedule(this._pollTimer);
        this._pollTimer = null;
      }
      for (const [element, type, listener] of this._listeners) {
        element.removeEventListener(type, listener);
      }
      this._listeners = [];
      for (const scrub of this._scrubNumbers) scrub.destroy();
      this._scrubNumbers = [];
      this._bound = false;
    }
  }

  root.NkcolorScanFeature = Object.freeze({
    ACTIVE_JOB_STATES,
    SHARED_CONTROL_IDS,
    SCAN_PRESET_EXCLUDED,
    ScanApplicationState,
    ScanFeature,
    formatEta,
    scanEta,
    sequenceScanIndexes,
  });
})(globalThis);
