(function (root) {
  'use strict';

  // Nikon Scan's Hue tab, decoded from NikonScan4.ds
  // (docs/research/32-nikon-hue-editor.md). Mirrors nkcolor.image.curves
  // (hue curve) and nkcolor.output.lch.apply_hue_curve (pixels).
  //
  // A point is [x, v, w]: input hue in turns (0 at +a*, 0.25 yellow, 0.5
  // green, 0.75 blue), height v (output hue moves v / 2 turns), half-width w.
  // The points form a ring. There are no end points.

  const LEGACY_HUE_WIDTH = 0.15;
  const RANGE_STEPS = Object.freeze([1, 2, 3]);

  function normalizeHueCurve(points) {
    let raw = (Array.isArray(points) ? points : []).map(point => point.map(Number));
    if (raw.length && raw.every(point => point.length === 2)) {
      const first = raw[0], last = raw[raw.length - 1];
      if (first[0] === 0 && first[1] === 0.5 && last[0] === 1 && last[1] === 0.5) raw = raw.slice(1, -1);
      raw = raw.map(([x, y]) => [x, 2 * (y - 0.5), LEGACY_HUE_WIDTH]);
    }
    return raw.sort((first, second) => first[0] - second[0]);
  }

  function hueCurveIsIdentity(points) {
    return points.every(point => point[1] === 0);
  }

  // NikonScan4.ds:0x1010c2a0. Raised-cosine bumps; only the two points
  // around x shape it; where both reach, each bump ends at the other point.
  function hueCurveShift(points, x) {
    const count = points.length;
    if (!count) return 0;
    let below = -1;
    while (below + 1 < count && points[below + 1][0] <= x) below += 1;
    const previous = below < 0 ? count - 1 : below;
    const following = below + 1 >= count ? 0 : below + 1;
    const px = points[previous][0] - (below < 0 ? 1 : 0);
    const qx = points[following][0] + (below + 1 >= count ? 1 : 0);
    const [, pv, pw] = points[previous];
    const [, qv, qw] = points[following];
    const dp = x - px, dq = qx - x;
    const reachP = dp < pw, reachQ = dq < qw;
    if (reachP && reachQ) {
      const a = Math.max(px, qx - qw), b = Math.min(qx, px + pw);
      const kp = Math.PI * (pw - (a - px)) / pw / (b - a);
      const kq = Math.PI * (qw - (qx - b)) / qw / (b - a);
      return pv * (1 - Math.cos((b - x) * kp)) / 2 + qv * (1 - Math.cos((x - a) * kq)) / 2;
    }
    if (reachP) return pv * (1 - Math.cos(Math.PI * (pw - dp) / pw)) / 2;
    if (reachQ) return qv * (1 - Math.cos(Math.PI * (qw - dq) / qw)) / 2;
    return 0;
  }

  // NikonScan4.ds:0x1010c637, one table entry: input hue code -> output turns.
  function hueTableTurns(points, code, offset = 0) {
    const x = code / 65536;
    const out = ((x + (hueCurveShift(points, x) - offset) / 2 + 2) % 1);
    return (Math.trunc(65536 * out + 0.5) & 0xffff) / 65536;
  }

  // sRGB D65 <-> CIE Lab, the same constants as nkcolor.output.lch.
  const RGB_TO_XYZ = [
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
  ];
  const WHITE = RGB_TO_XYZ.map(row => row[0] + row[1] + row[2]);
  const XYZ_TO_RGB = invert3(RGB_TO_XYZ);
  const EPSILON = (6 / 29) ** 3;

  function invert3(m) {
    const [[a, b, c], [d, e, f], [g, h, i]] = m;
    const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
    const det = a * A + b * B + c * C;
    return [
      [A / det, -(b * i - c * h) / det, (b * f - c * e) / det],
      [B / det, (a * i - c * g) / det, -(a * f - c * d) / det],
      [C / det, -(a * h - b * g) / det, (a * e - b * d) / det],
    ];
  }
  const decode = v => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  const encode = v => {
    const c = Math.max(0, Math.min(1, v));
    return c <= 0.0031308 ? c * 12.92 : 1.055 * c ** (1 / 2.4) - 0.055;
  };
  const f = t => (t > EPSILON ? Math.cbrt(t) : t / (3 * (6 / 29) ** 2) + 4 / 29);
  const fInverse = t => (t > 6 / 29 ? t ** 3 : 3 * (6 / 29) ** 2 * (t - 4 / 29));

  function rgbToLab(red, green, blue) {
    const linear = [decode(red), decode(green), decode(blue)];
    const [fx, fy, fz] = RGB_TO_XYZ.map((row, index) => f(
      (row[0] * linear[0] + row[1] * linear[1] + row[2] * linear[2]) / WHITE[index],
    ));
    return [fy, 500 * (fx - fy), 200 * (fy - fz)];
  }

  // Lab hue in turns, Nikon's axis: 0 at +a*, 0.25 at +b*.
  function rgbHueTurns(red, green, blue) {
    const [, a, b] = rgbToLab(red, green, blue);
    return ((Math.atan2(b, a) / (2 * Math.PI)) % 1 + 1) % 1;
  }

  // Turn one pixel's Lab hue through the hue table. Keep L* and C*.
  function applyHueCurve(red, green, blue, points, offset = 0) {
    const [fy, a, b] = rgbToLab(red, green, blue);
    const chroma = Math.hypot(a, b);
    const turns = ((Math.atan2(b, a) / (2 * Math.PI)) % 1 + 1) % 1;
    const code = Math.floor(turns * 65536 + 0.5) & 0xffff;
    const angle = hueTableTurns(points, code, offset) * 2 * Math.PI;
    const xyz = [fInverse(fy + chroma * Math.cos(angle) / 500), fInverse(fy), fInverse(fy - chroma * Math.sin(angle) / 200)]
      .map((value, index) => value * WHITE[index]);
    return XYZ_TO_RGB.map(row => encode(row[0] * xyz[0] + row[1] * xyz[1] + row[2] * xyz[2]));
  }

  // applyHueCurve in two steps for whole images. Each step uses the same
  // arithmetic as applyHueCurve, so the composed result is identical.
  // Step 1 depends on the pixel only: it writes L* (as f(Y)), C* and the
  // hue table code into `out`.
  const [[M00, M01, M02], [M10, M11, M12], [M20, M21, M22]] = RGB_TO_XYZ;
  const [[N00, N01, N02], [N10, N11, N12], [N20, N21, N22]] = XYZ_TO_RGB;
  const [W0, W1, W2] = WHITE;

  function hueInput(red, green, blue, out) {
    const l0 = decode(red), l1 = decode(green), l2 = decode(blue);
    const fx = f((M00 * l0 + M01 * l1 + M02 * l2) / W0);
    const fy = f((M10 * l0 + M11 * l1 + M12 * l2) / W1);
    const fz = f((M20 * l0 + M21 * l1 + M22 * l2) / W2);
    const a = 500 * (fx - fy), b = 200 * (fy - fz);
    const turns = ((Math.atan2(b, a) / (2 * Math.PI)) % 1 + 1) % 1;
    out[0] = fy;
    out[1] = Math.hypot(a, b);
    out[2] = Math.floor(turns * 65536 + 0.5) & 0xffff;
    return out;
  }

  // rgbHueTurns for 8-bit codes (red / 255 and so on), with the same
  // arithmetic. The sRGB decode of each code is kept in a table.
  const DECODED_BYTES = Float64Array.from({length: 256}, (_, code) => decode(code / 255));

  function byteHueTurns(red, green, blue) {
    const l0 = DECODED_BYTES[red], l1 = DECODED_BYTES[green], l2 = DECODED_BYTES[blue];
    const fx = f((M00 * l0 + M01 * l1 + M02 * l2) / W0);
    const fy = f((M10 * l0 + M11 * l1 + M12 * l2) / W1);
    const fz = f((M20 * l0 + M21 * l1 + M22 * l2) / W2);
    return ((Math.atan2(200 * (fy - fz), 500 * (fx - fy)) / (2 * Math.PI)) % 1 + 1) % 1;
  }

  // The 8-bit result of encode: Math.round(clamp(encode(v)) * 255). The
  // result rises with v, so a table of the 255 points where it steps up
  // finds it with eight comparisons. A value very near a step point, or a
  // value that is not a number, uses encode itself, so every result is
  // the same as the direct calculation.
  const byteOfLinear = v => Math.round(Math.max(0, Math.min(1, encode(v))) * 255);
  const BYTE_STEPS = (() => {
    const steps = new Float64Array(256);
    steps[0] = -Infinity;
    for (let code = 1; code < 256; code += 1) {
      let low = 0, high = 1;
      for (;;) {
        const middle = (low + high) / 2;
        if (middle === low || middle === high) break;
        if (byteOfLinear(middle) >= code) high = middle;
        else low = middle;
      }
      steps[code] = high;
    }
    return steps;
  })();
  const STEP_GUARD = 1e-12;

  function encodeByte(v) {
    if (!(v > STEP_GUARD && v < 1 - STEP_GUARD)) return byteOfLinear(v);
    let low = 0, high = 255;
    while (low < high) {
      const middle = (low + high + 1) >> 1;
      if (BYTE_STEPS[middle] <= v) low = middle;
      else high = middle - 1;
    }
    if (v - BYTE_STEPS[low] < STEP_GUARD || (low < 255 && BYTE_STEPS[low + 1] - v < STEP_GUARD)) {
      return byteOfLinear(v);
    }
    return low;
  }

  // hueOutput, then the 8-bit result packed as 0xRRGGBB.
  function hueOutputPacked(fy, chroma, cosine, sine) {
    const x = fInverse(fy + chroma * cosine / 500) * W0;
    const y = fInverse(fy) * W1;
    const z = fInverse(fy - chroma * sine / 200) * W2;
    return (encodeByte(N00 * x + N01 * y + N02 * z) << 16)
      | (encodeByte(N10 * x + N11 * y + N12 * z) << 8)
      | encodeByte(N20 * x + N21 * y + N22 * z);
  }

  // The hue table of one curve: the cosine and sine of each output angle.
  function hueTable(points, offset = 0) {
    const cosine = new Float64Array(65536), sine = new Float64Array(65536);
    for (let code = 0; code < 65536; code += 1) {
      const angle = hueTableTurns(points, code, offset) * 2 * Math.PI;
      cosine[code] = Math.cos(angle);
      sine[code] = Math.sin(angle);
    }
    return {cosine, sine};
  }

  // Step 2: keep L* and C*, take the table angle, return to sRGB in `out`.
  function hueOutput(fy, chroma, cosine, sine, out) {
    const x = fInverse(fy + chroma * cosine / 500) * W0;
    const y = fInverse(fy) * W1;
    const z = fInverse(fy - chroma * sine / 200) * W2;
    out[0] = encode(N00 * x + N01 * y + N02 * z);
    out[1] = encode(N10 * x + N11 * y + N12 * z);
    out[2] = encode(N20 * x + N21 * y + N22 * z);
    return out;
  }

  // The graph background (NikonScan4.ds:0x10107865-0x10107a95): an HSV wheel
  // at S 0.667, V 0.753 (channels 64 to 192). At column fraction x and height
  // y (-1 bottom to +1 top) its hue in turns is x + (R*y/3 - O)/2 - 0.0906:
  // the colour a point there makes. Return [r, g, b] bytes.
  function backgroundColor(x, y, range, offset = 0) {
    const turns = (((x + (range * y / 3 - offset) / 2 - 0.543302108 / 6) % 1) + 1) % 1;
    const p = turns * 6, segment = Math.floor(p) % 6, t = p - Math.floor(p);
    const up = 64 + Math.trunc(128 * t), down = 64 + Math.trunc(128 * (1 - t));
    return [
      [192, up, 64], [down, 192, 64], [64, 192, up],
      [64, down, 192], [up, 64, 192], [192, 64, down],
    ][segment];
  }

  root.NkcolorHueCurve = Object.freeze({
    LEGACY_HUE_WIDTH,
    RANGE_STEPS,
    normalizeHueCurve,
    hueCurveIsIdentity,
    hueCurveShift,
    hueTableTurns,
    rgbHueTurns,
    applyHueCurve,
    byteHueTurns,
    hueInput,
    hueTable,
    hueOutput,
    hueOutputPacked,
    encodeByte,
    backgroundColor,
  });
})(typeof globalThis === 'undefined' ? this : globalThis);
