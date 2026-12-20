//! The Edit tab's display edits: the port of `createPixelMath` in
//! `static/features/edit-pixels.js`, `evaluateCurve` in `curve-editor.js` and
//! the pixel half of `hue-curve.js` (2026-11-03). Each expression follows the
//! JavaScript in the same order and in float64; see `js` for the number rules.

use crate::js;
use crate::quick_tones;
use std::f64::consts::{PI, SQRT_2};
use std::sync::OnceLock;

const TAU: f64 = PI * 2.0;

// ------------------------------------------------------------------ curves

/// `slopes` in curve-editor.js.
fn slopes(points: &[[f64; 2]]) -> Vec<f64> {
    let n = points.len();
    if n < 2 {
        // The reference never reads these: one point is a constant curve.
        return vec![f64::NAN; n];
    }
    if n == 2 {
        let slope = (points[1][1] - points[0][1]) / (points[1][0] - points[0][0]);
        return vec![slope, slope];
    }
    let mut widths = Vec::with_capacity(n - 1);
    let mut differences = Vec::with_capacity(n - 1);
    for index in 0..n - 1 {
        widths.push(points[index + 1][0] - points[index][0]);
        differences.push((points[index + 1][1] - points[index][1]) / widths[index]);
    }
    let mut result = vec![0.0; n];
    for index in 1..n - 1 {
        if differences[index - 1] * differences[index] > 0.0 {
            let first = 2.0 * widths[index] + widths[index - 1];
            let second = widths[index] + 2.0 * widths[index - 1];
            result[index] = (first + second) / (first / differences[index - 1] + second / differences[index]);
        }
    }
    let endpoint = |w0: f64, w1: f64, d0: f64, d1: f64| {
        let mut value = ((2.0 * w0 + w1) * d0 - w0 * d1) / (w0 + w1);
        if js::sign(value) != js::sign(d0) {
            return 0.0;
        }
        if js::sign(d0) != js::sign(d1) && value.abs() > (3.0 * d0).abs() {
            value = 3.0 * d0;
        }
        value
    };
    result[0] = endpoint(widths[0], widths[1], differences[0], differences[1]);
    result[n - 1] = endpoint(widths[n - 2], widths[n - 3], differences[n - 2], differences[n - 3]);
    result
}

/// A curve with its slopes, `evaluateCurve` in curve-editor.js.
pub struct Curve {
    points: Vec<[f64; 2]>,
    slopes: Vec<f64>,
}

impl Curve {
    pub fn new(points: Vec<[f64; 2]>) -> Self {
        let slopes = slopes(&points);
        Curve { points, slopes }
    }

    pub fn evaluate(&self, x: f64) -> f64 {
        let p = &self.points;
        let last = p.len() - 1;
        if x <= p[0][0] {
            return p[0][1];
        }
        if x >= p[last][0] {
            return p[last][1];
        }
        let mut index = 0;
        while p[index + 1][0] < x {
            index += 1;
        }
        let width = p[index + 1][0] - p[index][0];
        let position = (x - p[index][0]) / width;
        let squared = position * position;
        let cubed = squared * position;
        (2.0 * cubed - 3.0 * squared + 1.0) * p[index][1]
            + (cubed - 2.0 * squared + position) * width * self.slopes[index]
            + (-2.0 * cubed + 3.0 * squared) * p[index + 1][1]
            + (cubed - squared) * width * self.slopes[index + 1]
    }

    /// `toneCurveValue`: the curve with Nikon Scan's Curves gamma. Nikon
    /// adds the gamma between the output black and white points (P0.y and
    /// Plast.y here): it clamps to 0..1 and then applies the output range
    /// (NikonScan4.ds MakeLut 0x10112d5f to 0x10112db5).
    fn tone(&self, gamma: f64, x: f64) -> f64 {
        let value = self.evaluate(x);
        if gamma == 1.0 {
            return value;
        }
        let last = self.points.len() - 1;
        let low = self.points[0][0];
        let high = self.points[last][0];
        if !(x > low && x < high) {
            return clamp01(value);
        }
        let n = (x - low) / (high - low);
        let bottom = self.points[0][1];
        let top = self.points[last][1];
        if top == bottom {
            return clamp01(value);
        }
        let normal = (value - bottom) / (top - bottom);
        clamp01(bottom + (top - bottom) * clamp01(normal + js::pow(n, 1.0 / gamma) - n))
    }

    /// Extrapolated tone curve for single-shoulder HDR highlight recovery:
    /// identical to `tone` on `<= x_top`, continuing linearly at top slope
    /// above `x_top` so highlights are never hard-clipped before the shoulder.
    fn tone_ext(&self, gamma: f64, x: f64) -> f64 {
        let last = self.points.len() - 1;
        let x_top = self.points[last][0];
        let y_top = self.points[last][1];
        if x <= x_top {
            return self.tone(gamma, x);
        }
        let span = x_top - self.points[0][0];
        let eps = js::min(0.02, span * 0.25);
        if eps <= 1e-6 {
            return js::max(0.0, y_top);
        }
        let y_prev = self.tone(gamma, x_top - eps);
        let slope = js::max(0.0, (y_top - y_prev) / eps);
        js::max(0.0, y_top + (x - x_top) * slope)
    }
}

#[inline]
fn clamp01(value: f64) -> f64 {
    js::max(0.0, js::min(1.0, value))
}

/// Reads the flat parameter arrays the JavaScript glue writes.
pub struct Reader<'a> {
    values: &'a [f64],
    at: usize,
}

impl<'a> Reader<'a> {
    pub fn new(values: &'a [f64]) -> Self {
        Reader { values, at: 0 }
    }

    pub fn next(&mut self) -> f64 {
        let value = self.values[self.at];
        self.at += 1;
        value
    }

    pub fn take(&mut self, count: usize) -> &'a [f64] {
        let values = &self.values[self.at..self.at + count];
        self.at += count;
        values
    }

    /// How many values are left.
    pub fn remaining(&self) -> usize {
        self.values.len() - self.at
    }

    /// A count, then that many (x, y) points.
    pub fn points(&mut self) -> Vec<[f64; 2]> {
        let count = self.next() as usize;
        self.take(count * 2).chunks_exact(2).map(|p| [p[0], p[1]]).collect()
    }
}

// --------------------------------------------------------------- tone tables

pub const HDR_LUT_LEN: usize = 4096;
const HDR_LUT_MAX: f64 = 4.0;

fn apply_quick_tones_ext(tones: &[f64; 5], value: f64) -> f64 {
    let vc = clamp01(value);
    let over = js::max(0.0, value - 1.0);
    let [whites, highlights, mids, shadows, blacks] = *tones;
    let mut x = vc;
    if shadows != 0.0 {
        let one = 1.0 - x;
        let one2 = one * one;
        x = clamp01(x + 0.12 * shadows * (x * x) * (one2 * one2 * one2) * (65536.0 / 729.0));
    }
    if mids != 0.0 {
        let one = 1.0 - x;
        x = clamp01(x + 0.15 * mids * (x * x) * (one * one) * 16.0);
    }
    if highlights != 0.0 {
        let x2 = x * x;
        let one = 1.0 - x;
        x = clamp01(x + 0.12 * highlights * (x2 * x2 * x2) * (one * one) * (65536.0 / 729.0));
    }
    if blacks != 0.0 {
        let one = 1.0 - x;
        let one2 = one * one;
        x = clamp01(x + 0.2 * blacks * (one2 * one2));
    }
    if whites != 0.0 {
        let x2 = x * x;
        x = js::max(0.0, x + 0.2 * whites * (x2 * x2));
    }
    x + over
}

/// Build unclipped float32 output tone tables over `[0.0, 4.0]` (`3 * 4096`
/// floats) plus per-channel top slopes (`3` floats) for single-shoulder HDR
/// highlight recovery in the browser.
pub fn hdr_output_luts(params: &[f64], out: &mut [f32], top_slopes: &mut [f32]) {
    let mut reader = Reader::new(params);
    let temperature = reader.next();
    let balance = [reader.next(), reader.next(), reader.next()];
    let contrast = reader.next();
    let brightness = reader.next();
    let gammas = [reader.next(), reader.next(), reader.next(), reader.next()];
    let curves: Vec<Curve> = (0..4).map(|_| Curve::new(reader.points())).collect();
    let tones = [reader.next(), reader.next(), reader.next(), reader.next(), reader.next()];
    let tones_on = !quick_tones::is_identity(&tones);
    let effective = [balance[0] + 0.35 * temperature, balance[1], balance[2] - 0.35 * temperature];
    let step = HDR_LUT_MAX / ((HDR_LUT_LEN - 1) as f64);
    for channel in 0..3 {
        let exp = js::pow(2.0, -effective[channel]);
        let b_exp = js::pow(2.0, -brightness);
        let base = channel * HDR_LUT_LEN;
        for index in 0..HDR_LUT_LEN {
            let x = (index as f64) * step;
            let mut value = curves[channel].tone_ext(gammas[channel], x);
            if effective[channel] != 0.0 {
                value = js::pow(js::max(0.0, value), exp);
            }
            value = curves[3].tone_ext(gammas[3], value);
            if contrast != 0.0 {
                value = js::min((value - 0.5) * (1.0 + contrast) + 0.5, 0.1 * value + 0.9);
            }
            if brightness != 0.0 {
                value = js::pow(js::max(0.0, value), b_exp);
            }
            if tones_on {
                value = apply_quick_tones_ext(&tones, value);
            }
            out[base + index] = js::max(0.0, value) as f32;
        }
        let slope = ((out[base + HDR_LUT_LEN - 1] as f64) - (out[base + HDR_LUT_LEN - 2] as f64)) / step;
        top_slopes[channel] = js::max(0.0, slope) as f32;
    }
}

#[inline]
fn lookup_hdr_lut(lut: &[f32], slope: f32, value: f64) -> f64 {
    if value <= 0.0 {
        return js::max(0.0, lut[0] as f64);
    }
    if value >= HDR_LUT_MAX {
        return js::max(0.0, (lut[HDR_LUT_LEN - 1] as f64) + (value - HDR_LUT_MAX) * (slope as f64));
    }
    let pos = (value / HDR_LUT_MAX) * ((HDR_LUT_LEN - 1) as f64);
    let idx = pos as usize;
    let frac = pos - (idx as f64);
    let a = lut[idx] as f64;
    let b = lut[idx + 1] as f64;
    js::max(0.0, a + (b - a) * frac)
}

fn percentile_9999(values: &mut [f64]) -> f64 {
    let n = values.len();
    if n == 0 {
        return 1.0;
    }
    let pos = (n - 1) as f64 * 0.9999;
    let low = pos.floor() as usize;
    let high = (low + 1).min(n - 1);
    let frac = pos - (low as f64);
    let (_, low_ref, rest) = values.select_nth_unstable_by(low, |a, b| a.total_cmp(b));
    let low_val = *low_ref;
    if high == low || frac == 0.0 {
        return low_val;
    }
    let high_val = rest
        .iter()
        .copied()
        .min_by(|a, b| a.total_cmp(b))
        .unwrap_or(low_val);
    low_val + (high_val - low_val) * frac
}

/// Apply unclipped HDR output LUTs + grading + ONE ratio-preserving concave C1
/// Mobius shoulder at `knee` (`0.50..0.95`, default `0.90`) + LCH/controls on
/// RGBA8 + per-pixel `scale` (`>= 1.0`).
#[allow(clippy::too_many_arguments)]
pub fn edit_pixels_hdr(
    source: &[u8],
    scale: &[f32],
    width: usize,
    height: usize,
    crop: [f64; 4],
    knee_in: f64,
    cached_peak: f64,
    hdr_luts: &[f32],
    top_slopes: &[f32],
    offsets: &[f32],
    control_params: &[f64],
    target: &mut [u8],
    mut histograms: Option<&mut [u32]>,
) -> f64 {
    let pixels = width * height;
    let has_scale = scale.len() == pixels;
    let graded = offsets.len() == 768 && offsets.iter().any(|v| *v != 0.0);
    let knee = crate::precal::clamp_highlight_knee(knee_in);

    // Precompute exact 256-entry fast tables for pixels with scale == 1.0 (~97% of pixels)
    // so both Pass 1 and Pass 2 avoid float division and linear LUT interpolation.
    let mut lut_s1 = [[0.0f64; 256]; 3];
    let mut u8_s1 = [[0u8; 256]; 3];
    let mut under_knee = [[false; 256]; 3];
    for ch in 0..3 {
        let lut = &hdr_luts[ch * HDR_LUT_LEN..(ch + 1) * HDR_LUT_LEN];
        let slope = top_slopes[ch];
        for code in 0..256 {
            let val = lookup_hdr_lut(lut, slope, code as f64 / 255.0);
            lut_s1[ch][code] = val;
            u8_s1[ch][code] = js::round(clamp01(val) * 255.0) as u8;
            under_knee[ch][code] = val <= knee;
        }
    }

    let eval_pixel = |p_idx: usize| -> [f64; 3] {
        let base = p_idx * 4;
        let sr = source[base] as usize;
        let sg = source[base + 1] as usize;
        let sb = source[base + 2] as usize;
        let s = if has_scale { scale[p_idx] } else { 1.0f32 };
        let mut v = if s == 1.0f32 {
            [lut_s1[0][sr], lut_s1[1][sg], lut_s1[2][sb]]
        } else {
            let sf = s as f64 * (1.0 / 255.0);
            [
                lookup_hdr_lut(&hdr_luts[0..HDR_LUT_LEN], top_slopes[0], sr as f64 * sf),
                lookup_hdr_lut(&hdr_luts[HDR_LUT_LEN..2 * HDR_LUT_LEN], top_slopes[1], sg as f64 * sf),
                lookup_hdr_lut(&hdr_luts[2 * HDR_LUT_LEN..3 * HDR_LUT_LEN], top_slopes[2], sb as f64 * sf),
            ]
        };
        if graded {
            let luma_f = v[0] * 0.2126 + v[1] * 0.7152 + v[2] * 0.0722;
            let luma = (clamp01(luma_f) * 255.0).round() as usize;
            for ch in 0..3 {
                v[ch] = js::max(0.0, v[ch] + (offsets[ch * 256 + luma] as f64) / 255.0);
            }
        }
        v
    };

    // Pass 1: 4x4 block-averaged 99.99% peak inside active crop (skipped when cached_peak > 0).
    let peak = if cached_peak.is_finite() && cached_peak >= 1.0 {
        cached_peak
    } else {
        let row0 = ((crop[1] * height as f64).floor() as isize).clamp(0, (height.saturating_sub(1)) as isize) as usize;
        let row1 = ((crop[3] * height as f64).ceil() as isize).clamp((row0 + 1) as isize, height as isize) as usize;
        let col0 = ((crop[0] * width as f64).floor() as isize).clamp(0, (width.saturating_sub(1)) as isize) as usize;
        let col1 = ((crop[2] * width as f64).ceil() as isize).clamp((col0 + 1) as isize, width as isize) as usize;
        let ch_h = row1 - row0;
        let ch_w = col1 - col0;
        let mut samples: Vec<f64> = if ch_h >= 4 && ch_w >= 4 {
            let brs = ch_h / 4;
            let bcs = ch_w / 4;
            let mut out = Vec::with_capacity(brs * bcs);
            for br in 0..brs {
                let r0 = row0 + br * 4;
                for bc in 0..bcs {
                    let c0 = col0 + bc * 4;
                    let mut rs = [0.0f64; 4];
                    for (dr, row_sum) in rs.iter_mut().enumerate() {
                        let b = (r0 + dr) * width + c0;
                        let m0 = { let v = eval_pixel(b); v[0].max(v[1]).max(v[2]) };
                        let m1 = { let v = eval_pixel(b + 1); v[0].max(v[1]).max(v[2]) };
                        let m2 = { let v = eval_pixel(b + 2); v[0].max(v[1]).max(v[2]) };
                        let m3 = { let v = eval_pixel(b + 3); v[0].max(v[1]).max(v[2]) };
                        *row_sum = (m0 + m1) + (m2 + m3);
                    }
                    out.push(((rs[0] + rs[1]) + (rs[2] + rs[3])) * 0.0625);
                }
            }
            out
        } else {
            let mut out = Vec::with_capacity(ch_h * ch_w);
            for r in row0..row1 {
                for c in col0..col1 {
                    let v = eval_pixel(r * width + c);
                    out.push(v[0].max(v[1]).max(v[2]));
                }
            }
            out
        };
        js::max(1.0, percentile_9999(&mut samples))
    };
    let shoulder_on = peak > 1.0 + 1e-9 && knee < 1.0 - 1e-9;
    let span_out = 1.0 - knee;
    let inv_span_out = if shoulder_on { 1.0 / span_out } else { 0.0 };
    let mobius_c = if shoulder_on { 1.0 - span_out / (peak - knee) } else { 0.0 };

    // Pass 2: apply single ratio-preserving Mobius shoulder + optional LCH/controls.
    let stage = !control_params.is_empty() && control_params[0] != 0.0;
    if let Some(counts) = histograms.as_deref_mut() {
        counts.fill(0);
    }
    let identity_lut: [u8; 768] = core::array::from_fn(|i| (i & 255) as u8);
    let zero_offsets = [0.0f32; 768];

    for p_idx in 0..pixels {
        let base = p_idx * 4;
        if source[base + 3] == 0 {
            target[base] = 0;
            target[base + 1] = 0;
            target[base + 2] = 0;
            target[base + 3] = 0;
            continue;
        }
        let s = if has_scale { scale[p_idx] } else { 1.0f32 };
        let (r, g, b) = if !graded && s == 1.0f32 {
            let sr = source[base] as usize;
            let sg = source[base + 1] as usize;
            let sb = source[base + 2] as usize;
            if !shoulder_on || (under_knee[0][sr] && under_knee[1][sg] && under_knee[2][sb]) {
                (u8_s1[0][sr], u8_s1[1][sg], u8_s1[2][sb])
            } else {
                let v0 = lut_s1[0][sr];
                let v1 = lut_s1[1][sg];
                let v2 = lut_s1[2][sb];
                let m = v0.max(v1).max(v2);
                let rolled = if m >= peak {
                    1.0
                } else {
                    let t = (m - knee) * inv_span_out;
                    let y = knee + span_out * (t / (1.0 + mobius_c * t));
                    if y < 1.0 { y } else { 1.0 }
                };
                let factor = rolled / m;
                (
                    js::round(clamp01(v0 * factor) * 255.0) as u8,
                    js::round(clamp01(v1 * factor) * 255.0) as u8,
                    js::round(clamp01(v2 * factor) * 255.0) as u8,
                )
            }
        } else {
            let mut v = eval_pixel(p_idx);
            if shoulder_on {
                let m = v[0].max(v[1]).max(v[2]);
                if m > knee {
                    let rolled = if m >= peak {
                        1.0
                    } else {
                        let t = (m - knee) * inv_span_out;
                        let y = knee + span_out * (t / (1.0 + mobius_c * t));
                        if y < 1.0 { y } else { 1.0 }
                    };
                    let factor = rolled / m;
                    v[0] *= factor;
                    v[1] *= factor;
                    v[2] *= factor;
                }
            }
            (
                js::round(clamp01(v[0]) * 255.0) as u8,
                js::round(clamp01(v[1]) * 255.0) as u8,
                js::round(clamp01(v[2]) * 255.0) as u8,
            )
        };
        target[base] = r;
        target[base + 1] = g;
        target[base + 2] = b;
        target[base + 3] = 255;
        if !stage
            && let Some(counts) = histograms.as_deref_mut()
        {
            counts[r as usize] += 1;
            counts[256 + g as usize] += 1;
            counts[512 + b as usize] += 1;
            counts[768 + luma_byte(r as f64, g as f64, b as f64)] += 1;
        }
    }
    if stage {
        let intermediate = target.to_vec();
        edit_pixels(&intermediate, target, &identity_lut, &zero_offsets, control_params, histograms);
    }
    peak
}

/// `outputLuts`. Parameters: temperature, balance (3), contrast, brightness,
/// gammas (red, green, blue, master), then the red, green, blue and master
/// curves (each a count and points), then the five quick tone sliders
/// (whites, highlights, mids, shadows, blacks).
pub fn output_luts(params: &[f64], out: &mut [u8]) {
    let mut reader = Reader::new(params);
    let temperature = reader.next();
    let balance = [reader.next(), reader.next(), reader.next()];
    let contrast = reader.next();
    let brightness = reader.next();
    let gammas = [reader.next(), reader.next(), reader.next(), reader.next()];
    let curves: Vec<Curve> = (0..4).map(|_| Curve::new(reader.points())).collect();
    let tones = [reader.next(), reader.next(), reader.next(), reader.next(), reader.next()];
    let tones_on = !quick_tones::is_identity(&tones);
    let effective = [balance[0] + 0.35 * temperature, balance[1], balance[2] - 0.35 * temperature];
    for channel in 0..3 {
        for code in 0..256 {
            let mut value = curves[channel].tone(gammas[channel], code as f64 / 255.0);
            value = js::pow(clamp01(value), js::pow(2.0, -effective[channel]));
            value = curves[3].tone(gammas[3], value);
            if contrast != 0.0 {
                value = js::min((value - 0.5) * (1.0 + contrast) + 0.5, 0.1 * value + 0.9);
            }
            if brightness != 0.0 {
                value = js::pow(clamp01(value), js::pow(2.0, -brightness));
            }
            // The quick tone sliders run last; all at 0 skips them.
            if tones_on {
                value = quick_tones::apply(&tones, clamp01(value));
            }
            out[channel * 256 + code] = js::round(clamp01(value) * 255.0) as u8;
        }
    }
}

fn smoothstep(low: f64, high: f64, value: f64) -> f64 {
    let x = clamp01((value - low) / (high - low));
    x * x * (3.0 - 2.0 * x)
}

/// `gradingOffsets`. Parameters: hue and amount of shadows, midtones and
/// highlights. The table is float32, as the reference's Float32Array.
pub fn grading_offsets(params: &[f64], out: &mut [f32]) {
    let weights = [0.2126, 0.7152, 0.0722];
    let mut grades = [([0.0f64; 3], 0.0f64); 3];
    for grade in 0..3 {
        let hue = params[grade * 2];
        let amount = params[grade * 2 + 1];
        let angle = hue * PI / 180.0;
        let tint = [js::cos(angle), js::cos(angle - 2.0 * PI / 3.0), js::cos(angle - 4.0 * PI / 3.0)];
        let neutral = tint[0] * weights[0] + tint[1] * weights[1] + tint[2] * weights[2];
        grades[grade] = ([tint[0] - neutral, tint[1] - neutral, tint[2] - neutral], amount);
    }
    out.fill(0.0);
    for code in 0..256 {
        let luma = code as f64 / 255.0;
        let w = [
            1.0 - smoothstep(0.0, 0.55, luma),
            smoothstep(0.0, 0.5, luma) * (1.0 - smoothstep(0.5, 1.0, luma)),
            smoothstep(0.45, 1.0, luma),
        ];
        for grade in 0..3 {
            let (delta, amount) = grades[grade];
            let strength = amount * w[grade] * 0.22 * 255.0;
            for channel in 0..3 {
                let index = channel * 256 + code;
                out[index] = (out[index] as f64 + delta[channel] * strength) as f32;
            }
        }
    }
}

// ------------------------------------------------------------ colour tables

struct Tables {
    hsl_centers: [f64; 8],
    hsl_gaps: [f64; 8],
    m: [[f64; 3]; 3],
    n: [[f64; 3]; 3],
    white: [f64; 3],
    epsilon: f64,
    k: f64,
    decoded_bytes: [f64; 256],
    byte_steps: [f64; 256],
}

static TABLES: OnceLock<Tables> = OnceLock::new();

const RGB_TO_XYZ: [[f64; 3]; 3] = [
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
];

fn invert3(m: [[f64; 3]; 3]) -> [[f64; 3]; 3] {
    let [[a, b, c], [d, e, f], [g, h, i]] = m;
    let big_a = e * i - f * h;
    let big_b = -(d * i - f * g);
    let big_c = d * h - e * g;
    let det = a * big_a + b * big_b + c * big_c;
    [
        [big_a / det, -(b * i - c * h) / det, (b * f - c * e) / det],
        [big_b / det, (a * i - c * g) / det, -(a * f - c * d) / det],
        [big_c / det, -(a * h - b * g) / det, (a * e - b * d) / det],
    ]
}

fn decode(v: f64) -> f64 {
    if v <= 0.04045 { v / 12.92 } else { js::pow((v + 0.055) / 1.055, 2.4) }
}

fn encode(v: f64) -> f64 {
    let c = js::max(0.0, js::min(1.0, v));
    if c <= 0.0031308 { c * 12.92 } else { 1.055 * js::pow(c, 1.0 / 2.4) - 0.055 }
}

fn byte_of_linear(v: f64) -> f64 {
    js::round(js::max(0.0, js::min(1.0, encode(v))) * 255.0)
}

fn tables() -> &'static Tables {
    TABLES.get_or_init(|| {
        let references = [
            [1.0, 0.0, 0.0], [1.0, 0.5, 0.0], [1.0, 1.0, 0.0], [0.0, 1.0, 0.0],
            [0.0, 1.0, 1.0], [0.0, 0.0, 1.0], [0.5, 0.0, 1.0], [1.0, 0.0, 1.0],
        ];
        let mut hsl_centers = [0.0; 8];
        for (index, [r, g, b]) in references.iter().enumerate() {
            let luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
            hsl_centers[index] = ((-js::atan2(b - luma, r - luma)) % TAU + TAU) % TAU;
        }
        let mut hsl_gaps = [0.0; 8];
        for index in 0..8 {
            let next = hsl_centers[(index + 1) % 8];
            hsl_gaps[index] = ((next - hsl_centers[index]) % TAU + TAU) % TAU;
        }
        let white = [
            RGB_TO_XYZ[0][0] + RGB_TO_XYZ[0][1] + RGB_TO_XYZ[0][2],
            RGB_TO_XYZ[1][0] + RGB_TO_XYZ[1][1] + RGB_TO_XYZ[1][2],
            RGB_TO_XYZ[2][0] + RGB_TO_XYZ[2][1] + RGB_TO_XYZ[2][2],
        ];
        let mut decoded_bytes = [0.0; 256];
        for (code, value) in decoded_bytes.iter_mut().enumerate() {
            *value = decode(code as f64 / 255.0);
        }
        let mut byte_steps = [0.0; 256];
        byte_steps[0] = f64::NEG_INFINITY;
        for code in 1..256 {
            let (mut low, mut high) = (0.0f64, 1.0f64);
            loop {
                let middle = (low + high) / 2.0;
                if middle == low || middle == high {
                    break;
                }
                if byte_of_linear(middle) >= code as f64 { high = middle } else { low = middle }
            }
            byte_steps[code] = high;
        }
        Tables {
            hsl_centers,
            hsl_gaps,
            m: RGB_TO_XYZ,
            n: invert3(RGB_TO_XYZ),
            white,
            epsilon: js::pow(6.0 / 29.0, 3.0),
            k: 3.0 * js::pow(6.0 / 29.0, 2.0),
            decoded_bytes,
            byte_steps,
        }
    })
}

#[inline]
fn lab_f(t: f64, tables: &Tables) -> f64 {
    if t > tables.epsilon { js::cbrt(t) } else { t / tables.k + 4.0 / 29.0 }
}

#[inline]
fn lab_f_inverse(t: f64, tables: &Tables) -> f64 {
    if t > 6.0 / 29.0 { js::pow(t, 3.0) } else { tables.k * (t - 4.0 / 29.0) }
}

const STEP_GUARD: f64 = 1e-12;

/// `encodeByte`: `Math.round(clamp(encode(v)) * 255)` by table search.
fn encode_byte(v: f64, tables: &Tables) -> u32 {
    if !(v > STEP_GUARD && v < 1.0 - STEP_GUARD) {
        return byte_of_linear(v) as u32;
    }
    let steps = &tables.byte_steps;
    let (mut low, mut high) = (0usize, 255usize);
    while low < high {
        let middle = (low + high + 1) >> 1;
        if steps[middle] <= v { low = middle } else { high = middle - 1 }
    }
    if v - steps[low] < STEP_GUARD || (low < 255 && steps[low + 1] - v < STEP_GUARD) {
        return byte_of_linear(v) as u32;
    }
    low as u32
}

/// `hueInput`: f(Y), C* and the hue table code of one colour (0 to 1).
fn hue_input(red: f64, green: f64, blue: f64, tables: &Tables) -> (f64, f64, usize) {
    let (m, w) = (&tables.m, &tables.white);
    let (l0, l1, l2) = (decode(red), decode(green), decode(blue));
    let fx = lab_f((m[0][0] * l0 + m[0][1] * l1 + m[0][2] * l2) / w[0], tables);
    let fy = lab_f((m[1][0] * l0 + m[1][1] * l1 + m[1][2] * l2) / w[1], tables);
    let fz = lab_f((m[2][0] * l0 + m[2][1] * l1 + m[2][2] * l2) / w[2], tables);
    let a = 500.0 * (fx - fy);
    let b = 200.0 * (fy - fz);
    let turns = ((js::atan2(b, a) / (2.0 * PI)) % 1.0 + 1.0) % 1.0;
    let code = (js::to_int32((turns * 65536.0 + 0.5).floor()) & 0xffff) as usize;
    (fy, js::hypot(a, b), code)
}

/// `hueOutputPacked`.
fn hue_output_packed(fy: f64, chroma: f64, cosine: f64, sine: f64, tables: &Tables) -> u32 {
    let (n, w) = (&tables.n, &tables.white);
    let x = lab_f_inverse(fy + chroma * cosine / 500.0, tables) * w[0];
    let y = lab_f_inverse(fy, tables) * w[1];
    let z = lab_f_inverse(fy - chroma * sine / 200.0, tables) * w[2];
    (encode_byte(n[0][0] * x + n[0][1] * y + n[0][2] * z, tables) << 16)
        | (encode_byte(n[1][0] * x + n[1][1] * y + n[1][2] * z, tables) << 8)
        | encode_byte(n[2][0] * x + n[2][1] * y + n[2][2] * z, tables)
}

/// `byteHueTurns`.
fn byte_hue_turns(red: u8, green: u8, blue: u8, tables: &Tables) -> f64 {
    let (m, w, d) = (&tables.m, &tables.white, &tables.decoded_bytes);
    let (l0, l1, l2) = (d[red as usize], d[green as usize], d[blue as usize]);
    let fx = lab_f((m[0][0] * l0 + m[0][1] * l1 + m[0][2] * l2) / w[0], tables);
    let fy = lab_f((m[1][0] * l0 + m[1][1] * l1 + m[1][2] * l2) / w[1], tables);
    let fz = lab_f((m[2][0] * l0 + m[2][1] * l1 + m[2][2] * l2) / w[2], tables);
    ((js::atan2(200.0 * (fy - fz), 500.0 * (fx - fy)) / (2.0 * PI)) % 1.0 + 1.0) % 1.0
}

/// `hueCurveShift`. Points are (x, height, half-width).
fn hue_curve_shift(points: &[[f64; 3]], x: f64) -> f64 {
    let count = points.len();
    if count == 0 {
        return 0.0;
    }
    let mut below: isize = -1;
    while ((below + 1) as usize) < count && points[(below + 1) as usize][0] <= x {
        below += 1;
    }
    let previous = if below < 0 { count - 1 } else { below as usize };
    let following = if (below + 1) as usize >= count { 0 } else { (below + 1) as usize };
    let px = points[previous][0] - if below < 0 { 1.0 } else { 0.0 };
    let qx = points[following][0] + if (below + 1) as usize >= count { 1.0 } else { 0.0 };
    let (pv, pw) = (points[previous][1], points[previous][2]);
    let (qv, qw) = (points[following][1], points[following][2]);
    let dp = x - px;
    let dq = qx - x;
    let reach_p = dp < pw;
    let reach_q = dq < qw;
    if reach_p && reach_q {
        let a = js::max(px, qx - qw);
        let b = js::min(qx, px + pw);
        let kp = PI * (pw - (a - px)) / pw / (b - a);
        let kq = PI * (qw - (qx - b)) / qw / (b - a);
        return pv * (1.0 - js::cos((b - x) * kp)) / 2.0 + qv * (1.0 - js::cos((x - a) * kq)) / 2.0;
    }
    if reach_p {
        return pv * (1.0 - js::cos(PI * (pw - dp) / pw)) / 2.0;
    }
    if reach_q {
        return qv * (1.0 - js::cos(PI * (qw - dq) / qw)) / 2.0;
    }
    0.0
}

/// `hueTableTurns`.
fn hue_table_turns(points: &[[f64; 3]], code: usize, offset: f64) -> f64 {
    let x = code as f64 / 65536.0;
    let out = (x + (hue_curve_shift(points, x) - offset) / 2.0 + 2.0) % 1.0;
    (js::to_int32((65536.0 * out + 0.5).trunc()) & 0xffff) as f64 / 65536.0
}

// ----------------------------------------------------------- colour controls

/// The colour controls of one render. Parameters: active, hue on, luminance,
/// saturation, vibrance, hue turn, HSL present, hue offset, then 24 HSL
/// values, the lightness and chroma curves (count and points) and the hue
/// curve (count and x, height, half-width triples; NaN for a missing width).
struct Controls {
    luminance: f64,
    saturation: f64,
    vibrance: f64,
    hue_turn: f64,
    hsl: Option<[f64; 24]>,
    lightness: Curve,
    chroma: Curve,
}

struct Stage {
    base_key: Vec<u64>,
    hue_key: Vec<u64>,
    controls: Option<Controls>,
    hue_on: bool,
    cosine: Vec<f64>,
    sine: Vec<f64>,
    generation: u32,
}

/// Remembered results per 24-bit colour: open addressing, linear probing,
/// cleared at 70 percent full (as the reference's memo).
struct Memo {
    keys: Vec<i32>,
    values: Vec<u32>,
    lightness: Vec<f64>,
    chroma: Vec<f64>,
    code: Vec<u32>,
    generation: Vec<u32>,
    count: usize,
}

const MEMO_BITS: u32 = 20;

impl Memo {
    fn new() -> Self {
        let size = 1usize << MEMO_BITS;
        Memo {
            keys: vec![-1; size],
            values: vec![0; size],
            lightness: vec![0.0; size],
            chroma: vec![0.0; size],
            code: vec![0; size],
            generation: vec![0; size],
            count: 0,
        }
    }

    fn clear(&mut self) {
        if self.count != 0 {
            self.keys.fill(-1);
        }
        self.count = 0;
    }
}

struct State {
    stage: Option<Stage>,
    memo: Option<Memo>,
}

static mut STATE: State = State { stage: None, memo: None };
static mut LCH_MEMO_STORE: Option<(Vec<i32>, Vec<u32>, usize)> = None;

#[allow(static_mut_refs)]
fn state() -> &'static mut State {
    // The module runs on one thread; each worker has its own instance.
    unsafe { &mut STATE }
}

fn bits(values: &[f64]) -> Vec<u64> {
    values.iter().map(|v| v.to_bits()).collect()
}

fn prepare(params: &[f64]) -> &'static Stage {
    let mut reader = Reader::new(params);
    let active = reader.next() != 0.0;
    let hue_on = reader.next() != 0.0;
    let luminance = reader.next();
    let saturation = reader.next();
    let vibrance = reader.next();
    let hue_turn = reader.next();
    let hsl_present = reader.next() != 0.0;
    let hue_offset = reader.next();
    let hsl_values = reader.take(24);
    let lightness = reader.points();
    let chroma = reader.points();
    let hue_start = reader.at;
    let hue_count = reader.next() as usize;
    let hue_points: Vec<[f64; 3]> = reader.take(hue_count * 3).chunks_exact(3).map(|p| [p[0], p[1], p[2]]).collect();
    // The hue offset belongs to the hue key, so a hue drag keeps the memo.
    let mut base_key = bits(&params[..hue_start]);
    base_key[7] = 0;
    let mut hue_key = bits(&params[hue_start..]);
    hue_key.push(hue_offset.to_bits());
    let state = state();
    if let Some(stage) = state.stage.as_mut() {
        if stage.base_key == base_key {
            if stage.controls.is_none() || !stage.hue_on || stage.hue_key == hue_key {
                return state.stage.as_ref().unwrap();
            }
            let (cosine, sine) = hue_table(&hue_points, hue_offset);
            stage.cosine = cosine;
            stage.sine = sine;
            stage.hue_key = hue_key;
            stage.generation += 1;
            return state.stage.as_ref().unwrap();
        }
    }
    let controls = active.then(|| {
        let mut hsl = [0.0; 24];
        hsl.copy_from_slice(hsl_values);
        Controls {
            luminance,
            saturation,
            vibrance,
            hue_turn,
            hsl: hsl_present.then_some(hsl),
            lightness: Curve::new(lightness),
            chroma: Curve::new(chroma),
        }
    });
    let (cosine, sine) = if controls.is_some() && hue_on { hue_table(&hue_points, hue_offset) } else { (Vec::new(), Vec::new()) };
    if controls.is_some() {
        state.memo.get_or_insert_with(Memo::new).clear();
    }
    state.stage = Some(Stage { base_key, hue_key, controls, hue_on, cosine, sine, generation: 1 });
    state.stage.as_ref().unwrap()
}

/// `hueTable`: the cosine and sine of each output angle.
fn hue_table(points: &[[f64; 3]], offset: f64) -> (Vec<f64>, Vec<f64>) {
    let mut cosine = vec![0.0; 65536];
    let mut sine = vec![0.0; 65536];
    for code in 0..65536 {
        let angle = hue_table_turns(points, code, offset) * 2.0 * PI;
        cosine[code] = js::cos(angle);
        sine[code] = js::sin(angle);
    }
    (cosine, sine)
}

/// `hslMix`.
fn hsl_mix(values: &[f64; 24], luma: f64, chroma: f64, angle: f64, tables: &Tables) -> (f64, f64, f64) {
    let (centers, gaps) = (&tables.hsl_centers, &tables.hsl_gaps);
    let count = 8;
    let position = ((-angle) % TAU + TAU) % TAU;
    let mut low = count - 1;
    for index in 0..count {
        if centers[index] <= position {
            low = index;
        }
    }
    let high = (low + 1) % count;
    let t = ((position - centers[low]) % TAU + TAU) % TAU / gaps[low];
    let weight_high = (1.0 - js::cos(PI * js::min(1.0, t))) / 2.0;
    let weight_low = 1.0 - weight_high;
    let shift = |index: usize| {
        let value = values[index * 3];
        let gap = if value >= 0.0 { gaps[index] } else { gaps[(index + count - 1) % count] };
        value * gap * 0.5
    };
    let x = js::max(0.0, js::min(1.0, chroma / 0.12));
    let fade = x * x * (3.0 - 2.0 * x);
    let hue = (weight_low * shift(low) + weight_high * shift(high)) * fade;
    let saturation = weight_low * values[low * 3 + 1] + weight_high * values[high * 3 + 1];
    let luminance = (weight_low * values[low * 3 + 2] + weight_high * values[high * 3 + 2]) * fade;
    (
        clamp01(luma * js::pow(2.0, luminance)),
        chroma * js::max(0.0, 1.0 + saturation),
        angle - hue,
    )
}

/// `colorControlBase`: the clamped colour after the controls, before the hue curve.
fn control_base(c: &Controls, red: u32, green: u32, blue: u32, tables: &Tables) -> [f64; 3] {
    let r = red as f64 / 255.0;
    let g = green as f64 / 255.0;
    let b = blue as f64 / 255.0;
    let mut luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    let u = r - luma;
    let v = b - luma;
    let mut chroma = js::hypot(u, v);
    let mut angle = js::atan2(v, u) + PI * c.hue_turn;
    let mut scale = js::max(0.0, 1.0 + c.saturation);
    scale *= js::max(0.0, 1.0 + c.vibrance * (1.0 - js::min(1.0, chroma * 2.0)));
    chroma *= scale;
    luma = clamp01(luma + 0.25 * c.luminance);
    if let Some(hsl) = &c.hsl {
        (luma, chroma, angle) = hsl_mix(hsl, luma, chroma, angle, tables);
    }
    luma = c.lightness.evaluate(luma);
    chroma = c.chroma.evaluate(js::min(1.0, chroma / SQRT_2)) * SQRT_2;
    let r = luma + js::cos(angle) * chroma;
    let b = luma + js::sin(angle) * chroma;
    let g = (luma - 0.2126 * r - 0.0722 * b) / 0.7152;
    [clamp01(r), clamp01(g), clamp01(b)]
}

#[inline]
fn pack(rgb: [f64; 3]) -> u32 {
    ((js::round(clamp01(rgb[0]) * 255.0) as u32) << 16)
        | ((js::round(clamp01(rgb[1]) * 255.0) as u32) << 8)
        | js::round(clamp01(rgb[2]) * 255.0) as u32
}

#[inline]
fn clamp_byte(value: f64) -> u32 {
    js::max(0.0, js::min(255.0, js::round(value))) as u32
}

#[inline]
fn luma_byte(r: f64, g: f64, b: f64) -> usize {
    js::max(0.0, js::min(255.0, js::round(0.2126 * r + 0.7152 * g + 0.0722 * b))) as usize
}

/// `editPixels` over RGBA bytes. `histograms`, when given, holds red,
/// green, blue and luma counts (4 by 256).
pub fn edit_pixels(
    source: &[u8],
    target: &mut [u8],
    luts: &[u8],
    offsets: &[f32],
    controls: &[f64],
    mut histograms: Option<&mut [u32]>,
) {
    let tables = tables();
    let stage = prepare(controls);
    let state = state();
    let memo = if stage.controls.is_some() { state.memo.as_mut() } else { None };
    let (shift, mask) = (32 - MEMO_BITS, (1u32 << MEMO_BITS) - 1);
    let limit = ((1usize << MEMO_BITS) as f64 * 0.7).floor() as usize;
    let mut memo = memo;
    for index in (0..source.len()).step_by(4) {
        if source[index + 3] == 0 {
            target[index..index + 4].fill(0);
            continue;
        }
        let red = luts[source[index] as usize] as f64;
        let green = luts[256 + source[index + 1] as usize] as f64;
        let blue = luts[512 + source[index + 2] as usize] as f64;
        let luma = luma_byte(red, green, blue);
        let mut r = clamp_byte(red + offsets[luma] as f64);
        let mut g = clamp_byte(green + offsets[256 + luma] as f64);
        let mut b = clamp_byte(blue + offsets[512 + luma] as f64);
        if let (Some(controls), Some(memo)) = (stage.controls.as_ref(), memo.as_deref_mut()) {
            let color = ((r << 16) | (g << 8) | b) as i32;
            let mut slot = (color.wrapping_mul(-1640531535) as u32 >> shift) as usize;
            while memo.keys[slot] != -1 && memo.keys[slot] != color {
                slot = (slot + 1) & mask as usize;
            }
            let packed = if memo.keys[slot] == color {
                if !stage.hue_on || memo.generation[slot] == stage.generation {
                    memo.values[slot]
                } else {
                    let code = memo.code[slot] as usize;
                    let value = hue_output_packed(memo.lightness[slot], memo.chroma[slot], stage.cosine[code], stage.sine[code], tables);
                    memo.values[slot] = value;
                    memo.generation[slot] = stage.generation;
                    value
                }
            } else {
                let rgb = control_base(controls, r, g, b, tables);
                let (mut lightness, mut chroma, mut code) = (0.0, 0.0, 0usize);
                let value = if stage.hue_on {
                    (lightness, chroma, code) = hue_input(rgb[0], rgb[1], rgb[2], tables);
                    hue_output_packed(lightness, chroma, stage.cosine[code], stage.sine[code], tables)
                } else {
                    pack(rgb)
                };
                if memo.count >= limit {
                    memo.clear();
                    slot = (color.wrapping_mul(-1640531535) as u32 >> shift) as usize;
                }
                memo.keys[slot] = color;
                memo.values[slot] = value;
                memo.count += 1;
                if stage.hue_on {
                    memo.lightness[slot] = lightness;
                    memo.chroma[slot] = chroma;
                    memo.code[slot] = code as u32;
                    memo.generation[slot] = stage.generation;
                }
                value
            };
            r = packed >> 16;
            g = (packed >> 8) & 255;
            b = packed & 255;
        }
        target[index] = r as u8;
        target[index + 1] = g as u8;
        target[index + 2] = b as u8;
        target[index + 3] = 255;
        if let Some(counts) = histograms.as_deref_mut() {
            counts[r as usize] += 1;
            counts[256 + g as usize] += 1;
            counts[512 + b as usize] += 1;
            counts[768 + luma_byte(r as f64, g as f64, b as f64)] += 1;
        }
    }
}

struct FastLutCache {
    key: Vec<u64>,
    lut: Vec<[u8; 3]>, // 17 * 17 * 17 = 4,913 entries
}

static mut FAST_LUT_CACHE: Option<FastLutCache> = None;

/// Fast 17×17×17 tetrahedral 3D-LUT interactive preview for colour controls
/// (LCH / HSL / Vibrance). Builds the 4,913-node table once per control change
/// and applies pure integer/fixed-point tetrahedral interpolation to every
/// pixel — no per-pixel trig, Lab conversion, or hash-table thrashing.
///
/// Exact `edit_pixels` still runs on settle (`_scheduleExact`) and in
/// `checkPixelMath`, so final pixels remain bit-for-bit identical.
pub fn edit_pixels_fast(
    source: &[u8],
    target: &mut [u8],
    luts: &[u8],
    offsets: &[f32],
    controls: &[f64],
) {
    let tables = tables();
    let active = controls.first().copied().unwrap_or(0.0) != 0.0;
    if !active {
        // Pure 1D LUT + grading fast path (identical to edit_pixels without colour controls).
        for index in (0..source.len()).step_by(4) {
            if source[index + 3] == 0 {
                target[index..index + 4].fill(0);
                continue;
            }
            let red = luts[source[index] as usize] as f64;
            let green = luts[256 + source[index + 1] as usize] as f64;
            let blue = luts[512 + source[index + 2] as usize] as f64;
            let luma = luma_byte(red, green, blue);
            target[index] = clamp_byte(red + offsets[luma] as f64) as u8;
            target[index + 1] = clamp_byte(green + offsets[256 + luma] as f64) as u8;
            target[index + 2] = clamp_byte(blue + offsets[512 + luma] as f64) as u8;
            target[index + 3] = 255;
        }
        return;
    }

    const N: usize = 17;
    let key: Vec<u64> = controls.iter().map(|v| v.to_bits()).collect();
    #[allow(static_mut_refs)]
    let lut: &[[u8; 3]] = unsafe {
        let needs_build = match FAST_LUT_CACHE.as_ref() {
            Some(c) => c.key != key,
            None => true,
        };
        if needs_build {
            let stage = prepare(controls);
            let mut table = vec![[0u8; 3]; N * N * N];
            if let Some(ctrl) = stage.controls.as_ref() {
                for ri in 0..N {
                    let r = ((ri * 255 + 8) / 16) as u32;
                    for gi in 0..N {
                        let g = ((gi * 255 + 8) / 16) as u32;
                        for bi in 0..N {
                            let b = ((bi * 255 + 8) / 16) as u32;
                            let rgb = control_base(ctrl, r, g, b, tables);
                            let packed = if stage.hue_on {
                                let (fy, ch, code) = hue_input(rgb[0], rgb[1], rgb[2], tables);
                                hue_output_packed(
                                    fy,
                                    ch,
                                    stage.cosine[code],
                                    stage.sine[code],
                                    tables,
                                )
                            } else {
                                pack(rgb)
                            };
                            table[(ri * N + gi) * N + bi] = [
                                (packed >> 16) as u8,
                                ((packed >> 8) & 255) as u8,
                                (packed & 255) as u8,
                            ];
                        }
                    }
                }
            }
            FAST_LUT_CACHE = Some(FastLutCache { key, lut: table });
        }
        &FAST_LUT_CACHE.as_ref().unwrap().lut
    };

    // Integer-indexed tetrahedral interpolation across the 17×17×17 cube:
    // Each byte v in 0..=255 maps to scaled = v * 16; cell = scaled / 255 (0..=15),
    // frac = (scaled - cell * 255) / 255. Using fixed-point /255 avoids all f64 trig!
    let mut cell_lut = [0usize; 256];
    let mut frac_lut = [0i32; 256];
    for v in 0..256 {
        let scaled = v * 16;
        let c = (scaled / 255).min(15);
        cell_lut[v] = c;
        frac_lut[v] = (scaled - c * 255) as i32; // 0..=255
    }

    let grading_on = offsets.iter().any(|&v| v != 0.0);
    for index in (0..source.len()).step_by(4) {
        if source[index + 3] == 0 {
            target[index..index + 4].fill(0);
            continue;
        }
        let (r, g, b) = if grading_on {
            let red = luts[source[index] as usize] as f64;
            let green = luts[256 + source[index + 1] as usize] as f64;
            let blue = luts[512 + source[index + 2] as usize] as f64;
            let luma = luma_byte(red, green, blue);
            (
                clamp_byte(red + offsets[luma] as f64) as usize,
                clamp_byte(green + offsets[256 + luma] as f64) as usize,
                clamp_byte(blue + offsets[512 + luma] as f64) as usize,
            )
        } else {
            (
                luts[source[index] as usize] as usize,
                luts[256 + source[index + 1] as usize] as usize,
                luts[512 + source[index + 2] as usize] as usize,
            )
        };
        let (ri, gi, bi) = (cell_lut[r], cell_lut[g], cell_lut[b]);
        let (fr, fg, fb) = (frac_lut[r], frac_lut[g], frac_lut[b]);
        let base = (ri * N + gi) * N + bi;
        let c000 = lut[base];
        let c111 = lut[base + N * N + N + 1];
        let (ca, cb, w0, w1, w2, w3) = if fr >= fg {
            if fg >= fb {
                (lut[base + N * N], lut[base + N * N + N], 255 - fr, fr - fg, fg - fb, fb)
            } else if fr >= fb {
                (lut[base + N * N], lut[base + N * N + 1], 255 - fr, fr - fb, fb - fg, fg)
            } else {
                (lut[base + 1], lut[base + N * N + 1], 255 - fb, fb - fr, fr - fg, fg)
            }
        } else if fb > fg {
            (lut[base + 1], lut[base + N + 1], 255 - fb, fb - fg, fg - fr, fr)
        } else if fb > fr {
            (lut[base + N], lut[base + N + 1], 255 - fg, fg - fb, fb - fr, fr)
        } else {
            (lut[base + N], lut[base + N * N + N], 255 - fg, fg - fr, fr - fb, fb)
        };
        target[index] = ((w0 * c000[0] as i32 + w1 * ca[0] as i32 + w2 * cb[0] as i32 + w3 * c111[0] as i32 + 127) / 255) as u8;
        target[index + 1] = ((w0 * c000[1] as i32 + w1 * ca[1] as i32 + w2 * cb[1] as i32 + w3 * c111[1] as i32 + 127) / 255) as u8;
        target[index + 2] = ((w0 * c000[2] as i32 + w1 * ca[2] as i32 + w2 * cb[2] as i32 + w3 * c111[2] as i32 + 127) / 255) as u8;
        target[index + 3] = 255;
    }
}

/// `countRgbHistograms`: red, green, blue and luma counts (4 by 256).
pub fn rgb_histograms(pixels: &[u8], counts: &mut [u32]) {
    counts.fill(0);
    for index in (0..pixels.len()).step_by(4) {
        if pixels[index + 3] == 0 {
            continue;
        }
        let (r, g, b) = (pixels[index], pixels[index + 1], pixels[index + 2]);
        counts[r as usize] += 1;
        counts[256 + g as usize] += 1;
        counts[512 + b as usize] += 1;
        counts[768 + luma_byte(r as f64, g as f64, b as f64)] += 1;
    }
}

/// `countLchHistograms`: lightness, chroma and hue counts (3 by 256). The
/// buckets of each colour are kept for later calls, as in the reference.
pub fn lch_histograms(pixels: &[u8], counts: &mut [u32]) {
    let tables = tables();
    counts.fill(0);
    const BITS: u32 = 18;
    #[allow(static_mut_refs)]
    let memo = unsafe { LCH_MEMO_STORE.get_or_insert_with(|| (vec![-1; 1 << BITS], vec![0; 1 << BITS], 0)) };
    let (shift, mask, limit) = (32 - BITS, (1usize << BITS) - 1, ((1usize << BITS) as f64 * 0.7).floor() as usize);
    for index in (0..pixels.len()).step_by(4) {
        if pixels[index + 3] == 0 {
            continue;
        }
        let (red, green, blue) = (pixels[index], pixels[index + 1], pixels[index + 2]);
        let color = ((red as i32) << 16) | ((green as i32) << 8) | blue as i32;
        let mut slot = (color.wrapping_mul(-1640531535) as u32 >> shift) as usize;
        while memo.0[slot] != -1 && memo.0[slot] != color {
            slot = (slot + 1) & mask;
        }
        let packed = if memo.0[slot] == color {
            memo.1[slot]
        } else {
            let r = red as f64 / 255.0;
            let g = green as f64 / 255.0;
            let b = blue as f64 / 255.0;
            let luma = 0.2126 * r + 0.7152 * g + 0.0722 * b;
            let u = r - luma;
            let v = b - luma;
            let chroma = js::min(1.0, js::hypot(u, v) / SQRT_2);
            let hue = byte_hue_turns(red, green, blue, tables);
            let value = ((js::round(luma * 255.0) as u32) << 16) | ((js::round(chroma * 255.0) as u32) << 8) | js::round(hue * 255.0) as u32;
            if memo.2 >= limit {
                memo.0.fill(-1);
                memo.2 = 0;
                slot = (color.wrapping_mul(-1640531535) as u32 >> shift) as usize;
            }
            memo.0[slot] = color;
            memo.1[slot] = value;
            memo.2 += 1;
            value
        };
        counts[(packed >> 16) as usize] += 1;
        counts[256 + ((packed >> 8) & 255) as usize] += 1;
        counts[512 + (packed & 255) as usize] += 1;
    }
}

/// `measureClipping`: total, shadows (3), highlights (3), any shadow, any highlight.
pub fn clipping(pixels: &[u8], out: &mut [u32]) {
    out.fill(0);
    for index in (0..pixels.len()).step_by(4) {
        if pixels[index + 3] == 0 {
            continue;
        }
        out[0] += 1;
        let (mut shadow, mut highlight) = (false, false);
        for channel in 0..3 {
            let value = pixels[index + channel];
            if value == 0 {
                out[1 + channel] += 1;
                shadow = true;
            }
            if value == 255 {
                out[4 + channel] += 1;
                highlight = true;
            }
        }
        out[7] += shadow as u32;
        out[8] += highlight as u32;
    }
}
