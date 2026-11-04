//! JavaScript's number rules, so the ports give the same bits as the
//! JavaScript reference (2026-11-03).
//!
//! Float64 add, subtract, multiply, divide and square root round the same way
//! in WebAssembly and JavaScript. The browser's `Math` functions are its own
//! implementations, so the module imports them from the page (`math.*`) and
//! the browser calls them directly. Outside WebAssembly (the Rust unit tests)
//! the platform library stands in.

#[cfg(target_arch = "wasm32")]
mod imports {
    #[link(wasm_import_module = "math")]
    unsafe extern "C" {
        pub fn sin(x: f64) -> f64;
        pub fn cos(x: f64) -> f64;
        pub fn atan2(y: f64, x: f64) -> f64;
        pub fn hypot(x: f64, y: f64) -> f64;
        pub fn pow(x: f64, y: f64) -> f64;
        pub fn cbrt(x: f64) -> f64;
        pub fn log10(x: f64) -> f64;
    }
}

#[cfg(target_arch = "wasm32")]
macro_rules! host {
    ($name:ident, $($arg:ident),+) => {
        #[inline]
        pub fn $name($($arg: f64),+) -> f64 {
            unsafe { imports::$name($($arg),+) }
        }
    };
}

#[cfg(target_arch = "wasm32")]
host!(sin, x);
#[cfg(target_arch = "wasm32")]
host!(cos, x);
#[cfg(target_arch = "wasm32")]
host!(atan2, y, x);
#[cfg(target_arch = "wasm32")]
host!(hypot, x, y);
#[cfg(target_arch = "wasm32")]
host!(pow, x, y);
#[cfg(target_arch = "wasm32")]
host!(cbrt, x);
#[cfg(target_arch = "wasm32")]
host!(log10, x);

#[cfg(not(target_arch = "wasm32"))]
mod native {
    pub fn sin(x: f64) -> f64 { x.sin() }
    pub fn cos(x: f64) -> f64 { x.cos() }
    pub fn atan2(y: f64, x: f64) -> f64 { y.atan2(x) }
    pub fn hypot(x: f64, y: f64) -> f64 { x.hypot(y) }
    pub fn pow(x: f64, y: f64) -> f64 { x.powf(y) }
    pub fn cbrt(x: f64) -> f64 { x.cbrt() }
    pub fn log10(x: f64) -> f64 { x.log10() }
}
#[cfg(not(target_arch = "wasm32"))]
pub use native::*;

/// `Math.round`: the nearest integer, halves toward +infinity.
#[inline]
pub fn round(x: f64) -> f64 {
    if !x.is_finite() {
        return x;
    }
    let floor = x.floor();
    let result = if x - floor >= 0.5 { floor + 1.0 } else { floor };
    // Math.round(-0.3) is -0.
    if result == 0.0 && x < 0.0 { -0.0 } else { result }
}

/// `Math.fround`.
#[inline]
pub fn fround(x: f64) -> f64 {
    x as f32 as f64
}

/// `Math.min(a, b)`: NaN wins, and -0 is below +0.
#[inline]
pub fn min(a: f64, b: f64) -> f64 {
    if a.is_nan() || b.is_nan() {
        return f64::NAN;
    }
    if a == b {
        return if a.is_sign_negative() { a } else { b };
    }
    if a < b { a } else { b }
}

/// `Math.max(a, b)`: NaN wins, and +0 is above -0.
#[inline]
pub fn max(a: f64, b: f64) -> f64 {
    if a.is_nan() || b.is_nan() {
        return f64::NAN;
    }
    if a == b {
        return if a.is_sign_negative() { b } else { a };
    }
    if a > b { a } else { b }
}

/// `Math.sign`.
#[inline]
pub fn sign(x: f64) -> f64 {
    if x.is_nan() || x == 0.0 { x } else if x > 0.0 { 1.0 } else { -1.0 }
}

/// `Math.max(low, Math.min(high, value))`, the reference's `clamp`.
#[inline]
pub fn clamp(value: f64, low: f64, high: f64) -> f64 {
    max(low, min(high, value))
}

/// `value & 0xffff` and the other int32 bit operations start with ToInt32.
#[inline]
pub fn to_int32(x: f64) -> i32 {
    if !x.is_finite() {
        return 0;
    }
    let truncated = x.trunc();
    let modulo = truncated.rem_euclid(4294967296.0);
    let unsigned = modulo as u64 as u32;
    unsigned as i32
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rounding_follows_javascript() {
        assert_eq!(round(2.5), 3.0);
        assert_eq!(round(-2.5), -2.0);
        assert_eq!(round(0.49999999999999994), 0.0);
        assert_eq!(to_int32(4294967297.0), 1);
        assert_eq!(to_int32(-1.0), -1);
        assert!(min(0.0, -0.0).is_sign_negative());
        assert!(!max(-0.0, 0.0).is_sign_negative());
    }
}
