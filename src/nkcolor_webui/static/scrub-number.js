(function (root) {
  'use strict';

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`ScrubNumber ${name} must be a function.`);
    }
    return value;
  }

  class ScrubNumber {
    static active = null;

    constructor(element, options) {
      if (!element || typeof element.addEventListener !== 'function') {
        throw new TypeError('ScrubNumber needs an input element.');
      }
      if (!options || typeof options !== 'object') {
        throw new TypeError('ScrubNumber needs options.');
      }
      this.element = element;
      this.options = {
        get: requireFunction(options.get, 'get'),
        valueAt: requireFunction(options.valueAt, 'valueAt'),
        set: requireFunction(options.set, 'set'),
        begin: options.begin === undefined ? null : requireFunction(options.begin, 'begin'),
        finish: options.finish === undefined ? null : requireFunction(options.finish, 'finish'),
      };
      this.drag = null;
      this.destroyed = false;
      this._editStart = null;
      this._pointerDown = event => this.begin(event);
      this._focus = () => this._rememberEditStart();
      this._blur = () => { this._editStart = null; };
      this._keyDown = event => this._keyboard(event);
      element.addEventListener('pointerdown', this._pointerDown);
      element.addEventListener('focus', this._focus);
      element.addEventListener('blur', this._blur);
      element.addEventListener('keydown', this._keyDown);
    }

    _rememberEditStart() {
      if (this.destroyed || this.drag) return;
      const value = Number(this.options.get());
      this._editStart = Number.isFinite(value) ? value : null;
    }

    _keyboard(event) {
      if (this.destroyed || this.drag) return;
      if (event.key === 'Enter') {
        event.preventDefault();
        this.element.blur();
      } else if (event.key === 'Escape') {
        event.preventDefault();
        if (this._editStart !== null) this.options.set(this._editStart, false);
        this.element.blur();
      }
    }

    begin(event) {
      if (this.destroyed || event.button !== 0 || ScrubNumber.active) return;
      const value = Number(this.options.get());
      if (!Number.isFinite(value)) return;
      this.drag = {
        pointerId: event.pointerId,
        start: value,
        total: 0,
        lastX: event.clientX,
        moved: false,
      };
      ScrubNumber.active = this;
      if (this.options.begin) this.options.begin();
      try {
        this.element.setPointerCapture(event.pointerId);
      } catch (_error) {
        // Pointer capture is optional for older browsers and detached controls.
      }
      try {
        // Chrome answers with a promise and can refuse the lock (for
        // example just after the user left a lock with Escape). The drag
        // then uses client coordinates. An uncaught refusal logged an
        // error (crop fuzzing, 2026-12-06).
        const request = this.element.requestPointerLock ? this.element.requestPointerLock() : null;
        if (request && typeof request.catch === 'function') request.catch(() => {});
      } catch (_error) {
        // Continue with normal client coordinates when pointer lock is unavailable.
      }
      event.preventDefault();
    }

    move(event) {
      const drag = this.drag;
      if (this.destroyed || !drag) return;
      const locked = document.pointerLockElement === this.element;
      const delta = locked ? event.movementX : event.clientX - drag.lastX;
      drag.lastX = event.clientX;
      if (!Number.isFinite(delta)) return;
      drag.total += delta;
      if (!drag.moved && Math.abs(drag.total) < 2) return;
      if (!drag.moved) {
        drag.moved = true;
        this.element.classList.add('active');
      }
      this.options.set(this.options.valueAt(drag.start, drag.total), true);
      event.preventDefault();
    }

    finish(event, cancelled = false) {
      const drag = this.drag;
      if (
        !drag
        || (event && event.pointerId !== undefined && event.pointerId !== drag.pointerId)
      ) return;
      this.drag = null;
      if (ScrubNumber.active === this) ScrubNumber.active = null;
      this.element.classList.remove('active');
      try {
        if (this.element.hasPointerCapture(drag.pointerId)) {
          this.element.releasePointerCapture(drag.pointerId);
        }
      } catch (_error) {
        // A browser can release capture before it sends the final event.
      }
      if (document.pointerLockElement === this.element) document.exitPointerLock();
      if (this.options.finish) this.options.finish(drag.moved, cancelled);
      if (drag.moved) {
        this.element.blur();
      } else {
        this.element.focus();
        if (this.element.select) this.element.select();
      }
    }

    destroy() {
      if (this.destroyed) return;
      if (this.drag) this.finish(undefined, true);
      this.destroyed = true;
      this.element.removeEventListener('pointerdown', this._pointerDown);
      this.element.removeEventListener('focus', this._focus);
      this.element.removeEventListener('blur', this._blur);
      this.element.removeEventListener('keydown', this._keyDown);
      this.element.classList.remove('active');
      if (document.activeElement === this.element) this.element.blur();
      this._editStart = null;
    }
  }

  document.addEventListener(
    'pointermove',
    event => {
      if (ScrubNumber.active) ScrubNumber.active.move(event);
    },
    true,
  );
  document.addEventListener(
    'pointerup',
    event => {
      if (ScrubNumber.active) ScrubNumber.active.finish(event);
    },
    true,
  );
  document.addEventListener(
    'pointercancel',
    event => {
      if (ScrubNumber.active) ScrubNumber.active.finish(event, true);
    },
    true,
  );
  document.addEventListener('pointerlockchange', () => {
    const active = ScrubNumber.active;
    if (
      active
      && active.drag
      && active.drag.moved
      && document.pointerLockElement !== active.element
    ) {
      active.finish(undefined, true);
    }
  });

  root.NkcolorScrubNumber = Object.freeze({ScrubNumber});
})(typeof globalThis === 'undefined' ? this : globalThis);
