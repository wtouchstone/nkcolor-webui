(function (root) {
  'use strict';

  // Whites, Highlights, Mids, Shadows, and Blacks: the quick tone sliders
  // that the user asked for, as in Lightroom (2026-11-10). This file holds
  // the tone curve and the small section that reads and writes the slider
  // values. The server twin is nkcolor_webui/output_edit/quick_tones.py; the
  // WebAssembly port is browser-native/src/quick_tones.rs. All three use the
  // same arithmetic in the same order, so they give the same numbers.
  //
  // Each slider runs from -1 to 1 (-100 to 100 on screen) and is saved in
  // output.quick_tones. The object is removed when all five are 0, and the
  // pixel math then skips the curve, so the image is exactly as before.
  // The curve runs last in the tone tables (edit-pixels.js outputLuts), on
  // each channel, as the RGB tone curve does.
  //
  // Each slider is one step v -> clamp(v + a * b(v), 0, 1), a = K * value,
  // in the order Shadows, Mids, Highlights, Blacks, Whites. Each bump b has
  // a peak of 1. K times the largest slope of its bump is below 1, so no step
  // changes the tone order, and the curve never inverts tones.
  const NAMES = Object.freeze(['whites', 'highlights', 'mids', 'shadows', 'blacks']);
  const STRENGTH = Object.freeze({whites: 0.2, highlights: 0.12, mids: 0.15, shadows: 0.12, blacks: 0.2});

  function clamp01(value) {
    return Math.max(0, Math.min(1, value));
  }

  function requireName(name) {
    if (!NAMES.includes(name)) throw new RangeError(`Unknown quick tone slider: ${name}`);
    return name;
  }

  // Returns the five values in NAMES order, each from -1 to 1, or null when
  // all are zero.
  function values(output) {
    const source = output?.quick_tones;
    if (!source || typeof source !== 'object') return null;
    const result = NAMES.map(name => Math.max(-1, Math.min(1, Number(source[name]) || 0)));
    return result.some(value => value !== 0) ? result : null;
  }

  // Returns the quick tone curve at x (0 to 1) for the values from values().
  function apply(tones, x) {
    const [whites, highlights, mids, shadows, blacks] = tones;
    let v = x;
    if (shadows) {
      const a = STRENGTH.shadows * shadows, x2 = v * v, u = 1 - v, u2 = u * u, u6 = u2 * u2 * u2;
      v = clamp01(v + a * (x2 * u6 * 65536 / 729));
    }
    if (mids) {
      const a = STRENGTH.mids * mids, x2 = v * v, u = 1 - v;
      v = clamp01(v + a * (x2 * (u * u) * 16));
    }
    if (highlights) {
      const a = STRENGTH.highlights * highlights, x2 = v * v, x6 = x2 * x2 * x2, u = 1 - v;
      v = clamp01(v + a * (x6 * (u * u) * 65536 / 729));
    }
    if (blacks) {
      const a = STRENGTH.blacks * blacks, u = 1 - v, u2 = u * u;
      v = clamp01(v + a * (u2 * u2));
    }
    if (whites) {
      const a = STRENGTH.whites * whites, x2 = v * v;
      v = clamp01(v + a * (x2 * x2));
    }
    return v;
  }

  function requireFunction(value, name) {
    if (typeof value !== 'function') {
      throw new TypeError(`QuickTonesFeature needs a ${name} service.`);
    }
    return value;
  }

  // This class reads and writes the section's slider values. The shared
  // slider control does the drag,
  // the typed value, the double-click reset and the commit.
  class QuickTonesFeature {
    constructor(options = {}) {
      const services = options.services || {};
      this.services = Object.freeze({
        readOutput: requireFunction(services.readOutput, 'readOutput'),
      });
    }

    // Returns the value of one slider, from -100 to 100.
    read(name) {
      const value = Number(this.services.readOutput()?.quick_tones?.[requireName(name)]) || 0;
      return 100 * Math.max(-1, Math.min(1, value));
    }

    // Store a slider value. A slider that returns to 0 is removed, and so is
    // the object when all five are 0, so an image without these edits keeps
    // no quick_tones object.
    write(name, value) {
      requireName(name);
      const output = this.services.readOutput();
      const tones = output.quick_tones && typeof output.quick_tones === 'object' ? output.quick_tones : {};
      const number = Math.max(-1, Math.min(1, Number(value) / 100 || 0));
      if (number === 0) delete tones[name];
      else tones[name] = number;
      if (Object.keys(tones).length) output.quick_tones = tones;
      else delete output.quick_tones;
    }

    // Returns the slider descriptions for the shared slider binding in Color.
    sliders(inputs, lookup) {
      return Array.from(inputs, input => {
        const name = requireName(input.dataset.quickTone);
        return {
          input,
          output: lookup(`${input.id}Value`),
          read: () => this.read(name),
          write: value => this.write(name, value),
        };
      });
    }
  }

  root.NkcolorEditQuickTones = Object.freeze({NAMES, STRENGTH, values, apply, QuickTonesFeature});
})(typeof globalThis === 'undefined' ? this : globalThis);
