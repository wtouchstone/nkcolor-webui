//! The pixel steps of `static/precal-worker.js` (2026-11-03): the scan codes
//! at the selected exposures, `correctCodes`, `analyzePrescan`,
//! `buildRenderedTables` and the table lookup without CMS. A JavaScript
//! `f32(...)` is an `f32` operation here. For float32 inputs, one float64
//! operation then a float32 rounding gives the float32 result, so the two
//! agree. Sums the reference does in float64 stay in float64.

use crate::edit::Reader;
use crate::js;
use crate::rolloff::Rolloff;

const FS16: f64 = 65535.0;
const DENSITIES: [f64; 3] = [0.316, 0.737, 0.886];

#[inline]
fn f32_of(value: f64) -> f32 {
    value as f32
}

/// `roundEven`.
#[inline]
fn round_even(value: f64) -> f64 {
    value.round_ties_even()
}

/// `curveSlopes` (float32).
fn curve_slopes(points: &[[f32; 2]]) -> Vec<f32> {
    let count = points.len();
    if count < 2 {
        return vec![f32::NAN; count];
    }
    if count == 2 {
        let slope = (points[1][1] - points[0][1]) / (points[1][0] - points[0][0]);
        return vec![slope, slope];
    }
    let mut widths = vec![0.0f32; count - 1];
    let mut deltas = vec![0.0f32; count - 1];
    for index in 0..count - 1 {
        widths[index] = points[index + 1][0] - points[index][0];
        deltas[index] = (points[index + 1][1] - points[index][1]) / widths[index];
    }
    let mut slopes = vec![0.0f32; count];
    for index in 1..count - 1 {
        if deltas[index - 1] * deltas[index] > 0.0 {
            let left = 2.0 * widths[index] as f64 + widths[index - 1] as f64;
            let right = widths[index] as f64 + 2.0 * widths[index - 1] as f64;
            slopes[index] = f32_of((left + right) / (left / deltas[index - 1] as f64 + right / deltas[index] as f64));
        }
    }
    let endpoint = |h0: f32, h1: f32, d0: f32, d1: f32| -> f32 {
        let first = (2.0 * h0 as f64 + h1 as f64) * d0 as f64;
        let second = (h0 * d1) as f64;
        let denominator = (h0 + h1) as f64;
        let mut value = (first - second) / denominator;
        let d0 = d0 as f64;
        let d1 = d1 as f64;
        if js::sign(value) != js::sign(d0) {
            return 0.0;
        }
        if js::sign(d0) != js::sign(d1) && value.abs() > (3.0 * d0).abs() {
            value = 3.0 * d0;
        }
        f32_of(value)
    };
    slopes[0] = endpoint(widths[0], widths[1], deltas[0], deltas[1]);
    slopes[count - 1] = endpoint(widths[count - 2], widths[count - 3], deltas[count - 2], deltas[count - 3]);
    slopes
}

/// `curveValue` (float32).
fn curve_value(value: f32, points: &[[f32; 2]], slopes: &[f32]) -> f32 {
    if value <= points[0][0] {
        return points[0][1];
    }
    let last = points[points.len() - 1];
    if value >= last[0] {
        return last[1];
    }
    let mut segment = 0;
    while segment + 1 < points.len() && value >= points[segment + 1][0] {
        segment += 1;
    }
    segment = segment.min(points.len() - 2);
    let x0 = points[segment][0];
    let width = points[segment + 1][0] - x0;
    let t = (value - x0) / width;
    let t2 = t * t;
    let t3 = t2 * t;
    let first = ((2.0 * t3 - 3.0 * t2) + 1.0) * points[segment][1];
    let second = (((t3 - 2.0 * t2) + t) * width) * slopes[segment];
    let third = (-2.0 * t3 + 3.0 * t2) * points[segment + 1][1];
    let fourth = ((t3 - t2) * width) * slopes[segment + 1];
    ((first + second) + third) + fourth
}

/// `curveIsIdentity`.
fn curve_is_identity(points: &[[f32; 2]]) -> bool {
    points.len() >= 2
        && points[0] == [0.0, 0.0]
        && points[points.len() - 1] == [1.0, 1.0]
        && points.iter().all(|p| (p[0] as f64 - p[1] as f64).abs() < 1e-12)
}

/// The settings of one `correctCodes` call. Parameters: bits, float64 flag,
/// bounds flag, reference (3), span (3), bounds (6, low and high per
/// channel), matrix (9), then the red, green and blue curves. Optional at the
/// end: a count, then the server's packed shadow colour roll-off
/// (`NativeCore.packed_rolloff`); a count of 0 or no count means off.
pub struct Correction {
    maximum: f64,
    floor: f64,
    precision64: bool,
    bounded: bool,
    reference: [f64; 3],
    low: [f64; 3],
    width: [f64; 3],
    matrix: [[f64; 3]; 3],
    curves: Vec<(Vec<[f32; 2]>, Vec<f32>, bool)>,
    rolloff: Option<Rolloff>,
}

impl Correction {
    pub fn new(params: &[f64]) -> Self {
        let mut reader = Reader::new(params);
        let bits = reader.next() as u32;
        let precision64 = reader.next() != 0.0;
        let bounded = reader.next() != 0.0;
        let reference = [reader.next(), reader.next(), reader.next()];
        let span = [reader.next(), reader.next(), reader.next()];
        let bounds = reader.take(6);
        let raw = reader.take(9);
        let mut matrix = [[0.0; 3]; 3];
        for row in 0..3 {
            for column in 0..3 {
                matrix[row][column] = js::fround(raw[row * 3 + column]);
            }
        }
        let curves = (0..3)
            .map(|_| {
                let points: Vec<[f32; 2]> = reader.points().iter().map(|p| [p[0] as f32, p[1] as f32]).collect();
                let slopes = curve_slopes(&points);
                let identity = curve_is_identity(&points);
                (points, slopes, identity)
            })
            .collect();
        let rolloff = if reader.remaining() > 0 {
            let count = reader.next() as usize;
            if count > 0 { Rolloff::from_packed(reader.take(count)) } else { None }
        } else {
            None
        };
        let (mut low, mut width) = ([0.0; 3], [0.0; 3]);
        for c in 0..3 {
            if bounded {
                low[c] = js::fround(bounds[c * 2]);
                width[c] = js::fround(bounds[c * 2 + 1] - bounds[c * 2]);
            } else {
                width[c] = js::fround(span[c]);
            }
        }
        let maximum = ((1u64 << bits) - 1) as f64;
        Correction {
            maximum,
            floor: js::fround(1.0 / maximum),
            precision64,
            bounded,
            reference,
            low,
            width,
            matrix,
            curves,
            rolloff,
        }
    }

    #[inline]
    fn curved(&self, channel: usize, normalized: f64) -> f64 {
        let (points, slopes, identity) = &self.curves[channel];
        if *identity { normalized } else { curve_value(f32_of(normalized), points, slopes) as f64 }
    }

    /// One pixel of `correctCodes`.
    #[inline]
    fn pixel(&self, codes: [u16; 3]) -> [u16; 3] {
        let mut relative = [0.0f64; 3];
        for c in 0..3 {
            let linear = js::fround(codes[c] as f64 / self.maximum);
            let density = js::fround(-js::log10(js::max(self.floor, js::min(1.0, linear))));
            let (low, width) = (self.low[c], self.width[c]);
            relative[c] = if self.precision64 {
                let centered = density - self.reference[c];
                let curved = self.curved(c, (centered - low) / width);
                if self.bounded { low + curved * width } else { curved * width }
            } else {
                let centered = js::fround(density - js::fround(self.reference[c]));
                let curved = self.curved(c, js::fround(js::fround(centered - low) / width));
                if self.bounded { js::fround(low + js::fround(curved * width)) } else { js::fround(curved * width) }
            };
        }
        if let Some(rolloff) = &self.rolloff {
            return self.rolled(relative, rolloff);
        }
        let mut out = [0u16; 3];
        for c in 0..3 {
            let row = self.matrix[c];
            let scaled = if self.precision64 {
                let mixed = row[0] * relative[0] + row[1] * relative[1] + row[2] * relative[2];
                let corrected = js::pow(10.0, -(mixed + self.reference[c]));
                js::clamp(corrected, 0.0, 1.0) * self.maximum
            } else {
                let mixed = js::fround(
                    js::fround(row[0] * relative[0]) + js::fround(row[1] * relative[1]) + js::fround(row[2] * relative[2]),
                );
                let corrected = js::fround(js::pow(10.0, js::fround(-js::fround(mixed + js::fround(self.reference[c])))));
                js::fround(js::clamp(corrected, 0.0, 1.0) * self.maximum)
            };
            out[c] = js::clamp(round_even(scaled), 0.0, self.maximum) as u16;
        }
        out
    }

    /// The rest of one pixel with the shadow colour roll-off on, in the
    /// order of the server's `precalibration.correct_linear`. The roll-off
    /// takes float32 densities and returns float32
    /// (`precalibration.shadow_rolloff`), so the reference adds in place to
    /// a float32 array and the power runs in float32 in both precisions.
    fn rolled(&self, relative: [f64; 3], rolloff: &Rolloff) -> [u16; 3] {
        let mut mixed = [0.0f32; 3];
        for c in 0..3 {
            let row = self.matrix[c];
            mixed[c] = if self.precision64 {
                (row[0] * relative[0] + row[1] * relative[1] + row[2] * relative[2]) as f32
            } else {
                js::fround(js::fround(row[0] * relative[0]) + js::fround(row[1] * relative[1]) + js::fround(row[2] * relative[2]))
                    as f32
            };
        }
        let moved = rolloff.apply(mixed);
        let mut out = [0u16; 3];
        for c in 0..3 {
            let reference = if self.precision64 { self.reference[c] } else { js::fround(self.reference[c]) };
            let corrected = js::fround(moved[c] as f64 + reference);
            let value = js::fround(js::pow(10.0, -corrected));
            let scaled = js::fround(js::clamp(value, 0.0, 1.0) * self.maximum);
            out[c] = js::clamp(round_even(scaled), 0.0, self.maximum) as u16;
        }
        out
    }

    /// `correctCodes` over RGB codes, in place.
    pub fn apply(&self, codes: &mut [u16]) {
        for pixel in codes.chunks_exact_mut(3) {
            let fixed = self.pixel([pixel[0], pixel[1], pixel[2]]);
            pixel.copy_from_slice(&fixed);
        }
    }
}

/// The scan codes at the selected exposures (`renderPixels`, first loop).
pub fn source_codes(pixels: &[u16], source_scale: f32, ratios: [f32; 3], native_max: u32, out: &mut [u16]) {
    let maximum = native_max as f64;
    for (source, target) in pixels.chunks_exact(3).zip(out.chunks_exact_mut(3)) {
        for c in 0..3 {
            let value = (source[c] as f32 * source_scale) * ratios[c];
            target[c] = js::clamp((value as f64).floor(), 0.0, maximum) as u16;
        }
    }
}

/// The film process correction (`light_conversion.apply_lut`): one 16-bit
/// table per channel on the raw scan codes.
pub fn light_codes(pixels: &[u16], tables: &[u16], out: &mut [u16]) {
    for (source, target) in pixels.chunks_exact(3).zip(out.chunks_exact_mut(3)) {
        for c in 0..3 {
            target[c] = tables[c * 65_536 + source[c] as usize];
        }
    }
}

pub(crate) const HIGHLIGHT_KNEE_MIN: f64 = 0.80;
pub(crate) const HIGHLIGHT_KNEE_ALPHA: f64 = 1.5;
pub(crate) const MAX_HIGHLIGHT_HEADROOM: f64 = 16.0;
const OUTPUT_LUT_LEN: usize = 65_536;
const OUTPUT_LUT_SLOPE_STEP: usize = 256;

#[inline]
fn output_lut_top_slope(output_lut: &[u16]) -> f64 {
    let top = output_lut[OUTPUT_LUT_LEN - 1] as f64;
    let prev = output_lut[OUTPUT_LUT_LEN - 1 - OUTPUT_LUT_SLOPE_STEP] as f64;
    let slope = (top - prev) / (OUTPUT_LUT_SLOPE_STEP as f64);
    if slope > 0.0 { slope } else { 0.0 }
}

#[inline]
pub(crate) fn adaptive_knee(peak: f64) -> f64 {
    if peak <= 1.0 {
        return 1.0;
    }
    let span = 1.0 - HIGHLIGHT_KNEE_MIN;
    HIGHLIGHT_KNEE_MIN + span / (1.0 + (HIGHLIGHT_KNEE_ALPHA / span) * (peak - 1.0))
}

#[inline]
pub(crate) fn ratio_c1_shoulder(value: f64, knee: f64, peak: f64) -> f64 {
    if value <= knee {
        return if value > 0.0 { value } else { 0.0 };
    }
    if value >= peak || peak <= 1.0 || knee >= 1.0 {
        return 1.0;
    }
    let span_in = peak - knee;
    let span_out = 1.0 - knee;
    let r = span_in / span_out;
    let u = (value - knee) / span_in;
    knee + span_out * (1.0 - (1.0 - u).powf(r))
}

/// Unclipped highlight recovery (`nkcolor_highlight_unclipped_rgb16`): outputs
/// chroma-preserving in-gamut RGB16 plus per-pixel display-space scale (`>= 1.0`).
pub fn highlight_unclipped_codes(
    codes: &[u16],
    rendered: &[u16],
    tables: &[f64],
    entries: usize,
    output_lut: &[u16],
    out: &mut [u16],
    scale_out: &mut [f32],
) {
    let s_top = output_lut_top_slope(output_lut);
    let last = entries - 1;
    for ((pixel, target), scale_slot) in codes
        .chunks_exact(3)
        .zip(out.chunks_exact_mut(3))
        .zip(scale_out.iter_mut())
    {
        let c0 = (pixel[0] as usize).min(last);
        let c1 = (pixel[1] as usize).min(last);
        let c2 = (pixel[2] as usize).min(last);
        let u0 = tables[c0];
        let u1 = tables[entries + c1];
        let u2 = tables[2 * entries + c2];
        let first = if u1 > u0 { u1 } else { u0 };
        let m = if u2 > first { u2 } else { first };
        if m <= 1.0 {
            target[0] = rendered[c0];
            target[1] = rendered[entries + c1];
            target[2] = rendered[2 * entries + c2];
            *scale_slot = 1.0;
            continue;
        }
        let inv_m = 1.0 / m;
        let channels = [u0, u1, u2];
        for c in 0..3 {
            let clamped = (channels[c] * inv_m).clamp(0.0, 1.0);
            let index = (clamped * FS16).round_ties_even() as usize;
            target[c] = output_lut[index.min(OUTPUT_LUT_LEN - 1)];
        }
        let m_cap = if m < MAX_HIGHLIGHT_HEADROOM { m } else { MAX_HIGHLIGHT_HEADROOM };
        *scale_slot = (1.0 + (m_cap - 1.0) * s_top) as f32;
    }
}

/// Standalone highlight recovery (`nkcolor_highlight_render_rgb16`): chroma-preserving
/// `output_lut(u / m) * (1 + (m - 1) * s_top)` + conservative ratio-preserving
/// peak-adaptive smooth C1 shoulder (`k_min = 0.80`).
pub fn highlight_codes(
    codes: &[u16],
    rendered: &[u16],
    tables: &[f64],
    entries: usize,
    headroom: f64,
    output_lut: &[u16],
    out: &mut [u16],
) {
    let s_top = output_lut_top_slope(output_lut);
    let h_cap = if headroom < MAX_HIGHLIGHT_HEADROOM { headroom } else { MAX_HIGHLIGHT_HEADROOM };
    let disp_peak = if h_cap > 1.0 && s_top > 0.0 {
        1.0 + (h_cap - 1.0) * s_top
    } else {
        1.0
    };
    let knee = adaptive_knee(disp_peak);
    let active = disp_peak > 1.0 + 1e-9 && knee < 1.0 - 1e-9;
    let last = entries - 1;
    for (pixel, target) in codes.chunks_exact(3).zip(out.chunks_exact_mut(3)) {
        let c0 = (pixel[0] as usize).min(last);
        let c1 = (pixel[1] as usize).min(last);
        let c2 = (pixel[2] as usize).min(last);
        if !active {
            target[0] = rendered[c0];
            target[1] = rendered[entries + c1];
            target[2] = rendered[2 * entries + c2];
            continue;
        }
        let u0 = tables[c0];
        let u1 = tables[entries + c1];
        let u2 = tables[2 * entries + c2];
        let first = if u1 > u0 { u1 } else { u0 };
        let m_lin = if u2 > first { u2 } else { first };
        let (d0, d1, d2) = if m_lin <= 1.0 {
            let r0 = rendered[c0];
            let r1 = rendered[entries + c1];
            let r2 = rendered[2 * entries + c2];
            let max_r = r0.max(r1).max(r2);
            if (max_r as f64) / FS16 <= knee {
                target[0] = r0;
                target[1] = r1;
                target[2] = r2;
                continue;
            }
            (r0 as f64 / FS16, r1 as f64 / FS16, r2 as f64 / FS16)
        } else {
            let inv_m = 1.0 / m_lin;
            let m_cap = if m_lin < MAX_HIGHLIGHT_HEADROOM { m_lin } else { MAX_HIGHLIGHT_HEADROOM };
            let scale = 1.0 + (m_cap - 1.0) * s_top;
            let mut d = [0.0_f64; 3];
            let channels = [u0, u1, u2];
            for c in 0..3 {
                let clamped = (channels[c] * inv_m).clamp(0.0, 1.0);
                let index = (clamped * FS16).round_ties_even() as usize;
                d[c] = (output_lut[index.min(OUTPUT_LUT_LEN - 1)] as f64 / FS16) * scale;
            }
            (d[0], d[1], d[2])
        };
        let m_disp = d0.max(d1).max(d2);
        let factor = if m_disp > knee {
            ratio_c1_shoulder(m_disp, knee, disp_peak) / m_disp
        } else {
            1.0
        };
        let vals = [d0 * factor, d1 * factor, d2 * factor];
        for c in 0..3 {
            target[c] = (vals[c].clamp(0.0, 1.0) * FS16).round_ties_even() as u16;
        }
    }
}

/// The table lookup without CMS (`renderPixels`, last loop).
pub fn table_rgba(codes: &[u16], tables: &[u16], table_length: usize, out: &mut [u8]) {
    for (pixel, target) in codes.chunks_exact(3).zip(out.chunks_exact_mut(4)) {
        target[0] = ((tables[pixel[0] as usize] as u32 + 128) / 257) as u8;
        target[1] = ((tables[table_length + pixel[1] as usize] as u32 + 128) / 257) as u8;
        target[2] = ((tables[2 * table_length + pixel[2] as usize] as u32 + 128) / 257) as u8;
        target[3] = 255;
    }
}

/// `tableGrayRgba`: the table lookup, then Nikon Scan's Grayscale mix of a
/// black and white negative, `(2 R + 5 G + B) >> 3` on the 16-bit values
/// (nkcolor `gray_from_rgb`; `StdFilters2.dll:0x1001ae91`), then 8 bits.
pub fn table_gray_rgba(codes: &[u16], tables: &[u16], table_length: usize, out: &mut [u8]) {
    for (pixel, target) in codes.chunks_exact(3).zip(out.chunks_exact_mut(4)) {
        let red = tables[pixel[0] as usize] as u32;
        let green = tables[table_length + pixel[1] as usize] as u32;
        let blue = tables[2 * table_length + pixel[2] as usize] as u32;
        let level = (((2 * red + 5 * green + blue) >> 3) + 128) / 257;
        target[0] = level as u8;
        target[1] = level as u8;
        target[2] = level as u8;
        target[3] = 255;
    }
}

/// `histogramRange`. Counts wrap at 65536, as the reference's Uint16Array.
fn histogram_range(histogram: &[u16], threshold: f64) -> [f64; 2] {
    let mut cumulative = 0.0;
    let mut low = if threshold == 0.0 { 0.0 } else { 65536.0 };
    let mut high = 0.0;
    for (code, &count) in histogram.iter().enumerate() {
        cumulative += count as f64;
        if low == 65536.0 && cumulative >= threshold {
            low = code as f64;
        }
        if count != 0 {
            high = code as f64;
        }
    }
    [js::min(low, 65535.0), high]
}

/// `analyzePrescan`. `out` takes low, high, balanced low and balanced high
/// (3 each).
pub fn analyze_prescan(pixels: &[u16], width: usize, rect: [usize; 4], variant: u32, exposure: [f64; 3], out: &mut [f64]) {
    let [row0, column0, row1, column1] = rect;
    let total = ((row1 - row0 + 1) * (column1 - column0 + 1)) as f64;
    let threshold = (total * 0.0042).trunc();
    let mut histogram = vec![0u16; 65536];
    for channel in 0..3 {
        histogram.fill(0);
        for row in row0..=row1 {
            for column in column0..=column1 {
                let code = pixels[(row * width + column) * 3 + channel] as usize;
                histogram[code] = histogram[code].wrapping_add(1);
            }
        }
        let [low, high] = histogram_range(&histogram, threshold);
        out[channel] = low;
        out[3 + channel] = high;
    }
    let balance = [
        js::pow(10.0, DENSITIES[1] - DENSITIES[0]),
        js::pow(10.0, DENSITIES[2] - DENSITIES[0]),
        js::pow(10.0, DENSITIES[2] - DENSITIES[1]),
    ];
    let pairs = [[0, 1], [0, 2], [1, 2]];
    let (ratio_low, ratio_high) = if variant == 1 { (0.125, 8.0) } else { (1.0 / 3.0, 3.0) };
    for channel in 0..3 {
        histogram.fill(0);
        let pair = pairs[channel];
        let (mut rejected, mut accepted) = (0.0f64, 0.0f64);
        for row in row0..=row1 {
            for column in column0..=column1 {
                let offset = (row * width + column) * 3;
                let values = [
                    pixels[offset] as f64 * exposure[0],
                    pixels[offset + 1] as f64 * exposure[1],
                    pixels[offset + 2] as f64 * exposure[2],
                ];
                let ratios = [
                    values[0] / (balance[0] * values[1]),
                    values[0] / (balance[1] * values[2]),
                    values[1] / (balance[2] * values[2]),
                ];
                let valid = ratios.map(|ratio| ratio > ratio_low && ratio < ratio_high);
                let good = if variant == 1 { valid[pair[0]] && valid[pair[1]] } else { valid[pair[0]] || valid[pair[1]] };
                if !good {
                    rejected += 1.0;
                }
                if good || rejected > 0.9 * total {
                    let code = pixels[offset + channel] as usize;
                    histogram[code] = histogram[code].wrapping_add(1);
                    accepted += 1.0;
                }
            }
        }
        let population = if variant == 1 { total } else { accepted };
        let [low, high] = histogram_range(&histogram, (population * 0.0042).trunc());
        out[6 + channel] = low;
        out[9 + channel] = high;
    }
}

/// `interpolate` over 32 control points.
fn interpolate(x: &[f64], y: &[f64], query: f64) -> f64 {
    let mut index = 0;
    while index < 32 && x[index] <= query {
        index += 1;
    }
    if index == 0 {
        return y[0];
    }
    if index >= 32 {
        return y[31];
    }
    let (x0, x1, y0, y1) = (x[index - 1], x[index], y[index - 1], y[index]);
    if x1 == x0 { y0 } else { y0 + (query - x0) * (y1 - y0) / (x1 - x0) }
}

/// `buildRenderedTables`. Parameters: native bits, top, bottom, contrast,
/// then per channel the end, mix, density at top and high density, then the
/// control x (3 by 32) and control y (3 by 32).
pub fn rendered_tables(params: &[f64], fixed: &[u16], gamma: &[u16], out: &mut [u16]) {
    let mut reader = Reader::new(params);
    let native_bits = reader.next() as u32;
    let top = reader.next();
    let bottom = reader.next();
    let contrast = reader.next();
    let channels: Vec<[f64; 4]> = (0..3).map(|_| [reader.next(), reader.next(), reader.next(), reader.next()]).collect();
    let control_x = reader.take(96);
    let control_y = reader.take(96);
    let native_max = ((1u32 << native_bits) - 1) as f64;
    let table_length = 1usize << native_bits;
    let shift = 16 - native_bits;
    let step = js::fround(FS16 / native_max);
    for channel in 0..3 {
        let [end, mix, density_at_top, high_density] = channels[channel];
        let x = &control_x[channel * 32..channel * 32 + 32];
        let y = &control_y[channel * 32..channel * 32 + 32];
        let slope = js::clamp((top - ((1.0 - mix) * bottom + end * mix)) / contrast, 0.01, 4.0);
        let first = js::min(65536.0, (FS16 * js::pow(10.0, -(density_at_top - high_density).abs())).trunc() + 1.0);
        for code in 0..table_length {
            let source_code = (code << shift) as f64;
            let mut preoutput = FS16;
            if source_code >= first {
                let density = js::log10(FS16 / source_code) + high_density;
                let curve = interpolate(x, y, density);
                preoutput = js::clamp((FS16 * js::pow(10.0, (top - curve) * (-1.0 / slope))).trunc(), 0.0, FS16);
            }
            // A missing table entry reads as undefined, and undefined >> n is 0.
            let table_code = if preoutput.is_nan() { 0 } else { fixed[preoutput as usize] >> shift };
            let device16 = js::clamp(round_even(js::fround(js::fround(table_code as f64) * step)), 0.0, FS16);
            out[channel * table_length + code] = if device16.is_nan() { 0 } else { gamma[device16 as usize] };
        }
    }
}
