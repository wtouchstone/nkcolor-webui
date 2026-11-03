(function (root) {
  'use strict';

  // Wording approved by the user (2026-10-27).
  const CONFIRM_CALIBRATION = 'Calibrate banding scans the first selected frame two times at the scan resolution: '
    + 'one time in normal mode and one time in Super Fine mode. Super Fine is slow, so this can take several minutes. '
    + 'Keep the film in the scanner until it is done.';
  const NOT_CALIBRATED = 'Calibrate banding first.';
  const BUSY_LABEL = 'Calibrating…';
  const LABEL = 'Calibrate banding';
  const JOB_KIND = 'banding-calibration';
  // Wording pending the user's approval (2026-10-30).
  const CONFIRM_DIAGNOSTICS = 'Banding diagnostics scans the first selected frame two times, like Calibrate banding. '
    + 'It saves both scans and the measurements in a new folder in the open folder. '
    + 'It does not change the calibration. This can take several minutes.';
  const DIAGNOSTICS_LABEL = 'Banding diagnostics';
  const DIAGNOSTICS_BUSY_LABEL = 'Capturing…';
  const DIAGNOSTICS_JOB_KIND = 'banding-diagnostics';
  const JOB_KINDS = Object.freeze([JOB_KIND, DIAGNOSTICS_JOB_KIND]);
  const ACTIVE = Object.freeze(['queued', 'starting', 'scanning', 'processing', 'cancelling']);

  const noAction = () => {};

  function requireElement(value, name) {
    if (!value || typeof value.addEventListener !== 'function') {
      throw new TypeError(`BandingFeature needs a ${name} element.`);
    }
    return value;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`BandingFeature needs a ${name} service.`);
    }
    return value;
  }

  function normalizedStatus(value = {}) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError('Banding status must be an object.');
    }
    const dpi = Number(value.dpi);
    return {
      calibrated: Boolean(value.calibrated),
      dpi: value.calibrated && Number.isFinite(dpi) && dpi > 0 ? dpi : null,
      created_utc: value.created_utc ? String(value.created_utc) : null,
      error: value.error ? String(value.error) : null,
    };
  }

  function statusText(value) {
    if (value.error) return value.error;
    return value.calibrated ? `Calibrated at ${value.dpi} dpi.` : 'Not calibrated.';
  }

  // The Scan panel's banding controls. Calibration scans one frame in normal
  // and Super Fine mode. Diagnostics scans the same pair and saves everything
  // needed to study the banding; it leaves the calibration alone. Scans are
  // no longer corrected when they are written: banding correction is in the
  // Edit tab (2026-11-03). The old scan switch is optional for older pages.
  class BandingFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      this.toggle = elements.toggle ? requireElement(elements.toggle, 'toggle') : null;
      this.calibrateButton = requireElement(elements.calibrate, 'calibrate button');
      this.statusElement = requireElement(elements.status, 'status');
      // The diagnostics button is optional, so a page without it still works.
      this.diagnoseButton = elements.diagnose ? requireElement(elements.diagnose, 'diagnose button') : null;
      this.services = Object.freeze({
        requestStatus: requireFunction(services.requestStatus, 'requestStatus'),
        requestCalibrate: requireFunction(services.requestCalibrate, 'requestCalibrate'),
        requestDiagnostics: this.diagnoseButton
          ? requireFunction(services.requestDiagnostics, 'requestDiagnostics') : noAction,
        followJob: requireFunction(services.followJob, 'followJob'),
        // Returns a reason the job kind cannot start yet, or an empty text.
        checkReady: typeof services.checkReady === 'function' ? services.checkReady : () => '',
        confirm: typeof services.confirm === 'function'
          ? services.confirm : message => root.confirm(message),
        onError: typeof services.onError === 'function' ? services.onError : noAction,
      });
      this.value = normalizedStatus();
      this.model = '';
      this.multiLine = false;
      // The banding job kind that runs, or null. Both buttons wait for it.
      this.busyKind = null;
      this.requestVersion = 0;
      this.disposed = false;
      this._calibrateClick = () => this.calibrate();
      this._diagnoseClick = () => this.diagnose();
      this.calibrateButton.addEventListener('click', this._calibrateClick);
      this.diagnoseButton?.addEventListener('click', this._diagnoseClick);
      this._draw();
    }

    get busy() {
      return this.busyKind !== null;
    }

    _draw() {
      const usable = Boolean(this.model) && this.multiLine;
      if (this.toggle) {
        this.toggle.disabled = !usable || !this.value.calibrated;
        this.toggle.title = usable && !this.value.calibrated ? NOT_CALIBRATED : '';
      }
      this.calibrateButton.disabled = !usable || this.busy;
      this.calibrateButton.textContent = this.busyKind === JOB_KIND ? BUSY_LABEL : LABEL;
      if (this.diagnoseButton) {
        this.diagnoseButton.disabled = !usable || this.busy;
        this.diagnoseButton.textContent = this.busyKind === DIAGNOSTICS_JOB_KIND
          ? DIAGNOSTICS_BUSY_LABEL : DIAGNOSTICS_LABEL;
      }
      this.statusElement.textContent = usable ? statusText(this.value) : '';
    }

    setScanner(model, multiLine) {
      const nextModel = String(model || '');
      const nextMultiLine = Boolean(multiLine);
      const changed = nextModel !== this.model || nextMultiLine !== this.multiLine;
      this.model = nextModel;
      this.multiLine = nextMultiLine;
      if (changed) {
        this.value = normalizedStatus();
        this._draw();
        if (this.model && this.multiLine) this.refresh();
      }
      return changed;
    }

    jobChanged(job = {}) {
      if (!job) return false;
      const state = String(job.state || '');
      const kind = String(job.kind || '');
      let busyKind;
      if (JOB_KINDS.includes(kind) && (!this.busy || kind === this.busyKind)) {
        busyKind = ACTIVE.includes(state) ? kind : null;
      } else if (JOB_KINDS.includes(kind)) {
        // The other banding job. While it waits or has ended, the job still
        // shows it from before ours started. Only its run ends ours.
        if (state === 'queued' || !ACTIVE.includes(state)) return false;
        busyKind = kind;
      } else if (this.busy && state !== 'queued') {
        // The scanner shows other work, so the banding job is over. The
        // button stayed on "Calibrating…" when its last update was missed
        // (user report, 2026-10-30). A queued state can still be ours: the
        // job keeps the previous kind until the queued work starts.
        busyKind = null;
      } else {
        return false;
      }
      if (busyKind === this.busyKind) return false;
      this.busyKind = busyKind;
      this._draw();
      if (!this.busy) this.refresh();
      return true;
    }

    async refresh() {
      const requestVersion = ++this.requestVersion;
      try {
        const value = normalizedStatus(await this.services.requestStatus());
        if (this.disposed || requestVersion !== this.requestVersion) return false;
        this.value = value;
        this._draw();
        return true;
      } catch (error) {
        if (!this.disposed && requestVersion === this.requestVersion) this.services.onError(error);
        return false;
      }
    }

    async calibrate() {
      return this._start(this.calibrateButton, JOB_KIND, CONFIRM_CALIBRATION,
        this.services.requestCalibrate);
    }

    async diagnose() {
      if (!this.diagnoseButton) return null;
      return this._start(this.diagnoseButton, DIAGNOSTICS_JOB_KIND, CONFIRM_DIAGNOSTICS,
        this.services.requestDiagnostics);
    }

    async _start(button, kind, message, request) {
      if (this.disposed || button.disabled) return null;
      const reason = String(this.services.checkReady(kind) || '');
      if (reason) {
        this.services.onError(new Error(reason));
        return null;
      }
      if (!this.services.confirm(message)) return null;
      this.busyKind = kind;
      this._draw();
      try {
        const job = await request();
        this.services.followJob(job);
        return job;
      } catch (error) {
        this.busyKind = null;
        this._draw();
        this.services.onError(error);
        return null;
      }
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      this.requestVersion += 1;
      this.calibrateButton.removeEventListener('click', this._calibrateClick);
      this.diagnoseButton?.removeEventListener('click', this._diagnoseClick);
    }
  }

  root.NkcolorBandingFeature = Object.freeze({
    BandingFeature,
    CONFIRM_CALIBRATION,
    CONFIRM_DIAGNOSTICS,
    DIAGNOSTICS_JOB_KIND,
    JOB_KIND,
    normalizedStatus,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
