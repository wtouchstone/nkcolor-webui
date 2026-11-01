(function (root) {
  'use strict';

  const SOURCE_ORDER = Object.freeze(['scan', 'preview', 'framing', 'fallback']);
  let nextKey = 0;

  function abortError(reason) {
    const error = new Error(typeof reason === 'string' && reason ? reason : 'thumbnail load cancelled');
    error.name = 'AbortError';
    return error;
  }

  function limit(value, fallback, name) {
    const number = value === undefined ? fallback : Number(value);
    if (!Number.isFinite(number) || number < 0 || !Number.isInteger(number)) {
      throw new RangeError(`${name} must be a non-negative integer`);
    }
    return number;
  }

  function blobSize(blob) {
    const size = blob && Number(blob.size);
    if (!Number.isFinite(size) || size < 0) {
      throw new TypeError('thumbnail loader must return a blob with a valid size');
    }
    return size;
  }

  class ThumbnailBlobLoader {
    constructor(options) {
      if (!options || typeof options !== 'object') {
        throw new TypeError('thumbnail blob loader options must be an object');
      }
      if (typeof options.loadBlob !== 'function') {
        throw new TypeError('thumbnail blob loader needs a loadBlob function');
      }
      this._loadBlob = options.loadBlob;
      this._createAbortController = options.createAbortController || (() => new root.AbortController());
      if (typeof this._createAbortController !== 'function') {
        throw new TypeError('thumbnail blob loader needs an abort controller factory');
      }
      this._concurrency = limit(options.concurrency, 4, 'thumbnail concurrency');
      if (this._concurrency < 1) {
        throw new RangeError('thumbnail concurrency must be at least one');
      }
      this._maxEntries = limit(options.maxEntries, 256, 'thumbnail cache entry limit');
      this._maxBytes = limit(options.maxBytes, 256 * 1024 * 1024, 'thumbnail cache byte limit');
      this._records = new Map();
      this._queue = [];
      this._active = 0;
      this._cachedBytes = 0;
      this._closed = false;
    }

    get active() {
      return this._active;
    }

    get queued() {
      return this._queue.reduce((count, record) => count + (record.state === 'queued' ? 1 : 0), 0);
    }

    get cachedEntries() {
      let count = 0;
      for (const record of this._records.values()) if (record.state === 'done') count += 1;
      return count;
    }

    get cachedBytes() {
      return this._cachedBytes;
    }

    get closed() {
      return this._closed;
    }

    setLimits(options = {}) {
      if (!options || typeof options !== 'object') {
        throw new TypeError('thumbnail cache limits must be an object');
      }
      if (options.maxEntries !== undefined) {
        this._maxEntries = limit(options.maxEntries, this._maxEntries, 'thumbnail cache entry limit');
      }
      if (options.maxBytes !== undefined) {
        this._maxBytes = limit(options.maxBytes, this._maxBytes, 'thumbnail cache byte limit');
      }
      this._trim();
    }

    load(source) {
      if (this._closed) {
        return {promise: Promise.reject(new Error('thumbnail blob loader is closed')), cancel() {}};
      }
      if (typeof source !== 'string' || source.length === 0) {
        return {promise: Promise.reject(new TypeError('thumbnail source must be a non-empty string')), cancel() {}};
      }
      let record = this._records.get(source);
      if (record && record.state === 'done') {
        this._touch(record);
        return {promise: Promise.resolve(record.blob), cancel() {}};
      }
      if (!record) {
        record = {
          source,
          state: 'queued',
          controller: null,
          subscribers: new Set(),
          blob: null,
          size: 0,
        };
        this._records.set(source, record);
        this._queue.push(record);
      }
      let subscriber;
      const promise = new Promise((resolve, reject) => {
        subscriber = {resolve, reject, settled: false};
        record.subscribers.add(subscriber);
      });
      const cancel = () => {
        if (subscriber.settled) return;
        subscriber.settled = true;
        record.subscribers.delete(subscriber);
        subscriber.reject(abortError());
        if (!record.subscribers.size) this._cancelUnused(record);
      };
      this._pump();
      return {promise, cancel};
    }

    delete(source, reason = 'thumbnail cache entry deleted') {
      const record = this._records.get(source);
      if (!record) return false;
      this._remove(record, abortError(reason));
      this._pump();
      return true;
    }

    clear(reason = 'thumbnail cache cleared') {
      const error = abortError(reason);
      for (const record of Array.from(this._records.values())) this._remove(record, error);
      this._queue.length = 0;
    }

    close(reason = 'thumbnail blob loader closed') {
      if (this._closed) return;
      this._closed = true;
      this.clear(reason);
    }

    _pump() {
      while (!this._closed && this._active < this._concurrency && this._queue.length) {
        const record = this._queue.shift();
        if (record.state !== 'queued' || this._records.get(record.source) !== record) continue;
        if (!record.subscribers.size) {
          this._records.delete(record.source);
          continue;
        }
        let controller;
        try {
          controller = this._createAbortController();
          if (!controller || !controller.signal || typeof controller.abort !== 'function') {
            throw new TypeError('abort controller factory must return an AbortController');
          }
        } catch (error) {
          this._records.delete(record.source);
          this._settle(record, false, error);
          continue;
        }
        record.state = 'active';
        record.controller = controller;
        this._active += 1;
        Promise.resolve()
          .then(() => this._loadBlob(record.source, {signal: controller.signal}))
          .then(blob => this._complete(record, blob), error => this._fail(record, error))
          .finally(() => {
            this._active -= 1;
            this._pump();
          });
      }
    }

    _complete(record, blob) {
      if (record.state !== 'active' || this._records.get(record.source) !== record) return;
      let size;
      try {
        size = blobSize(blob);
      } catch (error) {
        this._fail(record, error);
        return;
      }
      record.state = 'done';
      record.controller = null;
      record.blob = blob;
      record.size = size;
      this._cachedBytes += size;
      this._touch(record);
      this._settle(record, true, blob);
      this._trim();
    }

    _fail(record, error) {
      if (record.state !== 'active' || this._records.get(record.source) !== record) return;
      this._records.delete(record.source);
      record.controller = null;
      record.state = 'failed';
      this._settle(record, false, error);
    }

    _settle(record, succeeded, value) {
      for (const subscriber of record.subscribers) {
        if (subscriber.settled) continue;
        subscriber.settled = true;
        if (succeeded) subscriber.resolve(value);
        else subscriber.reject(value);
      }
      record.subscribers.clear();
    }

    _cancelUnused(record) {
      if (record.state === 'done' || this._records.get(record.source) !== record) return;
      this._records.delete(record.source);
      if (record.state === 'active' && record.controller) record.controller.abort();
      record.controller = null;
      record.state = 'cancelled';
    }

    _remove(record, error) {
      if (this._records.get(record.source) !== record) return;
      this._records.delete(record.source);
      if (record.state === 'done') {
        this._cachedBytes -= record.size;
      } else {
        if (record.state === 'active' && record.controller) record.controller.abort();
        this._settle(record, false, error);
      }
      record.controller = null;
      record.state = 'deleted';
    }

    _touch(record) {
      this._records.delete(record.source);
      this._records.set(record.source, record);
    }

    _trim() {
      while (this.cachedEntries > this._maxEntries || this._cachedBytes > this._maxBytes) {
        let oldest = null;
        for (const record of this._records.values()) {
          if (record.state === 'done') {
            oldest = record;
            break;
          }
        }
        if (!oldest) return;
        this._remove(oldest, abortError('thumbnail cache entry evicted'));
      }
    }
  }

  function requireService(value, method, name) {
    if (!value || typeof value[method] !== 'function') {
      throw new TypeError(`image thumbnail needs a ${name} service`);
    }
    return value;
  }

  function sourceList(value) {
    if (typeof value === 'string') return value ? [value] : [];
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new TypeError('thumbnail sources must be an object or string');
    }
    const result = [];
    for (const name of SOURCE_ORDER) {
      const source = value[name];
      if (source === undefined || source === null || source === '') continue;
      if (typeof source !== 'string') {
        throw new TypeError(`thumbnail ${name} source must be a string`);
      }
      if (!result.includes(source)) result.push(source);
    }
    return result;
  }

  function sameSources(left, right) {
    return left.length === right.length && left.every((value, index) => value === right[index]);
  }

  function directSource(value) {
    return value.startsWith('data:') || value.startsWith('blob:');
  }

  class ImageThumbnail {
    constructor(options) {
      if (!options || typeof options !== 'object') {
        throw new TypeError('image thumbnail options must be an object');
      }
      this.visibility = requireService(options.visibility, 'observe', 'visibility');
      this.loading = requireService(options.loading, 'load', 'loading');
      this.objectUrls = requireService(options.objectUrls, 'set', 'object URL');
      requireService(options.objectUrls, 'delete', 'object URL');
      const createImage = options.createImage || (() => root.document.createElement('img'));
      if (typeof createImage !== 'function') {
        throw new TypeError('image thumbnail needs an image factory');
      }
      this.element = options.element || createImage();
      if (!this.element || !this.element.style || typeof this.element.removeAttribute !== 'function') {
        throw new TypeError('image factory must return an image element');
      }
      this.element.alt = String(options.alt || '');
      this.element.decoding = 'async';
      this.element.style.display = 'block';
      this.element.style.width = '100%';
      this.element.style.height = '100%';
      this.element.style.objectFit = 'contain';
      this._key = `image-thumbnail:${String(options.key || ++nextKey)}`;
      this._onError = typeof options.onError === 'function' ? options.onError : () => {};
      this._sources = [];
      this._generation = 0;
      this._stopVisibility = null;
      this._load = null;
      this._ownsUrl = false;
      this._connected = true;
      this._disposed = false;
      this.source = null;
      this.error = null;
    }

    get connected() {
      return this._connected;
    }

    get disposed() {
      return this._disposed;
    }

    setSources(value) {
      if (this._disposed) return;
      const sources = sourceList(value);
      if (sameSources(sources, this._sources)) {
        if (this.error !== null && this._connected) {
          this._generation += 1;
          this.error = null;
          this._schedule();
        }
        return;
      }
      this._generation += 1;
      this._stopPending();
      this._sources = sources;
      this.source = null;
      this.error = null;
      if (!sources.length) {
        this._releaseUrl();
        this.element.removeAttribute('src');
        return;
      }
      if (this._connected) this._schedule();
    }

    connect() {
      if (this._disposed || this._connected) return;
      this._connected = true;
      this._generation += 1;
      this._schedule();
    }

    disconnect() {
      if (!this._connected) return;
      this._connected = false;
      this._generation += 1;
      this._stopPending();
      this._releaseUrl();
      this.element.removeAttribute('src');
      this.source = null;
      this.error = null;
    }

    dispose() {
      if (this._disposed) return;
      this.disconnect();
      this._disposed = true;
      this._sources = [];
    }

    _schedule() {
      if (!this._connected || !this._sources.length) return;
      const generation = this._generation;
      if (directSource(this._sources[0])) {
        this._showDirect(this._sources[0], generation);
        return;
      }
      let visible = false;
      const stop = this.visibility.observe(this.element, () => {
        if (visible) return;
        visible = true;
        if (this._stopVisibility) this._stopVisibility();
        this._stopVisibility = null;
        this._loadCandidate(0, generation);
      });
      if (visible && typeof stop === 'function') stop();
      this._stopVisibility = visible ? null : (typeof stop === 'function' ? stop : null);
    }

    _showDirect(source, generation) {
      if (!this._current(generation)) return;
      this._releaseUrl();
      this.element.src = source;
      this.source = source;
    }

    _loadCandidate(index, generation) {
      if (!this._current(generation)) return;
      if (index >= this._sources.length) return;
      const source = this._sources[index];
      if (directSource(source)) {
        this._showDirect(source, generation);
        return;
      }
      let operation;
      try {
        operation = this.loading.load(source);
      } catch (error) {
        this._loadFailed(index, generation, error);
        return;
      }
      const promise = operation && operation.promise !== undefined ? operation.promise : operation;
      const cancel = operation && typeof operation.cancel === 'function' ? operation.cancel : null;
      const active = {generation, cancel};
      this._load = active;
      Promise.resolve(promise).then(
        blob => {
          if (this._load === active) this._load = null;
          if (!this._current(generation)) return;
          try {
            const url = this.objectUrls.set(this._key, blob);
            this._ownsUrl = true;
            this.element.src = url;
            this.source = source;
            this.error = null;
          } catch (error) {
            this._loadFailed(index, generation, error);
          }
        },
        error => {
          if (this._load === active) this._load = null;
          this._loadFailed(index, generation, error);
        },
      );
    }

    _loadFailed(index, generation, error) {
      if (!this._current(generation)) return;
      if (index + 1 < this._sources.length) {
        this._loadCandidate(index + 1, generation);
        return;
      }
      this.error = error instanceof Error ? error : new Error(String(error));
      this._onError(this.error);
    }

    _current(generation) {
      return this._connected && !this._disposed && generation === this._generation;
    }

    _stopPending() {
      if (this._stopVisibility) {
        const stop = this._stopVisibility;
        this._stopVisibility = null;
        stop();
      }
      if (this._load) {
        const active = this._load;
        this._load = null;
        if (active.cancel) active.cancel();
      }
    }

    _releaseUrl() {
      if (!this._ownsUrl) return;
      this._ownsUrl = false;
      this.objectUrls.delete(this._key);
    }
  }

  root.NkcolorImageThumbnail = Object.freeze({ImageThumbnail, ThumbnailBlobLoader});
})(globalThis);
