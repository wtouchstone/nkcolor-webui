(function (root) {
  'use strict';

  // WebGPU renderers for the first, fast image of a render (user direction,
  // 2026-11-03: "render everything with webgpu first, snap in web assembly
  // for perfect representation when it's done"). The WebAssembly result
  // always replaces the GPU image; nothing is saved or compared from it.
  //
  // A GPU shader has float32 only, and its sine, power and logarithm are not
  // correctly rounded. The parts built from integers and tables (the Edit
  // tone tables and grading, the table lookup, CML4) give the exact bytes;
  // the colour controls and the pre-calibration correction can be one level
  // off. The page and the precalibration worker both load this file.

  let devicePromise = null;

  // The GPU device, or null when this browser has no WebGPU.
  function device() {
    if (devicePromise) return devicePromise;
    devicePromise = (async () => {
      const gpu = root.navigator?.gpu;
      if (!gpu) return null;
      const adapter = await gpu.requestAdapter({powerPreference: 'high-performance'});
      if (!adapter) return null;
      const result = await adapter.requestDevice({
        requiredLimits: {
          maxStorageBufferBindingSize: adapter.limits.maxStorageBufferBindingSize,
          maxBufferSize: adapter.limits.maxBufferSize,
        },
      });
      result.lost.then(() => { devicePromise = null; });
      return result;
    })().catch(() => null);
    return devicePromise;
  }

  async function supported() {
    return Boolean(await device());
  }

  // Bytes as u32 words, padded to a multiple of 4 bytes.
  function words(typed) {
    if (typed instanceof Uint32Array) return typed;
    const bytes = new Uint8Array(typed.buffer, typed.byteOffset, typed.byteLength);
    if (bytes.byteLength % 4 === 0 && typed.byteOffset % 4 === 0) return new Uint32Array(typed.buffer, typed.byteOffset, typed.byteLength / 4);
    const padded = new Uint8Array(Math.ceil(bytes.length / 4) * 4 || 4);
    padded.set(bytes);
    return new Uint32Array(padded.buffer);
  }

  // A storage buffer that keeps its contents until the owner changes.
  class Slot {
    constructor(gpu, usage) {
      this.gpu = gpu;
      this.usage = usage;
      this.buffer = null;
      this.owner = null;
    }

    write(typed, owner = null) {
      const data = words(typed);
      if (owner && this.owner === owner && this.buffer && this.buffer.size >= data.byteLength) return this.buffer;
      if (!this.buffer || this.buffer.size < data.byteLength) {
        this.buffer?.destroy();
        this.buffer = this.gpu.createBuffer({size: Math.max(16, data.byteLength), usage: this.usage | GPUBufferUsage.COPY_DST});
      }
      this.gpu.queue.writeBuffer(this.buffer, 0, data);
      this.owner = owner;
      return this.buffer;
    }

    sized(bytes) {
      const size = Math.max(16, Math.ceil(bytes / 4) * 4);
      if (!this.buffer || this.buffer.size < size) {
        this.buffer?.destroy();
        this.buffer = this.gpu.createBuffer({size, usage: this.usage});
        this.owner = null;
      }
      return this.buffer;
    }

    destroy() {
      this.buffer?.destroy();
      this.buffer = null;
      this.owner = null;
    }
  }

  async function pipeline(gpu, code) {
    const module = gpu.createShaderModule({code});
    return gpu.createComputePipelineAsync({layout: 'auto', compute: {module, entryPoint: 'main'}});
  }

  // One dispatch over `count` items; read back `bytes` from `output`.
  async function run(gpu, computePipeline, buffers, count, output, bytes, readSlot) {
    const bindGroup = gpu.createBindGroup({
      layout: computePipeline.getBindGroupLayout(0),
      entries: buffers.map((buffer, binding) => ({binding, resource: {buffer}})),
    });
    const encoder = gpu.createCommandEncoder();
    const pass = encoder.beginComputePass();
    pass.setPipeline(computePipeline);
    pass.setBindGroup(0, bindGroup);
    const groups = Math.ceil(count / 256);
    pass.dispatchWorkgroups(Math.min(groups, 65535), Math.ceil(groups / 65535));
    pass.end();
    const read = readSlot.sized(bytes);
    encoder.copyBufferToBuffer(output, 0, read, 0, Math.ceil(bytes / 4) * 4);
    gpu.queue.submit([encoder.finish()]);
    await read.mapAsync(GPUMapMode.READ, 0, Math.ceil(bytes / 4) * 4);
    const result = new Uint8ClampedArray(read.getMappedRange(0, Math.ceil(bytes / 4) * 4).slice(0, bytes));
    read.unmap();
    return result;
  }

  // ---------------------------------------------------------------- Edit

  // The colours where float64 Math.round(.2126 r + .7152 g + .0722 b) is one
  // below the integer rounding (2126 r + 7152 g + 722 b + 5000) / 10000: 769
  // exact halves that float64 stores just below .5.
  let halvesCache = null;
  function lumaHalves() {
    if (halvesCache) return halvesCache;
    const keys = [];
    for (let r = 0; r < 256; r += 1) for (let g = 0; g < 256; g += 1) for (let b = 0; b < 256; b += 1) {
      const sum = 2126 * r + 7152 * g + 722 * b;
      if (sum % 10000 !== 5000) continue;
      const exact = Math.max(0, Math.min(255, Math.round(.2126 * r + .7152 * g + .0722 * b)));
      if (exact !== Math.min(255, Math.floor((sum + 5000) / 10000))) keys.push((r << 16) | (g << 8) | b);
    }
    halvesCache = Uint32Array.from(keys);
    return halvesCache;
  }

  // The grading step as one table: byte = clamp(round(value + offset[luma])),
  // the reference expression, for each channel, luma and value.
  function gradeTable(offsets) {
    const table = new Uint8Array(3 * 65536);
    for (let channel = 0; channel < 3; channel += 1) for (let luma = 0; luma < 256; luma += 1) {
      const offset = offsets[channel][luma], base = channel * 65536 + luma * 256;
      for (let value = 0; value < 256; value += 1) table[base + value] = Math.max(0, Math.min(255, Math.round(value + offset)));
    }
    return table;
  }

  const EDIT_WGSL = `
const PI = 3.141592653589793;
const TAU = 6.283185307179586;
struct Params {
  count: u32, halves: u32, colourOn: u32, hueOn: u32,
  hslOn: u32, lightnessCount: u32, chromaCount: u32, unused: u32,
  luminance: f32, saturation: f32, vibrance: f32, hueTurn: f32,
};
@group(0) @binding(0) var<storage, read> source: array<u32>;
@group(0) @binding(1) var<storage, read> luts: array<u32>;
@group(0) @binding(2) var<storage, read> grade: array<u32>;
@group(0) @binding(3) var<storage, read> halves: array<u32>;
@group(0) @binding(4) var<storage, read> numbers: array<f32>;
@group(0) @binding(5) var<storage, read> hueTable: array<f32>;
@group(0) @binding(6) var<storage, read_write> outputPixels: array<u32>;
@group(0) @binding(7) var<uniform> params: Params;
fn lutByte(index: u32) -> u32 { return (luts[index >> 2u] >> ((index & 3u) * 8u)) & 255u; }
fn gradeByte(index: u32) -> u32 { return (grade[index >> 2u] >> ((index & 3u) * 8u)) & 255u; }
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
}
// numbers: 0..7 HSL centres, 8..15 gaps, 16..39 HSL values,
// 40..87 lightness (x, y, slope) by 16, 88..135 chroma (x, y, slope) by 16,
// 136..156 Lab matrices (rgb to xyz 9, xyz to rgb 9, white 3),
// 160..415 the exact angle and 416..671 the exact chroma of each grey.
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
fn colour(red: u32, green: u32, blue: u32) -> vec3<u32> {
  var r = f32(red) / 255.0;
  var g = f32(green) / 255.0;
  var b = f32(blue) / 255.0;
  var y = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  var chroma = 0.0;
  var angle = 0.0;
  if (red == green && green == blue) {
    // A grey's hue comes from float64 rounding in the exact math; float32
    // rounds differently, so the exact values come from a table.
    chroma = numbers[416u + red];
    angle = numbers[160u + red] + PI * params.hueTurn;
  } else {
    let u = r - y;
    let v = b - y;
    chroma = sqrt(u * u + v * v);
    angle = atan2(v, u) + PI * params.hueTurn;
  }
  var scale = max(0.0, 1.0 + params.saturation);
  scale = scale * max(0.0, 1.0 + params.vibrance * (1.0 - min(1.0, chroma * 2.0)));
  chroma = chroma * scale;
  y = clamp01(y + 0.25 * params.luminance);
  if (params.hslOn != 0u) { let mixed = hslMix(y, chroma, angle); y = mixed.x; chroma = mixed.y; angle = mixed.z; }
  y = curve(40u, params.lightnessCount, y);
  chroma = curve(88u, params.chromaCount, min(1.0, chroma / 1.4142135623730951)) * 1.4142135623730951;
  r = y + cos(angle) * chroma;
  b = y + sin(angle) * chroma;
  g = (y - 0.2126 * r - 0.0722 * b) / 0.7152;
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
    let yy = labFInverse(fy) * m(19u);
    let z = labFInverse(fy - c * hueTable[code * 2u + 1u] / 200.0) * m(20u);
    r = encode(m(9u) * x + m(10u) * yy + m(11u) * z);
    g = encode(m(12u) * x + m(13u) * yy + m(14u) * z);
    b = encode(m(15u) * x + m(16u) * yy + m(17u) * z);
  }
  return vec3<u32>(byte(r), byte(g), byte(b));
}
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
  var rgb = vec3<u32>(gradeByte(y * 256u + red), gradeByte(65536u + y * 256u + green), gradeByte(131072u + y * 256u + blue));
  if (params.colourOn != 0u) { rgb = colour(rgb.x, rgb.y, rgb.z); }
  outputPixels[pixel] = rgb.x | (rgb.y << 8u) | (rgb.z << 16u) | (255u << 24u);
}`;

  // Curve points and their slopes (curve-editor.js), 16 points at most.
  function curveSlopes(points) {
    if (points.length === 2) {
      const slope = (points[1][1] - points[0][1]) / (points[1][0] - points[0][0]);
      return [slope, slope];
    }
    const widths = [], differences = [], result = new Array(points.length).fill(0);
    for (let index = 0; index < points.length - 1; index += 1) {
      widths.push(points[index + 1][0] - points[index][0]);
      differences.push((points[index + 1][1] - points[index][1]) / widths[index]);
    }
    for (let index = 1; index < points.length - 1; index += 1) {
      if (differences[index - 1] * differences[index] > 0) {
        const first = 2 * widths[index] + widths[index - 1], second = widths[index] + 2 * widths[index - 1];
        result[index] = (first + second) / (first / differences[index - 1] + second / differences[index]);
      }
    }
    const endpoint = (w0, w1, d0, d1) => {
      let value = ((2 * w0 + w1) * d0 - w0 * d1) / (w0 + w1);
      if (Math.sign(value) !== Math.sign(d0)) return 0;
      if (Math.sign(d0) !== Math.sign(d1) && Math.abs(value) > Math.abs(3 * d0)) value = 3 * d0;
      return value;
    };
    result[0] = endpoint(widths[0], widths[1], differences[0], differences[1]);
    result[result.length - 1] = endpoint(widths.at(-1), widths.at(-2), differences.at(-1), differences.at(-2));
    return result;
  }

  const TAU = Math.PI * 2;
  const HSL_REFERENCES = [[1, 0, 0], [1, 0.5, 0], [1, 1, 0], [0, 1, 0], [0, 1, 1], [0, 0, 1], [0.5, 0, 1], [1, 0, 1]];
  const HSL_CENTERS = HSL_REFERENCES.map(([r, g, b]) => {
    const luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    return (((-Math.atan2(b - luma, r - luma)) % TAU) + TAU) % TAU;
  });
  const HSL_GAPS = HSL_CENTERS.map((center, index) => (((HSL_CENTERS[(index + 1) % 8] - center) % TAU) + TAU) % TAU);
  const RGB_TO_XYZ = [[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]];
  function invert3(matrix) {
    const [[a, b, c], [d, e, f], [g, h, i]] = matrix, A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g, det = a * A + b * B + c * C;
    return [[A / det, -(b * i - c * h) / det, (b * f - c * e) / det], [B / det, (a * i - c * g) / det, -(a * f - c * d) / det],
      [C / det, -(a * h - b * g) / det, (a * e - b * d) / det]];
  }
  // The exact float64 angle and chroma of each grey (colorControlBase).
  const GREY_ANGLES = new Float32Array(256), GREY_CHROMA = new Float32Array(256);
  for (let code = 0; code < 256; code += 1) {
    const value = code / 255, luma = .2126 * value + .7152 * value + .0722 * value, u = value - luma, v = value - luma;
    GREY_ANGLES[code] = Math.atan2(v, u);
    GREY_CHROMA[code] = Math.hypot(u, v);
  }
  const LAB_MATRICES = [...RGB_TO_XYZ.flat(), ...invert3(RGB_TO_XYZ).flat(), ...RGB_TO_XYZ.map(row => row[0] + row[1] + row[2])];

  function curveNumbers(points) {
    const slopes = curveSlopes(points), values = new Float32Array(48);
    points.slice(0, 16).forEach((point, index) => values.set([point[0], point[1], slopes[index]], index * 3));
    return values;
  }

  function sameValues(first, second) {
    if (!first || first.length !== second.length) return false;
    for (let index = 0; index < first.length; index += 1) if (first[index] !== second[index]) return false;
    return true;
  }

  // The Edit image: tone tables, grading and the colour controls. `helpers`
  // gives hslValues, curveIsIdentity and hueCurveIsIdentity.
  async function createEditRenderer(helpers) {
    const gpu = await device();
    if (!gpu) return null;
    const computePipeline = await pipeline(gpu, EDIT_WGSL);
    const storage = GPUBufferUsage.STORAGE;
    const slots = {
      source: new Slot(gpu, storage), luts: new Slot(gpu, storage), grade: new Slot(gpu, storage), halves: new Slot(gpu, storage),
      numbers: new Slot(gpu, storage), hue: new Slot(gpu, storage), output: new Slot(gpu, storage | GPUBufferUsage.COPY_SRC),
      params: new Slot(gpu, GPUBufferUsage.UNIFORM), read: new Slot(gpu, GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ),
    };
    let gradeKey = null, hueKey = null, busy = false;
    const zeroHue = new Float32Array(4);

    async function render(source, luts, offsets, output) {
      if (busy) return null;
      busy = true;
      try {
        const joined = new Uint8Array(768), flatOffsets = new Float32Array(768);
        luts.forEach((lut, channel) => joined.set(lut, channel * 256));
        offsets.forEach((offset, channel) => flatOffsets.set(offset, channel * 256));
        if (!sameValues(gradeKey, flatOffsets)) {
          slots.grade.write(gradeTable(offsets));
          gradeKey = flatOffsets;
        }
        const lch = output.lch, hsl = helpers.hslValues(output);
        const hueOn = !helpers.hueCurveIsIdentity(lch.hue) || !!lch.hue_offset;
        const lchActive = !helpers.curveIsIdentity(lch.lightness) || !helpers.curveIsIdentity(lch.chroma) || hueOn;
        const colourOn = Boolean(output.luminance || output.saturation || output.vibrance || output.hue || hsl || lchActive);
        const numbers = new Float32Array(672);
        numbers.set(GREY_ANGLES, 160);
        numbers.set(GREY_CHROMA, 416);
        numbers.set(HSL_CENTERS, 0);
        numbers.set(HSL_GAPS, 8);
        if (hsl) numbers.set(hsl, 16);
        numbers.set(curveNumbers(lch.lightness), 40);
        numbers.set(curveNumbers(lch.chroma), 88);
        numbers.set(LAB_MATRICES, 136);
        if (hueOn) {
          const key = JSON.stringify([lch.hue, lch.hue_offset || 0]);
          if (key !== hueKey) {
            const table = root.NkcolorHueCurve.hueTable(lch.hue.map(point => point.slice()), lch.hue_offset || 0);
            const pairs = new Float32Array(131072);
            for (let code = 0; code < 65536; code += 1) { pairs[code * 2] = table.cosine[code]; pairs[code * 2 + 1] = table.sine[code]; }
            slots.hue.write(pairs);
            hueKey = key;
          }
        } else if (!slots.hue.buffer) {
          slots.hue.write(zeroHue);
        }
        const halves = lumaHalves(), pixels = source.length / 4;
        const params = new Uint32Array(12), floats = new Float32Array(params.buffer);
        params.set([pixels, halves.length, colourOn ? 1 : 0, hueOn ? 1 : 0, hsl ? 1 : 0, lch.lightness.length, lch.chroma.length, 0]);
        floats.set([output.luminance || 0, output.saturation || 0, output.vibrance || 0, output.hue || 0], 8);
        const buffers = [
          slots.source.write(source, source), slots.luts.write(joined), slots.grade.buffer, slots.halves.write(halves, halves),
          slots.numbers.write(numbers), slots.hue.buffer, slots.output.sized(source.length), slots.params.write(params),
        ];
        return await run(gpu, computePipeline, buffers, pixels, slots.output.buffer, source.length, slots.read);
      } finally {
        busy = false;
      }
    }

    return Object.freeze({render, destroy: () => Object.values(slots).forEach(slot => slot.destroy())});
  }

  // ------------------------------------------------------ pre-calibration

  const PRECAL_WGSL = `
struct Params {
  count: u32, nativeMax: u32, tableLength: u32, bounded: u32,
  sourceScale: f32, cms: u32, codesGiven: u32, unused: u32,
  ratios: vec4<f32>, reference: vec4<f32>, low: vec4<f32>, width: vec4<f32>,
  m0: vec4<f32>, m1: vec4<f32>, m2: vec4<f32>, counts: vec4<u32>, identity: vec4<u32>,
  assets0: vec4<u32>, assets1: vec4<u32>, assets2: vec4<u32>,
};
@group(0) @binding(0) var<storage, read> source: array<u32>;
@group(0) @binding(1) var<storage, read> tables: array<u32>;
@group(0) @binding(2) var<storage, read> curves: array<f32>;
@group(0) @binding(3) var<storage, read> assets: array<u32>;
@group(0) @binding(4) var<storage, read_write> outputPixels: array<u32>;
@group(0) @binding(5) var<uniform> params: Params;
fn half(packed: u32, index: u32) -> u32 { return select(packed >> 16u, packed & 65535u, (index & 1u) == 0u); }
fn sourceWord(index: u32) -> u32 { return half(source[index >> 1u], index); }
fn tableWord(index: u32) -> u32 { return half(tables[index >> 1u], index); }
fn asset(index: u32) -> u32 { return half(assets[index >> 1u], index); }
fn signedAsset(index: u32) -> i32 { let value = asset(index); return select(i32(value), i32(value) - 65536, value >= 32768u); }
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
fn corrected(pixel: u32) -> vec3<u32> {
  if (params.codesGiven != 0u) { return vec3<u32>(sourceWord(pixel * 3u), sourceWord(pixel * 3u + 1u), sourceWord(pixel * 3u + 2u)); }
  let maximum = f32(params.nativeMax);
  var codes = vec3<f32>(0.0);
  for (var c = 0u; c < 3u; c = c + 1u) {
    codes[c] = clamp(floor(f32(sourceWord(pixel * 3u + c)) * params.sourceScale * params.ratios[c]), 0.0, maximum);
  }
  if (params.counts.w == 0u) { return vec3<u32>(codes); }
  let floorValue = 1.0 / maximum;
  var relative = vec3<f32>(0.0);
  for (var c = 0u; c < 3u; c = c + 1u) {
    let density = -log2(max(floorValue, min(1.0, codes[c] / maximum))) * 0.30102999566398120;
    let normalized = (density - params.reference[c] - params.low[c]) / params.width[c];
    var value = normalized;
    if (params.identity[c] == 0u) { value = curve(c, normalized); }
    relative[c] = select(value * params.width[c], params.low[c] + value * params.width[c], params.bounded != 0u);
  }
  var rows = array<vec4<f32>, 3>(params.m0, params.m1, params.m2);
  var out = vec3<u32>(0u);
  for (var c = 0u; c < 3u; c = c + 1u) {
    let row = rows[c];
    let mixed = row.x * relative.x + row.y * relative.y + row.z * relative.z;
    let linear = exp2(-(mixed + params.reference[c]) * 3.3219280948873623);
    out[c] = u32(clamp(round(clamp(linear, 0.0, 1.0) * maximum), 0.0, maximum));
  }
  return out;
}
fn axis(value: u32) -> vec2<u32> {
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
// (code - 8192) * 65535 * 87384: high word plus bit 31 of the low word.
// 65535 * 87384 = 2^32 + 1431743144. Codes below 8192 do not occur in
// Nikon's tables; the preview reads them as 8192.
fn rescale(code: u32) -> i32 {
  let d = max(code, 8192u) - 8192u;
  let a = d * (1431743144u & 65535u);
  let b = d * (1431743144u >> 16u);
  let low = a + (b << 16u);
  var carry = 0u;
  if (low < a) { carry = 1u; }
  return i32(d + (b >> 16u) + carry + (low >> 31u));
}
fn roundedHypot(a: i32, b: i32) -> u32 {
  let squared = u32(a * a) + u32(b * b);
  var root = u32(floor(sqrt(f32(squared))));
  loop { if (root == 0u || root * root <= squared) { break; } root = root - 1u; }
  loop { if (root >= 65535u || (root + 1u) * (root + 1u) > squared) { break; } root = root + 1u; }
  return (root + select(0u, 1u, squared - root * root > root)) & 65535u;
}
fn hue(a: i32, b: i32) -> u32 {
  if (a == 0 && b > 0) { return 16384u; }
  if (a < 0 && b == 0) { return 32768u; }
  if (a == 0 && b < 0) { return 49152u; }
  if (a == 0 && b == 0) { return 0u; }
  let aa = abs(a); let bb = abs(b);
  let high = max(aa, bb); let low = min(aa, bb);
  let angle = i32(asset(params.assets0.x + u32((low << 13u) / high)));
  let aMajor = aa >= bb;
  var value = 0;
  if (a > 0 && b > 0) { value = select(16384 - angle, angle, aMajor); }
  else if (a < 0 && b > 0) { value = select(16384 + angle, 32768 - angle, aMajor); }
  else if (a < 0 && b < 0) { value = select(49152 - angle, 32768 + angle, aMajor); }
  else if (a > 0 && b < 0) { value = select(49152 + angle, 65536 - angle, aMajor); }
  return u32(value) & 65535u;
}
fn truncQ15(product: i32) -> i32 { return select(product >> 15u, -((-product) >> 15u), product < 0); }
// assets0: atan, sincos, reciprocal, s1Input; assets1: s1Clut, s1Output,
// s2Input, s2Clut; assets2: s2Output (offsets in 16-bit words).
fn cml4(rendered: vec3<u32>) -> vec3<u32> {
  var w = vec3<u32>(asset(params.assets0.w + rendered.x), asset(params.assets0.w + 65536u + rendered.y), asset(params.assets0.w + 131072u + rendered.z));
  w = trilinear(params.assets1.x, w);
  let a = rescale(w.y) - 32768;
  let b = rescale(w.z) - 32768;
  w = vec3<u32>(asset(params.assets1.y + w.x), asset(params.assets1.y + 65536u + roundedHypot(a, b)), asset(params.assets1.y + 131072u + hue(a, b)));
  let l = asset(params.assets1.z + w.x);
  let chroma = asset(params.assets1.z + 65536u + w.y);
  let h = w.z;
  let used = i32(min(chroma, asset(params.assets0.z + h)));
  let labA = u32(32768 + truncQ15(signedAsset(params.assets0.y + h * 2u + 1u) * used)) & 65535u;
  let labB = u32(32768 + truncQ15(signedAsset(params.assets0.y + h * 2u) * used)) & 65535u;
  w = trilinear(params.assets1.w, vec3<u32>(l, labA, labB));
  return vec3<u32>(asset(params.assets2.x + w.x), asset(params.assets2.x + 65536u + w.y), asset(params.assets2.x + 131072u + w.z));
}
@compute @workgroup_size(256)
fn main(@builtin(global_invocation_id) id: vec3<u32>) {
  let pixel = id.x + id.y * 65535u * 256u;
  if (pixel >= params.count) { return; }
  let codes = corrected(pixel);
  let n = params.tableLength;
  var value = vec3<u32>(tableWord(codes.x), tableWord(n + codes.y), tableWord(2u * n + codes.z));
  if (params.cms != 0u) { value = cml4(value); }
  let rgb = (value + vec3<u32>(128u)) / vec3<u32>(257u);
  outputPixels[pixel] = rgb.x | (rgb.y << 8u) | (rgb.z << 16u) | (255u << 24u);
}`;

  // The pre-calibration image: scan codes at the selected exposures, the
  // pre-calibration curves and matrix, the rendered tables and, with CMS,
  // CML4. With codesGiven the source holds corrected codes already.
  async function createPrecalRenderer() {
    const gpu = await device();
    if (!gpu) return null;
    const computePipeline = await pipeline(gpu, PRECAL_WGSL);
    const storage = GPUBufferUsage.STORAGE;
    const slots = {
      source: new Slot(gpu, storage), tables: new Slot(gpu, storage), curves: new Slot(gpu, storage), assets: new Slot(gpu, storage),
      output: new Slot(gpu, storage | GPUBufferUsage.COPY_SRC), params: new Slot(gpu, GPUBufferUsage.UNIFORM),
      read: new Slot(gpu, GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ),
    };
    const f32 = Math.fround, empty = new Uint16Array(8);
    let busy = false;

    // job: {pixels, nativeBits, capturedExposures, selectedExposures,
    // finalReference, span, settings, tables, cml4 ({buffer, lengths}) or
    // null, codesGiven, identity}
    async function render(job) {
      if (busy) return null;
      busy = true;
      try {
        const settings = job.settings, nativeMax = (1 << job.nativeBits) - 1, pixels = job.pixels.length / 3;
        const curves = new Float32Array(144), counts = [0, 0, 0, job.identity ? 0 : 1], identity = [0, 0, 0, 0];
        ['red', 'green', 'blue'].forEach((name, channel) => {
          const points = settings.curves[name].map(point => [f32(point[0]), f32(point[1])]);
          const slopes = job.curveSlopes(points);
          counts[channel] = points.length;
          identity[channel] = job.curveIsIdentity(points) ? 1 : 0;
          points.slice(0, 16).forEach((point, index) => curves.set([point[0], point[1], slopes[index]], channel * 48 + index * 3));
        });
        const bounds = settings.densityBounds;
        const params = new ArrayBuffer(224), u = new Uint32Array(params), f = new Float32Array(params);
        u.set([pixels, nativeMax, nativeMax + 1, bounds ? 1 : 0]);
        f[4] = f32(nativeMax / 65535);
        u.set([job.cml4 ? 1 : 0, job.codesGiven ? 1 : 0], 5);
        if (!job.codesGiven) {
          f.set(job.selectedExposures.map((value, index) => f32(value / job.capturedExposures[index])), 8);
          f.set(job.finalReference, 12);
          f.set(bounds ? bounds.map(pair => pair[0]) : [0, 0, 0], 16);
          f.set(bounds ? bounds.map(pair => pair[1] - pair[0]) : job.span, 20);
          settings.matrix.forEach((row, index) => f.set(row, 24 + index * 4));
        }
        u.set(counts, 36);
        u.set(identity, 40);
        if (job.cml4) {
          let offset = 0;
          const offsets = job.cml4.lengths.map(length => { const start = offset / 2; offset += length; return start; });
          u.set(offsets.slice(0, 4), 44);
          u.set(offsets.slice(4, 8), 48);
          u.set([offsets[8], 0, 0, 0], 52);
        }
        const buffers = [
          slots.source.write(job.pixels, job.pixels), slots.tables.write(job.tables, job.tables), slots.curves.write(curves),
          job.cml4 ? slots.assets.write(new Uint8Array(job.cml4.buffer), job.cml4.buffer) : (slots.assets.buffer || slots.assets.write(empty)),
          slots.output.sized(pixels * 4), slots.params.write(new Uint32Array(params)),
        ];
        return await run(gpu, computePipeline, buffers, pixels, slots.output.buffer, pixels * 4, slots.read);
      } finally {
        busy = false;
      }
    }

    return Object.freeze({render, destroy: () => Object.values(slots).forEach(slot => slot.destroy())});
  }

  root.NkcolorGpuMath = Object.freeze({device, supported, createEditRenderer, createPrecalRenderer, lumaHalves, gradeTable});
})(typeof globalThis === 'undefined' ? this : globalThis);
