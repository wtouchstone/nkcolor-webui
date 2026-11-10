(function (root) {
  'use strict';

  const noAction = () => {};

  function requireObject(value, name) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError(`ApplicationStartupController needs ${name}.`);
    }
    return value;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`ApplicationStartupController needs ${name}.`);
    }
    return value;
  }

  function requireMethod(owner, method, name) {
    requireObject(owner, name);
    requireFunction(owner[method], `${name}.${method}`);
    return owner;
  }

  // The frame's scanner orientation, as the Edit selection reads it.
  function frameTurns(item) {
    const number = Number(item?.frame_rotation);
    return Number.isFinite(number) ? ((Math.round(number) % 4) + 4) % 4 : 0;
  }

  function errorMessage(error) {
    return error instanceof Error ? error.message : String(error);
  }

  class ApplicationStartupController {
    constructor(options = {}) {
      requireObject(options, 'options');
      const elements = requireObject(options.elements, 'elements');
      for (const name of ['cms', 'connection', 'scanFolder', 'exportFolder', 'scannerStatus']) {
        requireObject(elements[name], `elements.${name}`);
      }

      const features = requireObject(options.features, 'features');
      const methodGroups = {
        session: ['hydrate', 'startPolling', 'stopPolling'],
        scan: [
          'setDirectScanner', 'populateDevices', 'syncJob', 'loadCapabilities',
          'loadPresets', 'startMediaPolling', 'stopMediaPolling',
        ],
        export: ['setFormats'],
        color: ['setCmsAvailability', 'syncExactStatus', 'sync'],
        edit: ['update'],
        geometry: ['select'],
        preferences: ['apply'],
        precalibration: ['drawDensity', 'loadPresets', 'loadHistogram'],
        frames: ['render'],
        shell: ['refreshDebugLog'],
      };
      this.features = {};
      for (const [name, methods] of Object.entries(methodGroups)) {
        const feature = requireObject(features[name], `${name} feature`);
        for (const method of methods) requireMethod(feature, method, `${name} feature`);
        this.features[name] = feature;
      }
      this.features = Object.freeze(this.features);

      const state = requireObject(options.state, 'state services');
      this.state = Object.freeze({
        workspace: requireMethod(state.workspace, 'setScannerJob', 'state.workspace'),
        savedEdits: requireMethod(state.savedEdits, 'activate', 'state.savedEdits'),
        readEditState: requireFunction(state.readEditState, 'state.readEditState'),
        readCropGeometry: requireFunction(state.readCropGeometry, 'state.readCropGeometry'),
        readExportFormats: requireFunction(state.readExportFormats, 'state.readExportFormats'),
        readPreferences: requireFunction(state.readPreferences, 'state.readPreferences'),
        readDustDrivers: requireFunction(state.readDustDrivers, 'state.readDustDrivers'),
        readLibrary: requireFunction(state.readLibrary, 'state.readLibrary'),
        write: requireFunction(state.write, 'state.write'),
        applyOpenFolder: requireFunction(state.applyOpenFolder, 'state.applyOpenFolder'),
      });

      const services = requireObject(options.services, 'services');
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'services.requestStatus'),
        sourceQuarterTurns: requireFunction(
          services.sourceQuarterTurns,
          'services.sourceQuarterTurns',
        ),
        scheduleSharedState: requireFunction(
          services.scheduleSharedState,
          'services.scheduleSharedState',
        ),
        publish: requireFunction(services.publish, 'services.publish'),
        clearEditor: requireFunction(services.clearEditor, 'services.clearEditor'),
        settle: requireFunction(services.settle, 'services.settle'),
        reportStart: requireFunction(services.reportStart, 'services.reportStart'),
        recordPerformance: requireFunction(
          services.recordPerformance,
          'services.recordPerformance',
        ),
        now: services.now === undefined
          ? (() => root.performance.now())
          : requireFunction(services.now, 'services.now'),
      });

      const client = requireObject(options.client || {}, 'client');
      this.client = Object.freeze({
        build: String(client.build || ''),
        user_agent: String(client.userAgent || ''),
        location: String(client.location || ''),
      });
      this.elements = elements;
      this.sharedControls = Array.from(options.sharedControls || []);
      for (const control of this.sharedControls) {
        if (!control || typeof control.addEventListener !== 'function'
            || typeof control.removeEventListener !== 'function') {
          throw new TypeError('ApplicationStartupController shared controls must be event targets.');
        }
      }
      this._sharedStateListener = () => this.services.scheduleSharedState();
      this._listenersBound = false;
      this._startPromise = null;
      this._status = null;
      this._generation = 0;
      this.started = false;
      this.disposed = false;
    }

    get status() {
      return this._status;
    }

    _bindSharedControls() {
      if (this._listenersBound) return;
      this._listenersBound = true;
      for (const control of this.sharedControls) {
        control.addEventListener('input', this._sharedStateListener);
        control.addEventListener('change', this._sharedStateListener);
      }
    }

    _current(generation) {
      return !this.disposed && generation === this._generation;
    }

    _startCapabilities(generation) {
      let operation;
      try {
        operation = this.features.scan.loadCapabilities();
      } catch (error) {
        if (this._current(generation)) this.elements.scannerStatus.textContent = errorMessage(error);
        return;
      }
      Promise.resolve(operation).catch(error => {
        if (this._current(generation)) this.elements.scannerStatus.textContent = errorMessage(error);
      });
    }

    async applyStatus(status, options = {}) {
      if (this.disposed) return null;
      requireObject(status, 'status');
      const generation = this._generation;
      // options.library is the page's library when the status was requested.
      // When the page has a newer library, the status answer is older than
      // the page. It must not replace the library or the open image
      // (2026-10-28: a late status answer cut a new preview from its frame).
      // options.selectionVersion is the page's image selection when the
      // status was requested. A selection made since then is newer than the
      // status, so the status must not change the open image either. (User
      // report, 2026-10-30: edits landed on an image the user had left.)
      const edit = this.features.edit;
      const current = (options.library === undefined
        || options.library === this.state.readLibrary())
        && (options.selectionVersion === undefined
          || (options.selectionVersion === edit.selectionVersion && !edit.selectionActive));
      const libraryItems = status.library || [];
      const devices = status.devices || [];
      if (!Array.isArray(libraryItems)) throw new TypeError('Application status library must be an array.');
      if (!Array.isArray(devices)) throw new TypeError('Application status devices must be an array.');
      const editorAvailable = Boolean(status.editor);
      const activeCaptureId = status.active_capture_id ?? null;
      const activeItem = libraryItems.find(item => item.id === activeCaptureId);
      const exactNikonAvailable = Boolean(status.nikon_available);

      if (!current) this.state.write({exactNikonAvailable});
      if (current) {
        this.state.write({editorAvailable, activeCaptureId, libraryItems, exactNikonAvailable});
        const sourceQuarterTurns = this.services.sourceQuarterTurns(activeItem);
        // A status that names another open frame also swaps the live edits.
        const switched = this.state.savedEdits.activate(
          activeItem, Boolean(status.cms_supported), frameTurns(activeItem),
        );
        this.state.write({sourceQuarterTurns});
        if (this.state.savedEdits.activeKey) {
          const editState = requireObject(this.state.readEditState(), 'edit state');
          this.features.geometry.select({
            key: this.state.savedEdits.activeKey,
            geometry: editState.geometry,
            sourceQuarterTurns,
            cropGeometry: this.state.readCropGeometry(),
          });
        }
        this.features.edit.update({
          available: editorAvailable,
          activeId: activeCaptureId,
          libraryItems,
        }, {render: false});
        if (switched && typeof this.features.edit.syncControls === 'function') {
          this.features.edit.syncControls();
        }
      }

      const directScanner = Boolean(status.direct_scanner);
      const scannerConnected = devices.length > 0;
      this.state.write({directScanner, scannerConnected});
      this.features.scan.setDirectScanner(directScanner);

      const exportFormats = status.export_formats || this.state.readExportFormats();
      this.state.write({exportFormats});
      this.features.export.setFormats(exportFormats);
      this.features.color.setCmsAvailability(Boolean(status.cms_supported));
      if (typeof this.features.color.setLs5000BlackAvailability === 'function') {
        this.features.color.setLs5000BlackAvailability(Boolean(status.ls5000_black_available));
      }
      const currentEditState = requireObject(this.state.readEditState(), 'edit state');
      this.elements.cms.checked = Boolean(currentEditState.cms);
      this.elements.connection.textContent = status.nkscan_version || 'nkscan executable not found';

      this.state.applyOpenFolder(status.project_path || '', status.project_generation);
      if (!this.elements.scanFolder.value && status.project_path) {
        this.elements.scanFolder.value = status.project_path;
      }
      if (!this.elements.exportFolder.value && status.project_path) {
        this.elements.exportFolder.value = `${String(status.project_path).replace(/[\\/]$/, '')}/exports`;
      }
      this.elements.scannerStatus.textContent = directScanner
        ? 'Scanner preview is ready.'
        : 'Install the nkscan Python package under Python 3.13 for live thumbnails.';

      const dustDrivers = status.dust_drivers || this.state.readDustDrivers();
      this.state.write({dustDrivers});
      this.features.scan.populateDevices(devices);
      const job = status.job || {};
      this.state.workspace.setScannerJob(job);
      this.features.scan.syncJob(job);
      this.features.color.syncExactStatus();
      if (directScanner && devices.length) this._startCapabilities(generation);

      await Promise.all([
        this.features.precalibration.loadPresets(),
        this.features.scan.loadPresets(),
      ]);
      if (!this._current(generation)) return null;
      this.services.publish(job);
      if (!current) {
        this.features.frames.render();
      } else if (editorAvailable) {
        await this.features.precalibration.loadHistogram(
          activeCaptureId,
          this.features.edit.selectionVersion,
        );
        if (!this._current(generation)) return null;
        Promise.resolve(this.services.settle()).catch(noAction);
      } else {
        this.services.clearEditor();
        this.features.frames.render();
      }
      this._status = status;
      return status;
    }

    async refreshStatus() {
      if (this.disposed) return null;
      const generation = this._generation;
      const started = this.services.now();
      const library = this.state.readLibrary();
      const selectionVersion = this.features.edit.selectionVersion;
      try {
        const status = await this.services.requestStatus();
        if (!this._current(generation)) return null;
        return await this.applyStatus(status, {library, selectionVersion});
      } catch (error) {
        if (this._current(generation)) this.elements.connection.textContent = errorMessage(error);
        return null;
      } finally {
        this.services.recordPerformance('initial status total', this.services.now() - started);
      }
    }

    start() {
      if (this.disposed) return Promise.resolve(null);
      if (this._startPromise) return this._startPromise;
      this.started = true;
      this._bindSharedControls();
      this.features.preferences.apply(this.state.readPreferences());
      this.features.precalibration.drawDensity();
      this.features.color.sync();
      this.services.reportStart(this.client);
      Promise.resolve(this.features.shell.refreshDebugLog()).catch(noAction);
      const generation = this._generation;
      this._startPromise = (async () => {
        await this.features.session.hydrate();
        if (!this._current(generation)) return null;
        const status = await this.refreshStatus();
        if (!this._current(generation)) return null;
        this.features.session.startPolling();
        this.features.scan.startMediaPolling();
        return status;
      })();
      return this._startPromise;
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      this._generation += 1;
      if (this._listenersBound) {
        for (const control of this.sharedControls) {
          control.removeEventListener('input', this._sharedStateListener);
          control.removeEventListener('change', this._sharedStateListener);
        }
        this._listenersBound = false;
      }
      this.features.session.stopPolling();
      this.features.scan.stopMediaPolling();
    }
  }

  root.NkcolorApplicationStartup = Object.freeze({ApplicationStartupController});
})(typeof globalThis === 'undefined' ? this : globalThis);
