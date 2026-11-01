(function (root) {
  'use strict';

  // The HSL section's per-color controls, as in Lightroom Classic's HSL
  // panel. A button chooses hue, saturation, or luminance. The eight color
  // sliders then read and write that part for each color in output.hsl. The
  // pixel math is in edit-pixels.js (hslMix) and output_edit/hsl.py.
  // (User direction, 2026-10-29: the key is the part, not the color.)
  const COLORS = Object.freeze(['red', 'orange', 'yellow', 'green', 'aqua', 'blue', 'purple', 'magenta']);
  const PARTS = Object.freeze(['hue', 'saturation', 'luminance']);

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`HslFeature needs a ${name} service.`);
    }
    return value;
  }

  function requireColor(color) {
    if (!COLORS.includes(color)) throw new RangeError(`Unknown HSL color: ${color}`);
    return color;
  }

  class HslFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const services = options.services || {};
      if (!elements.parts || typeof elements.parts.querySelectorAll !== 'function') {
        throw new TypeError('HslFeature needs a parts element.');
      }
      this.partsElement = elements.parts;
      this.partButtons = Array.from(this.partsElement.querySelectorAll('[data-hsl-part]'));
      for (const button of this.partButtons) {
        if (!PARTS.includes(button.dataset.hslPart)) {
          throw new RangeError(`Unknown HSL part: ${button.dataset.hslPart}`);
        }
      }
      this.services = Object.freeze({
        readOutput: requireFunction(services.readOutput, 'readOutput'),
        syncControls: requireFunction(services.syncControls, 'syncControls'),
      });
      this._part = PARTS[0];
      this._listeners = [];
      for (const button of this.partButtons) {
        const listener = () => this.select(button.dataset.hslPart);
        button.addEventListener('click', listener);
        this._listeners.push([button, listener]);
      }
      this.sync();
    }

    get part() {
      return this._part;
    }

    select(part) {
      if (!PARTS.includes(part)) throw new RangeError(`Unknown HSL part: ${part}`);
      this._part = part;
      this.services.syncControls();
      this.sync();
      return part;
    }

    // Slider value of one color for the chosen part, from -100 to 100.
    read(color) {
      const row = this.services.readOutput()?.hsl?.[requireColor(color)];
      const value = Array.isArray(row) ? Number(row[PARTS.indexOf(this._part)]) || 0 : 0;
      return 100 * value;
    }

    // Store a slider value. Rows that return to zero are removed, so an
    // image with no HSL edit keeps no hsl object.
    write(color, value) {
      requireColor(color);
      const output = this.services.readOutput();
      const hsl = output.hsl && typeof output.hsl === 'object' ? output.hsl : {};
      const row = Array.isArray(hsl[color]) ? hsl[color].slice(0, 3) : [0, 0, 0];
      while (row.length < 3) row.push(0);
      row[PARTS.indexOf(this._part)] = Math.max(-1, Math.min(1, Number(value) / 100 || 0));
      if (row.every(item => item === 0)) delete hsl[color];
      else hsl[color] = row;
      if (Object.keys(hsl).length) output.hsl = hsl;
      else delete output.hsl;
      this.sync();
    }

    // Mark the chosen part, and each part that has an edit in any color.
    // The section carries the chosen part so the slider tracks can show it.
    sync() {
      const rows = Object.values(this.services.readOutput()?.hsl || {});
      const section = this.partsElement.parentElement;
      if (section) section.dataset.hslPart = this._part;
      for (const button of this.partButtons) {
        const part = button.dataset.hslPart;
        const index = PARTS.indexOf(part);
        const chosen = part === this._part;
        button.setAttribute('aria-checked', chosen ? 'true' : 'false');
        button.classList.toggle('active', chosen);
        button.classList.toggle('changed', rows.some(row => Array.isArray(row) && Number(row[index])));
      }
      return true;
    }

    dispose() {
      for (const [element, listener] of this._listeners) {
        element.removeEventListener('click', listener);
      }
      this._listeners.length = 0;
    }
  }

  root.NkcolorEditHslFeature = Object.freeze({COLORS, PARTS, HslFeature});
})(typeof globalThis === 'undefined' ? this : globalThis);
