(() => {
  'use strict';

  class ApiError extends Error {
    constructor(message, status, response, payload = null) {
      super(message);
      this.name = 'ApiError';
      this.status = Number(status) || 0;
      this.response = response;
      this.payload = payload;
    }
  }

  class ApiClient {
    constructor(options = {}) {
      const fetchFunction = options.fetch || globalThis.fetch;
      if (typeof fetchFunction !== 'function') {
        throw new TypeError('ApiClient needs a fetch function.');
      }
      this.fetch = (...arguments_) => fetchFunction(...arguments_);
      this.now = options.now || (() => performance.now());
      this.onWork = options.onWork || (() => {});
      this.onPerformance = options.onPerformance || (() => {});
    }

    async request(path, body, options = {}) {
      const started = this.now();
      const method = body === undefined ? 'GET' : 'POST';
      const metricPath = String(path).split('?')[0];
      const requestOptions = body === undefined
        ? {}
        : {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(body),
          };
      if (options.signal !== undefined) requestOptions.signal = options.signal;

      const response = await this.fetch(path, requestOptions);
      const contentType = response.headers.get('content-type') || '';
      if (!response.ok) {
        let payload = null;
        let message = response.statusText;
        try {
          payload = await response.json();
          message = payload.error || message;
        } catch (_error) {
          // Keep the HTTP status text when the error body is not JSON.
        }
        throw new ApiError(message, response.status, response, payload);
      }

      const bytes = Number(response.headers.get('Content-Length')) || 0;
      if (contentType.includes('json')) {
        const result = await response.json();
        if (result && result.work) this.onWork(result.work);
        if (!metricPath.startsWith('/api/debug-log')) {
          this.onPerformance(
            `${method} ${metricPath}`,
            this.now() - started,
            bytes,
          );
        }
        return result;
      }

      if (!metricPath.startsWith('/api/debug-log')) {
        this.onPerformance(
          `${method} ${metricPath} headers`,
          this.now() - started,
          bytes,
        );
      }
      return response;
    }
  }

  globalThis.NkcolorApiClient = Object.freeze({ApiClient, ApiError});
})();
