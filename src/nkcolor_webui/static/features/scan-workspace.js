(function (root) {
  'use strict';

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`ScanWorkspaceCoordinator needs a ${name} service.`);
    }
    return value;
  }

  function requireElement(value, name, property) {
    if (!value || !(property in value)) {
      throw new TypeError(`ScanWorkspaceCoordinator needs the ${name} element.`);
    }
    return value;
  }

  function requiredGroup(owner, name, methods) {
    if (!owner || typeof owner !== 'object' || Array.isArray(owner)) {
      throw new TypeError(`ScanWorkspaceCoordinator needs a ${name} object.`);
    }
    for (const method of methods) requireFunction(owner[method], `${name}.${method}`);
    return owner;
  }

  class ScanWorkspaceCoordinator {
    constructor(options = {}) {
      if (!options || typeof options !== 'object' || Array.isArray(options)) {
        throw new TypeError('ScanWorkspaceCoordinator options must be an object.');
      }
      this.runtime = requiredGroup(options.runtime, 'runtime', ['read', 'write']);
      this.positioning = requiredGroup(options.positioning, 'positioning', [
        'createDiscoveredFrames',
        'updatePreviewJob',
        'resolveScanJobFrame',
        'applyScanCapture',
        'captureLibraryItem',
        'resolveScannedCapture',
        'clearScanCapture',
      ]);
      this.edits = requiredGroup(options.edits, 'edits', [
        'serializeFrameEdits',
        'replaceAll',
        'keyFor',
      ]);
      this.requests = requiredGroup(options.requests, 'requests', ['deleteCapture']);
      this.services = requiredGroup(options.services, 'services', [
        'now',
        'publishProject',
        'setMediaLoaded',
        'clearFramingStrip',
        'loadFramingStrip',
        'renderFrames',
        'renderActivity',
        'scheduleState',
        'clearEditor',
        'selectReplacement',
        'scheduleMicrotask',
      ]);
      const elements = options.elements || {};
      this.elements = Object.freeze({
        scannerStatus: requireElement(elements.scannerStatus, 'scanner status', 'textContent'),
        scanWorkspaceStatus: requireElement(
          elements.scanWorkspaceStatus,
          'scan workspace status',
          'textContent',
        ),
        renderStatus: elements.renderStatus || null,
      });
      this._appliedDiscoveryId = '';
    }

    get appliedDiscoveryId() {
      return this._appliedDiscoveryId;
    }

    applyDiscovery(result) {
      if (!result || !Array.isArray(result.frames)) return false;
      const resultId = String(result.id || '');
      const existingFrames = (this.runtime.read() || {}).scanFrames;
      if (resultId && resultId === this._appliedDiscoveryId && Array.isArray(existingFrames) && existingFrames.length > 0) {
        return false;
      }
      if (resultId) this._appliedDiscoveryId = resultId;
      const version = this.services.now();
      const frameEdits = this.edits.serializeFrameEdits();
      this.services.clearFramingStrip();
      for (const key of Object.keys(frameEdits)) {
        if (key.startsWith('pending-frame:')) delete frameEdits[key];
      }
      this.edits.replaceAll(frameEdits);
      const scanFrames = this.positioning.createDiscoveredFrames(result, version);
      this.runtime.write({scanFrames});
      this.services.setMediaLoaded(true);
      if (result.thumbnail) this.services.loadFramingStrip(version);
      this.services.renderFrames(true);
      // applyDiscovery can run inside session.observe() while session.applying
      // is true, which causes scheduleState() to return false; defer so
      // discovered frames are always persisted after session.apply() finishes.
      if (this.services.scheduleState() === false) {
        this.services.scheduleMicrotask(() => {
          if (this.services.scheduleState() === false && typeof root.setTimeout === 'function') {
            root.setTimeout(() => this.services.scheduleState(), 0);
          }
        });
      }
      const message = `Found ${scanFrames.length} frame${scanFrames.length === 1 ? '' : 's'}.`;
      this.elements.scannerStatus.textContent = message;
      this.elements.scanWorkspaceStatus.textContent = message;
      return true;
    }

    applyJob(job = {}) {
      // job.project is the folder this job writes to. It does not name the
      // open folder: the server reports that, and only applyOpenFolder in
      // app.js shows it (2026-10-28: a finished scan's folder kept replacing
      // a newly opened one on every scanner status poll).
      if (job.kind === 'thumbnail' && job.state === 'complete') {
        this.applyDiscovery(job.result);
      }
      const current = this.runtime.read() || {};
      const scanFrames = Array.isArray(current.scanFrames) ? current.scanFrames : [];
      const libraryItems = Array.isArray(current.libraryItems) ? current.libraryItems : [];
      const activeStates = new Set(['queued', 'starting', 'scanning', 'processing', 'cancelling']);
      for (const update of job.items || []) {
        if (update.kind === 'preview') {
          const item = scanFrames.find(frame => frame.frame === update.frame);
          if (item) this.positioning.updatePreviewJob(item, update);
          continue;
        }
        if (update.kind === 'thumbnail') continue;
        if (job.transient) continue;
        if (
          !activeStates.has(update.state)
          && !scanFrames.some(frame => frame.frame === update.frame)
        ) continue;
        const item = this.positioning.resolveScanJobFrame(scanFrames, update);
        if (!item) continue;
        item.state = update.state || item.state;
        item.progress = update.progress;
        item.eta_seconds = update.eta_seconds;
        if (!update.capture_id) continue;
        const previewWasOpen = item.preview_capture_id === current.activeCaptureId;
        // The server gave the scan its frame's edit, turned as the frame was
        // when the scan landed (set_frame_orientation in app.py owns it).
        this.positioning.applyScanCapture(item, update);
        if (!libraryItems.some(entry => entry.id === update.capture_id)) {
          libraryItems.push(this.positioning.captureLibraryItem(item, update));
        }
        if (previewWasOpen && !item.activeReplacementStarted) {
          item.activeReplacementStarted = true;
          this.services.scheduleMicrotask(() => {
            const replacement = libraryItems.find(entry => entry.id === update.capture_id);
            if (replacement) this.services.selectReplacement(replacement, false);
          });
        }
      }
      this.services.renderActivity(job);
      this.services.renderFrames();
      return job;
    }

    markSubmitted(frameNumbers = []) {
      const submitted = new Set(frameNumbers);
      const current = this.runtime.read() || {};
      for (const item of current.scanFrames || []) {
        if (submitted.has(item.frame)) item.queued = false;
      }
      this.services.renderFrames(true);
      return submitted.size;
    }

    clearFrames() {
      this._appliedDiscoveryId = '';
      this.runtime.write({scanFrames: []});
      this.services.renderFrames(true);
      return true;
    }

    async deleteScan(item) {
      const current = this.runtime.read() || {};
      const libraryItems = Array.isArray(current.libraryItems) ? current.libraryItems : [];
      const actual = item?.id && !item.preview
        ? item
        : this.positioning.resolveScannedCapture(item, libraryItems);
      if (!actual) return false;
      try {
        const result = await this.requests.deleteCapture(actual);
        const nextLibrary = result.library || [];
        this.runtime.write({libraryItems: nextLibrary});
        this.services.publishProject();
        for (const frame of current.scanFrames || []) {
          this.positioning.clearScanCapture(frame, actual.id);
        }
        if (current.activeCaptureId === actual.id) this.services.clearEditor();
        if (nextLibrary.length && this.elements.renderStatus) {
          this.elements.renderStatus.textContent = `Moved to ${result.recoverable_from}`;
        }
        this.services.renderFrames(true);
        this.services.scheduleState();
        return true;
      } catch (error) {
        if (this.elements.renderStatus) {
          this.elements.renderStatus.textContent = error instanceof Error ? error.message : String(error);
        }
        return false;
      }
    }
  }

  root.NkcolorScanWorkspace = Object.freeze({ScanWorkspaceCoordinator});
})(typeof globalThis === 'undefined' ? this : globalThis);
