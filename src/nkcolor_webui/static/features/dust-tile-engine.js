(function (global) {
  'use strict';

  const DETECT_LONG_EDGE = 2000;
  const PAINT_SEED_BAR = 2.25;
  const PAINT_GROW_FLOOR = 1.30;
  const AUTO_REFINE_SEED_BAR = 2.6;
  const AUTO_REFINE_GROW_FLOOR = 1.55;
  const PAINT_MIN_PIXEL_EXCESS = 0.015;
  const PAINT_COARSE_UP_EXCESS = 0.018;

  const K11 = [-5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5];
  const NEG_K11 = [5, 4, 3, 2, 1, 0, -1, -2, -3, -4, -5];
  const HALF11 = [-2, -2, -1, -1, 0, 0, 0, 1, 1, 2, 2];
  const NEG_HALF11 = [2, 2, 1, 1, 0, 0, 0, -1, -1, -2, -2];
  const ZERO11 = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];

  // Eight integer 11-tap ridge kernels closed under D4 (quarter-turns and flips).
  const RIDGE_KERNELS = [
    [K11, ZERO11, 0, 2],
    [ZERO11, K11, 2, 0],
    [K11, K11, 2, -2],
    [K11, NEG_K11, 2, 2],
    [K11, HALF11, -1, 2],
    [K11, NEG_HALF11, 1, 2],
    [HALF11, K11, 2, -1],
    [NEG_HALF11, K11, 2, 1],
  ];

  function _refineStrides(coarseStride) {
    if (coarseStride <= 1) return [1];
    if (coarseStride === 2) return [1, 2];
    return [1, 2, coarseStride];
  }

  function _ridgeD4At(dens, rh, rw, sy, sx) {
    const rhMax = rh - 1;
    const rwMax = rw - 1;
    const inv = 1.0 / 11.0;
    let best = -Infinity;
    for (let a = 0; a < 8; a++) {
      const [dxs, dys, fx, fy] = RIDGE_KERNELS[a];
      let c = 0.0, l = 0.0, r = 0.0;
      for (let k = 0; k < 11; k++) {
        const x = sx + dxs[k];
        const y = sy + dys[k];
        const cx = x < 0 ? 0 : (x > rwMax ? rwMax : x);
        const cy = y < 0 ? 0 : (y > rhMax ? rhMax : y);
        const lx = (x + fx) < 0 ? 0 : ((x + fx) > rwMax ? rwMax : (x + fx));
        const ly = (y + fy) < 0 ? 0 : ((y + fy) > rhMax ? rhMax : (y + fy));
        const rx = (x - fx) < 0 ? 0 : ((x - fx) > rwMax ? rwMax : (x - fx));
        const ry = (y - fy) < 0 ? 0 : ((y - fy) > rhMax ? rhMax : (y - fy));
        c += dens[cy * rw + cx];
        l += dens[ly * rw + lx];
        r += dens[ry * rw + rx];
      }
      const cl = c - l;
      const cr = c - r;
      const rv = (cl < cr ? cl : cr) * inv;
      if (rv > best) best = rv;
    }
    return best;
  }

  function _unpaintedMadSigma(excess, localPaint, rh, rw, sy, sx, baseSigma, unpBuf) {
    let cnt = 0;
    for (let dy = -12; dy <= 12; dy += 3) {
      const yy = Math.max(0, Math.min(rh - 1, sy + dy)) * rw;
      for (let dx = -12; dx <= 12; dx += 3) {
        const xx = Math.max(0, Math.min(rw - 1, sx + dx));
        const idx = yy + xx;
        if (!localPaint[idx]) {
          unpBuf[cnt++] = excess[idx];
        }
      }
    }
    if (cnt < 24) return baseSigma;
    const med = _quickMedian(unpBuf, cnt);
    for (let k = 0; k < cnt; k++) unpBuf[k] = Math.abs(unpBuf[k] - med);
    const uSig = Math.max(_quickMedian(unpBuf, cnt) * 1.4826, AUTO_MIN_SIGMA);
    const cap = uSig * 1.10;
    return baseSigma < cap ? baseSigma : cap;
  }
  const AUTO_SEED_BAR = 5.3;
  const AUTO_GROW_FLOOR = 2.15;
  const AUTO_MIN_EXCESS = 0.056;
  const AUTO_FLAT_MIN_EXCESS = 0.040;
  const AUTO_MIN_SIGMA = 0.012;
  const AUTO_FLAT_CEIL = 0.015;
  const AUTO_FLAT_BOOST = 0.80;
  const AUTO_TEXTURE_FLOOR = 0.016;
  const AUTO_TEXTURE_GAIN = 85.0;
  const AUTO_TEXTURE_CAP = 0.065;
  const AUTO_CROWD_SCORE_THR = 3.2;
  const AUTO_CROWD_FLOOR = 0.018;
  const AUTO_CROWD_GAIN = 30.0;
  const AUTO_MAX_BUSY_SC = 0.040;
  const AUTO_MAX_BUSY_FLAT = 0.060;
  const AUTO_NBR_RADIUS_S2 = 24;
  const AUTO_NBR_TEX_FLOOR = 0.015;
  const AUTO_PIN_TEX = 0.013;
  const AUTO_PIN_DARK_BG = 0.48;
  const AUTO_PIN_EX_DARK = 0.105;
  const AUTO_PIN_EX_LIGHT = 0.170;
  const AUTO_PIN_SC = 7.8;
  const TINY_PIN_SEED_EX = 0.08;
  const TINY_PIN_Z1_MIN = 7.5;
  const TINY_PIN_EX_MIN = 0.22;
  const TINY_PIN_BG_STD17_MAX = 0.018;
  const TINY_PIN_BG_STD49_MAX = 0.025;
  const TINY_PIN_RING_RATIO_MAX = 0.60;
  const TINY_PIN_BG_LO = 0.30;
  const TINY_PIN_MAD_FLOOR = 0.012;
  const AUTO_PIN_SIG = 0.038;
  const AUTO_PIN_BUSY = 0.016;
  const DMAX_MARGIN = 0.15;

  function _boxMeanReplicate(src, rh, rw, radius) {
    const n = rh * rw;
    const out = new Float32Array(n);
    if (n === 0) return out;
    const invWin = 1.0 / (2 * radius + 1);
    const tmp = new Float64Array(n);
    for (let y = 0; y < rh; y++) {
      const row = y * rw;
      let acc = 0.0;
      for (let d = -radius; d <= radius; d++) {
        const x = d < 0 ? 0 : (d >= rw ? rw - 1 : d);
        acc += src[row + x];
      }
      tmp[row] = acc * invWin;
      for (let x = 1; x < rw; x++) {
        const xOut = x - 1 - radius < 0 ? 0 : (x - 1 - radius >= rw ? rw - 1 : x - 1 - radius);
        const xIn = x + radius < 0 ? 0 : (x + radius >= rw ? rw - 1 : x + radius);
        acc += src[row + xIn] - src[row + xOut];
        tmp[row + x] = acc * invWin;
      }
    }
    for (let x = 0; x < rw; x++) {
      let acc = 0.0;
      for (let d = -radius; d <= radius; d++) {
        const y = d < 0 ? 0 : (d >= rh ? rh - 1 : d);
        acc += tmp[y * rw + x];
      }
      out[x] = acc * invWin;
      for (let y = 1; y < rh; y++) {
        const yOut = y - 1 - radius < 0 ? 0 : (y - 1 - radius >= rh ? rh - 1 : y - 1 - radius);
        const yIn = y + radius < 0 ? 0 : (y + radius >= rh ? rh - 1 : y + radius);
        acc += tmp[yIn * rw + x] - tmp[yOut * rw + x];
        out[y * rw + x] = acc * invWin;
      }
    }
    return out;
  }

  function _boxStdReplicate(src, rh, rw, radius) {
    const n = rh * rw;
    const out = new Float32Array(n);
    if (n === 0) return out;
    const m1 = _boxMeanReplicate(src, rh, rw, radius);
    const sq = new Float32Array(n);
    for (let i = 0; i < n; i++) sq[i] = src[i] * src[i];
    const m2 = _boxMeanReplicate(sq, rh, rw, radius);
    for (let i = 0; i < n; i++) {
      const v = m2[i] - m1[i] * m1[i];
      out[i] = v > 0 ? Math.sqrt(v) : 0;
    }
    return out;
  }

  /**
   * Convert a tile pixel (tx, ty) in [0..width, 0..height] to whole-canvas
   * normalized raw scan coordinates [rx, ry] in [0..1].
   */
  function tilePixelToRawNorm(tx, ty, meta) {
    const [ox0, oy0] = meta.oriented_rect;
    let ox = ox0 + tx;
    let oy = oy0 + ty;
    const ow = meta.oriented_width;
    const oh = meta.oriented_height;
    const fullW = meta.full_width;
    const fullH = meta.full_height;
    const q = ((meta.quarter_turns || 0) % 4 + 4) % 4;

    if (meta.flip_vertical) oy = oh - oy;
    if (meta.flip_horizontal) ox = ow - ox;

    let rx, ry;
    if (q === 0) {
      rx = ox; ry = oy;
    } else if (q === 1) {
      rx = fullW - oy; ry = ox;
    } else if (q === 2) {
      rx = fullW - ox; ry = fullH - oy;
    } else {
      rx = oy; ry = fullH - ox;
    }
    return [
      Math.max(0, Math.min(1, rx / fullW)),
      Math.max(0, Math.min(1, ry / fullH)),
    ];
  }

  /**
   * Convert whole-canvas normalized raw scan coordinates [rx, ry] in [0..1]
   * to tile pixel coordinates [tx, ty] (may lie outside [0..width, 0..height]).
   */
  function rawNormToTilePixel(rxNorm, ryNorm, meta) {
    const fullW = meta.full_width;
    const fullH = meta.full_height;
    const rx = rxNorm * fullW;
    const ry = ryNorm * fullH;
    const ow = meta.oriented_width;
    const oh = meta.oriented_height;
    const q = ((meta.quarter_turns || 0) % 4 + 4) % 4;

    let ox, oy;
    if (q === 0) {
      ox = rx; oy = ry;
    } else if (q === 1) {
      ox = ry; oy = fullW - rx;
    } else if (q === 2) {
      ox = fullW - rx; oy = fullH - ry;
    } else {
      ox = fullH - ry; oy = rx;
    }

    if (meta.flip_horizontal) ox = ow - ox;
    if (meta.flip_vertical) oy = oh - oy;

    const [ox0, oy0] = meta.oriented_rect;
    return [ox - ox0, oy - oy0];
  }

  /**
   * Parse the binary tile packet:
   * [u32 BE headerLen][JSON header][rgb JPEG bytes][u16 LE density bytes][optional packed auto_mask bits]
   */
  function parseTilePacket(arrayBuffer) {
    const view = new DataView(arrayBuffer);
    const headerLen = view.getUint32(0, false);
    const headerText = new TextDecoder('utf-8').decode(
      new Uint8Array(arrayBuffer, 4, headerLen)
    );
    const meta = JSON.parse(headerText);
    const rgbOffset = 4 + headerLen;
    const rgbBytes = new Uint8Array(arrayBuffer, rgbOffset, meta.rgb_bytes);
    const densityOffset = rgbOffset + meta.rgb_bytes;
    const densityCopy = arrayBuffer.slice(densityOffset, densityOffset + meta.density_bytes);
    const densityU16 = new Uint16Array(densityCopy);
    const autoMaskLen = Number(meta.auto_mask_bytes || 0);
    let autoMask = null;
    if (autoMaskLen > 0) {
      const maskOffset = densityOffset + meta.density_bytes;
      const packed = new Uint8Array(arrayBuffer, maskOffset, autoMaskLen);
      const totalPx = Number(meta.width) * Number(meta.height);
      autoMask = new Uint8Array(totalPx);
      for (let i = 0; i < totalPx; i++) {
        autoMask[i] = (packed[i >> 3] >> (7 - (i & 7))) & 1;
      }
    }
    return {
      meta,
      rgbBlob: new Blob([rgbBytes], {type: 'image/jpeg'}),
      densityU16,
      autoMask,
      autoMaskModel: meta.auto_mask_model || 'heuristic',
    };
  }

  function _stampDiskGroup(setTargets, clearTargets, width, height, cx, cy, radius) {
    const y0 = Math.max(0, Math.floor(cy - radius));
    const y1 = Math.min(height - 1, Math.ceil(cy + radius));
    const x0 = Math.max(0, Math.floor(cx - radius));
    const x1 = Math.min(width - 1, Math.ceil(cx + radius));
    if (y1 < y0 || x1 < x0) return false;
    const r2 = radius * radius;
    let touched = false;
    for (let y = y0; y <= y1; y++) {
      const dy = y - cy;
      const dy2 = dy * dy;
      const row = y * width;
      for (let x = x0; x <= x1; x++) {
        const dx = x - cx;
        if (dx * dx + dy2 <= r2) {
          const idx = row + x;
          for (let k = 0; k < setTargets.length; k++) setTargets[k][idx] = 1;
          for (let k = 0; k < clearTargets.length; k++) clearTargets[k][idx] = 0;
          touched = true;
        }
      }
    }
    return touched;
  }

  /**
   * Rasterize all whole-canvas strokes overlapping this tile (or its padded filter
   * surround ``dw x dh``) in exact chronological order, matching
   * ``optical_heal.rasterize_layered_strokes``.
   */
  function rasterizeTileStrokes(strokes, meta) {
    const width = meta.width;
    const height = meta.height;
    const dw = meta.density_width || width;
    const dh = meta.density_height || height;
    const padL = meta.pad_left || 0;
    const padT = meta.pad_top || 0;
    const total = dw * dh;

    const addLight = new Uint8Array(total);
    const addDark = new Uint8Array(total);
    const rawAdd = new Uint8Array(total);
    const detectErase = new Uint8Array(total);
    const lightErase = new Uint8Array(total);
    const darkErase = new Uint8Array(total);
    const longEdge = Math.max(meta.full_width || width, meta.full_height || height);
    let anyLight = false;
    let anyDark = false;
    let anyRaw = false;
    let anyErase = false;

    for (const stroke of strokes || []) {
      const pts = stroke?.points;
      if (!Array.isArray(pts) || !pts.length) continue;
      const radius = Math.max(1.0, (Number(stroke.size) || 0.004) * longEdge * 0.5);
      const isErase = Boolean(stroke.erase);
      const isRaw = !isErase && Boolean(stroke.raw);
      const isDark = !isErase && !isRaw && stroke.polarity === 'dark';
      // Shift by (padL - 0.5, padT - 0.5) so integer padded pixel indices align
      // with optical_heal pixel centers under flips and quarter-turns.
      const mapped = pts.map(([rx, ry]) => {
        const [tx, ty] = rawNormToTilePixel(rx, ry, meta);
        return [tx + padL - 0.5, ty + padT - 0.5];
      });
      if (mapped.length === 1) mapped.push(mapped[0]);

      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      for (const [x, y] of mapped) {
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
      }
      if (maxX + radius < 0 || minX - radius >= dw || maxY + radius < 0 || minY - radius >= dh) {
        continue;
      }

      const setTargets = isErase
        ? [detectErase, lightErase, darkErase]
        : isRaw
          ? [rawAdd]
          : isDark
            ? [addDark]
            : [addLight];
      const clearTargets = isErase
        ? [addLight, addDark, rawAdd]
        : isRaw
          ? []
          : isDark
            ? [darkErase]
            : [lightErase];

      for (let i = 0; i < mapped.length - 1; i++) {
        const [ax, ay] = mapped[i];
        const [bx, by] = mapped[i + 1];
        const len = Math.hypot(bx - ax, by - ay);
        const steps = Math.max(1, Math.floor(len / Math.max(radius * 0.5, 1)) + 1);
        for (let s = 0; s <= steps; s++) {
          const t = s / steps;
          const cx = ax + (bx - ax) * t;
          const cy = ay + (by - ay) * t;
          const touched = _stampDiskGroup(setTargets, clearTargets, dw, dh, cx, cy, radius);
          if (touched) {
            if (isErase) anyErase = true;
            else if (isRaw) anyRaw = true;
            else if (isDark) anyDark = true;
            else anyLight = true;
          }
        }
      }
    }
    return {
      addLight,
      addDark,
      rawAdd,
      erase: detectErase,
      detectErase,
      lightErase,
      darkErase,
      anyLight,
      anyDark,
      anyRaw,
      anyErase,
      padded: true,
    };
  }

  function _quickMedian(arr, len) {
    // Insertion sort on tiny window or built-in sort on small array (< 81).
    const sub = arr.subarray(0, len);
    sub.sort();
    return sub[len >> 1];
  }

  function _rawGridOrientation(meta) {
    const dw = meta.density_width || meta.width || 1;
    const dh = meta.density_height || meta.height || 1;
    const ow = meta.oriented_width || meta.full_width || dw;
    const oh = meta.oriented_height || meta.full_height || dh;
    const fw = meta.full_width || ow;
    const fh = meta.full_height || oh;
    const q = ((meta.quarter_turns || 0) % 4 + 4) % 4;
    let rawOriginOx = 0, rawOriginOy = 0, dirX = 1, dirY = 1;
    if (q === 1) {
      rawOriginOx = 0; rawOriginOy = fw - 1; dirX = 1; dirY = -1;
    } else if (q === 2) {
      rawOriginOx = fw - 1; rawOriginOy = fh - 1; dirX = -1; dirY = -1;
    } else if (q === 3) {
      rawOriginOx = fh - 1; rawOriginOy = 0; dirX = -1; dirY = 1;
    }
    if (meta.flip_horizontal) {
      rawOriginOx = ow - 1 - rawOriginOx;
      dirX = -dirX;
    }
    if (meta.flip_vertical) {
      rawOriginOy = oh - 1 - rawOriginOy;
      dirY = -dirY;
    }
    return {ow, oh, rawOriginOx, rawOriginOy, dirX, dirY};
  }

  function _refineComponentAtStride(
    densityU16, meta, queue, qt, minX, minY, maxX, maxY, stride, winBuf, madBuf, outMask, sign,
    seedBar = PAINT_SEED_BAR, growFloor = PAINT_GROW_FLOOR, brushHint = true
  ) {
    const dw = meta.density_width || meta.width;
    const dh = meta.density_height || meta.height;
    const scale = ((meta.density_max || 4.0) / 65535.0) * (sign < 0 ? -1.0 : 1.0);
    const {dirX, dirY} = _rawGridOrientation(meta);

    const roiPad = 16 * stride;
    const rx0 = Math.max(0, minX - roiPad);
    const ry0 = Math.max(0, minY - roiPad);
    const rx1 = Math.min(dw, maxX + roiPad + 1);
    const ry1 = Math.min(dh, maxY + roiPad + 1);
    const rw = Math.max(1, Math.ceil((rx1 - rx0) / stride));
    const rh = Math.max(1, Math.ceil((ry1 - ry0) / stride));
    const startX = dirX > 0 ? rx0 : rx1 - 1;
    const startY = dirY > 0 ? ry0 : ry1 - 1;
    const dens = new Float32Array(rw * rh);
    for (let sy = 0; sy < rh; sy++) {
      const srcY = Math.max(0, Math.min(dh - 1, startY + dirY * sy * stride));
      const srcRow = srcY * dw;
      const dstRow = sy * rw;
      for (let sx = 0; sx < rw; sx++) {
        const srcX = Math.max(0, Math.min(dw - 1, startX + dirX * sx * stride));
        dens[dstRow + sx] = densityU16[srcRow + srcX] * scale;
      }
    }

    // Separable 9x9 grey opening at this stride scale.
    const rFoot = 4;
    const tmp = new Float32Array(rw * rh);
    const eroded = new Float32Array(rw * rh);
    const opened = new Float32Array(rw * rh);
    for (let y = 0; y < rh; y++) {
      const row = y * rw;
      for (let x = 0; x < rw; x++) {
        let m = Infinity;
        const a = Math.max(0, x - rFoot), b = Math.min(rw - 1, x + rFoot);
        for (let k = a; k <= b; k++) { const v = dens[row + k]; if (v < m) m = v; }
        tmp[row + x] = m;
      }
    }
    for (let y = 0; y < rh; y++) {
      const a = Math.max(0, y - rFoot), b = Math.min(rh - 1, y + rFoot);
      for (let x = 0; x < rw; x++) {
        let m = Infinity;
        for (let k = a; k <= b; k++) { const v = tmp[k * rw + x]; if (v < m) m = v; }
        eroded[y * rw + x] = m;
      }
    }
    for (let y = 0; y < rh; y++) {
      const row = y * rw;
      for (let x = 0; x < rw; x++) {
        let m = -Infinity;
        const a = Math.max(0, x - rFoot), b = Math.min(rw - 1, x + rFoot);
        for (let k = a; k <= b; k++) { const v = eroded[row + k]; if (v > m) m = v; }
        tmp[row + x] = m;
      }
    }
    for (let y = 0; y < rh; y++) {
      const a = Math.max(0, y - rFoot), b = Math.min(rh - 1, y + rFoot);
      for (let x = 0; x < rw; x++) {
        let m = -Infinity;
        for (let k = a; k <= b; k++) { const v = tmp[k * rw + x]; if (v > m) m = v; }
        opened[y * rw + x] = m;
      }
    }

    // Excess = density - max(median_9x9, grey_opening_9x9).
    const med9 = new Float32Array(rw * rh);
    const excess = new Float32Array(rw * rh);
    for (let y = 0; y < rh; y++) {
      const row = y * rw;
      for (let x = 0; x < rw; x++) {
        let n = 0;
        for (let dy = -4; dy <= 4; dy += 2) {
          const yy = Math.max(0, Math.min(rh - 1, y + dy)) * rw;
          for (let dx = -4; dx <= 4; dx += 2) {
            const xx = Math.max(0, Math.min(rw - 1, x + dx));
            winBuf[n++] = dens[yy + xx];
          }
        }
        const med = _quickMedian(winBuf, n);
        med9[row + x] = med;
        const bg = med > opened[row + x] ? med : opened[row + x];
        excess[row + x] = dens[row + x] - bg;
      }
    }

    // Mark which stride-cells overlap the painted component (in padded coords).
    const localPaint = new Uint8Array(rw * rh);
    for (let i = 0; i < qt; i++) {
      const cur = queue[i];
      const py = (cur / dw) | 0;
      const px = cur - py * dw;
      const sx = Math.min(rw - 1, Math.floor(((px - startX) * dirX) / stride));
      const sy = Math.min(rh - 1, Math.floor(((py - startY) * dirY) / stride));
      if (sx >= 0 && sy >= 0) localPaint[sy * rw + sx] = 1;
    }

    // Score = signal / unpainted-surround MAD(excess) over painted stride-cells.
    const score = new Float32Array(rw * rh);
    const sigmaMap = new Float32Array(rw * rh);
    sigmaMap.fill(AUTO_MIN_SIGMA);
    const unpBuf = new Float32Array(81);
    const seeds = [];
    for (let sy = 0; sy < rh; sy++) {
      for (let sx = 0; sx < rw; sx++) {
        const si = sy * rw + sx;
        if (!localPaint[si]) continue;

        let sum = 0;
        for (let dy = -1; dy <= 1; dy++) {
          const yy = Math.max(0, Math.min(rh - 1, sy + dy)) * rw;
          for (let dx = -1; dx <= 1; dx++) {
            const xx = Math.max(0, Math.min(rw - 1, sx + dx));
            sum += excess[yy + xx];
          }
        }
        const avg = sum / 9.0;
        const rawEx = excess[si];
        let signal = avg;
        if (stride === 1 && rawEx > 0) {
          let s0 = 0, s90 = 0, s45 = 0, s135 = 0;
          for (let d = -3; d <= 3; d++) {
            const xh = Math.max(0, Math.min(rw - 1, sx + d));
            const yv = Math.max(0, Math.min(rh - 1, sy + d));
            const xneg = Math.max(0, Math.min(rw - 1, sx - d));
            s0 += excess[sy * rw + xh];
            s90 += excess[yv * rw + sx];
            s45 += excess[yv * rw + xh];
            s135 += excess[yv * rw + xneg];
          }
          const lineMax = Math.max(s0, s90, s45, s135) / 7.0;
          signal = Math.max(avg, lineMax * 1.35);
        } else if (stride > 1 && rawEx > 0) {
          let s0 = 0, s90 = 0, s45 = 0, s135 = 0;
          for (let d = -2; d <= 2; d++) {
            const xh = Math.max(0, Math.min(rw - 1, sx + d));
            const yv = Math.max(0, Math.min(rh - 1, sy + d));
            const xneg = Math.max(0, Math.min(rw - 1, sx - d));
            s0 += excess[sy * rw + xh];
            s90 += excess[yv * rw + sx];
            s45 += excess[yv * rw + xh];
            s135 += excess[yv * rw + xneg];
          }
          const lineMax = Math.max(s0, s90, s45, s135) / 5.0;
          signal = Math.max(avg, lineMax * 1.25);
        }

        let mn = 0;
        for (let dy = -9; dy <= 9; dy += 3) {
          const yy = Math.max(0, Math.min(rh - 1, sy + dy)) * rw;
          for (let dx = -9; dx <= 9; dx += 3) {
            const xx = Math.max(0, Math.min(rw - 1, sx + dx));
            madBuf[mn++] = excess[yy + xx];
          }
        }
        const med = _quickMedian(madBuf, mn);
        for (let k = 0; k < mn; k++) madBuf[k] = Math.abs(madBuf[k] - med);
        const baseSigma = Math.max(_quickMedian(madBuf, mn) * 1.4826, AUTO_MIN_SIGMA);
        const sigma = _unpaintedMadSigma(excess, localPaint, rh, rw, sy, sx, baseSigma, unpBuf);
        const sc = signal / sigma;
        sigmaMap[si] = sigma;
        score[si] = sc;
        if (sc >= seedBar && (dens[si] - opened[si]) >= PAINT_MIN_PIXEL_EXCESS) seeds.push(si);
      }
    }

    const doRidge = stride === 1 && brushHint;
    if (!seeds.length && !doRidge) return false;

    const grown = new Uint8Array(rw * rh);
    let anyGrown = false;
    if (seeds.length) {
      const gq = [];
      for (const s of seeds) {
        if (!grown[s]) { grown[s] = 1; anyGrown = true; gq.push(s); }
      }
      let head = 0;
      while (head < gq.length) {
        const cur = gq[head++];
        const sy = (cur / rw) | 0;
        const sx = cur - sy * rw;
        for (let dy = -1; dy <= 1; dy++) {
          const ny = sy + dy;
          if (ny < 0 || ny >= rh) continue;
          const rowOff = ny * rw;
          for (let dx = -1; dx <= 1; dx++) {
            if (dx === 0 && dy === 0) continue;
            const nx = sx + dx;
            if (nx < 0 || nx >= rw) continue;
            const nb = rowOff + nx;
            if (
              !grown[nb]
              && localPaint[nb]
              && score[nb] >= growFloor
              && (dens[nb] - opened[nb]) >= PAINT_MIN_PIXEL_EXCESS
            ) {
              grown[nb] = 1;
              gq.push(nb);
            }
          }
        }
      }
    }

    // D4-symmetric 8-angle ridge pass + 1-px gap bridge for thin hairs under brush hints.
    if (doRidge) {
      const rNorm = new Float32Array(rw * rh);
      const rSeeds = [];
      for (let sy = 0; sy < rh; sy++) {
        for (let sx = 0; sx < rw; sx++) {
          const si = sy * rw + sx;
          if (!localPaint[si]) continue;
          const rn = _ridgeD4At(dens, rh, rw, sy, sx) / sigmaMap[si];
          rNorm[si] = rn;
          if (rn >= 1.60 && (dens[si] - opened[si]) >= 0.015 && (dens[si] - med9[si]) >= 0.010) {
            rSeeds.push(si);
          }
        }
      }
      if (rSeeds.length) {
        const rVis = new Uint8Array(rw * rh);
        const rQueue = [];
        for (const s of rSeeds) {
          if (rVis[s]) continue;
          rVis[s] = 1;
          rQueue.length = 0;
          rQueue.push(s);
          let head = 0;
          let cMinX = rw, cMaxX = 0, cMinY = rh, cMaxY = 0;
          let touchesGrown = false;
          while (head < rQueue.length) {
            const cur = rQueue[head++];
            const sy = (cur / rw) | 0;
            const sx = cur - sy * rw;
            if (sx < cMinX) cMinX = sx;
            if (sx > cMaxX) cMaxX = sx;
            if (sy < cMinY) cMinY = sy;
            if (sy > cMaxY) cMaxY = sy;
            if (grown[cur]) touchesGrown = true;
            const y0 = sy > 0 ? sy - 1 : 0;
            const y1 = sy + 1 < rh ? sy + 1 : rh - 1;
            const x0 = sx > 0 ? sx - 1 : 0;
            const x1 = sx + 1 < rw ? sx + 1 : rw - 1;
            for (let ny = y0; ny <= y1; ny++) {
              const rowOff = ny * rw;
              for (let nx = x0; nx <= x1; nx++) {
                const nb = rowOff + nx;
                if (
                  !rVis[nb]
                  && localPaint[nb]
                  && rNorm[nb] >= 0.95
                  && (dens[nb] - opened[nb]) >= 0.012
                  && (dens[nb] - med9[nb]) >= 0.005
                ) {
                  rVis[nb] = 1;
                  rQueue.push(nb);
                }
              }
            }
          }
          const cbw = cMaxX - cMinX + 1;
          const cbh = cMaxY - cMinY + 1;
          const carea = rQueue.length;
          const elong = (cbw * cbw + cbh * cbh) / Math.max(1, carea);
          if ((Math.max(cbw, cbh) >= 8 && elong >= 3.8) || touchesGrown) {
            for (let i = 0; i < rQueue.length; i++) grown[rQueue[i]] = 1;
            anyGrown = true;
          }
        }
      }
      if (anyGrown) {
        const dil = new Uint8Array(rw * rh);
        for (let sy = 0; sy < rh; sy++) {
          const y0 = sy > 0 ? sy - 1 : 0;
          const y1 = sy + 1 < rh ? sy + 1 : rh - 1;
          for (let sx = 0; sx < rw; sx++) {
            const x0 = sx > 0 ? sx - 1 : 0;
            const x1 = sx + 1 < rw ? sx + 1 : rw - 1;
            let hit = false;
            for (let ny = y0; ny <= y1 && !hit; ny++) {
              const rowOff = ny * rw;
              for (let nx = x0; nx <= x1; nx++) {
                if (grown[rowOff + nx]) { hit = true; break; }
              }
            }
            if (hit) dil[sy * rw + sx] = 1;
          }
        }
        for (let sy = 0; sy < rh; sy++) {
          const y0 = sy > 0 ? sy - 1 : 0;
          const y1 = sy + 1 < rh ? sy + 1 : rh - 1;
          for (let sx = 0; sx < rw; sx++) {
            const si = sy * rw + sx;
            if (grown[si] || !localPaint[si]) continue;
            if ((dens[si] - opened[si]) < 0.014 || (rNorm[si] < 0.65 && score[si] < 1.05)) continue;
            const x0 = sx > 0 ? sx - 1 : 0;
            const x1 = sx + 1 < rw ? sx + 1 : rw - 1;
            let allOn = true;
            for (let ny = y0; ny <= y1 && allOn; ny++) {
              const rowOff = ny * rw;
              for (let nx = x0; nx <= x1; nx++) {
                if (!dil[rowOff + nx]) { allOn = false; break; }
              }
            }
            if (allOn) grown[si] = 1;
          }
        }
      }
    }

    if (!anyGrown) return false;
    for (let i = 0; i < qt; i++) {
      const cur = queue[i];
      const py = (cur / dw) | 0;
      const px = cur - py * dw;
      const sx = Math.min(rw - 1, Math.floor(((px - startX) * dirX) / stride));
      const sy = Math.min(rh - 1, Math.floor(((py - startY) * dirY) / stride));
      if (sx < 0 || sy < 0) continue;
      const si = sy * rw + sx;
      if (!grown[si]) continue;
      if (stride === 1) {
        outMask[cur] = 1;
      } else {
        const fullD = densityU16[cur] * scale;
        const bg = dens[si] - excess[si];
        if (fullD - bg >= PAINT_COARSE_UP_EXCESS) {
          outMask[cur] = 1;
        }
      }
    }
    return true;
  }

  function _refineBinaryLayer(densityU16, meta, add, strides, sign) {
    const dw = meta.density_width || meta.width;
    const dh = meta.density_height || meta.height;
    const refined = new Uint8Array(dw * dh);
    if (!add) return refined;
    const visited = new Uint8Array(dw * dh);
    const queue = new Int32Array(dw * dh);
    const winBuf = new Float32Array(81);
    const madBuf = new Float32Array(121);

    for (let idx = 0; idx < dw * dh; idx++) {
      if (!add[idx] || visited[idx]) continue;

      let qh = 0, qt = 0;
      queue[qt++] = idx;
      visited[idx] = 1;
      let minX = dw, minY = dh, maxX = 0, maxY = 0;
      while (qh < qt) {
        const cur = queue[qh++];
        const y = (cur / dw) | 0;
        const x = cur - y * dw;
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
        if (x > 0 && add[cur - 1] && !visited[cur - 1]) { visited[cur - 1] = 1; queue[qt++] = cur - 1; }
        if (x + 1 < dw && add[cur + 1] && !visited[cur + 1]) { visited[cur + 1] = 1; queue[qt++] = cur + 1; }
        if (y > 0 && add[cur - dw] && !visited[cur - dw]) { visited[cur - dw] = 1; queue[qt++] = cur - dw; }
        if (y + 1 < dh && add[cur + dw] && !visited[cur + dw]) { visited[cur + dw] = 1; queue[qt++] = cur + dw; }
      }

      for (const stride of strides) {
        _refineComponentAtStride(
          densityU16, meta, queue, qt, minX, minY, maxX, maxY, stride, winBuf, madBuf, refined, sign,
          PAINT_SEED_BAR, PAINT_GROW_FLOOR, true
        );
      }
    }
    return refined;
  }

  /**
   * Multi-scale client-side edge-snapping refinement matching
   * ``optical_heal.combine_polarity_masks`` + ``refine_painted_mask``.
   * Accepts either the object returned by ``rasterizeTileStrokes`` or
   * separate layer arrays, plus optional ``detectedMask`` (padded ``dw x dh``
   * or visible ``width x height``). Returns visible ``width x height`` masks.
   */
  function refineTileMask(densityU16, meta, addLightOrState, addDark, erase, rawAdd, detectedMask) {
    const width = meta.width;
    const height = meta.height;
    const dw = meta.density_width || width;
    const dh = meta.density_height || height;
    const padL = meta.pad_left || 0;
    const padT = meta.pad_top || 0;
    const totalPadded = dw * dh;

    let lightSrc = addLightOrState;
    let darkSrc = addDark;
    let rawSrc = rawAdd;
    let detectEr = erase;
    let lightEr = erase;
    let darkEr = erase;
    let detMask = detectedMask || null;
    if (addLightOrState && typeof addLightOrState === 'object' && !(addLightOrState instanceof Uint8Array)) {
      lightSrc = addLightOrState.addLight;
      darkSrc = addLightOrState.addDark;
      rawSrc = addLightOrState.rawAdd;
      detectEr = addLightOrState.detectErase || addLightOrState.erase || null;
      lightEr = addLightOrState.lightErase || addLightOrState.erase || null;
      darkEr = addLightOrState.darkErase || addLightOrState.erase || null;
      if (!detMask && addLightOrState.detectedMask) detMask = addLightOrState.detectedMask;
    }

    const toPadded = (arr) => {
      if (!arr) return null;
      if (arr.length === totalPadded) return arr;
      if (arr.length === width * height) {
        const out = new Uint8Array(totalPadded);
        for (let ty = 0; ty < height; ty++) {
          out.set(arr.subarray(ty * width, (ty + 1) * width), (ty + padT) * dw + padL);
        }
        return out;
      }
      return arr;
    };

    const pAddLight = toPadded(lightSrc);
    const pAddDark = toPadded(darkSrc);
    const pRawAdd = toPadded(rawSrc);
    const pDetectEr = toPadded(detectEr);
    const pLightEr = toPadded(lightEr);
    const pDarkEr = toPadded(darkEr);
    const pDet = toPadded(detMask);

    const coarseStride = Math.max(
      1,
      Math.round(Math.max(meta.full_width || width, meta.full_height || height) / DETECT_LONG_EDGE)
    );
    const strides = _refineStrides(coarseStride);

    const lightPadded = pAddLight ? _refineBinaryLayer(densityU16, meta, pAddLight, strides, 1) : null;
    const darkPadded = pAddDark ? _refineBinaryLayer(densityU16, meta, pAddDark, strides, -1) : null;

    const visCount = width * height;
    const mask = new Uint8Array(visCount);
    const lightMask = new Uint8Array(visCount);
    const darkMask = new Uint8Array(visCount);

    for (let ty = 0; ty < height; ty++) {
      const pRow = (ty + padT) * dw + padL;
      const vRow = ty * width;
      for (let tx = 0; tx < width; tx++) {
        const pi = pRow + tx;
        const vi = vRow + tx;
        const detOn = pDet && pDet[pi] && !(pDetectEr && pDetectEr[pi]);
        const lightOn = lightPadded && lightPadded[pi] && !(pLightEr && pLightEr[pi]);
        const rawOn = pRawAdd && pRawAdd[pi];
        const darkOn = darkPadded && darkPadded[pi] && !(pDarkEr && pDarkEr[pi]);
        if (detOn || lightOn || rawOn) {
          lightMask[vi] = 1;
          mask[vi] = 1;
        }
        if (darkOn) {
          darkMask[vi] = 1;
          mask[vi] = 1;
        }
      }
    }
    return {mask, lightMask, darkMask};
  }

  /**
   * Fast client-side harmonic inpaint fill on a copy of cleanRGB ImageData.
   * Seeds masked pixels inward from clean neighbors, then runs 16 Gauss-Seidel
   * Laplace relaxation passes only over the masked pixels (< 3 ms).
   */
  function inpaintTileRGB(cleanImageData, mask) {
    const width = cleanImageData.width;
    const height = cleanImageData.height;
    const out = new ImageData(
      new Uint8ClampedArray(cleanImageData.data),
      width,
      height
    );
    const data = out.data;

    // Grow by 2-px Manhattan L1 cross (2x MORPH_CROSS 3x3), matching optical_heal.heal skirt dilation.
    const n = width * height;
    const fillMask = new Uint8Array(n);
    const masked = [];
    for (let y = 0; y < height; y++) {
      const row = y * width;
      for (let x = 0; x < width; x++) {
        if (!mask[row + x]) continue;
        for (let dy = -2; dy <= 2; dy++) {
          const ny = y + dy;
          if (ny < 0 || ny >= height) continue;
          const maxDx = 2 - Math.abs(dy);
          const nRow = ny * width;
          for (let dx = -maxDx; dx <= maxDx; dx++) {
            const nx = x + dx;
            if (nx >= 0 && nx < width) {
              const nb = nRow + nx;
              if (!fillMask[nb]) {
                fillMask[nb] = 1;
                masked.push(nb);
              }
            }
          }
        }
      }
    }
    if (!masked.length) return out;

    const R = new Float32Array(n);
    const G = new Float32Array(n);
    const B = new Float32Array(n);
    const filled = new Uint8Array(n);
    for (let i = 0; i < n; i++) {
      if (!fillMask[i]) {
        const p = i << 2;
        R[i] = data[p];
        G[i] = data[p + 1];
        B[i] = data[p + 2];
        filled[i] = 1;
      }
    }

    // Pass 1: BFS inward from clean boundary to initialize every masked pixel
    // AND record each masked pixel's nearest clean boundary pixel (for grain transplant).
    const nearX = new Int32Array(n);
    const nearY = new Int32Array(n);
    for (let i = 0; i < n; i++) {
      if (!fillMask[i]) {
        const y = (i / width) | 0;
        nearX[i] = i - y * width;
        nearY[i] = y;
      }
    }
    let frontier = [];
    for (const idx of masked) {
      const y = (idx / width) | 0;
      const x = idx - y * width;
      if (
        (x > 0 && filled[idx - 1])
        || (x + 1 < width && filled[idx + 1])
        || (y > 0 && filled[idx - width])
        || (y + 1 < height && filled[idx + width])
      ) {
        frontier.push(idx);
      }
    }
    const inQueue = new Uint8Array(n);
    for (const idx of frontier) inQueue[idx] = 1;
    let safety = 0;
    while (frontier.length && safety++ < 256) {
      const next = [];
      for (const idx of frontier) {
        const y = (idx / width) | 0;
        const x = idx - y * width;
        let sr = 0, sg = 0, sb = 0, cnt = 0;
        let bx = x, by = y, gotNear = false;
        if (x > 0 && filled[idx - 1]) {
          sr += R[idx - 1]; sg += G[idx - 1]; sb += B[idx - 1]; cnt++;
          if (!gotNear) { bx = nearX[idx - 1]; by = nearY[idx - 1]; gotNear = true; }
        }
        if (x + 1 < width && filled[idx + 1]) {
          sr += R[idx + 1]; sg += G[idx + 1]; sb += B[idx + 1]; cnt++;
          if (!gotNear) { bx = nearX[idx + 1]; by = nearY[idx + 1]; gotNear = true; }
        }
        if (y > 0 && filled[idx - width]) {
          sr += R[idx - width]; sg += G[idx - width]; sb += B[idx - width]; cnt++;
          if (!gotNear) { bx = nearX[idx - width]; by = nearY[idx - width]; gotNear = true; }
        }
        if (y + 1 < height && filled[idx + width]) {
          sr += R[idx + width]; sg += G[idx + width]; sb += B[idx + width]; cnt++;
          if (!gotNear) { bx = nearX[idx + width]; by = nearY[idx + width]; gotNear = true; }
        }
        if (cnt > 0) {
          R[idx] = sr / cnt;
          G[idx] = sg / cnt;
          B[idx] = sb / cnt;
          nearX[idx] = bx;
          nearY[idx] = by;
          filled[idx] = 1;
          if (x > 0 && !filled[idx - 1] && !inQueue[idx - 1]) { inQueue[idx - 1] = 1; next.push(idx - 1); }
          if (x + 1 < width && !filled[idx + 1] && !inQueue[idx + 1]) { inQueue[idx + 1] = 1; next.push(idx + 1); }
          if (y > 0 && !filled[idx - width] && !inQueue[idx - width]) { inQueue[idx - width] = 1; next.push(idx - width); }
          if (y + 1 < height && !filled[idx + width] && !inQueue[idx + width]) { inQueue[idx + width] = 1; next.push(idx + width); }
        }
      }
      frontier = next;
    }

    // Pass 2: 40 Gauss-Seidel harmonic relaxation iterations over masked pixels
    // so wide strokes converge smoothly without single-pixel boundary streaks.
    for (let iter = 0; iter < 40; iter++) {
      for (let k = 0; k < masked.length; k++) {
        const idx = masked[k];
        const y = (idx / width) | 0;
        const x = idx - y * width;
        let sr = 0, sg = 0, sb = 0, cnt = 0;
        if (x > 0) { sr += R[idx - 1]; sg += G[idx - 1]; sb += B[idx - 1]; cnt++; }
        if (x + 1 < width) { sr += R[idx + 1]; sg += G[idx + 1]; sb += B[idx + 1]; cnt++; }
        if (y > 0) { sr += R[idx - width]; sg += G[idx - width]; sb += B[idx - width]; cnt++; }
        if (y + 1 < height) { sr += R[idx + width]; sg += G[idx + width]; sb += B[idx + width]; cnt++; }
        if (cnt > 0) {
          R[idx] = sr / cnt;
          G[idx] = sg / cnt;
          B[idx] = sb / cnt;
        }
      }
    }

    // Pass 3: Coherent shift-transplanted film grain per masked component.
    // Using a single coherent donor offset per component preserves the exact
    // multi-pixel spatial clump structure of real film grain, and subtracting a
    // wide local mean (13x13) keeps full grain clump scale instead of only 1px noise.
    const src = cleanImageData.data;
    const compVisited = new Uint8Array(n);
    const compQueue = new Int32Array(masked.length);

    for (let k = 0; k < masked.length; k++) {
      const start = masked[k];
      if (compVisited[start]) continue;

      // Extract connected component + bounding box.
      let qh = 0, qt = 0;
      compQueue[qt++] = start;
      compVisited[start] = 1;
      let minX = width, minY = height, maxX = 0, maxY = 0;
      while (qh < qt) {
        const cur = compQueue[qh++];
        const y = (cur / width) | 0;
        const x = cur - y * width;
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
        if (x > 0 && fillMask[cur - 1] && !compVisited[cur - 1]) { compVisited[cur - 1] = 1; compQueue[qt++] = cur - 1; }
        if (x + 1 < width && fillMask[cur + 1] && !compVisited[cur + 1]) { compVisited[cur + 1] = 1; compQueue[qt++] = cur + 1; }
        if (y > 0 && fillMask[cur - width] && !compVisited[cur - width]) { compVisited[cur - width] = 1; compQueue[qt++] = cur - width; }
        if (y + 1 < height && fillMask[cur + width] && !compVisited[cur + width]) { compVisited[cur + width] = 1; compQueue[qt++] = cur + width; }
      }

      const bw = maxX - minX + 1;
      const bh = maxY - minY + 1;
      const margin = 6;
      // Pick the best coherent clean shift around this component, strongly preferring
      // nearby shifts that stay in the same tonal region (avoiding jumping across
      // high-contrast edges on long hairs or edge-touching scratches).
      const candidates = [
        [0, -10], [0, 10], [-10, 0], [10, 0],
        [0, -16], [0, 16], [-16, 0], [16, 0],
        [0, -24], [0, 24], [-24, 0], [24, 0],
        [0, -34], [0, 34], [-34, 0], [34, 0],
        [0, -(bh + margin)], [0, bh + margin],
        [-(bw + margin), 0], [bw + margin, 0],
      ];
      let bestShiftX = 0, bestShiftY = -10, bestScore = -1e18;
      const sampleStep = Math.max(1, (qt / 64) | 0);
      for (const [sx, sy] of candidates) {
        let ok = 0;
        let toneErr = 0;
        for (let i = 0; i < qt; i += sampleStep) {
          const cur = compQueue[i];
          const y = (cur / width) | 0;
          const x = cur - y * width;
          const dx = x + sx;
          const dy = y + sy;
          if (dx >= 0 && dx < width && dy >= 0 && dy < height && !fillMask[dy * width + dx]) {
            ok++;
            const dp = (dy * width + dx) << 2;
            toneErr += (
              Math.abs(src[dp] - R[cur])
              + Math.abs(src[dp + 1] - G[cur])
              + Math.abs(src[dp + 2] - B[cur])
            ) * (1.0 / 3.0);
          }
        }
        if (ok === 0) continue;
        const avgToneErr = toneErr / ok;
        const distPenalty = 0.25 * (Math.abs(sx) + Math.abs(sy));
        const sc = ok * 250.0 - avgToneErr * 4.0 - distPenalty;
        if (sc > bestScore) {
          bestScore = sc;
          bestShiftX = sx;
          bestShiftY = sy;
        }
      }

      // Helper to compute clean 13x13 local mean (stride 2) around a donor pixel.
      const rSmooth = 6;
      const donorStats = (dx, dy) => {
        let mr = 0, mg = 0, mb = 0, mc = 0;
        for (let oy = -rSmooth; oy <= rSmooth; oy += 2) {
          const sy = dy + oy;
          if (sy < 0 || sy >= height) continue;
          const row = sy * width;
          for (let ox = -rSmooth; ox <= rSmooth; ox += 2) {
            const sx = dx + ox;
            if (sx < 0 || sx >= width) continue;
            const ni = row + sx;
            if (!fillMask[ni]) {
              const np = ni << 2;
              mr += src[np]; mg += src[np + 1]; mb += src[np + 2];
              mc++;
            }
          }
        }
        if (mc === 0) return null;
        return [mr / mc, mg / mc, mb / mc];
      };

      // Estimate typical clean grain amplitude near this component so high-contrast
      // structure edges at a donor never stamp bright/dark blotches into shadows.
      const grainSamples = [];
      for (let i = 0; i < qt; i += sampleStep) {
        const cur = compQueue[i];
        const bx = nearX[cur], by = nearY[cur];
        const st = donorStats(bx, by);
        if (!st) continue;
        const bp = (by * width + bx) << 2;
        const res = (
          Math.abs(src[bp] - st[0])
          + Math.abs(src[bp + 1] - st[1])
          + Math.abs(src[bp + 2] - st[2])
        ) * (1.0 / 3.0);
        grainSamples.push(res);
      }
      let grainCap = 28.0;
      if (grainSamples.length >= 4) {
        grainSamples.sort((a, b) => a - b);
        const mad = grainSamples[(grainSamples.length * 0.5) | 0] * 1.4826;
        grainCap = Math.max(8.0, Math.min(36.0, mad * 2.8));
      }

      const fallbackOffsets = [
        [-bestShiftX, -bestShiftY],
        [0, -10], [0, 10], [-10, 0], [10, 0],
        [0, -16], [0, 16], [-16, 0], [16, 0],
      ];

      for (let i = 0; i < qt; i++) {
        const idx = compQueue[i];
        const y = (idx / width) | 0;
        const x = idx - y * width;
        const fr = R[idx], fg = G[idx], fb = B[idx];
        let dx = x + bestShiftX;
        let dy = y + bestShiftY;
        let st = null;
        let toneDiff = Infinity;
        if (dx >= 0 && dx < width && dy >= 0 && dy < height && !fillMask[dy * width + dx]) {
          st = donorStats(dx, dy);
          if (st) {
            toneDiff = (Math.abs(st[0] - fr) + Math.abs(st[1] - fg) + Math.abs(st[2] - fb)) * (1.0 / 3.0);
          }
        }
        // If primary donor is invalid or crossed onto a contrasting structure edge,
        // pick the closest-in-tone nearby clean donor on the same side of the edge.
        if (!st || toneDiff > 22.0) {
          let bestDx = dx, bestDy = dy, bestSt = st, bestTd = toneDiff;
          for (const [fx, fy] of fallbackOffsets) {
            const cx = x + fx, cy = y + fy;
            if (cx < 0 || cx >= width || cy < 0 || cy >= height || fillMask[cy * width + cx]) continue;
            const cst = donorStats(cx, cy);
            if (!cst) continue;
            const td = (Math.abs(cst[0] - fr) + Math.abs(cst[1] - fg) + Math.abs(cst[2] - fb)) * (1.0 / 3.0);
            if (td < bestTd) {
              bestTd = td; bestDx = cx; bestDy = cy; bestSt = cst;
              if (bestTd <= 12.0) break;
            }
          }
          if (!bestSt) {
            const bx = nearX[idx], by = nearY[idx];
            const mx = 2 * bx - x, my = 2 * by - y;
            if (mx >= 0 && mx < width && my >= 0 && my < height && !fillMask[my * width + mx]) {
              bestDx = mx; bestDy = my;
            } else {
              bestDx = bx; bestDy = by;
            }
            bestSt = donorStats(bestDx, bestDy);
            bestTd = bestSt
              ? (Math.abs(bestSt[0] - fr) + Math.abs(bestSt[1] - fg) + Math.abs(bestSt[2] - fb)) * (1.0 / 3.0)
              : 0;
          }
          dx = bestDx; dy = bestDy; st = bestSt; toneDiff = bestTd;
        }
        let gr = 0, gg = 0, gb = 0;
        if (st) {
          const dp = (dy * width + dx) << 2;
          const edgeAtten = Math.max(0.0, Math.min(1.0, 1.0 - Math.max(0.0, toneDiff - 14.0) / 28.0));
          const clampG = (v) => Math.max(-grainCap, Math.min(grainCap, v)) * edgeAtten;
          gr = clampG(src[dp] - st[0]);
          gg = clampG(src[dp + 1] - st[1]);
          gb = clampG(src[dp + 2] - st[2]);
        }
        const p = idx << 2;
        data[p] = Math.max(0, Math.min(255, Math.round(fr + gr)));
        data[p + 1] = Math.max(0, Math.min(255, Math.round(fg + gg)));
        data[p + 2] = Math.max(0, Math.min(255, Math.round(fb + gb)));
      }
    }
    return out;
  }

  function _detectComponents(densityU16, meta) {
    const width = meta.width;
    const height = meta.height;
    const dw = meta.density_width || width;
    const dh = meta.density_height || height;
    const padL = meta.pad_left || 0;
    const padT = meta.pad_top || 0;
    const scale = (meta.density_max || 4.0) / 65535.0;
    const longEdge = Math.max(meta.full_width || width, meta.full_height || height);
    // Cap stride at 2 so thin 2-3 px hairs on 120 scans are never aliased away.
    const stride = Math.min(2, Math.max(1, Math.round(longEdge / DETECT_LONG_EDGE)));

    // Align stride sampling phase and axis directions to raw scan (0, 0) so
    // rotated/flipped tiles hit the exact same subgrid as nkcolor_detect_optical_dust.
    const {ow, oh, rawOriginOx, rawOriginOy, dirX, dirY} = _rawGridOrientation(meta);
    const [ox0, oy0] = meta.oriented_rect || [0, 0];
    const pox0 = ox0 - padL;
    const poy0 = oy0 - padT;
    const phaseX = ((rawOriginOx - pox0) % stride + stride) % stride;
    const phaseY = ((rawOriginOy - poy0) % stride + stride) % stride;

    const rw = dw > phaseX ? Math.floor((dw - 1 - phaseX) / stride) + 1 : 0;
    const rh = dh > phaseY ? Math.floor((dh - 1 - phaseY) / stride) + 1 : 0;
    if (rw < 24 || rh < 24) {
      return {stride, rw, rh, phaseX, phaseY, dirX, dirY, longEdge, components: []};
    }

    const dens = new Float32Array(rw * rh);
    for (let sy = 0; sy < rh; sy++) {
      const srcRow = Math.min(dh - 1, phaseY + sy * stride) * dw;
      const dstRow = sy * rw;
      for (let sx = 0; sx < rw; sx++) {
        dens[dstRow + sx] = densityU16[srcRow + Math.min(dw - 1, phaseX + sx * stride)] * scale;
      }
    }

    // Separable 9x9 grey opening.
    const rFoot = 4;
    const tmp = new Float32Array(rw * rh);
    const eroded = new Float32Array(rw * rh);
    const opened = new Float32Array(rw * rh);
    for (let y = 0; y < rh; y++) {
      const row = y * rw;
      for (let x = 0; x < rw; x++) {
        let m = Infinity;
        const a = Math.max(0, x - rFoot), b = Math.min(rw - 1, x + rFoot);
        for (let k = a; k <= b; k++) { const v = dens[row + k]; if (v < m) m = v; }
        tmp[row + x] = m;
      }
    }
    for (let y = 0; y < rh; y++) {
      const a = Math.max(0, y - rFoot), b = Math.min(rh - 1, y + rFoot);
      for (let x = 0; x < rw; x++) {
        let m = Infinity;
        for (let k = a; k <= b; k++) { const v = tmp[k * rw + x]; if (v < m) m = v; }
        eroded[y * rw + x] = m;
      }
    }
    for (let y = 0; y < rh; y++) {
      const row = y * rw;
      for (let x = 0; x < rw; x++) {
        let m = -Infinity;
        const a = Math.max(0, x - rFoot), b = Math.min(rw - 1, x + rFoot);
        for (let k = a; k <= b; k++) { const v = eroded[row + k]; if (v > m) m = v; }
        tmp[row + x] = m;
      }
    }
    for (let y = 0; y < rh; y++) {
      const a = Math.max(0, y - rFoot), b = Math.min(rh - 1, y + rFoot);
      for (let x = 0; x < rw; x++) {
        let m = -Infinity;
        for (let k = a; k <= b; k++) { const v = tmp[k * rw + x]; if (v > m) m = v; }
        opened[y * rw + x] = m;
      }
    }

    const winBuf = new Float32Array(81);
    const madBuf = new Float32Array(121);
    const excess = new Float32Array(rw * rh);
    for (let y = 0; y < rh; y++) {
      const row = y * rw;
      for (let x = 0; x < rw; x++) {
        let n = 0;
        for (let dy = -4; dy <= 4; dy += 2) {
          const yy = Math.max(0, Math.min(rh - 1, y + dy)) * rw;
          for (let dx = -4; dx <= 4; dx += 2) {
            winBuf[n++] = dens[yy + Math.max(0, Math.min(rw - 1, x + dx))];
          }
        }
        const med = _quickMedian(winBuf, n);
        const bg = med > opened[row + x] ? med : opened[row + x];
        excess[row + x] = dens[row + x] - bg;
      }
    }

    const bgArr = new Float32Array(rw * rh);
    for (let i = 0; i < rw * rh; i++) bgArr[i] = dens[i] - excess[i];

    // Whole-frame border inset matching nkcolor_detect_optical_dust across all orientations.
    const fullSw = Math.max(1, Math.ceil(ow / stride));
    const fullSh = Math.max(1, Math.ceil(oh / stride));
    const inset = Math.max(8, Math.floor(fullSh / 96), Math.floor(fullSw / 96));
    if (inset * 2 >= fullSh || inset * 2 >= fullSw) {
      return {stride, rw, rh, phaseX, phaseY, dirX, dirY, longEdge, components: []};
    }

    const validOxLo = dirX > 0 ? inset * stride : (ow - 1 - (fullSw - inset - 1) * stride);
    const validOxHi = dirX > 0 ? (fullSw - inset - 1) * stride : (ow - 1 - inset * stride);
    const validOyLo = dirY > 0 ? inset * stride : (oh - 1 - (fullSh - inset - 1) * stride);
    const validOyHi = dirY > 0 ? (fullSh - inset - 1) * stride : (oh - 1 - inset * stride);
    const minSx = Math.max(0, Math.ceil((validOxLo - pox0 - phaseX) / stride));
    const maxSx = Math.min(rw - 1, Math.floor((validOxHi - pox0 - phaseX) / stride));
    const minSy = Math.max(0, Math.ceil((validOyLo - poy0 - phaseY) / stride));
    const maxSy = Math.min(rh - 1, Math.floor((validOyHi - poy0 - phaseY) / stride));
    if (minSx > maxSx || minSy > maxSy) {
      return {stride, rw, rh, phaseX, phaseY, dirX, dirY, longEdge, components: []};
    }

    const score = new Float32Array(rw * rh);
    const signalBuf = new Float32Array(rw * rh);
    const sigmaBuf = new Float32Array(rw * rh);
    sigmaBuf.fill(AUTO_MIN_SIGMA);
    for (let sy = minSy; sy <= maxSy; sy++) {
      for (let sx = minSx; sx <= maxSx; sx++) {
        const si = sy * rw + sx;
        let sum = 0;
        for (let dy = -1; dy <= 1; dy++) {
          const yy = Math.max(0, Math.min(rh - 1, sy + dy)) * rw;
          for (let dx = -1; dx <= 1; dx++) {
            sum += excess[yy + Math.max(0, Math.min(rw - 1, sx + dx))];
          }
        }
        const avg = sum / 9.0;
        let signal = avg;
        if (excess[si] > 0) {
          let s0 = 0, s90 = 0, s45 = 0, s135 = 0;
          for (let k = -3; k <= 3; k++) {
            const xk = Math.max(0, Math.min(rw - 1, sx + k));
            const yk = Math.max(0, Math.min(rh - 1, sy + k));
            const xmk = Math.max(0, Math.min(rw - 1, sx - k));
            s0 += excess[sy * rw + xk];
            s90 += excess[yk * rw + sx];
            s45 += excess[yk * rw + xk];
            s135 += excess[yk * rw + xmk];
          }
          const lineMax = Math.max(s0, s90, s45, s135) / 7.0;
          signal = Math.max(avg, lineMax * 1.35);
        }
        if (signal <= 0) continue;

        let mn = 0;
        for (let dy = -9; dy <= 9; dy += 3) {
          const yy = Math.max(0, Math.min(rh - 1, sy + dy)) * rw;
          for (let dx = -9; dx <= 9; dx += 3) {
            madBuf[mn++] = excess[yy + Math.max(0, Math.min(rw - 1, sx + dx))];
          }
        }
        const med = _quickMedian(madBuf, mn);
        for (let k = 0; k < mn; k++) madBuf[k] = Math.abs(madBuf[k] - med);
        const sigma = Math.max(_quickMedian(madBuf, mn) * 1.4826, AUTO_MIN_SIGMA);
        signalBuf[si] = signal;
        sigmaBuf[si] = sigma;
        score[si] = signal / sigma;
      }
    }

    const bgStd17 = _boxStdReplicate(bgArr, rh, rw, 8);
    const bgStd49 = _boxStdReplicate(bgArr, rh, rw, 24);
    const hiSc = new Float32Array(rw * rh);
    for (let i = 0; i < rw * rh; i++) {
      if (score[i] >= AUTO_CROWD_SCORE_THR) hiSc[i] = 1.0;
    }
    const busySc = _boxMeanReplicate(hiSc, rh, rw, 24);

    const dmaxCeiling = Number(meta.dmax_ceiling || 0);
    const seeds = [];
    const pinMask = new Uint8Array(rw * rh);
    const superDmaxMask = new Uint8Array(rw * rh);
    for (let sy = minSy; sy <= maxSy; sy++) {
      const row = sy * rw;
      for (let sx = minSx; sx <= maxSx; sx++) {
        const si = row + sx;
        const sig = signalBuf[si];
        if (sig <= 0) continue;
        const sc = score[si];
        const tex = bgStd17[si] > bgStd49[si] ? bgStd17[si] : bgStd49[si];
        const bsc = busySc[si];
        const over = Math.min(AUTO_TEXTURE_CAP, tex > AUTO_TEXTURE_FLOOR ? (tex - AUTO_TEXTURE_FLOOR) : 0);
        const ft = Math.max(0, Math.min(1, (AUTO_FLAT_CEIL - tex) / AUTO_FLAT_CEIL));
        const bar = AUTO_SEED_BAR
          * (1.0 + over * AUTO_TEXTURE_GAIN)
          * (1.0 - (1.0 - AUTO_FLAT_BOOST) * ft);
        const effMinEx = AUTO_MIN_EXCESS - (AUTO_MIN_EXCESS - AUTO_FLAT_MIN_EXCESS) * ft;

        let seeded = sig >= effMinEx && sc >= bar;
        if (tex < AUTO_PIN_TEX && bsc < AUTO_PIN_BUSY && sig >= AUTO_PIN_SIG) {
          const pinEx = bgArr[si] < AUTO_PIN_DARK_BG ? AUTO_PIN_EX_DARK : AUTO_PIN_EX_LIGHT;
          if (excess[si] >= pinEx && (excess[si] / sigmaBuf[si]) >= AUTO_PIN_SC) {
            pinMask[si] = 1;
            seeded = true;
          }
        }
        if (dmaxCeiling > 0.0 && dens[si] >= dmaxCeiling + DMAX_MARGIN && excess[si] >= 0.05 && sc >= 3.2) {
          superDmaxMask[si] = 1;
          seeded = true;
        }
        if (seeded) seeds.push(si);
      }
    }

    if (!seeds.length) {
      return {
        stride, rw, rh, phaseX, phaseY, dirX, dirY, longEdge,
        components: [], bgArr, bgStd17, bgStd49,
        minSx, maxSx, minSy, maxSy, pox0, poy0,
        occupied: new Uint8Array(rw * rh),
      };
    }

    // 8-connected hysteresis + flat-aware shape, crowding, and hair-cluster filter across the full
    // padded region so defects crossing a tile seam keep identical connected-component area.
    const visited = new Uint8Array(rw * rh);
    const cands = [];
    const queue = [];
    const minBig = stride === 1 ? 48 : 16;
    const minBigFlat = stride === 1 ? 16 : 5;
    const minHair = stride === 1 ? 24 : 8;
    const minPin = stride === 1 ? 6 : 2;
    const minCore = stride === 1 ? 6 : 2;
    for (const seed of seeds) {
      if (visited[seed]) continue;
      visited[seed] = 1;
      queue.length = 0;
      queue.push(seed);
      let head = 0;
      let minCx = rw, maxCx = 0, minCy = rh, maxCy = 0;
      let sumX = 0, sumY = 0;
      let hasPin = false;
      let hasSuperDmax = false;
      let coreArea = 0;
      let selfHi = 0;
      let peakSc = 0;
      while (head < queue.length) {
        const cur = queue[head++];
        const cy = (cur / rw) | 0;
        const cx = cur - cy * rw;
        if (cx < minCx) minCx = cx;
        if (cx > maxCx) maxCx = cx;
        if (cy < minCy) minCy = cy;
        if (cy > maxCy) maxCy = cy;
        sumX += cx;
        sumY += cy;
        if (pinMask[cur]) hasPin = true;
        if (superDmaxMask[cur]) hasSuperDmax = true;
        if (excess[cur] >= 0.035) coreArea++;
        if (score[cur] >= AUTO_CROWD_SCORE_THR) selfHi++;
        if (score[cur] > peakSc) peakSc = score[cur];
        for (let dy = -1; dy <= 1; dy++) {
          const ny = cy + dy;
          if (ny < minSy || ny > maxSy) continue;
          const rowOff = ny * rw;
          for (let dx = -1; dx <= 1; dx++) {
            if (dx === 0 && dy === 0) continue;
            const nx = cx + dx;
            if (nx < minSx || nx > maxSx) continue;
            const nb = rowOff + nx;
            if (!visited[nb] && (score[nb] >= AUTO_GROW_FLOOR || pinMask[nb] || superDmaxMask[nb])) {
              visited[nb] = 1;
              queue.push(nb);
            }
          }
        }
      }
      const area = queue.length;
      if (area > 2500 || coreArea < minCore) continue;
      const cx = Math.min(rw - 1, Math.round(sumX / area));
      const cy = Math.min(rh - 1, Math.round(sumY / area));
      const locTex = bgStd17[cy * rw + cx] > bgStd49[cy * rw + cx]
        ? bgStd17[cy * rw + cx]
        : bgStd49[cy * rw + cx];
      const bw = maxCx - minCx + 1;
      const bh = maxCy - minCy + 1;
      const spanSq = bw * bw + bh * bh;
      const effMinBig = locTex < AUTO_FLAT_CEIL ? minBigFlat : minBig;
      const isBigDust = area >= effMinBig;
      const isHairlike = area >= minHair && (spanSq / area) >= 3.2;
      const isPin = hasPin && coreArea >= minPin;
      const isSuperDmax = hasSuperDmax && coreArea >= minCore;
      if (!(isBigDust || isHairlike || isPin || isSuperDmax)) continue;

      if (!isSuperDmax) {
        const selfFrac = Math.min(selfHi / (49.0 * 49.0), 1.0);
        const extBusy = Math.max(0, busySc[cy * rw + cx] - selfFrac);
        const busyCap = locTex < AUTO_FLAT_CEIL ? AUTO_MAX_BUSY_FLAT : AUTO_MAX_BUSY_SC;
        if (extBusy > busyCap) continue;
        if (!isPin && extBusy > AUTO_CROWD_FLOOR) {
          const over = Math.min(AUTO_TEXTURE_CAP, locTex > AUTO_TEXTURE_FLOOR ? (locTex - AUTO_TEXTURE_FLOOR) : 0);
          const ft = Math.max(0, Math.min(1, (AUTO_FLAT_CEIL - locTex) / AUTO_FLAT_CEIL));
          const crowdBar = AUTO_SEED_BAR
            * (1.0 + over * AUTO_TEXTURE_GAIN)
            * (1.0 - (1.0 - AUTO_FLAT_BOOST) * ft)
            * (1.0 + (extBusy - AUTO_CROWD_FLOOR) * AUTO_CROWD_GAIN);
          if (peakSc < crowdBar) continue;
        }
      }

      cands.push({
        minCx,
        minCy,
        maxCx,
        maxCy,
        cx,
        cy,
        locTex,
        isSuperDmax,
        cells: queue.slice(),
      });
    }

    const nbrR = stride === 1 ? AUTO_NBR_RADIUS_S2 * 2 : AUTO_NBR_RADIUS_S2;
    const nbrR2 = nbrR * nbrR;
    const components = [];
    for (let i = 0; i < cands.length; i++) {
      if (!cands[i].isSuperDmax && cands[i].locTex >= AUTO_NBR_TEX_FLOOR && cands.length > 1) {
        let nbrs = 0;
        const xi = cands[i].cx;
        const yi = cands[i].cy;
        for (let j = 0; j < cands.length; j++) {
          if (i === j) continue;
          const ddx = cands[j].cx - xi;
          const ddy = cands[j].cy - yi;
          if (ddx * ddx + ddy * ddy <= nbrR2) {
            nbrs++;
            if (nbrs > 1) break;
          }
        }
        if (nbrs > 1) continue;
      }
      components.push({
        minCx: cands[i].minCx,
        minCy: cands[i].minCy,
        maxCx: cands[i].maxCx,
        maxCy: cands[i].maxCy,
        cells: cands[i].cells,
      });
    }
    const occupied = new Uint8Array(rw * rh);
    for (let i = 0; i < components.length; i++) {
      const cells = components[i].cells;
      for (let j = 0; j < cells.length; j++) occupied[cells[j]] = 1;
    }
    return {
      stride, rw, rh, phaseX, phaseY, dirX, dirY, longEdge,
      components, bgArr, bgStd17, bgStd49,
      minSx, maxSx, minSy, maxSy, pox0, poy0, occupied,
    };
  }

  function _fullresEllipse5Excess(dens, h, w) {
    const n = h * w;
    const hMin = new Float32Array(n);
    const eroded = new Float32Array(n);
    const hMax = new Float32Array(n);
    const ex = new Float32Array(n);
    for (let y = 0; y < h; y++) {
      const row = y * w;
      for (let x = 0; x < w; x++) {
        const x0 = Math.max(0, x - 2);
        const x1 = Math.min(w - 1, x + 2);
        let m = Infinity;
        for (let xx = x0; xx <= x1; xx++) {
          const v = dens[row + xx];
          if (v < m) m = v;
        }
        hMin[row + x] = m;
      }
    }
    for (let y = 0; y < h; y++) {
      const ym2 = Math.max(0, y - 2) * w;
      const ym1 = Math.max(0, y - 1) * w;
      const y0 = y * w;
      const yp1 = Math.min(h - 1, y + 1) * w;
      const yp2 = Math.min(h - 1, y + 2) * w;
      for (let x = 0; x < w; x++) {
        let m = dens[ym2 + x];
        if (hMin[ym1 + x] < m) m = hMin[ym1 + x];
        if (hMin[y0 + x] < m) m = hMin[y0 + x];
        if (hMin[yp1 + x] < m) m = hMin[yp1 + x];
        if (dens[yp2 + x] < m) m = dens[yp2 + x];
        eroded[y0 + x] = m;
      }
    }
    for (let y = 0; y < h; y++) {
      const row = y * w;
      for (let x = 0; x < w; x++) {
        const x0 = Math.max(0, x - 2);
        const x1 = Math.min(w - 1, x + 2);
        let m = -Infinity;
        for (let xx = x0; xx <= x1; xx++) {
          const v = eroded[row + xx];
          if (v > m) m = v;
        }
        hMax[row + x] = m;
      }
    }
    for (let y = 0; y < h; y++) {
      const ym2 = Math.max(0, y - 2) * w;
      const ym1 = Math.max(0, y - 1) * w;
      const y0 = y * w;
      const yp1 = Math.min(h - 1, y + 1) * w;
      const yp2 = Math.min(h - 1, y + 2) * w;
      for (let x = 0; x < w; x++) {
        let m = eroded[ym2 + x];
        if (hMax[ym1 + x] > m) m = hMax[ym1 + x];
        if (hMax[y0 + x] > m) m = hMax[y0 + x];
        if (hMax[yp1 + x] > m) m = hMax[yp1 + x];
        if (eroded[yp2 + x] > m) m = eroded[yp2 + x];
        ex[y0 + x] = dens[y0 + x] - m;
      }
    }
    return ex;
  }

  function _applyTinyPinpointsS1(densityU16, meta, det, outMask) {
    const dw = meta.density_width || meta.width;
    const dh = meta.density_height || meta.height;
    const {
      stride, rw, rh, phaseX = 0, phaseY = 0,
      bgArr, bgStd17, bgStd49, minSx, maxSx, minSy, maxSy, occupied,
    } = det;
    if (!bgArr || !bgStd17 || !bgStd49 || !occupied || dw < 10 || dh < 10) return;

    const smooth = new Uint8Array(rw * rh);
    let hasSmooth = false;
    for (let sy = minSy; sy <= maxSy; sy++) {
      const row = sy * rw;
      for (let sx = minSx; sx <= maxSx; sx++) {
        const i = row + sx;
        if (
          bgStd17[i] > TINY_PIN_BG_STD17_MAX ||
          bgStd49[i] >= TINY_PIN_BG_STD49_MAX ||
          bgArr[i] < TINY_PIN_BG_LO
        ) continue;
        let nearOcc = false;
        for (let dy = -2; dy <= 2 && !nearOcc; dy++) {
          const yy = Math.max(0, Math.min(rh - 1, sy + dy)) * rw;
          for (let dx = -2; dx <= 2; dx++) {
            const xx = Math.max(0, Math.min(rw - 1, sx + dx));
            if (occupied[yy + xx]) { nearOcc = true; break; }
          }
        }
        if (!nearOcc) { smooth[i] = 1; hasSmooth = true; }
      }
    }
    if (!hasSmooth) return;

    const scale = (meta.density_max || 4.0) / 65535.0;
    const densS1 = new Float32Array(dw * dh);
    for (let i = 0; i < dw * dh; i++) densS1[i] = densityU16[i] * scale;
    const s1Ex = _fullresEllipse5Excess(densS1, dh, dw);

    const fyLo = Math.max(0, minSy * stride + phaseY);
    const fyHi = Math.min(dh, (maxSy + 1) * stride + phaseY);
    const fxLo = Math.max(0, minSx * stride + phaseX);
    const fxHi = Math.min(dw, (maxSx + 1) * stride + phaseX);

    const visited = new Uint8Array(dw * dh);
    const queue = [];
    const ringD = new Float32Array(40);
    const ringDev = new Float32Array(40);

    for (let fy = fyLo; fy < fyHi; fy++) {
      const sy = Math.max(0, Math.min(rh - 1, Math.floor((fy - phaseY) / stride)));
      const rowOff = fy * dw;
      for (let fx = fxLo; fx < fxHi; fx++) {
        const idx = rowOff + fx;
        if (visited[idx] || s1Ex[idx] < TINY_PIN_SEED_EX) continue;
        const sx = Math.max(0, Math.min(rw - 1, Math.floor((fx - phaseX) / stride)));
        if (!smooth[sy * rw + sx]) continue;
        visited[idx] = 1;
        queue.length = 0;
        queue.push(idx);
        let head = 0;
        while (head < queue.length) {
          const cur = queue[head++];
          const cyF = (cur / dw) | 0;
          const cxF = cur - cyF * dw;
          for (let dy = -1; dy <= 1; dy++) {
            const ny = cyF + dy;
            if (ny < fyLo || ny >= fyHi) continue;
            const nsy = Math.max(0, Math.min(rh - 1, Math.floor((ny - phaseY) / stride)));
            for (let dx = -1; dx <= 1; dx++) {
              if (dx === 0 && dy === 0) continue;
              const nx = cxF + dx;
              if (nx < fxLo || nx >= fxHi) continue;
              const nidx = ny * dw + nx;
              if (!visited[nidx] && s1Ex[nidx] >= TINY_PIN_SEED_EX) {
                const nsx = Math.max(0, Math.min(rw - 1, Math.floor((nx - phaseX) / stride)));
                if (smooth[nsy * rw + nsx]) {
                  visited[nidx] = 1;
                  queue.push(nidx);
                }
              }
            }
          }
        }
        const farea = queue.length;
        if (farea < 1 || farea > 4) continue;
        let minX = dw, maxX = 0, minY = dh, maxY = 0;
        let pkEx = -Infinity, pkD = -Infinity;
        for (let k = 0; k < farea; k++) {
          const pidx = queue[k];
          const pyI = (pidx / dw) | 0;
          const pxI = pidx - pyI * dw;
          if (pxI < minX) minX = pxI;
          if (pxI > maxX) maxX = pxI;
          if (pyI < minY) minY = pyI;
          if (pyI > maxY) maxY = pyI;
          if (s1Ex[pidx] > pkEx) pkEx = s1Ex[pidx];
          if (densS1[pidx] > pkD) pkD = densS1[pidx];
        }
        if (pkEx < TINY_PIN_EX_MIN) continue;
        const fbh = maxY - minY + 1;
        const fbw = maxX - minX + 1;
        const cy = minY + (fbh >> 1);
        const cx = minX + (fbw >> 1);
        if (cy < 4 || cy >= dh - 4 || cx < 4 || cx >= dw - 4) continue;
        let rn = 0;
        let maxRingEx = -Infinity;
        for (let dy = -3; dy <= 3; dy++) {
          const yy = (cy + dy) * dw;
          for (let dx = -3; dx <= 3; dx++) {
            if (Math.abs(dy) <= 1 && Math.abs(dx) <= 1) continue;
            const ridx = yy + (cx + dx);
            ringD[rn] = densS1[ridx];
            if (s1Ex[ridx] > maxRingEx) maxRingEx = s1Ex[ridx];
            rn++;
          }
        }
        if (maxRingEx / Math.max(pkEx, 1e-4) > TINY_PIN_RING_RATIO_MAX) continue;
        const med = _quickMedian(ringD, rn);
        for (let k = 0; k < rn; k++) ringDev[k] = Math.abs(ringD[k] - med);
        const mad = Math.max(_quickMedian(ringDev, rn) * 1.4826, TINY_PIN_MAD_FLOOR);
        if ((pkD - med) / mad >= TINY_PIN_Z1_MIN) {
          for (let k = 0; k < farea; k++) outMask[queue[k]] = 1;
        }
      }
    }
  }

  /**
   * Detect and edge-snap optical dust on the padded tile (``dw x dh``),
   * matching native ``nkcolor_detect_optical_dust``. Returns a binary
   * ``Uint8Array(dw * dh)`` ready for ``refineTileMask(..., detectedMask)``.
   */
  function detectTileMask(densityU16, meta) {
    const width = meta.width;
    const height = meta.height;
    const dw = meta.density_width || width;
    const dh = meta.density_height || height;
    const outMask = new Uint8Array(dw * dh);
    const det = _detectComponents(densityU16, meta);
    const {
      stride,
      rw,
      phaseX = 0,
      phaseY = 0,
      dirX = 1,
      dirY = 1,
      longEdge,
      components,
    } = det;
    if (!components.length) {
      _applyTinyPinpointsS1(densityU16, meta, det, outMask);
      return outMask;
    }

    const radius = Math.max(stride * 5.0, longEdge * 0.0025) * 0.5;
    const rCeil = Math.ceil(radius);
    const r2 = radius * radius;
    const coarseStride = Math.max(1, Math.round(longEdge / DETECT_LONG_EDGE));
    const strides = _refineStrides(coarseStride);
    const winBuf = new Float32Array(81);
    const madBuf = new Float32Array(121);

    for (const comp of components) {
      const fxMin = phaseX + comp.minCx * stride + Math.min(0, dirX * stride);
      const fxMax = phaseX + comp.maxCx * stride + Math.max(0, dirX * stride);
      const fyMin = phaseY + comp.minCy * stride + Math.min(0, dirY * stride);
      const fyMax = phaseY + comp.maxCy * stride + Math.max(0, dirY * stride);
      const bx0 = Math.max(0, fxMin - rCeil);
      const by0 = Math.max(0, fyMin - rCeil);
      const bx1 = Math.min(dw - 1, Math.min(dw, fxMax) + rCeil);
      const by1 = Math.min(dh - 1, Math.min(dh, fyMax) + rCeil);
      const bw = bx1 - bx0 + 1;
      const bh = by1 - by0 + 1;
      const stamped = new Uint8Array(bw * bh);
      for (let i = 0; i < comp.cells.length; i++) {
        const c = comp.cells[i];
        const cy = (c / rw) | 0;
        const cx = c - cy * rw;
        const fx = phaseX + cx * stride + dirX * (stride * 0.5);
        const fy = phaseY + cy * stride + dirY * (stride * 0.5);
        const x0 = Math.max(bx0, Math.floor(fx - radius));
        const x1 = Math.min(bx1, Math.ceil(fx + radius));
        const y0 = Math.max(by0, Math.floor(fy - radius));
        const y1 = Math.min(by1, Math.ceil(fy + radius));
        for (let y = y0; y <= y1; y++) {
          const dy = y - fy;
          const dy2 = dy * dy;
          const sRow = (y - by0) * bw;
          for (let x = x0; x <= x1; x++) {
            const dx = x - fx;
            if (dx * dx + dy2 <= r2) stamped[sRow + (x - bx0)] = 1;
          }
        }
      }
      const queue = new Int32Array(bw * bh);
      let qt = 0;
      let pMinX = dw, pMinY = dh, pMaxX = 0, pMaxY = 0;
      for (let ly = 0; ly < bh; ly++) {
        const y = by0 + ly;
        const sRow = ly * bw;
        for (let lx = 0; lx < bw; lx++) {
          if (stamped[sRow + lx]) {
            const x = bx0 + lx;
            if (x < pMinX) pMinX = x;
            if (x > pMaxX) pMaxX = x;
            if (y < pMinY) pMinY = y;
            if (y > pMaxY) pMaxY = y;
            queue[qt++] = y * dw + x;
          }
        }
      }
      if (!qt) continue;
      for (const s of strides) {
        _refineComponentAtStride(
          densityU16, meta, queue, qt, pMinX, pMinY, pMaxX, pMaxY, s, winBuf, madBuf, outMask, 1,
          AUTO_REFINE_SEED_BAR, AUTO_REFINE_GROW_FLOOR, false
        );
      }
    }
    _applyTinyPinpointsS1(densityU16, meta, det, outMask);
    return outMask;
  }

  /**
   * Extract ordered whole-canvas strokes covering auto-detected defects on the
   * visible tile interior (useful when exporting auto-detect hints as strokes).
   */
  function autoDetectTileStrokes(densityU16, meta) {
    const width = meta.width;
    const height = meta.height;
    const padL = meta.pad_left || 0;
    const padT = meta.pad_top || 0;
    const {
      stride,
      rw,
      phaseX = 0,
      phaseY = 0,
      dirX = 1,
      dirY = 1,
      longEdge,
      components,
    } = _detectComponents(densityU16, meta);
    if (!components.length) return [];

    const strokes = [];
    const brushSize = Math.max(0.0025, (stride * 5.0) / longEdge);
    for (const comp of components) {
      // Keep only components intersecting the visible tile [padL..padL+width, padT..padT+height].
      const vx0 = phaseX + comp.minCx * stride + Math.min(0, dirX * stride);
      const vx1 = phaseX + comp.maxCx * stride + Math.max(0, dirX * stride);
      const vy0 = phaseY + comp.minCy * stride + Math.min(0, dirY * stride);
      const vy1 = phaseY + comp.maxCy * stride + Math.max(0, dirY * stride);
      if (vx1 <= padL || vx0 >= padL + width || vy1 <= padT || vy0 >= padT + height) {
        continue;
      }

      const step = Math.max(1, Math.floor(comp.cells.length / 80));
      const maxJump = stride * 8;
      let seg = [];
      let prevTx = null, prevTy = null;
      for (let i = 0; i < comp.cells.length; i += step) {
        const c = comp.cells[i];
        const cy = (c / rw) | 0;
        const cx = c - cy * rw;
        const rawTx = phaseX + cx * stride - padL + dirX * (stride * 0.5);
        const rawTy = phaseY + cy * stride - padT + dirY * (stride * 0.5);
        if (rawTx < 0 || rawTx >= width || rawTy < 0 || rawTy >= height) continue;
        const tx = Math.max(0, Math.min(width - 1, rawTx));
        const ty = Math.max(0, Math.min(height - 1, rawTy));
        if (prevTx !== null && Math.hypot(tx - prevTx, ty - prevTy) > maxJump) {
          if (seg.length) strokes.push({points: seg, size: brushSize, erase: false});
          seg = [];
        }
        seg.push(tilePixelToRawNorm(tx, ty, meta));
        prevTx = tx;
        prevTy = ty;
      }
      if (seg.length) {
        strokes.push({points: seg, size: brushSize, erase: false});
      }
    }
    return strokes;
  }

  global.DustTileEngine = Object.freeze({
    tilePixelToRawNorm,
    rawNormToTilePixel,
    parseTilePacket,
    rasterizeTileStrokes,
    refineTileMask,
    inpaintTileRGB,
    detectTileMask,
    autoDetectTileStrokes,
  });
})(window);
