(function (root) {
  'use strict';

  // The browser pixel math in WebAssembly, built from Rust in
  // nkcolor-webui/browser-native (user direction, 2026-11-03). Each export
  // gives the same bytes as its JavaScript reference. The module takes the
  // page's own Math functions, so a sine or a power is the same value in both.
  // A caller uses the module only after a check against the reference passes.
  // The page and the precalibration worker both load this file.

  const WASM_URL = '/static/nkcolor-native.wasm';

  function mathImports() {
    return {
      math: {
        sin: Math.sin,
        cos: Math.cos,
        atan2: Math.atan2,
        hypot: Math.hypot,
        pow: Math.pow,
        cbrt: Math.cbrt,
        log10: Math.log10,
      },
    };
  }

  class NativeModule {
    constructor(exports) {
      this.api = exports;
      this.blocks = new Map();
    }

    // A named block of module memory, kept between calls. It grows when a
    // call needs more.
    block(name, bytes) {
      let entry = this.blocks.get(name);
      if (!entry || entry.bytes < bytes) {
        if (entry) this.api.release(entry.pointer, entry.bytes);
        const size = Math.max(16, bytes);
        const pointer = this.api.allocate(size);
        if (pointer % 8 !== 0) throw new Error('The browser math module returned unaligned memory.');
        entry = {pointer, bytes: size, owner: null};
        this.blocks.set(name, entry);
      }
      return entry;
    }

    // Copy a typed array into a named block; return its address.
    put(name, values, owner = null) {
      const entry = this.block(name, values.byteLength);
      if (owner && entry.owner === owner && entry.length === values.length) return entry.pointer;
      new Uint8Array(this.api.memory.buffer, entry.pointer, values.byteLength)
        .set(new Uint8Array(values.buffer, values.byteOffset, values.byteLength));
      entry.owner = owner;
      entry.length = values.length;
      return entry.pointer;
    }

    view(Type, pointer, length) {
      return new Type(this.api.memory.buffer, pointer, length);
    }

    release() {
      for (const entry of this.blocks.values()) this.api.release(entry.pointer, entry.bytes);
      this.blocks.clear();
    }
  }

  async function instantiate(buffer) {
    if (!buffer || typeof WebAssembly !== 'object') return null;
    const {instance} = await WebAssembly.instantiate(buffer, mathImports());
    const api = instance.exports;
    for (const name of ['memory', 'allocate', 'release', 'edit_pixels', 'precal_correct_codes', 'render_cml4_rgba']) {
      if (!api[name]) throw new Error(`The browser math module has no ${name}.`);
    }
    return new NativeModule(api);
  }

  async function load(fetchBuffer) {
    const buffer = await (fetchBuffer
      ? fetchBuffer(WASM_URL)
      : fetch(WASM_URL).then(response => {
        if (!response.ok) throw new Error(`The browser math module did not load (${response.status}).`);
        return response.arrayBuffer();
      }));
    return instantiate(buffer);
  }

  function writePoints(values, points) {
    values.push(points.length);
    for (const point of points) values.push(point[0], point[1]);
  }

  function equalArrays(first, second) {
    if (first.length !== second.length) return false;
    for (let index = 0; index < first.length; index += 1) {
      if (!Object.is(first[index], second[index])) return false;
    }
    return true;
  }

  // ------------------------------------------------------------ Edit tab

  // The Edit tab's pixel math with the interface of createPixelMath
  // (features/edit-pixels.js). The live image, the histograms and the
  // clipping counts run in the module. A pointer probe (a few pixels), the
  // tone curve helpers and the single-colour controls stay in the reference.
  function createPixelMath(native, reference, helpers) {
    const {curveIsIdentity, hueCurveIsIdentity, hslValues} = helpers;
    const api = native.api;
    const SMALL_IMAGE = 1024;
    const CHANNELS = ['red', 'green', 'blue'];

    function curveGamma(output, channel) {
      const gamma = output.curve_gamma?.[channel];
      return typeof gamma === 'number' && Number.isFinite(gamma) ? gamma : 1;
    }

    function lutParameters(output) {
      const values = [output.temperature, output.balance[0], output.balance[1], output.balance[2], output.contrast, output.brightness];
      for (const name of [...CHANNELS, 'master']) values.push(curveGamma(output, name));
      for (const name of [...CHANNELS, 'master']) writePoints(values, output.curves[name]);
      // The five quick tone sliders come last. They are zeros when the image has none.
      const tones = output.quick_tones ? globalThis.NkcolorEditQuickTones?.values(output) : null;
      values.push(...(tones || [0, 0, 0, 0, 0]));
      return Float64Array.from(values);
    }

    function controlParameters(output) {
      const lch = output.lch, hsl = hslValues(output);
      const hueOn = !hueCurveIsIdentity(lch.hue) || !!lch.hue_offset;
      const lchActive = !curveIsIdentity(lch.lightness) || !curveIsIdentity(lch.chroma) || hueOn;
      const active = output.luminance || output.saturation || output.vibrance || output.hue || hsl || lchActive;
      const values = [active ? 1 : 0, hueOn ? 1 : 0, output.luminance, output.saturation, output.vibrance, output.hue, hsl ? 1 : 0, lch.hue_offset || 0];
      for (let index = 0; index < 24; index += 1) values.push(hsl ? hsl[index] : 0);
      writePoints(values, lch.lightness);
      writePoints(values, lch.chroma);
      values.push(lch.hue.length);
      for (const point of lch.hue) values.push(point[0], point[1], point[2]);
      return Float64Array.from(values);
    }

    const HDR_LUT_LEN = 4096;

    function hdrOutputLuts(output) {
      const parameters = lutParameters(output);
      const out = native.block('hdr luts', 3 * HDR_LUT_LEN * 4).pointer;
      const slopesOut = native.block('hdr slopes', 3 * 4).pointer;
      api.edit_hdr_output_luts(native.put('lut parameters', parameters), parameters.length, out, slopesOut);
      return {
        tables: native.view(Float32Array, out, 3 * HDR_LUT_LEN).slice(),
        topSlopes: native.view(Float32Array, slopesOut, 3).slice(),
      };
    }

    let lastHdrPeak = 0;

    function editPixelsHdr(source, scale, width, height, crop, hdrLuts, gradeOffsets, output, target, histogramCounts = null, knee = 0.90, cachedPeak = 0) {
      if (typeof api.edit_pixels_hdr !== 'function' || typeof api.edit_hdr_output_luts !== 'function') {
        return editPixels(source, target, outputLuts(output), gradeOffsets, output, histogramCounts);
      }
      const controls = controlParameters(output);
      const sourcePointer = native.put('source', source, source);
      const scaleLen = scale && scale.length === width * height ? scale.length : 0;
      const scalePointer = scaleLen ? native.put('hdr scale', scale, scale) : 0;
      const targetPointer = native.block('target', source.length).pointer;
      const hdrPointer = native.put('hdr edit luts', hdrLuts.tables);
      const slopesPointer = native.put('hdr edit slopes', hdrLuts.topSlopes);
      const offsetPointer = native.put('edit offsets', joined(gradeOffsets, Float32Array));
      const controlPointer = native.put('controls', controls);
      const histogramPointer = histogramCounts ? native.block('histograms', 4096).pointer : 0;
      if (histogramCounts) native.view(Uint32Array, histogramPointer, 1024).fill(0);
      const bounds = Array.isArray(crop) && crop.length === 4 ? crop : [0, 0, 1, 1];
      const resolvedKnee = Number.isFinite(Number(knee)) ? Number(knee) : 0.90;
      const resolvedCachedPeak = Number.isFinite(Number(cachedPeak)) ? Number(cachedPeak) : 0;
      lastHdrPeak = api.edit_pixels_hdr(
        sourcePointer, scalePointer, scaleLen,
        width, height,
        Number(bounds[0]) || 0, Number(bounds[1]) || 0, Number(bounds[2]) || 1, Number(bounds[3]) || 1,
        resolvedKnee, resolvedCachedPeak,
        hdrPointer, slopesPointer, offsetPointer, controlPointer, controls.length,
        targetPointer, histogramPointer,
      );
      target.set(native.view(Uint8Array, targetPointer, source.length));
      if (histogramCounts) {
        const counts = native.view(Uint32Array, histogramPointer, 1024);
        for (let channel = 0; channel < 4; channel += 1) {
          for (let code = 0; code < 256; code += 1) histogramCounts[channel][code] += counts[channel * 256 + code];
        }
      }
      return target;
    }

    function lastEditHdrPeak() {
      return lastHdrPeak;
    }

    function outputLuts(output) {
      const parameters = lutParameters(output);
      const out = native.block('luts', 768).pointer;
      api.edit_output_luts(native.put('lut parameters', parameters), parameters.length, out);
      const result = native.view(Uint8Array, out, 768).slice();
      return [result.subarray(0, 256), result.subarray(256, 512), result.subarray(512, 768)];
    }

    function gradingOffsets(output) {
      const parameters = Float64Array.from(['shadows', 'midtones', 'highlights'].flatMap(name => output.grading[name].slice(0, 2)));
      const out = native.block('grading', 768 * 4).pointer;
      api.edit_grading_offsets(native.put('grading parameters', parameters), out);
      const result = native.view(Float32Array, out, 768).slice();
      return [result.subarray(0, 256), result.subarray(256, 512), result.subarray(512, 768)];
    }

    function joined(parts, Type) {
      const result = new Type(768);
      parts.forEach((part, index) => result.set(part, index * 256));
      return result;
    }

    function editPixels(source, target, luts, gradeOffsets, output, histogramCounts = null) {
      if (source.length < SMALL_IMAGE * 4) {
        return reference.editPixels(source, target, luts, gradeOffsets, output, histogramCounts);
      }
      const controls = controlParameters(output);
      // The live base image is one array that is never written, so it stays
      // in module memory until a new array arrives.
      const sourcePointer = native.put('source', source, source);
      const targetPointer = native.block('target', source.length).pointer;
      const lutPointer = native.put('edit luts', joined(luts, Uint8Array));
      const offsetPointer = native.put('edit offsets', joined(gradeOffsets, Float32Array));
      const controlPointer = native.put('controls', controls);
      const histogramPointer = histogramCounts ? native.block('histograms', 4096).pointer : 0;
      if (histogramCounts) native.view(Uint32Array, histogramPointer, 1024).fill(0);
      api.edit_pixels(sourcePointer, targetPointer, source.length, lutPointer, offsetPointer, controlPointer, controls.length, histogramPointer);
      target.set(native.view(Uint8Array, targetPointer, source.length));
      if (histogramCounts) {
        const counts = native.view(Uint32Array, histogramPointer, 1024);
        for (let channel = 0; channel < 4; channel += 1) {
          for (let code = 0; code < 256; code += 1) histogramCounts[channel][code] += counts[channel * 256 + code];
        }
      }
      return target;
    }

    function editPixelsFast(source, target, luts, gradeOffsets, output) {
      if (typeof api.edit_pixels_fast !== 'function' || source.length < SMALL_IMAGE * 4) {
        return editPixels(source, target, luts, gradeOffsets, output);
      }
      const controls = controlParameters(output);
      const sourcePointer = native.put('source', source, source);
      const targetPointer = native.block('target', source.length).pointer;
      const lutPointer = native.put('edit luts', joined(luts, Uint8Array));
      const offsetPointer = native.put('edit offsets', joined(gradeOffsets, Float32Array));
      const controlPointer = native.put('controls', controls);
      api.edit_pixels_fast(sourcePointer, targetPointer, source.length, lutPointer, offsetPointer, controlPointer, controls.length);
      target.set(native.view(Uint8Array, targetPointer, source.length));
      return target;
    }

    function hasColorControls(output) {
      return controlParameters(output)[0] !== 0;
    }

    function counted(name, pixels, length, run) {
      const pixelPointer = native.put('counted pixels', pixels, pixels);
      const out = native.block(name, length * 4).pointer;
      run(pixelPointer, pixels.length, out);
      return native.view(Uint32Array, out, length);
    }

    function countRgbHistograms(pixels) {
      const counts = counted('rgb counts', pixels, 1024, api.edit_rgb_histograms);
      return Object.fromEntries(['red', 'green', 'blue', 'white'].map((name, index) => [name, Array.from(counts.subarray(index * 256, index * 256 + 256))]));
    }

    function countLchHistograms(pixels) {
      const counts = counted('lch counts', pixels, 768, api.edit_lch_histograms);
      return {
        lightness: Array.from(counts.subarray(0, 256)),
        chroma: Array.from(counts.subarray(256, 512)),
        hue: Array.from(counts.subarray(512, 768)),
      };
    }

    function measureClipping(pixels) {
      const values = counted('clipping', pixels, 9, api.edit_clipping);
      return {
        total: values[0],
        shadows: [values[1], values[2], values[3]],
        highlights: [values[4], values[5], values[6]],
        anyShadows: values[7],
        anyHighlights: values[8],
      };
    }

    const sourceHistogramCache = new WeakMap();

    function analyze(pixels, output) {
      let sourceHistograms = sourceHistogramCache.get(pixels);
      if (!sourceHistograms) {
        sourceHistograms = countRgbHistograms(pixels);
        sourceHistogramCache.set(pixels, sourceHistograms);
      }
      const edited = new Uint8ClampedArray(pixels.length);
      editPixels(pixels, edited, outputLuts(output), gradingOffsets(output), output);
      return {
        sourceHistograms,
        liveHistograms: countRgbHistograms(edited),
        lchHistograms: countLchHistograms(edited),
        clipping: measureClipping(edited),
      };
    }

    return Object.freeze({
      ...reference,
      outputLuts,
      hdrOutputLuts,
      gradingOffsets,
      editPixels,
      editPixelsFast,
      hasColorControls,
      editPixelsHdr,
      lastEditHdrPeak,
      measureClipping,
      countRgbHistograms,
      countLchHistograms,
      analyze,
      implementation: 'wasm',
    });
  }

  // Random Edit settings and a test image. The check compares every output
  // of the module with the reference on them.
  function testRandom(seed) {
    let state = seed >>> 0;
    return () => {
      state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
      return state / 4294967296;
    };
  }

  function testCurve(random, count) {
    const points = [[0, random() * 0.1]];
    for (let index = 1; index < count - 1; index += 1) points.push([index / (count - 1), random()]);
    points.push([1, 0.9 + random() * 0.1]);
    return points;
  }

  function testOutputs(defaults) {
    const random = testRandom(7);
    const identity = () => [[0, 0], [1, 1]];
    const copy = value => JSON.parse(JSON.stringify(value));
    const outputs = [copy(defaults)];
    for (let index = 0; index < 6; index += 1) {
      const output = copy(defaults);
      const signed = () => random() * 2 - 1;
      output.temperature = signed() * 0.5;
      output.balance = [signed() * 0.3, signed() * 0.3, signed() * 0.3];
      output.contrast = index % 3 === 0 ? 0 : signed() * 0.5;
      output.brightness = index % 2 === 0 ? 0 : signed() * 0.5;
      output.curves = {red: testCurve(random, 3), green: identity(), blue: testCurve(random, 4), master: testCurve(random, 5)};
      output.curve_gamma = {red: 1, green: 0.6 + random(), blue: 1, master: 0.5 + random() * 2};
      output.grading = {shadows: [random() * 360, signed()], midtones: [random() * 360, signed()], highlights: [random() * 360, signed()]};
      output.luminance = index === 1 ? 0 : signed() * 0.5;
      output.saturation = signed() * 0.5;
      output.vibrance = signed() * 0.5;
      output.hue = index === 2 ? 0 : signed() * 0.2;
      output.hsl = index % 2 ? {red: [signed(), signed(), signed()], blue: [signed(), 0, signed()], aqua: [0, signed(), 0]} : {};
      if (index % 3 !== 1) output.quick_tones = {whites: signed(), highlights: signed(), mids: index === 2 ? 0 : signed(), shadows: signed(), blacks: signed()};
      output.lch = {
        lightness: index === 3 ? identity() : testCurve(random, 4),
        chroma: index === 4 ? identity() : testCurve(random, 3),
        hue: index < 3 ? [] : [[0.1, signed(), 0.15], [0.45, signed(), 0.3], [0.8, signed(), 0.1]],
        hue_offset: index === 5 ? signed() * 0.3 : 0,
      };
      outputs.push(output);
    }
    return outputs;
  }

  function testImage(pixels) {
    const random = testRandom(11), image = new Uint8ClampedArray(pixels * 4);
    for (let index = 0; index < image.length; index += 4) {
      image[index] = Math.floor(random() * 256);
      image[index + 1] = Math.floor(random() * 256);
      image[index + 2] = Math.floor(random() * 256);
      image[index + 3] = index % 97 === 0 ? 0 : 255;
    }
    return image;
  }

  const pause = () => new Promise(resolve => setTimeout(resolve, 0));

  // Null when the module and the reference agree on every output; else the
  // first difference. It yields between settings, so the page never waits
  // long for it.
  async function checkPixelMath(candidate, reference, defaults) {
    const image = testImage(4096);
    for (const [index, output] of testOutputs(defaults).entries()) {
      await pause();
      const where = `edit setting ${index}`;
      const luts = reference.outputLuts(output), offsets = reference.gradingOffsets(output);
      const lutsFound = candidate.outputLuts(output), offsetsFound = candidate.gradingOffsets(output);
      for (let channel = 0; channel < 3; channel += 1) {
        if (!equalArrays(luts[channel], lutsFound[channel])) return `${where}: tone table`;
        if (!equalArrays(offsets[channel], offsetsFound[channel])) return `${where}: grading table`;
      }
      const expected = new Uint8ClampedArray(image.length), found = new Uint8ClampedArray(image.length);
      const expectedCounts = [0, 1, 2, 3].map(() => new Uint32Array(256)), foundCounts = [0, 1, 2, 3].map(() => new Uint32Array(256));
      reference.editPixels(image, expected, luts, offsets, output, expectedCounts);
      await pause();
      candidate.editPixels(image, found, luts, offsets, output, foundCounts);
      await pause();
      if (!equalArrays(expected, found)) return `${where}: pixels`;
      if (!expectedCounts.every((counts, channel) => equalArrays(counts, foundCounts[channel]))) return `${where}: render histograms`;
      if (JSON.stringify(reference.analyze(image, output)) !== JSON.stringify(candidate.analyze(image, output))) return `${where}: histograms`;
    }
    return null;
  }

  root.NkcolorNativeMath = Object.freeze({
    WASM_URL,
    mathImports,
    instantiate,
    load,
    createPixelMath,
    checkPixelMath,
    testOutputs,
    testImage,
    equalArrays,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
