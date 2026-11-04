// The WebGPU renderers of static/gpu-math.js, compared with the exact
// WebAssembly result on one real frame (user direction, 2026-11-03: "for
// webgpu candidates run tests and let me evaluate if i like them"; then
// "render everything with webgpu first, snap in web assembly").
//
// edit-tone and cml4 use integers and tables only and must give the same
// bytes. The colour controls and the pre-calibration correction use the
// GPU's float32 functions and can be one level off; the app replaces their
// image with the exact one. tools/webgpu_candidates.py runs this page.

(function (root) {
  'use strict';

  const now = () => performance.now();

  function compareBytes(expected, found, stride = 4) {
    let differing = 0, maximum = 0, first = null;
    const pixels = Math.floor(expected.length / stride);
    for (let pixel = 0; pixel < pixels; pixel += 1) {
      let any = false;
      for (let channel = 0; channel < Math.min(stride, 3); channel += 1) {
        const index = pixel * stride + channel, difference = Math.abs(expected[index] - found[index]);
        if (difference) {
          any = true;
          if (difference > maximum) maximum = difference;
          if (first === null) first = {pixel, channel, expected: expected[index], found: found[index]};
        }
      }
      if (any) differing += 1;
    }
    return {exact: differing === 0, differing, pixels, maximum, first};
  }

  function cpuTime(run, repeats = 3) {
    run();
    const runs = [];
    for (let index = 0; index < repeats; index += 1) {
      const started = now();
      run();
      runs.push(now() - started);
    }
    runs.sort((a, b) => a - b);
    return runs[Math.floor(repeats / 2)];
  }

  // The first GPU render (with its uploads), then the median of five
  // renders with the inputs already on the GPU.
  async function gpuTime(render) {
    let started = now();
    const result = await render();
    const firstMs = now() - started;
    const runs = [];
    for (let index = 0; index < 5; index += 1) {
      started = now();
      await render();
      runs.push(now() - started);
    }
    runs.sort((a, b) => a - b);
    return {result, gpuFirstMs: firstMs, gpuSteadyMs: runs[2]};
  }

  async function adapterName() {
    const adapter = await navigator.gpu?.requestAdapter({powerPreference: 'high-performance'});
    if (!adapter) return 'none';
    const info = adapter.info || (adapter.requestAdapterInfo ? await adapter.requestAdapterInfo() : {});
    return [info.vendor, info.architecture, info.description].filter(Boolean).join(' ') || 'unknown';
  }

  // Edit: the tone tables and grading only (exact), and the colour controls
  // on the toned image (float32).
  async function edit(renderer, math, image, tone, colour) {
    const luts = math.outputLuts(tone), offsets = math.gradingOffsets(tone);
    const toned = new Uint8ClampedArray(image.length);
    math.editPixels(image, toned, luts, offsets, tone);
    const toneRow = {name: 'edit-tone', note: 'tone curves and grading', kind: 'exact',
      wasmMs: cpuTime(() => math.editPixels(image, new Uint8ClampedArray(image.length), luts, offsets, tone)),
      ...await gpuTime(() => renderer.render(image, luts, offsets, tone))};
    Object.assign(toneRow, compareBytes(toned, toneRow.result), {expected: toned, found: toneRow.result});
    const identity = [0, 1, 2].map(() => Uint8Array.from({length: 256}, (_, code) => code));
    const zero = [0, 1, 2].map(() => new Float32Array(256));
    const expected = new Uint8ClampedArray(image.length);
    math.editPixels(toned, expected, identity, zero, colour);
    const fresh = () => { const value = JSON.parse(JSON.stringify(colour)); value.saturation += (Math.random() - 0.5) * 1e-9; return value; };
    const colourRow = {name: 'colour-controls', note: 'first render after a colour change; float32 GPU math', kind: 'float32',
      wasmMs: cpuTime(() => math.editPixels(toned, new Uint8ClampedArray(image.length), identity, zero, fresh())),
      ...await gpuTime(() => renderer.render(toned, identity, zero, colour))};
    Object.assign(colourRow, compareBytes(expected, colourRow.result), {expected, found: colourRow.result});
    return [toneRow, colourRow];
  }

  // Pre-calibration: CML4 on exact corrected codes (exact), then the whole
  // worker preview with and without CMS (float32 correction).
  async function precal(renderer, worker, source, model, settings, context, cml4) {
    const tableLength = 1 << source.nativeBits, pixelCount = source.width * source.height;
    worker.clearCodes();
    const withCodes = worker.renderPixels(source, model, {...settings, cms: true}, context, true);
    const base = {nativeBits: source.nativeBits, capturedExposures: source.capturedExposures, selectedExposures: model.selectedExposures,
      finalReference: model.finalReference, span: context.span, settings, tables: model.renderedTables,
      identity: worker.isIdentity(settings.curves, settings.matrix), curveSlopes: worker.curveSlopes, curveIsIdentity: worker.curveIsIdentity};
    const rows = [];
    const cml4Row = {name: 'cml4', note: 'Nikon CMS colour step on exact codes', kind: 'exact',
      wasmMs: cpuTime(() => worker.renderCml4Wasm(withCodes.codes, model.renderedTables, tableLength, cml4, pixelCount)),
      javascriptMs: cpuTime(() => worker.renderCml4(withCodes.codes, model.renderedTables, tableLength, cml4, pixelCount), 1),
      ...await gpuTime(() => renderer.render({...base, pixels: withCodes.codes, cml4, codesGiven: true}))};
    Object.assign(cml4Row, compareBytes(withCodes.rgba, cml4Row.result), {expected: withCodes.rgba, found: cml4Row.result});
    rows.push(cml4Row);
    for (const cms of [false, true]) {
      const exact = () => { worker.clearCodes(); return worker.renderPixels(source, model, {...settings, cms}, context); };
      const expected = exact();
      const row = {name: cms ? 'precal-cms' : 'precal-correction', kind: 'float32',
        note: cms ? 'whole worker preview with CMS; float32 correction, exact CML4' : 'scan codes, curves, matrix, tables; float32 correction',
        wasmMs: cpuTime(exact), ...await gpuTime(() => renderer.render({...base, pixels: source.pixels, cml4: cms ? cml4 : null, codesGiven: false}))};
      Object.assign(row, compareBytes(expected, row.result), {expected, found: row.result});
      rows.push(row);
    }
    return rows;
  }

  root.NkcolorWebGpuCandidates = Object.freeze({adapterName, edit, precal, compareBytes});
})(globalThis);
