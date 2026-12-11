(function (root) {
  'use strict';

  function callback(value, name, fallback) {
    if (value === undefined && fallback !== undefined) return fallback;
    if (typeof value !== 'function') {
      throw new TypeError(`range control ${name} must be a function`);
    }
    return value;
  }

  function finiteValue(value) {
    const result = Number(value);
    if (!Number.isFinite(result)) {
      throw new TypeError('range control value must be a finite number');
    }
    return result;
  }

  // A press this close to the handle, as a fraction of the track width,
  // steps the value toward the press instead of jumping to it.
  const STEP_REACH = 0.25;
  // One step is 10 points of a -100 to 100 range: the same fraction of any range.
  const STEP_FRACTION = 10 / 200;
  // A press that ends farther than this many pixels from its start is a drag.
  const DRAG_DISTANCE = 3;

  function numberAttribute(element, name, fallback) {
    const value = Number(element.getAttribute?.(name) ?? element[name]);
    return element.getAttribute?.(name) !== null && Number.isFinite(value) ? value : fallback;
  }

  /**
   * Build the shared single-line slider row: label, track, and value.
   * The value is a number field that reads as plain text until it is clicked.
   */
  function createRow(document, spec) {
    if (!document || typeof document.createElement !== 'function') {
      throw new TypeError('range control rows need a document');
    }
    if (!spec || typeof spec !== 'object') throw new TypeError('range control row spec must be an object');
    const id = String(spec.id || '');
    if (!id) throw new TypeError('range control rows need an id');
    const text = String(spec.label ?? '');
    const row = document.createElement('div');
    row.className = 'slider-row';
    const label = document.createElement('label');
    label.className = 'slider-label';
    label.htmlFor = id;
    label.textContent = text;
    const input = document.createElement('input');
    input.type = 'range';
    input.id = id;
    const output = document.createElement('input');
    output.type = 'number';
    output.className = 'slider-value';
    output.id = `${id}Value`;
    output.setAttribute('aria-label', `${text} value`);
    for (const name of ['min', 'max', 'step']) {
      if (spec[name] === undefined) continue;
      input.setAttribute(name, String(spec[name]));
      output.setAttribute(name, String(spec[name]));
    }
    input.value = String(spec.value ?? 0);
    output.value = input.value;
    row.append(label, input, output);
    return {row, label, input, output};
  }

  class RangeControl {
    constructor(options) {
      if (!options || typeof options !== 'object') {
        throw new TypeError('range control options must be an object');
      }
      const input = options.input;
      const output = options.output;
      if (!input || typeof input.addEventListener !== 'function' || typeof input.removeEventListener !== 'function') {
        throw new TypeError('range control needs an input element');
      }
      if (!output || !('textContent' in output)) {
        throw new TypeError('range control needs an output element');
      }
      this.input = input;
      this.output = output;
      this._read = callback(options.read, 'read');
      this._write = callback(options.write, 'write');
      this._preview = callback(options.preview, 'preview');
      this._commit = callback(options.commit, 'commit');
      this._start = callback(options.start, 'start', () => {});
      this._end = callback(options.end, 'end', () => {});
      this._format = callback(options.format, 'format', value => String(value));
      this._reset = options.reset === undefined
        ? null
        : typeof options.reset === 'function' ? options.reset : () => options.reset;
      this._editableOutput = output.matches?.('input[type="number"],input[type="text"]') || false;
      this._dirty = false;
      this._lastCommittedValue = null;
      this._destroyed = false;
      this._pointerId = null;
      // Whether the last two presses on the slider dragged it. A drag that
      // starts within the double-click time ends in a double-click event;
      // that must not reset the slider (user report, 2026-11-06: "preview
      // keeps resetting while i'm dragging").
      this._press = null;
      this._pressDragged = [false, false];
      this._suppressMouseDown = false;
      this._windowListening = false;
      this._input = () => this._onInput();
      this._change = () => this._onChange();
      this._pointerDown = event => this._onPointerDown(event);
      this._mouseDown = event => this._onMouseDown(event);
      this._pointerEnd = event => this._onPointerEnd(event);
      this._pointerUp = event => this._onPointerUp(event);
      this._doubleClick = event => this._onDoubleClick(event);
      this._outputChange = () => this._onOutputChange();
      this._outputKey = event => this._onOutputKey(event);
      this.input.addEventListener('input', this._input);
      this.input.addEventListener('change', this._change);
      this.input.addEventListener('pointerdown', this._pointerDown);
      this.input.addEventListener('mousedown', this._mouseDown);
      this.input.addEventListener('pointerup', this._pointerEnd);
      this.input.addEventListener('pointerup', this._pointerUp);
      this.input.addEventListener('pointercancel', this._pointerEnd);
      this.input.addEventListener('dblclick', this._doubleClick);
      // A double-click on the slider's label resets it too (user direction,
      // 2026-10-29). The second press of a double-click must not select the
      // label's text (user report, 2026-11-06). On the slider itself the
      // press is left alone: stopping it stops the drag, and the slider row
      // already blocks text selection in CSS.
      this._labels = Array.from(this.input.labels || []);
      this._labelDoubleClick = event => this._resetTo(event);
      this._noSelect = event => {
        if (event.detail > 1) event.preventDefault();
      };
      for (const label of this._labels) {
        label.addEventListener('dblclick', this._labelDoubleClick);
        label.addEventListener('mousedown', this._noSelect);
      }
      if (this._editableOutput) {
        this.output.addEventListener('change', this._outputChange);
        this.output.addEventListener('keydown', this._outputKey);
      }
      this.sync();
      this.setDisabled(Boolean(this.input.disabled));
    }

    get disabled() {
      return Boolean(this.input.disabled);
    }

    get destroyed() {
      return this._destroyed;
    }

    get active() {
      return this._pointerId !== null;
    }

    sync(value) {
      if (this._destroyed || this.active) return;
      const next = finiteValue(arguments.length ? value : this._read());
      this.input.value = String(next);
      this._show(next);
      this._dirty = false;
      this._lastCommittedValue = next;
    }

    /** Disable or enable the slider. A reason becomes the disabled hover text. */
    setDisabled(value, reason = '') {
      if (this._destroyed) return;
      const disabled = Boolean(value);
      if (this._titles === undefined) this._titles = [this.input.title, this.output.title];
      this.input.disabled = disabled;
      if (this._editableOutput) this.output.disabled = disabled;
      if (disabled) {
        this.output.setAttribute('aria-disabled', 'true');
        this._dirty = false;
      } else {
        this.output.removeAttribute('aria-disabled');
      }
      const why = disabled ? String(reason || '') : '';
      const title = (element, text) => {
        if (text) element.title = text;
        else element.removeAttribute?.('title');
      };
      title(this.input, why || this._titles[0]);
      if (this._editableOutput) title(this.output, why || this._titles[1]);
    }

    destroy() {
      if (this._destroyed) return;
      this._detachWindowListeners();
      this.input.removeEventListener('input', this._input);
      this.input.removeEventListener('change', this._change);
      this.input.removeEventListener('pointerdown', this._pointerDown);
      this.input.removeEventListener('mousedown', this._mouseDown);
      this.input.removeEventListener('pointerup', this._pointerEnd);
      this.input.removeEventListener('pointerup', this._pointerUp);
      this.input.removeEventListener('pointercancel', this._pointerEnd);
      this.input.removeEventListener('dblclick', this._doubleClick);
      for (const label of this._labels) {
        label.removeEventListener('dblclick', this._labelDoubleClick);
        label.removeEventListener('mousedown', this._noSelect);
      }
      if (this._editableOutput) {
        this.output.removeEventListener('change', this._outputChange);
        this.output.removeEventListener('keydown', this._outputKey);
      }
      this._pointerId = null;
      this._dirty = false;
      this._destroyed = true;
    }

    _onInput() {
      if (this._destroyed || this.disabled) return;
      const value = finiteValue(this.input.value);
      this._show(value);
      this._dirty = true;
      this._write(value);
      this._preview(value);
    }

    _onChange() {
      if (this._destroyed || this.disabled) return;
      if (this._pointerId !== null) return;
      const value = finiteValue(this.input.value);
      if (!this._dirty && Object.is(value, this._lastCommittedValue)) return;
      if (!this._dirty) {
        this._show(value);
        this._write(value);
        this._preview(value);
      }
      this._dirty = false;
      this._lastCommittedValue = value;
      this._commit(value);
    }

    /** The value a press near the handle steps to, or null for a normal press. */
    stepTarget(clientX, clientY) {
      const box = this.input.getBoundingClientRect();
      const minimum = numberAttribute(this.input, 'min', 0);
      const maximum = numberAttribute(this.input, 'max', 100);
      if (!(box.width > 0) || !(maximum > minimum) || !Number.isFinite(clientX)) return null;
      // Only a press on the track itself can step.
      if (clientX < box.left || clientX > box.right) return null;
      if (Number.isFinite(clientY) && (clientY < box.top || clientY > box.bottom)) return null;
      const value = finiteValue(this.input.value);
      const view = this.input.ownerDocument?.defaultView;
      const thumb = parseFloat(view?.getComputedStyle(this.input).getPropertyValue('--range-thumb')) || 10;
      const center = box.left + thumb / 2 + (value - minimum) / (maximum - minimum) * (box.width - thumb);
      const distance = clientX - center;
      if (Math.abs(distance) <= thumb / 2 + 1 || Math.abs(distance) > STEP_REACH * box.width) return null;
      const stepValue = numberAttribute(this.input, 'step', 1);
      const step = stepValue > 0 ? stepValue : (maximum - minimum) / 100;
      const amount = Math.max(step, Math.round((maximum - minimum) * STEP_FRACTION / step) * step);
      return Math.max(minimum, Math.min(maximum, value + Math.sign(distance) * amount));
    }

    _windowTarget() {
      return this.input.ownerDocument?.defaultView || root;
    }

    _attachWindowListeners() {
      if (this._windowListening) return;
      const target = this._windowTarget();
      if (!target || typeof target.addEventListener !== 'function') return;
      this._windowListening = true;
      target.addEventListener('pointerup', this._pointerEnd, true);
      target.addEventListener('pointerup', this._pointerUp, true);
      target.addEventListener('pointercancel', this._pointerEnd, true);
      target.addEventListener('blur', this._pointerEnd);
    }

    _detachWindowListeners() {
      if (!this._windowListening) return;
      this._windowListening = false;
      const target = this._windowTarget();
      if (!target || typeof target.removeEventListener !== 'function') return;
      target.removeEventListener('pointerup', this._pointerEnd, true);
      target.removeEventListener('pointerup', this._pointerUp, true);
      target.removeEventListener('pointercancel', this._pointerEnd, true);
      target.removeEventListener('blur', this._pointerEnd);
    }

    _onMouseDown(event) {
      if (!this._suppressMouseDown) return;
      this._suppressMouseDown = false;
      // In WebKit/Safari, preventDefault on pointerdown does not stop the
      // native range thumb from starting a drag on mousedown; suppress the
      // paired mousedown too so a step click never leaves the thumb dragging.
      event.preventDefault();
    }

    _onPointerDown(event) {
      if (this._destroyed || this.disabled || event.button !== 0) return;
      this._suppressMouseDown = false;
      this._press = {x: event.clientX, y: event.clientY};
      this._pressDragged = [this._pressDragged[1], false];
      const target = this.stepTarget(event.clientX, event.clientY);
      if (target !== null) {
        // Stop the browser from moving the handle to the press.
        this._suppressMouseDown = true;
        event.preventDefault();
        this.input.focus?.({preventScroll: true});
        this._start(finiteValue(this.input.value));
        this._setDirect(target);
        return;
      }
      this._pointerId = event.pointerId;
      this._start(finiteValue(this.input.value));
      // Do not call setPointerCapture on a native <input type="range">: in
      // Safari/WebKit, capturing the host input causes SliderThumbElement to
      // miss mouseup and stay stuck in drag mode, making the thumb follow
      // mouse hover without a click. Track drag release on window instead.
      this._attachWindowListeners();
    }

    _onPointerEnd(event) {
      if (this._destroyed || this._pointerId === null) return;
      if (event && event.type !== 'blur' && event.pointerId !== this._pointerId) return;
      this._pointerId = null;
      this._detachWindowListeners();
      const value = finiteValue(this.input.value);
      const changed = this._dirty && !this.disabled;
      this._dirty = false;
      if (changed) {
        this._lastCommittedValue = value;
        this._commit(value);
      }
      this._end(value, changed);
    }

    /** A press that ends more than a few pixels from where it began is a drag. */
    _onPointerUp(event) {
      if (!this._press) return;
      const moved = Math.hypot(event.clientX - this._press.x, event.clientY - this._press.y);
      this._press = null;
      if (moved > DRAG_DISTANCE) this._pressDragged[1] = true;
    }

    _show(value) {
      const shown = String(this._format(value));
      if (this._editableOutput) this.output.value = shown;
      else this.output.textContent = shown;
    }

    _setDirect(value) {
      this.input.value = String(finiteValue(value));
      const next = finiteValue(this.input.value);
      this._show(next);
      this._dirty = false;
      this._write(next);
      this._preview(next);
      this._lastCommittedValue = next;
      this._commit(next);
      return next;
    }

    _onOutputChange() {
      if (this._destroyed || this.disabled) return;
      const text = String(this.output.value).trim();
      const value = text === '' ? NaN : Number(text);
      if (!Number.isFinite(value)) {
        this.sync();
        return;
      }
      this._start(finiteValue(this.input.value));
      this._setDirect(value);
    }

    _onOutputKey(event) {
      if (this._destroyed) return;
      if (event.key === 'Enter') {
        event.preventDefault();
        this.output.blur();
      } else if (event.key === 'Escape') {
        event.preventDefault();
        this._show(finiteValue(this.input.value));
        this.output.blur();
      }
    }

    _onDoubleClick(event) {
      if (this._pressDragged[0] || this._pressDragged[1]) return;
      this._resetTo(event);
    }

    _resetTo(event) {
      if (this._destroyed || this.disabled || !this._reset) return;
      this._start(finiteValue(this.input.value));
      this._setDirect(this._reset());
      event.preventDefault();
      root.getSelection?.()?.removeAllRanges();
    }
  }

  RangeControl.createRow = createRow;
  root.NkcolorRangeControl = Object.freeze({RangeControl, createRow, STEP_REACH, STEP_FRACTION});
})(globalThis);
