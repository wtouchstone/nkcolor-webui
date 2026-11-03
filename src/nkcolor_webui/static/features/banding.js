(function (root) {
  'use strict';

  // Wording pending the user's approval (2026-11-03). It joins the approved
  // Calibrate banding text (2026-10-27) with the diagnostics folder sentence.
  const CONFIRM_DIAGNOSTICS = 'Banding diagnostics scans the first selected frame two times at the scan resolution: '
    + 'one time in normal mode and one time in Super Fine mode. '
    + 'It saves both scans and the measurements in a new folder in the open folder. '
    + 'Super Fine is slow, so this can take several minutes. '
    + 'Keep the film in the scanner until it is done.';
  const DIAGNOSTICS_LABEL = 'Banding diagnostics';
  const DIAGNOSTICS_BUSY_LABEL = 'Capturing…';
  const DIAGNOSTICS_JOB_KIND = 'banding-diagnostics';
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

  // The Scan panel's banding control. Diagnostics scans one frame in normal
  // and Super Fine mode and saves everything needed to study the banding.
  // Banding correction is in the Edit tab (2026-11-03). Calibrate banding
  // was removed on 2026-11-03; its code is in the workspace at
  // archive/banding-calibration/.
  class BandingFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      this.diagnoseButton = requireElement(elements.diagnose, 'diagnose button');
      this.services = Object.freeze({
        requestDiagnostics: requireFunction(services.requestDiagnostics, 'requestDiagnostics'),
        followJob: requireFunction(services.followJob, 'followJob'),
        // Returns a reason the job cannot start yet, or an empty text.
        checkReady: typeof services.checkReady === 'function' ? services.checkReady : () => '',
        confirm: typeof services.confirm === 'function'
          ? services.confirm : message => root.confirm(message),
        onError: typeof services.onError === 'function' ? services.onError : noAction,
      });
      this.model = '';
      this.multiLine = false;
      this.busy = false;
      this.disposed = false;
      this._diagnoseClick = () => this.diagnose();
      this.diagnoseButton.addEventListener('click', this._diagnoseClick);
      this._draw();
    }

    _draw() {
      const usable = Boolean(this.model) && this.multiLine;
      this.diagnoseButton.disabled = !usable || this.busy;
      this.diagnoseButton.textContent = this.busy ? DIAGNOSTICS_BUSY_LABEL : DIAGNOSTICS_LABEL;
    }

    setScanner(model, multiLine) {
      const nextModel = String(model || '');
      const nextMultiLine = Boolean(multiLine);
      const changed = nextModel !== this.model || nextMultiLine !== this.multiLine;
      this.model = nextModel;
      this.multiLine = nextMultiLine;
      if (changed) this._draw();
      return changed;
    }

    jobChanged(job = {}) {
      if (!job) return false;
      const state = String(job.state || '');
      const kind = String(job.kind || '');
      let busy;
      if (kind === DIAGNOSTICS_JOB_KIND) {
        busy = ACTIVE.includes(state);
      } else if (this.busy && state !== 'queued') {
        // The scanner shows other work, so the diagnostics job is over. A
        // queued state can still be ours: the job keeps the previous kind
        // until the queued work starts.
        busy = false;
      } else {
        return false;
      }
      if (busy === this.busy) return false;
      this.busy = busy;
      this._draw();
      return true;
    }

    async diagnose() {
      if (this.disposed || this.diagnoseButton.disabled) return null;
      const reason = String(this.services.checkReady(DIAGNOSTICS_JOB_KIND) || '');
      if (reason) {
        this.services.onError(new Error(reason));
        return null;
      }
      if (!this.services.confirm(CONFIRM_DIAGNOSTICS)) return null;
      this.busy = true;
      this._draw();
      try {
        const job = await this.services.requestDiagnostics();
        this.services.followJob(job);
        return job;
      } catch (error) {
        this.busy = false;
        this._draw();
        this.services.onError(error);
        return null;
      }
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      this.diagnoseButton.removeEventListener('click', this._diagnoseClick);
    }
  }

  root.NkcolorBandingFeature = Object.freeze({
    BandingFeature,
    CONFIRM_DIAGNOSTICS,
    DIAGNOSTICS_JOB_KIND,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
