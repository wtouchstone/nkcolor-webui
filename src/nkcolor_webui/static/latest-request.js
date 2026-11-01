(() => {
  'use strict';

  class StaleRequestError extends Error {
    constructor(sequence, cause = null) {
      super('A newer request replaced this request.');
      this.name = 'StaleRequestError';
      this.sequence = sequence;
      this.cause = cause;
    }
  }

  class LatestRequest {
    constructor(options = {}) {
      this.AbortController = options.AbortController || globalThis.AbortController;
      if (typeof this.AbortController !== 'function') {
        throw new TypeError('LatestRequest needs AbortController.');
      }
      this._sequence = 0;
      this._controller = null;
    }

    get sequence() {
      return this._sequence;
    }

    get pending() {
      return this._controller !== null;
    }

    isCurrent(sequence) {
      return sequence === this._sequence;
    }

    cancel() {
      this._sequence += 1;
      const controller = this._controller;
      this._controller = null;
      if (controller !== null) controller.abort();
    }

    async run(operation) {
      if (typeof operation !== 'function') {
        throw new TypeError('LatestRequest.run needs a function.');
      }
      const previous = this._controller;
      const sequence = this._sequence + 1;
      this._sequence = sequence;
      if (previous !== null) previous.abort();
      const controller = new this.AbortController();
      this._controller = controller;

      try {
        const value = await operation(controller.signal, sequence);
        if (!this.isCurrent(sequence)) throw new StaleRequestError(sequence);
        return value;
      } catch (error) {
        if (!this.isCurrent(sequence) && !(error instanceof StaleRequestError)) {
          throw new StaleRequestError(sequence, error);
        }
        throw error;
      } finally {
        if (this.isCurrent(sequence)) this._controller = null;
      }
    }
  }

  globalThis.NkcolorLatestRequest = Object.freeze({
    LatestRequest,
    StaleRequestError,
  });
})();
