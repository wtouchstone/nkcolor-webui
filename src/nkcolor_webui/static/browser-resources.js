(function (root) {
  'use strict';

  function keyName(value) {
    if (typeof value !== 'string' || value.length === 0) {
      throw new TypeError('object URL key must be a non-empty string');
    }
    return value;
  }

  class ObjectUrlStore {
    constructor(urlApi = root.URL) {
      if (!urlApi || typeof urlApi.createObjectURL !== 'function' || typeof urlApi.revokeObjectURL !== 'function') {
        throw new TypeError('object URL store needs createObjectURL and revokeObjectURL');
      }
      this._urlApi = urlApi;
      this._urls = new Map();
    }

    get size() {
      return this._urls.size;
    }

    has(key) {
      return this._urls.has(keyName(key));
    }

    get(key) {
      return this._urls.get(keyName(key));
    }

    keys() {
      return Array.from(this._urls.keys());
    }

    set(key, value) {
      const name = keyName(key);
      const next = this._urlApi.createObjectURL(value);
      const previous = this._urls.get(name);
      this._urls.set(name, next);
      if (previous !== undefined && previous !== next) {
        this._urlApi.revokeObjectURL(previous);
      }
      return next;
    }

    delete(key) {
      const name = keyName(key);
      const current = this._urls.get(name);
      if (current === undefined) return false;
      this._urls.delete(name);
      this._urlApi.revokeObjectURL(current);
      return true;
    }

    clear() {
      const urls = Array.from(this._urls.values());
      this._urls.clear();
      let firstError = null;
      for (const url of urls) {
        try {
          this._urlApi.revokeObjectURL(url);
        } catch (error) {
          if (firstError === null) firstError = error;
        }
      }
      if (firstError !== null) throw firstError;
    }
  }

  function abortError(reason) {
    const message = typeof reason === 'string' && reason ? reason : 'work cancelled';
    const error = new Error(message);
    error.name = 'AbortError';
    return error;
  }

  function workerError(event, fallback) {
    const message = event && event.message ? event.message : fallback;
    return new Error(message);
  }

  class WorkerPool {
    constructor(options) {
      if (!options || typeof options !== 'object') {
        throw new TypeError('worker pool options must be an object');
      }
      const size = Number(options.size === undefined ? 1 : options.size);
      if (!Number.isInteger(size) || size < 1) {
        throw new RangeError('worker pool size must be a positive integer');
      }
      if (typeof options.createWorker !== 'function') {
        throw new TypeError('worker pool needs a worker factory');
      }
      this._createWorker = options.createWorker;
      this._nextJob = 0;
      this._queue = [];
      this._slots = [];
      this._closed = false;
      try {
        for (let index = 0; index < size; index += 1) {
          this._slots.push(this._newSlot(index));
        }
      } catch (error) {
        this._closed = true;
        for (const slot of this._slots) {
          this._detach(slot.worker);
          slot.worker.terminate();
        }
        throw error;
      }
    }

    get size() {
      return this._slots.length;
    }

    get active() {
      return this._slots.reduce((count, slot) => count + (slot.job === null ? 0 : 1), 0);
    }

    get queued() {
      return this._queue.length;
    }

    get closed() {
      return this._closed;
    }

    affinityIndex(value) {
      if (value === undefined || value === null) return null;
      const text = String(value);
      let hash = 2166136261;
      for (let index = 0; index < text.length; index += 1) {
        hash ^= text.charCodeAt(index);
        hash = Math.imul(hash, 16777619);
      }
      return (hash >>> 0) % this._slots.length;
    }

    _newSlot(index) {
      const worker = this._createWorker();
      if (!worker || typeof worker.postMessage !== 'function' || typeof worker.terminate !== 'function') {
        throw new TypeError('worker factory must return a Worker');
      }
      const slot = {worker, job: null, index};
      this._bind(slot);
      return slot;
    }

    _bind(slot) {
      const worker = slot.worker;
      worker.onmessage = event => this._message(slot, event);
      worker.onerror = event => this._workerFailed(slot, event, 'worker failed');
      worker.onmessageerror = event => this._workerFailed(slot, event, 'worker message failed');
    }

    run(data, options = {}) {
      if (this._closed) return Promise.reject(new Error('worker pool is closed'));
      if (!data || typeof data !== 'object' || Array.isArray(data)) {
        return Promise.reject(new TypeError('worker data must be an object'));
      }
      const settings = options || {};
      const transfer = settings.transfer === undefined ? [] : settings.transfer;
      if (!Array.isArray(transfer)) {
        return Promise.reject(new TypeError('worker transfer list must be an array'));
      }
      const signal = settings.signal || null;
      const onProgress = typeof settings.onProgress === 'function' ? settings.onProgress : null;
      const affinity = this.affinityIndex(settings.affinity);
      if (signal && signal.aborted) {
        return Promise.reject(abortError(signal.reason));
      }
      return new Promise((resolve, reject) => {
        const job = {
          id: ++this._nextJob,
          data: Object.assign({}, data, {job: this._nextJob}),
          transfer: transfer.slice(),
          signal,
          affinity,
          abortListener: null,
          onProgress,
          resolve,
          reject,
          done: false,
        };
        if (signal) {
          job.abortListener = () => this._cancel(job, signal.reason);
          signal.addEventListener('abort', job.abortListener, {once: true});
        }
        this._queue.push(job);
        this._pump();
      });
    }

    _pump() {
      if (this._closed) return;
      for (const slot of this._slots) {
        if (slot.job !== null || this._queue.length === 0) continue;
        const queueIndex = this._queue.findIndex(
          candidate => candidate.affinity === null || candidate.affinity === slot.index,
        );
        if (queueIndex < 0) continue;
        const [job] = this._queue.splice(queueIndex, 1);
        if (job.done) continue;
        slot.job = job;
        try {
          slot.worker.postMessage(job.data, job.transfer);
        } catch (error) {
          slot.job = null;
          this._settle(job, false, error);
        }
      }
    }

    _message(slot, event) {
      const job = slot.job;
      const data = event && event.data;
      if (job === null || !data || data.job !== job.id) return;
      // A progress message (a first, fast image) leaves the job running.
      if (data.progress === true) {
        if (!job.done && job.onProgress) {
          try { job.onProgress(data); } catch {}
        }
        return;
      }
      slot.job = null;
      if (data.error) this._settle(job, false, new Error(String(data.error)));
      else this._settle(job, true, data);
      this._pump();
    }

    _workerFailed(slot, event, fallback) {
      if (event && typeof event.preventDefault === 'function') event.preventDefault();
      const job = slot.job;
      slot.job = null;
      if (job !== null) this._settle(job, false, workerError(event, fallback));
      this._replace(slot);
    }

    _replace(slot) {
      this._detach(slot.worker);
      slot.worker.terminate();
      if (this._closed) return;
      try {
        const replacement = this._newSlot(slot.index);
        slot.worker = replacement.worker;
        slot.job = null;
        slot.index = replacement.index;
        this._detach(replacement.worker);
        this._bind(slot);
      } catch (error) {
        this._shutdown(error);
        return;
      }
      this._pump();
    }

    _cancel(job, reason) {
      if (job.done) return;
      const queuedIndex = this._queue.indexOf(job);
      if (queuedIndex >= 0) {
        this._queue.splice(queuedIndex, 1);
        this._settle(job, false, abortError(reason));
        return;
      }
      const slot = this._slots.find(candidate => candidate.job === job);
      if (slot) {
        slot.job = null;
        this._settle(job, false, abortError(reason));
        this._replace(slot);
      }
    }

    _settle(job, succeeded, value) {
      if (job.done) return;
      job.done = true;
      if (job.signal && job.abortListener) {
        job.signal.removeEventListener('abort', job.abortListener);
      }
      if (succeeded) job.resolve(value);
      else job.reject(value);
    }

    _detach(worker) {
      worker.onmessage = null;
      worker.onerror = null;
      worker.onmessageerror = null;
    }

    _shutdown(error) {
      if (this._closed) return;
      this._closed = true;
      const queued = this._queue.splice(0);
      for (const job of queued) this._settle(job, false, error);
      for (const slot of this._slots) {
        if (slot.job !== null) {
          const job = slot.job;
          slot.job = null;
          this._settle(job, false, error);
        }
        this._detach(slot.worker);
        slot.worker.terminate();
      }
    }

    close(reason) {
      this._shutdown(abortError(reason));
    }
  }

  root.NkcolorBrowserResources = Object.freeze({ObjectUrlStore, WorkerPool});
})(globalThis);
