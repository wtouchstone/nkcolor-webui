// WebGPU candidates for the browser pixel math (user direction, 2026-11-03:
// "for webgpu candidates run tests and let me evaluate if i like them").
//
// Each candidate runs one step on the GPU and compares it with the
// WebAssembly result on the same input. A GPU shader has float32 only and
// its sine, power and logarithm are not correctly rounded, so:
//   - edit-tone, histograms and cml4 use integer arithmetic and tables only,
//     and must match to the byte;
//   - colour-controls and precal-correction use the float32 GPU functions
//     and cannot match; they report how far they are off.
// tools/webgpu_candidates.py loads this page script with the worker and the
// module, runs every candidate on a real frame and writes the images.

(function (root) {
  'use strict';

  const now = () => performance.now();

  async function gpuDevice() {
    if (!navigator.gpu) throw new Error('WebGPU is unavailable in this browser.');
    const adapter = await navigator.gpu.requestAdapter({powerPreference: 'high-performance'});
    if (!adapter) throw new Error('WebGPU has no adapter.');
    const device = await adapter.requestDevice({
      requiredLimits: {
        maxStorageBufferBindingSize: adapter.limits.maxStorageBufferBindingSize,
        maxBufferSize: adapter.limits.maxBufferSize,
      },
    });
    const info = adapter.info || (adapter.requestAdapterInfo ? await adapter.requestAdapterInfo() : {});
    return {device, adapter: [info.vendor, info.architecture, info.description].filter(Boolean).join(' ') || 'unknown'};
  }

  // Bytes as u32 words, padded to a multiple of 4 bytes.
  function words(typed) {
    const bytes = new Uint8Array(typed.buffer, typed.byteOffset, typed.byteLength);
    const padded = new Uint8Array(Math.ceil(bytes.length / 4) * 4 || 4);
    padded.set(bytes);
    return new Uint32Array(padded.buffer);
  }

  function storage(device, typed, extra = 0) {
    const data = words(typed);
    const buffer = device.createBuffer({size: data.byteLength, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST | extra});
    device.queue.writeBuffer(buffer, 0, data);
    return buffer;
  }

  function outputBuffer(device, bytes) {
    return device.createBuffer({size: Math.ceil(bytes / 4) * 4, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC | GPUBufferUsage.COPY_DST});
  }

  function uniform(device, values) {
    const data = new Uint32Array(Math.ceil(values.length / 4) * 4);
    data.set(values);
    const buffer = device.createBuffer({size: data.byteLength, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST});
    device.queue.writeBuffer(buffer, 0, data);
    return buffer;
  }

  async function pipeline(device, code) {
    const module = device.createShaderModule({code});
    const info = module.getCompilationInfo ? await module.getCompilationInfo() : module.compilationInfo ? await module.compilationInfo() : {messages: []};
    const errors = info.messages.filter(message => message.type === 'error');
    if (errors.length) throw new Error(errors.map(message => `${message.lineNum}:${message.linePos} ${message.message}`).join('\n'));
    return device.createComputePipelineAsync({layout: 'auto', compute: {module, entryPoint: 'main'}});
  }

  // Run one dispatch and read back the listed buffers.
  async function dispatch(device, computePipeline, buffers, count, reads) {
    const bindGroup = device.createBindGroup({
      layout: computePipeline.getBindGroupLayout(0),
      entries: buffers.map((buffer, binding) => ({binding, resource: {buffer}})),
    });
    const encoder = device.createCommandEncoder();
    const pass = encoder.beginComputePass();
    pass.setPipeline(computePipeline);
    pass.setBindGroup(0, bindGroup);
    const groups = Math.ceil(count / 256);
    pass.dispatchWorkgroups(Math.min(groups, 65535), Math.ceil(groups / 65535));
    pass.end();
    const staging = reads.map(buffer => {
      const read = device.createBuffer({size: buffer.size, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ});
      encoder.copyBufferToBuffer(buffer, 0, read, 0, buffer.size);
      return read;
    });
    device.queue.submit([encoder.finish()]);
    const results = [];
    for (const read of staging) {
      await read.mapAsync(GPUMapMode.READ);
      results.push(read.getMappedRange().slice(0));
      read.unmap();
      read.destroy();
    }
    return results;
  }

  // The GPU time of one candidate: the first run with its uploads, then the
  // median of five runs with the inputs already on the GPU (dispatch and
  // read back only).
  async function timed(first, again) {
    let started = now();
    const result = await first();
    const firstMs = now() - started;
    const runs = [];
    for (let index = 0; index < 5; index += 1) {
      started = now();
      await again();
      runs.push(now() - started);
    }
    runs.sort((a, b) => a - b);
    return {result, firstMs, steadyMs: runs[2]};
  }

  function cpuTime(run, repeats = 5) {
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

  function compareBytes(expected, found, stride = 4) {
    let differing = 0, maximum = 0, first = null;
    const pixels = Math.floor(expected.length / stride);
    for (let pixel = 0; pixel < pixels; pixel += 1) {
      let any = false;
      for (let channel = 0; channel < stride; channel += 1) {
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

  // ------------------------------------------------------------------ edit

  // The colours where float64 Math.round(.2126 r + .7152 g + .0722 b) is
  // one below the integer rounding (2126 r + 7152 g + 722 b + 5000) / 10000.
  // All of them are exact halves that float64 stores just below .5.
  function lumaHalves() {
    const keys = [];
    for (let r = 0; r < 256; r += 1) for (let g = 0; g < 256; g += 1) for (let b = 0; b < 256; b += 1) {
      const sum = 2126 * r + 7152 * g + 722 * b;
      if (sum % 10000 !== 5000) continue;
      const exact = Math.max(0, Math.min(255, Math.round(.2126 * r + .7152 * g + .0722 * b)));
      if (exact !== Math.min(255, Math.floor((sum + 5000) / 10000))) keys.push((r << 16) | (g << 8) | b);
    }
    return Uint32Array.from(keys);
  }

  // The grading step as one table: byte = clamp(round(value + offset[luma])),
  // the reference expression, for each channel, luma and value.
  function gradeTable(offsets) {
    const table = new Uint8Array(3 * 65536);
    for (let channel = 0; channel < 3; channel += 1) for (let luma = 0; luma < 256; luma += 1) for (let value = 0; value < 256; value += 1) {
      table[channel * 65536 + luma * 256 + value] = Math.max(0, Math.min(255, Math.round(value + offsets[channel][luma])));
    }
    return table;
  }

  const LUMA_WGSL = `
fn luma(r: u32, g: u32, b: u32) -> u32 {
  let sum = 2126u * r + 7152u * g + 722u * b;
  var result = (sum + 5000u) / 10000u;
  if (sum % 10000u == 5000u) {
    let key = (r << 16u) | (g << 8u) | b;
    var low = 0u;
    var high = params.halves;
    loop {
      if (low >= high) { break; }
      let middle = (low + high) / 2u;
      if (halves[middle] < key) { low = middle + 1u; } else { high = middle; }
    }
    if (low < params.halves && halves[low] == key) { result = result - 1u; }
  }
  return min(result, 255u);
}`;

  const EDIT_TONE_WGSL = `
struct Params { count: u32, halves: u32, histograms: u32, unused: u32 };
@group(0) @binding(0) var<storage, read> source: array<u32>;
@group(0) @binding(1) var<storage, read> luts: array<u32>;
@group(0) @binding(2) var<storage, read> grade: array<u32>;
@group(0) @binding(3) var<storage, read> halves: array<u32>;
@group(0) @binding(4) var<storage, read_write> outputPixels: array<u32>;
@group(0) @binding(5) var<storage, read_write> counts: array<atomic<u32>>;
@group(0) @binding(6) var<uniform> params: Params;
${LUMA_WGSL}
fn lutByte(index: u32) -> u32 { return (luts[index >> 2u] >> ((index & 3u) * 8u)) & 255u; }
fn gradeByte(index: u32) -> u32 { return (grade[index >> 2u] >> ((index & 3u) * 8u)) & 255u; }
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
  let pixel = id.x + id.y * 65535u * 256u;
  if (pixel >= params.count) { return; }
  let value = source[pixel];
  if ((value >> 24u) == 0u) { outputPixels[pixel] = 0u; return; }
  let red = lutByte(value & 255u);
  let green = lutByte(256u + ((value >> 8u) & 255u));
  let blue = lutByte(512u + ((value >> 16u) & 255u));
  let y = luma(red, green, blue);
  let r = gradeByte(y * 256u + red);
  let g = gradeByte(65536u + y * 256u + green);
  let b = gradeByte(131072u + y * 256u + blue);
  outputPixels[pixel] = r | (g << 8u) | (b << 16u) | (255u << 24u);
  if (params.histograms != 0u) {
    atomicAdd(&counts[r], 1u);
    atomicAdd(&counts[256u + g], 1u);
    atomicAdd(&counts[512u + b], 1u);
    atomicAdd(&counts[768u + luma(r, g, b)], 1u);
  }
}`;

  // Candidate: the tone curves, the grading and the four histograms of the
  // live Edit image, in one pass. Integers and tables only.
  async function editTone(device, native, math, image, output) {
    const luts = math.outputLuts(output), offsets = math.gradingOffsets(output);
    const expected = new Uint8ClampedArray(image.length), counts = [0, 1, 2, 3].map(() => new Uint32Array(256));
    math.editPixels(image, expected, luts, offsets, output, counts);
    const wasmMs = cpuTime(() => math.editPixels(image, new Uint8ClampedArray(image.length), luts, offsets, output, [0, 1, 2, 3].map(() => new Uint32Array(256))));
    const halves = lumaHalves(), joined = new Uint8Array(768);
    luts.forEach((lut, channel) => joined.set(lut, channel * 256));
    const computePipeline = await pipeline(device, EDIT_TONE_WGSL), pixels = image.length / 4;
    let buffers = null;
    const run = async () => {
      device.queue.writeBuffer(buffers[5], 0, new Uint32Array(1024));
      return dispatch(device, computePipeline, buffers, pixels, [buffers[4], buffers[5]]);
    };
    const timing = await timed(async () => {
      buffers = [storage(device, image), storage(device, joined), storage(device, gradeTable(offsets)), storage(device, halves),
        outputBuffer(device, image.length), outputBuffer(device, 4096), uniform(device, [pixels, halves.length, 1, 0])];
      return run();
    }, run);
    const [pixelsBuffer, countsBuffer] = timing.result;
    const found = new Uint8ClampedArray(pixelsBuffer), foundCounts = new Uint32Array(countsBuffer);
    let histogramsExact = true;
    for (let channel = 0; channel < 4; channel += 1) for (let code = 0; code < 256; code += 1) {
      if (foundCounts[channel * 256 + code] !== counts[channel][code]) histogramsExact = false;
    }
    buffers.forEach(buffer => buffer.destroy());
    return {
      name: 'edit-tone', kind: 'exact', note: 'tone curves, grading and the 4 histograms', ...compareBytes(expected, found), histogramsExact,
      gpuFirstMs: timing.firstMs, gpuSteadyMs: timing.steadyMs, wasmMs, lumaHalves: halves.length,
      expected, found,
    };
  }

  // Candidate: the colour controls (Basic, HSL, LCH curves and the hue
  // curve) in float32 GPU arithmetic. It cannot match; it shows how far.
  const COLOUR_WGSL = `
const PI = 3.141592653589793;
const TAU = 6.283185307179586;
struct Params {
  count: u32, hueOn: u32, hslOn: u32, lightnessCount: u32,
  chromaCount: u32, unused0: u32, unused1: u32, unused2: u32,
  luminance: f32, saturation: f32, vibrance: f32, hueTurn: f32,
};
@group(0) @binding(0) var<storage, read> source: array<u32>;
@group(0) @binding(1) var<storage, read> numbers: array<f32>;
@group(0) @binding(2) var<storage, read> hueTable: array<f32>;
@group(0) @binding(3) var<storage, read_write> outputPixels: array<u32>;
@group(0) @binding(4) var<uniform> params: Params;
// numbers: 0..7 HSL centres, 8..15 gaps, 16..39 HSL values,
// 40..87 lightness (x, y, slope) by 16, 88..135 chroma (x, y, slope) by 16,
// 136.. Lab matrices (rgb to xyz 9, xyz to rgb 9, white 3).
fn fmod(a: f32, b: f32) -> f32 { return a - b * trunc(a / b); }
fn wrap(a: f32) -> f32 { return fmod(fmod(a, TAU) + TAU, TAU); }
fn clamp01(v: f32) -> f32 { return max(0.0, min(1.0, v)); }
fn curve(base: u32, count: u32, x: f32) -> f32 {
  if (x <= numbers[base]) { return numbers[base + 1u]; }
  let last = base + (count - 1u) * 3u;
  if (x >= numbers[last]) { return numbers[last + 1u]; }
  var index = 0u;
  loop { if (numbers[base + (index + 1u) * 3u] >= x) { break; } index = index + 1u; }
  let p = base + index * 3u;
  let q = p + 3u;
  let width = numbers[q] - numbers[p];
  let t = (x - numbers[p]) / width;
  let t2 = t * t;
  let t3 = t2 * t;
  return (2.0 * t3 - 3.0 * t2 + 1.0) * numbers[p + 1u] + (t3 - 2.0 * t2 + t) * width * numbers[p + 2u]
    + (-2.0 * t3 + 3.0 * t2) * numbers[q + 1u] + (t3 - t2) * width * numbers[q + 2u];
}
fn hslMix(lumaIn: f32, chromaIn: f32, angle: f32) -> vec3<f32> {
  let position = wrap(-angle);
  var low = 7u;
  for (var index = 0u; index < 8u; index = index + 1u) { if (numbers[index] <= position) { low = index; } }
  let high = (low + 1u) % 8u;
  let t = wrap(position - numbers[low]) / numbers[8u + low];
  let weightHigh = (1.0 - cos(PI * min(1.0, t))) / 2.0;
  let weightLow = 1.0 - weightHigh;
  let lowValue = numbers[16u + low * 3u];
  let highValue = numbers[16u + high * 3u];
  let lowShift = lowValue * select(numbers[8u + (low + 7u) % 8u], numbers[8u + low], lowValue >= 0.0) * 0.5;
  let highShift = highValue * select(numbers[8u + (high + 7u) % 8u], numbers[8u + high], highValue >= 0.0) * 0.5;
  let x = clamp01(chromaIn / 0.12);
  let fade = x * x * (3.0 - 2.0 * x);
  let hue = (weightLow * lowShift + weightHigh * highShift) * fade;
  let saturation = weightLow * numbers[17u + low * 3u] + weightHigh * numbers[17u + high * 3u];
  let luminance = (weightLow * numbers[18u + low * 3u] + weightHigh * numbers[18u + high * 3u]) * fade;
  return vec3<f32>(clamp01(lumaIn * pow(2.0, luminance)), chromaIn * max(0.0, 1.0 + saturation), angle - hue);
}
fn decode(v: f32) -> f32 { return select(pow((v + 0.055) / 1.055, 2.4), v / 12.92, v <= 0.04045); }
fn encode(v: f32) -> f32 { let c = clamp01(v); return select(1.055 * pow(c, 1.0 / 2.4) - 0.055, c * 12.92, c <= 0.0031308); }
fn labF(t: f32) -> f32 { return select(t / (3.0 * (6.0 / 29.0) * (6.0 / 29.0)) + 4.0 / 29.0, pow(t, 1.0 / 3.0), t > 0.008856451679035631); }
fn labFInverse(t: f32) -> f32 { return select(3.0 * (6.0 / 29.0) * (6.0 / 29.0) * (t - 4.0 / 29.0), t * t * t, t > 6.0 / 29.0); }
fn m(index: u32) -> f32 { return numbers[136u + index]; }
fn byte(v: f32) -> u32 { return u32(floor(clamp01(v) * 255.0 + 0.5)); }
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
  let pixel = id.x + id.y * 65535u * 256u;
  if (pixel >= params.count) { return; }
  let value = source[pixel];
  if ((value >> 24u) == 0u) { outputPixels[pixel] = 0u; return; }
  var r = f32(value & 255u) / 255.0;
  var g = f32((value >> 8u) & 255u) / 255.0;
  var b = f32((value >> 16u) & 255u) / 255.0;
  var luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  let u = r - luma;
  let v = b - luma;
  var chroma = sqrt(u * u + v * v);
  var angle = atan2(v, u) + PI * params.hueTurn;
  var scale = max(0.0, 1.0 + params.saturation);
  scale = scale * max(0.0, 1.0 + params.vibrance * (1.0 - min(1.0, chroma * 2.0)));
  chroma = chroma * scale;
  luma = clamp01(luma + 0.25 * params.luminance);
  if (params.hslOn != 0u) { let mixed = hslMix(luma, chroma, angle); luma = mixed.x; chroma = mixed.y; angle = mixed.z; }
  luma = curve(40u, params.lightnessCount, luma);
  chroma = curve(88u, params.chromaCount, min(1.0, chroma / 1.4142135623730951)) * 1.4142135623730951;
  r = luma + cos(angle) * chroma;
  b = luma + sin(angle) * chroma;
  g = (luma - 0.2126 * r - 0.0722 * b) / 0.7152;
  r = clamp01(r); g = clamp01(g); b = clamp01(b);
  if (params.hueOn != 0u) {
    let l0 = decode(r); let l1 = decode(g); let l2 = decode(b);
    let fx = labF((m(0u) * l0 + m(1u) * l1 + m(2u) * l2) / m(18u));
    let fy = labF((m(3u) * l0 + m(4u) * l1 + m(5u) * l2) / m(19u));
    let fz = labF((m(6u) * l0 + m(7u) * l1 + m(8u) * l2) / m(20u));
    let a = 500.0 * (fx - fy);
    let bb = 200.0 * (fy - fz);
    let turns = fmod(fmod(atan2(bb, a) / TAU, 1.0) + 1.0, 1.0);
    let code = u32(floor(turns * 65536.0 + 0.5)) & 65535u;
    let c = sqrt(a * a + bb * bb);
    let x = labFInverse(fy + c * hueTable[code * 2u] / 500.0) * m(18u);
    let y = labFInverse(fy) * m(19u);
    let z = labFInverse(fy - c * hueTable[code * 2u + 1u] / 200.0) * m(20u);
    r = encode(m(9u) * x + m(10u) * y + m(11u) * z);
    g = encode(m(12u) * x + m(13u) * y + m(14u) * z);
    b = encode(m(15u) * x + m(16u) * y + m(17u) * z);
  }
  outputPixels[pixel] = byte(r) | (byte(g) << 8u) | (byte(b) << 16u) | (255u << 24u);
}`;

  function curveNumbers(points, evaluateSlopes) {
    const slopes = evaluateSlopes(points), values = new Float32Array(48);
    points.slice(0, 16).forEach((point, index) => { values[index * 3] = point[0]; values[index * 3 + 1] = point[1]; values[index * 3 + 2] = slopes[index]; });
    return values;
  }

  async function colourControls(device, native, math, reference, image, output, helpers) {
    // The input of the colour stage: the tone stage with no colour control.
    const luts = math.outputLuts(output), offsets = math.gradingOffsets(output);
    const plain = JSON.parse(JSON.stringify(output));
    Object.assign(plain, {luminance: 0, saturation: 0, vibrance: 0, hue: 0, hsl: {}, lch: {lightness: [[0, 0], [1, 1]], chroma: [[0, 0], [1, 1]], hue: [], hue_offset: 0}});
    const toned = new Uint8ClampedArray(image.length), identityLuts = [0, 1, 2].map(() => Uint8Array.from({length: 256}, (_, code) => code));
    const zeroOffsets = [0, 1, 2].map(() => new Float32Array(256));
    math.editPixels(image, toned, luts, offsets, plain);
    const expected = new Uint8ClampedArray(image.length);
    math.editPixels(toned, expected, identityLuts, zeroOffsets, output);
    const wasmMs = cpuTime(() => {
      const fresh = JSON.parse(JSON.stringify(output));
      fresh.saturation += (Math.random() - 0.5) * 1e-9;
      math.editPixels(toned, new Uint8ClampedArray(image.length), identityLuts, zeroOffsets, fresh);
    }, 3);
    const javascriptMs = cpuTime(() => {
      const fresh = JSON.parse(JSON.stringify(output));
      fresh.saturation += (Math.random() - 0.5) * 1e-9;
      reference.editPixels(toned, new Uint8ClampedArray(image.length), identityLuts, zeroOffsets, fresh);
    }, 3);
    const hsl = helpers.hslValues(output), lch = output.lch, hueOn = !helpers.hueCurveIsIdentity(lch.hue) || !!lch.hue_offset;
    const numbers = new Float32Array(160);
    const centres = helpers.hslCentres;
    numbers.set(centres.centers, 0);
    numbers.set(centres.gaps, 8);
    if (hsl) numbers.set(hsl, 16);
    numbers.set(curveNumbers(lch.lightness, helpers.slopes), 40);
    numbers.set(curveNumbers(lch.chroma, helpers.slopes), 88);
    numbers.set(helpers.labMatrices, 136);
    const table = hueOn ? NkcolorHueCurve.hueTable(lch.hue, lch.hue_offset || 0) : {cosine: new Float64Array(65536), sine: new Float64Array(65536)};
    const pairs = new Float32Array(131072);
    for (let code = 0; code < 65536; code += 1) { pairs[code * 2] = table.cosine[code]; pairs[code * 2 + 1] = table.sine[code]; }
    const params = new Uint32Array(12), floats = new Float32Array(params.buffer);
    params.set([toned.length / 4, hueOn ? 1 : 0, hsl ? 1 : 0, lch.lightness.length, lch.chroma.length]);
    floats.set([output.luminance, output.saturation, output.vibrance, output.hue], 8);
    const computePipeline = await pipeline(device, COLOUR_WGSL), pixels = toned.length / 4;
    let buffers = null;
    const run = () => dispatch(device, computePipeline, buffers, pixels, [buffers[3]]);
    const timing = await timed(async () => {
      buffers = [storage(device, toned), storage(device, numbers), storage(device, pairs), outputBuffer(device, toned.length), uniform(device, params)];
      return run();
    }, run);
    const found = new Uint8ClampedArray(timing.result[0]);
    buffers.forEach(buffer => buffer.destroy());
    return {
      name: 'colour-controls', kind: 'float32', note: 'first render after a colour change; float32 GPU math', ...compareBytes(expected, found),
      gpuFirstMs: timing.firstMs, gpuSteadyMs: timing.steadyMs, wasmMs, javascriptMs, expected, found,
    };
  }

  // ------------------------------------------------------------------ cml4

  const CML4_WGSL = `
struct Params { count: u32, tableLength: u32, atan: u32, sincos: u32, reciprocal: u32, s1Input: u32, s1Clut: u32, s1Output: u32, s2Input: u32, s2Clut: u32, s2Output: u32, unused: u32 };
@group(0) @binding(0) var<storage, read> codes: array<u32>;
@group(0) @binding(1) var<storage, read> tables: array<u32>;
@group(0) @binding(2) var<storage, read> assets: array<u32>;
@group(0) @binding(3) var<storage, read_write> outputPixels: array<u32>;
@group(0) @binding(4) var<storage, read_write> unhandled: array<atomic<u32>>;
@group(0) @binding(5) var<uniform> params: Params;
fn half(packed: u32, index: u32) -> u32 { return select(packed >> 16u, packed & 65535u, (index & 1u) == 0u); }
fn codeWord(index: u32) -> u32 { return half(codes[index >> 1u], index); }
fn tableWord(index: u32) -> u32 { return half(tables[index >> 1u], index); }
fn asset(index: u32) -> u32 { return half(assets[index >> 1u], index); }
fn signedAsset(index: u32) -> i32 { let value = asset(index); return select(i32(value), i32(value) - 65536, value >= 32768u); }
fn axis(value: u32) -> vec2<u32> {
  // value * 0x1f001f + 0x10000 in 64 bits: high word and fraction.
  let a = value * 31u;
  let low = a << 16u;
  let sum = low + a + 65536u;
  var carry = 0u;
  if (sum < low) { carry = 1u; }
  return vec2<u32>((a >> 16u) + carry, sum >> 17u);
}
fn node(base: u32, x: u32, y: u32, z: u32) -> vec3<i32> {
  let start = base + ((x * 32u + y) * 32u + z) * 4u;
  return vec3<i32>(i32(asset(start) >> 1u), i32(asset(start + 1u) >> 1u), i32(asset(start + 2u) >> 1u));
}
fn mixQ15(a: vec3<i32>, b: vec3<i32>, f: i32) -> vec3<i32> { return a + (((b - a) * f) >> vec3<u32>(15u)); }
fn trilinear(base: u32, pixel: vec3<u32>) -> vec3<u32> {
  let ax = axis(pixel.x); let ay = axis(pixel.y); let az = axis(pixel.z);
  let x = ax.x; let y = ay.x; let z = az.x;
  let fx = i32(ax.y); let fy = i32(ay.y); let fz = i32(az.y);
  let x1 = min(x + 1u, 31u); let y1 = min(y + 1u, 31u); let z1 = min(z + 1u, 31u);
  let z0 = mixQ15(mixQ15(node(base, x, y, z), node(base, x1, y, z), fx), mixQ15(node(base, x, y1, z), node(base, x1, y1, z), fx), fy);
  let z1v = mixQ15(mixQ15(node(base, x, y, z1), node(base, x1, y, z1), fx), mixQ15(node(base, x, y1, z1), node(base, x1, y1, z1), fx), fy);
  let result = mixQ15(z0, z1v, fz);
  return vec3<u32>(u32(result.x << 1u) & 65535u, u32(result.y << 1u) & 65535u, u32(result.z << 1u) & 65535u);
}
// (code - 8192) * 65535 * 87384, high word plus bit 31 of the low word.
// 65535 * 87384 = 2^32 + 1431743144.
fn rescale(code: u32) -> i32 {
  let d = code - 8192u;
  let low16 = 1431743144u & 65535u;
  let high16 = 1431743144u >> 16u;
  let a = d * low16;
  let b = d * high16;
  let low = a + (b << 16u);
  var carry = 0u;
  if (low < a) { carry = 1u; }
  let high = d + (b >> 16u) + carry;
  return i32(high + (low >> 31u));
}
fn roundedHypot(a: i32, b: i32) -> u32 {
  let squared = u32(a * a) + u32(b * b);
  var root = u32(floor(sqrt(f32(squared))));
  loop { if (root == 0u || root * root <= squared) { break; } root = root - 1u; }
  loop { if (root >= 65535u || (root + 1u) * (root + 1u) > squared) { break; } root = root + 1u; }
  let rest = squared - root * root;
  return (root + select(0u, 1u, rest > root)) & 65535u;
}
fn hue(a: i32, b: i32) -> u32 {
  if (a == 0 && b > 0) { return 16384u; }
  if (a < 0 && b == 0) { return 32768u; }
  if (a == 0 && b < 0) { return 49152u; }
  if (a == 0 && b == 0) { return 0u; }
  let aa = abs(a); let bb = abs(b);
  let high = max(aa, bb); let low = min(aa, bb);
  let angle = i32(asset(params.atan + u32((low << 13u) / high)));
  let aMajor = aa >= bb;
  var value = 0;
  if (a > 0 && b > 0) { value = select(16384 - angle, angle, aMajor); }
  else if (a < 0 && b > 0) { value = select(16384 + angle, 32768 - angle, aMajor); }
  else if (a < 0 && b < 0) { value = select(49152 - angle, 32768 + angle, aMajor); }
  else if (a > 0 && b < 0) { value = select(49152 + angle, 65536 - angle, aMajor); }
  return u32(value) & 65535u;
}
fn truncQ15(product: i32) -> i32 { return select(product >> 15u, -((-product) >> 15u), product < 0); }
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
  let pixel = id.x + id.y * 65535u * 256u;
  if (pixel >= params.count) { return; }
  let input = pixel * 3u;
  let n = params.tableLength;
  var w = vec3<u32>(
    asset(params.s1Input + tableWord(codeWord(input))),
    asset(params.s1Input + 65536u + tableWord(n + codeWord(input + 1u))),
    asset(params.s1Input + 131072u + tableWord(2u * n + codeWord(input + 2u))));
  w = trilinear(params.s1Clut, w);
  if (w.y < 8192u || w.z < 8192u) { atomicAdd(&unhandled[0], 1u); outputPixels[pixel] = 0xffff00ffu; return; }
  let a = rescale(w.y) - 32768;
  let b = rescale(w.z) - 32768;
  w = vec3<u32>(asset(params.s1Output + w.x), asset(params.s1Output + 65536u + roundedHypot(a, b)), asset(params.s1Output + 131072u + hue(a, b)));
  let l = asset(params.s2Input + w.x);
  let chroma = asset(params.s2Input + 65536u + w.y);
  let h = w.z;
  let used = i32(min(chroma, asset(params.reciprocal + h)));
  let labA = u32(32768 + truncQ15(signedAsset(params.sincos + h * 2u + 1u) * used)) & 65535u;
  let labB = u32(32768 + truncQ15(signedAsset(params.sincos + h * 2u) * used)) & 65535u;
  w = trilinear(params.s2Clut, vec3<u32>(l, labA, labB));
  let red = (asset(params.s2Output + w.x) + 128u) / 257u;
  let green = (asset(params.s2Output + 65536u + w.y) + 128u) / 257u;
  let blue = (asset(params.s2Output + 131072u + w.z) + 128u) / 257u;
  outputPixels[pixel] = red | (green << 8u) | (blue << 16u) | (255u << 24u);
}`;

  // Candidate: Nikon's CML4 colour step. Integers and tables only.
  async function cml4(device, cml4Assets, codes, tables, tableLength, pixelCount, wasmRender, javascriptRender) {
    const expected = wasmRender();
    const wasmMs = cpuTime(wasmRender, 3), javascriptMs = cpuTime(javascriptRender, 3);
    const offsets = [];
    let offset = 0;
    for (const length of cml4Assets.lengths) { offsets.push(offset / 2); offset += length; }
    const computePipeline = await pipeline(device, CML4_WGSL);
    let buffers = null;
    const run = async () => {
      device.queue.writeBuffer(buffers[4], 0, new Uint32Array(4));
      return dispatch(device, computePipeline, buffers, pixelCount, [buffers[3], buffers[4]]);
    };
    const timing = await timed(async () => {
      buffers = [storage(device, codes), storage(device, tables), storage(device, new Uint8Array(cml4Assets.buffer)),
        outputBuffer(device, pixelCount * 4), outputBuffer(device, 16), uniform(device, [pixelCount, tableLength, ...offsets, 0])];
      return run();
    }, run);
    const found = new Uint8ClampedArray(timing.result[0]), unhandled = new Uint32Array(timing.result[1])[0];
    buffers.forEach(buffer => buffer.destroy());
    return {
      name: 'cml4', kind: 'exact', note: 'Nikon CMS colour step', ...compareBytes(expected, found), unhandled,
      gpuFirstMs: timing.firstMs, gpuSteadyMs: timing.steadyMs, wasmMs, javascriptMs, expected, found,
    };
  }

  // ----------------------------------------------------- pre-calibration

  const PRECAL_WGSL = `
struct Params {
  count: u32, nativeMax: u32, tableLength: u32, bounded: u32,
  sourceScale: f32, unused0: f32, unused1: f32, unused2: f32,
  ratios: vec4<f32>, reference: vec4<f32>, low: vec4<f32>, width: vec4<f32>,
  m0: vec4<f32>, m1: vec4<f32>, m2: vec4<f32>, counts: vec4<u32>, identity: vec4<u32>,
};
@group(0) @binding(0) var<storage, read> source: array<u32>;
@group(0) @binding(1) var<storage, read> tables: array<u32>;
@group(0) @binding(2) var<storage, read> curves: array<f32>;
@group(0) @binding(3) var<storage, read_write> outputPixels: array<u32>;
@group(0) @binding(4) var<storage, read_write> codesOut: array<u32>;
@group(0) @binding(5) var<uniform> params: Params;
fn half(packed: u32, index: u32) -> u32 { return select(packed >> 16u, packed & 65535u, (index & 1u) == 0u); }
fn sourceWord(index: u32) -> u32 { return half(source[index >> 1u], index); }
fn tableWord(index: u32) -> u32 { return half(tables[index >> 1u], index); }
// curves: per channel 16 points of (x, y, slope).
fn curve(channel: u32, x: f32) -> f32 {
  let base = channel * 48u;
  let count = params.counts[channel];
  if (x <= curves[base]) { return curves[base + 1u]; }
  let last = base + (count - 1u) * 3u;
  if (x >= curves[last]) { return curves[last + 1u]; }
  var segment = 0u;
  loop { if (segment + 1u >= count || x < curves[base + (segment + 1u) * 3u]) { break; } segment = segment + 1u; }
  segment = min(segment, count - 2u);
  let p = base + segment * 3u;
  let q = p + 3u;
  let width = curves[q] - curves[p];
  let t = (x - curves[p]) / width;
  let t2 = t * t;
  let t3 = t2 * t;
  return ((((2.0 * t3 - 3.0 * t2) + 1.0) * curves[p + 1u] + (((t3 - 2.0 * t2) + t) * width) * curves[p + 2u])
    + (-2.0 * t3 + 3.0 * t2) * curves[q + 1u]) + ((t3 - t2) * width) * curves[q + 2u];
}
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
  let pixel = id.x + id.y * 65535u * 256u;
  if (pixel >= params.count) { return; }
  let maximum = f32(params.nativeMax);
  let floorValue = 1.0 / maximum;
  var relative = vec3<f32>(0.0);
  for (var c = 0u; c < 3u; c = c + 1u) {
    let code = clamp(floor(f32(sourceWord(pixel * 3u + c)) * params.sourceScale * params.ratios[c]), 0.0, maximum);
    let linear = code / maximum;
    let density = -log2(max(floorValue, min(1.0, linear))) * 0.30102999566398120;
    let centered = density - params.reference[c];
    let normalized = (centered - params.low[c]) / params.width[c];
    var curved = normalized;
    if (params.identity[c] == 0u) { curved = curve(c, normalized); }
    relative[c] = select(curved * params.width[c], params.low[c] + curved * params.width[c], params.bounded != 0u);
  }
  var out = vec3<u32>(0u);
  var rows = array<vec4<f32>, 3>(params.m0, params.m1, params.m2);
  for (var c = 0u; c < 3u; c = c + 1u) {
    let row = rows[c];
    let mixed = row.x * relative.x + row.y * relative.y + row.z * relative.z;
    let corrected = exp2(-(mixed + params.reference[c]) * 3.3219280948873623);
    out[c] = u32(clamp(round(clamp(corrected, 0.0, 1.0) * maximum), 0.0, maximum));
  }
  let n = params.tableLength;
  codesOut[pixel * 2u] = out.x | (out.y << 16u);
  codesOut[pixel * 2u + 1u] = out.z;
  let red = (tableWord(out.x) + 128u) / 257u;
  let green = (tableWord(n + out.y) + 128u) / 257u;
  let blue = (tableWord(2u * n + out.z) + 128u) / 257u;
  outputPixels[pixel] = red | (green << 8u) | (blue << 16u) | (255u << 24u);
}`;

  // Candidate: the scan codes at the selected exposures, the pre-calibration
  // curves and matrix, and the table lookup, in float32 GPU arithmetic.
  async function precalCorrection(device, worker, source, model, settings, context) {
    const native = worker.nativeModule();
    const run = () => worker.renderPixels(source, model, {...settings, cms: false}, context, true);
    worker.clearCodes();
    const expected = run();
    const wasmMs = cpuTime(() => { worker.clearCodes(); run(); }, 3);
    const nativeMax = (1 << source.nativeBits) - 1, tableLength = nativeMax + 1;
    const f32 = Math.fround, curves = new Float32Array(144), counts = [], identity = [];
    ['red', 'green', 'blue'].forEach((name, channel) => {
      const points = settings.curves[name].map(point => [f32(point[0]), f32(point[1])]), slopes = worker.curveSlopes(points);
      counts.push(points.length);
      identity.push(worker.curveIsIdentity(points) ? 1 : 0);
      points.slice(0, 16).forEach((point, index) => curves.set([point[0], point[1], slopes[index]], channel * 48 + index * 3));
    });
    const bounds = settings.densityBounds;
    const params = new ArrayBuffer(176), u = new Uint32Array(params), f = new Float32Array(params);
    u.set([source.pixels.length / 3, nativeMax, tableLength, bounds ? 1 : 0]);
    f[4] = f32(nativeMax / 65535);
    f.set(model.selectedExposures.map((value, index) => f32(value / source.capturedExposures[index])), 8);
    f.set(model.finalReference, 12);
    f.set(bounds ? bounds.map(pair => pair[0]) : [0, 0, 0], 16);
    f.set(bounds ? bounds.map(pair => pair[1] - pair[0]) : context.span, 20);
    settings.matrix.forEach((row, index) => f.set(row, 24 + index * 4));
    u.set(counts, 36);
    u.set(identity, 40);
    const computePipeline = await pipeline(device, PRECAL_WGSL), pixels = source.pixels.length / 3;
    let buffers = null;
    const go = () => dispatch(device, computePipeline, buffers, pixels, [buffers[3], buffers[4]]);
    const timing = await timed(async () => {
      const paramsBuffer = device.createBuffer({size: 176, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST});
      device.queue.writeBuffer(paramsBuffer, 0, params);
      buffers = [storage(device, source.pixels), storage(device, model.renderedTables), storage(device, curves),
        outputBuffer(device, pixels * 4), outputBuffer(device, pixels * 8), paramsBuffer];
      return go();
    }, go);
    const found = new Uint8ClampedArray(timing.result[0]), codeWords = new Uint32Array(timing.result[1]);
    const foundCodes = new Uint16Array(pixels * 3);
    for (let pixel = 0; pixel < pixels; pixel += 1) {
      foundCodes[pixel * 3] = codeWords[pixel * 2] & 65535;
      foundCodes[pixel * 3 + 1] = codeWords[pixel * 2] >>> 16;
      foundCodes[pixel * 3 + 2] = codeWords[pixel * 2 + 1] & 65535;
    }
    buffers.forEach(buffer => buffer.destroy());
    return {
      name: 'precal-correction', kind: 'float32', note: 'scan codes, pre-calibration curves and matrix, tables; float32 GPU math', ...compareBytes(expected.rgba, found),
      codes: compareBytes(expected.codes, foundCodes, 3),
      gpuFirstMs: timing.firstMs, gpuSteadyMs: timing.steadyMs, wasmMs, expected: expected.rgba, found,
      native: Boolean(native),
    };
  }

  root.NkcolorWebGpuCandidates = Object.freeze({gpuDevice, editTone, colourControls, cml4, precalCorrection, lumaHalves});
})(globalThis);
