//! The quick tone sliders (Whites, Highlights, Mids, Shadows, Blacks): the
//! port of `apply` in `static/features/edit-quick-tones.js` (2026-11-10).
//! The server twin is `nkcolor_webui/output_edit/quick_tones.py`. Each
//! expression follows the JavaScript in the same order and in float64, so the
//! tone tables have the same bytes.

use crate::js;

const WHITES: f64 = 0.2;
const HIGHLIGHTS: f64 = 0.12;
const MIDS: f64 = 0.15;
const SHADOWS: f64 = 0.12;
const BLACKS: f64 = 0.2;

#[inline]
fn clamp01(value: f64) -> f64 {
    js::max(0.0, js::min(1.0, value))
}

/// Returns true when every slider is at 0.
pub fn is_identity(tones: &[f64; 5]) -> bool {
    tones.iter().all(|value| *value == 0.0)
}

/// Returns the quick tone curve at `x` (0 to 1). `tones` holds whites, highlights,
/// mids, shadows and blacks, each from -1 to 1.
pub fn apply(tones: &[f64; 5], x: f64) -> f64 {
    let [whites, highlights, mids, shadows, blacks] = *tones;
    let mut v = x;
    if shadows != 0.0 {
        let a = SHADOWS * shadows;
        let x2 = v * v;
        let u = 1.0 - v;
        let u2 = u * u;
        let u6 = u2 * u2 * u2;
        v = clamp01(v + a * (x2 * u6 * 65536.0 / 729.0));
    }
    if mids != 0.0 {
        let a = MIDS * mids;
        let x2 = v * v;
        let u = 1.0 - v;
        v = clamp01(v + a * (x2 * (u * u) * 16.0));
    }
    if highlights != 0.0 {
        let a = HIGHLIGHTS * highlights;
        let x2 = v * v;
        let x6 = x2 * x2 * x2;
        let u = 1.0 - v;
        v = clamp01(v + a * (x6 * (u * u) * 65536.0 / 729.0));
    }
    if blacks != 0.0 {
        let a = BLACKS * blacks;
        let u = 1.0 - v;
        let u2 = u * u;
        v = clamp01(v + a * (u2 * u2));
    }
    if whites != 0.0 {
        let a = WHITES * whites;
        let x2 = v * v;
        v = clamp01(v + a * (x2 * x2));
    }
    v
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn zero_sliders_leave_every_value() {
        let tones = [0.0; 5];
        assert!(is_identity(&tones));
        for code in 0..256 {
            let x = code as f64 / 255.0;
            assert_eq!(apply(&tones, x), x);
        }
    }

    #[test]
    fn every_extreme_setting_keeps_the_tone_order() {
        for index in 0..243 {
            let mut tones = [0.0; 5];
            let mut rest = index;
            for slot in tones.iter_mut() {
                *slot = (rest % 3) as f64 - 1.0;
                rest /= 3;
            }
            let mut previous = apply(&tones, 0.0);
            for code in 1..4096 {
                let value = apply(&tones, code as f64 / 4095.0);
                assert!(value >= previous, "tones {tones:?} invert at code {code}");
                previous = value;
            }
        }
    }
}
