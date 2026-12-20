//! The browser's pixel math in WebAssembly (2026-11-03): Nikon's CML4
//! colour step, the Edit tab's display edits (`edit`) and the
//! pre-calibration worker's pixel steps (`precal`). Each port gives the same
//! bytes as its JavaScript reference; the page checks that before it uses
//! the module.

mod edit;
mod js;
mod precal;
mod quick_tones;
// The server's shadow colour roll-off, the same source file
// (`nkcolor/native/src/rolloff.rs` has no crate dependencies for this).
#[path = "../../../nkcolor/native/src/rolloff.rs"]
mod rolloff;

use std::slice;

const LUT_LENGTH: usize = 65_536;
const ATAN_LENGTH: usize = 8_193;
const SINCOS_LENGTH: usize = 65_537 * 2;
const RECIPROCAL_LENGTH: usize = 65_537;
const CLUT_LENGTH: usize = 32 * 32 * 32 * 4;

#[unsafe(no_mangle)]
pub extern "C" fn allocate(length: usize) -> *mut u8 {
    Box::into_raw(vec![0_u8; length].into_boxed_slice()) as *mut u8
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn release(pointer: *mut u8, length: usize) {
    if !pointer.is_null() && length != 0 {
        let slice = std::ptr::slice_from_raw_parts_mut(pointer, length);
        unsafe { drop(Box::from_raw(slice)) };
    }
}

#[inline]
fn lut(table: &[u16], channel: usize, value: u16) -> u16 {
    table[channel * LUT_LENGTH + value as usize]
}

#[inline]
fn clut_node(table: &[u16], x: usize, y: usize, z: usize) -> [i32; 3] {
    let start = ((x * 32 + y) * 32 + z) * 4;
    [
        (table[start] as i32) >> 1,
        (table[start + 1] as i32) >> 1,
        (table[start + 2] as i32) >> 1,
    ]
}

#[inline]
fn lerp(a: [i32; 3], b: [i32; 3], fraction: i32) -> [i32; 3] {
    [
        a[0] + (((b[0] - a[0]) * fraction) >> 15),
        a[1] + (((b[1] - a[1]) * fraction) >> 15),
        a[2] + (((b[2] - a[2]) * fraction) >> 15),
    ]
}

#[inline]
fn axis(value: u16) -> (usize, i32) {
    let packed = (value as u64).wrapping_mul(0x1f001f).wrapping_add(0x10000);
    ((packed >> 32) as usize, ((packed & 0xffff_ffff) >> 17) as i32)
}

#[inline]
fn trilinear(table: &[u16], pixel: [u16; 3]) -> [u16; 3] {
    let (x, fx) = axis(pixel[0]);
    let (y, fy) = axis(pixel[1]);
    let (z, fz) = axis(pixel[2]);
    let x1 = (x + 1).min(31);
    let y1 = (y + 1).min(31);
    let z1 = (z + 1).min(31);
    let z0 = lerp(
        lerp(clut_node(table, x, y, z), clut_node(table, x1, y, z), fx),
        lerp(clut_node(table, x, y1, z), clut_node(table, x1, y1, z), fx),
        fy,
    );
    let z1v = lerp(
        lerp(clut_node(table, x, y, z1), clut_node(table, x1, y, z1), fx),
        lerp(clut_node(table, x, y1, z1), clut_node(table, x1, y1, z1), fx),
        fy,
    );
    let result = lerp(z0, z1v, fz);
    [
        ((result[0] << 1) & 0xffff) as u16,
        ((result[1] << 1) & 0xffff) as u16,
        ((result[2] << 1) & 0xffff) as u16,
    ]
}

#[inline]
fn rescale(code: u16) -> i64 {
    let value = (code as u64).wrapping_sub(8192).wrapping_mul(65_535);
    let product = value.wrapping_mul(87_384);
    ((product >> 32) + ((product & 0xffff_ffff) >> 31)) as i64
}

#[inline]
fn rounded_hypot(a: i64, b: i64) -> u16 {
    let squared = a * a + b * b;
    let mut root = (squared as f64).sqrt() as i64;
    if root * root > squared { root -= 1; }
    if (root + 1) * (root + 1) <= squared { root += 1; }
    (root + i64::from(squared - root * root > root)) as u16
}

#[inline]
fn hue(a: i64, b: i64, atan: &[u16]) -> u16 {
    if a == 0 && b > 0 { return 16_384; }
    if a < 0 && b == 0 { return 32_768; }
    if a == 0 && b < 0 { return 49_152; }
    if a == 0 && b == 0 { return 0; }
    let aa = a.abs();
    let bb = b.abs();
    let high = aa.max(bb);
    let low = aa.min(bb);
    let angle = atan[((low << 13) / high) as usize] as i64;
    let a_major = aa >= bb;
    let value = if a > 0 && b > 0 {
        if a_major { angle } else { 16_384 - angle }
    } else if a < 0 && b > 0 {
        if a_major { 32_768 - angle } else { 16_384 + angle }
    } else if a < 0 && b < 0 {
        if a_major { 32_768 + angle } else { 49_152 - angle }
    } else if a > 0 && b < 0 {
        if a_major { 65_536 - angle } else { 49_152 + angle }
    } else { 0 };
    (value & 0xffff) as u16
}

#[inline]
fn lab_to_lch(pixel: [u16; 3], atan: &[u16]) -> [u16; 3] {
    let a = rescale(pixel[1]) - 32_768;
    let b = rescale(pixel[2]) - 32_768;
    [pixel[0], rounded_hypot(a, b), hue(a, b, atan)]
}

#[inline]
fn trunc_q15(product: i64) -> i64 {
    if product < 0 { -((-product) >> 15) } else { product >> 15 }
}

#[inline]
fn lch_to_lab(pixel: [u16; 3], sincos: &[i16], reciprocal: &[u16]) -> [u16; 3] {
    let chroma = pixel[1] as i64;
    let hue = pixel[2] as usize;
    let used = chroma.min(reciprocal[hue] as i64);
    let a = trunc_q15(sincos[hue * 2 + 1] as i64 * used);
    let b = trunc_q15(sincos[hue * 2] as i64 * used);
    [pixel[0], (32_768 + a) as u16, (32_768 + b) as u16]
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn render_cml4_rgba(
    codes_pointer: *const u16,
    rendered_tables_pointer: *const u16,
    table_length: usize,
    output_pointer: *mut u8,
    pixel_count: usize,
    atan_pointer: *const u16,
    sincos_pointer: *const i16,
    reciprocal_pointer: *const u16,
    s1_input_pointer: *const u16,
    s1_clut_pointer: *const u16,
    s1_output_pointer: *const u16,
    s2_input_pointer: *const u16,
    s2_clut_pointer: *const u16,
    s2_output_pointer: *const u16,
) -> i32 {
    if codes_pointer.is_null() || rendered_tables_pointer.is_null() || output_pointer.is_null() {
        return 1;
    }
    let codes = unsafe { slice::from_raw_parts(codes_pointer, pixel_count * 3) };
    let rendered = unsafe { slice::from_raw_parts(rendered_tables_pointer, table_length * 3) };
    let output = unsafe { slice::from_raw_parts_mut(output_pointer, pixel_count * 4) };
    let atan = unsafe { slice::from_raw_parts(atan_pointer, ATAN_LENGTH) };
    let sincos = unsafe { slice::from_raw_parts(sincos_pointer, SINCOS_LENGTH) };
    let reciprocal = unsafe { slice::from_raw_parts(reciprocal_pointer, RECIPROCAL_LENGTH) };
    let s1_input = unsafe { slice::from_raw_parts(s1_input_pointer, LUT_LENGTH * 3) };
    let s1_clut = unsafe { slice::from_raw_parts(s1_clut_pointer, CLUT_LENGTH) };
    let s1_output = unsafe { slice::from_raw_parts(s1_output_pointer, LUT_LENGTH * 3) };
    let s2_input = unsafe { slice::from_raw_parts(s2_input_pointer, LUT_LENGTH * 3) };
    let s2_clut = unsafe { slice::from_raw_parts(s2_clut_pointer, CLUT_LENGTH) };
    let s2_output = unsafe { slice::from_raw_parts(s2_output_pointer, LUT_LENGTH * 3) };

    for pixel in 0..pixel_count {
        let input = pixel * 3;
        let destination = pixel * 4;
        let mut working = [
            lut(s1_input, 0, rendered[codes[input] as usize]),
            lut(s1_input, 1, rendered[table_length + codes[input + 1] as usize]),
            lut(s1_input, 2, rendered[table_length * 2 + codes[input + 2] as usize]),
        ];
        working = trilinear(s1_clut, working);
        working = lab_to_lch(working, atan);
        working = [
            lut(s1_output, 0, working[0]),
            lut(s1_output, 1, working[1]),
            lut(s1_output, 2, working[2]),
        ];
        working[0] = lut(s2_input, 0, working[0]);
        working[1] = lut(s2_input, 1, working[1]);
        working = lch_to_lab(working, sincos, reciprocal);
        working = trilinear(s2_clut, working);
        working = [
            lut(s2_output, 0, working[0]),
            lut(s2_output, 1, working[1]),
            lut(s2_output, 2, working[2]),
        ];
        output[destination] = ((working[0] as u32 + 128) / 257) as u8;
        output[destination + 1] = ((working[1] as u32 + 128) / 257) as u8;
        output[destination + 2] = ((working[2] as u32 + 128) / 257) as u8;
        output[destination + 3] = 255;
    }
    0
}

// ------------------------------------------------------------ Edit exports

unsafe fn view<'a, T>(pointer: *const T, length: usize) -> &'a [T] {
    if length == 0 { &[] } else { unsafe { slice::from_raw_parts(pointer, length) } }
}

unsafe fn view_mut<'a, T>(pointer: *mut T, length: usize) -> &'a mut [T] {
    if length == 0 { &mut [] } else { unsafe { slice::from_raw_parts_mut(pointer, length) } }
}

/// `outputLuts`: 3 by 256 bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn edit_output_luts(params: *const f64, length: usize, out: *mut u8) {
    unsafe { edit::output_luts(view(params, length), view_mut(out, 768)) }
}

/// `gradingOffsets`: 3 by 256 float32 values.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn edit_grading_offsets(params: *const f64, out: *mut f32) {
    unsafe { edit::grading_offsets(view(params, 6), view_mut(out, 768)) }
}

/// Unclipped HDR `outputLuts`: 3 by 4096 float32 values plus 3 top slopes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn edit_hdr_output_luts(
    params: *const f64,
    length: usize,
    out: *mut f32,
    top_slopes: *mut f32,
) {
    unsafe {
        edit::hdr_output_luts(
            view(params, length),
            view_mut(out, 3 * edit::HDR_LUT_LEN),
            view_mut(top_slopes, 3),
        )
    }
}

/// Single-shoulder HDR `editPixels` over `width * height` RGBA8 pixels plus
/// optional per-pixel `scale` (`float32`, length `scale_len`).
#[unsafe(no_mangle)]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn edit_pixels_hdr(
    source: *const u8,
    scale: *const f32,
    scale_len: usize,
    width: usize,
    height: usize,
    crop_left: f64,
    crop_top: f64,
    crop_right: f64,
    crop_bottom: f64,
    knee: f64,
    cached_peak: f64,
    hdr_luts: *const f32,
    top_slopes: *const f32,
    offsets: *const f32,
    controls: *const f64,
    controls_length: usize,
    target: *mut u8,
    histograms: *mut u32,
) -> f64 {
    unsafe {
        let bytes = width * height * 4;
        let scale_slice = if scale.is_null() || scale_len == 0 {
            &[]
        } else {
            view(scale, scale_len)
        };
        let histograms = if histograms.is_null() { None } else { Some(view_mut(histograms, 1024)) };
        edit::edit_pixels_hdr(
            view(source, bytes),
            scale_slice,
            width,
            height,
            [crop_left, crop_top, crop_right, crop_bottom],
            knee,
            cached_peak,
            view(hdr_luts, 3 * edit::HDR_LUT_LEN),
            view(top_slopes, 3),
            view(offsets, 768),
            view(controls, controls_length),
            view_mut(target, bytes),
            histograms,
        )
    }
}

/// `editPixels` over `bytes` RGBA bytes. `histograms` may be null.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn edit_pixels(
    source: *const u8,
    target: *mut u8,
    bytes: usize,
    luts: *const u8,
    offsets: *const f32,
    controls: *const f64,
    controls_length: usize,
    histograms: *mut u32,
) {
    unsafe {
        let histograms = if histograms.is_null() { None } else { Some(view_mut(histograms, 1024)) };
        edit::edit_pixels(
            view(source, bytes),
            view_mut(target, bytes),
            view(luts, 768),
            view(offsets, 768),
            view(controls, controls_length),
            histograms,
        )
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn edit_pixels_fast(
    source: *const u8,
    target: *mut u8,
    bytes: usize,
    luts: *const u8,
    offsets: *const f32,
    controls: *const f64,
    controls_length: usize,
) {
    unsafe {
        edit::edit_pixels_fast(
            view(source, bytes),
            view_mut(target, bytes),
            view(luts, 768),
            view(offsets, 768),
            view(controls, controls_length),
        )
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn edit_rgb_histograms(pixels: *const u8, bytes: usize, counts: *mut u32) {
    unsafe { edit::rgb_histograms(view(pixels, bytes), view_mut(counts, 1024)) }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn edit_lch_histograms(pixels: *const u8, bytes: usize, counts: *mut u32) {
    unsafe { edit::lch_histograms(view(pixels, bytes), view_mut(counts, 768)) }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn edit_clipping(pixels: *const u8, bytes: usize, out: *mut u32) {
    unsafe { edit::clipping(view(pixels, bytes), view_mut(out, 9)) }
}

// --------------------------------------------------- pre-calibration exports

#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_source_codes(
    pixels: *const u16,
    values: usize,
    source_scale: f32,
    red: f32,
    green: f32,
    blue: f32,
    native_max: u32,
    out: *mut u16,
) {
    unsafe { precal::source_codes(view(pixels, values), source_scale, [red, green, blue], native_max, view_mut(out, values)) }
}

/// `correctCodes`, in place.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_correct_codes(codes: *mut u16, values: usize, params: *const f64, length: usize) {
    unsafe { precal::Correction::new(view(params, length)).apply(view_mut(codes, values)) }
}

/// The film process correction tables (3 by 65536) on raw scan codes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_light_codes(pixels: *const u16, values: usize, tables: *const u16, out: *mut u16) {
    unsafe { precal::light_codes(view(pixels, values), view(tables, 3 * 65_536), view_mut(out, values)) }
}

/// Unclipped highlight recovery: chroma-preserving in-gamut RGB16 plus
/// per-pixel display-space scale (`f32`).
#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_highlight_unclipped_codes(
    codes: *const u16,
    values: usize,
    rendered: *const u16,
    tables: *const f64,
    entries: usize,
    output_lut: *const u16,
    out: *mut u16,
    scale_out: *mut f32,
) {
    unsafe {
        precal::highlight_unclipped_codes(
            view(codes, values),
            view(rendered, 3 * entries),
            view(tables, 3 * entries),
            entries,
            view(output_lut, 65_536),
            view_mut(out, values),
            view_mut(scale_out, values / 3),
        )
    }
}

/// Highlight recovery: standalone Column 5 chroma-preserving + ratio shoulder.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_highlight_codes(
    codes: *const u16,
    values: usize,
    rendered: *const u16,
    tables: *const f64,
    entries: usize,
    headroom: f64,
    output_lut: *const u16,
    out: *mut u16,
) {
    unsafe {
        precal::highlight_codes(
            view(codes, values),
            view(rendered, 3 * entries),
            view(tables, 3 * entries),
            entries,
            headroom,
            view(output_lut, 65_536),
            view_mut(out, values),
        )
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_table_rgba(codes: *const u16, pixel_count: usize, tables: *const u16, table_length: usize, out: *mut u8) {
    unsafe { precal::table_rgba(view(codes, pixel_count * 3), view(tables, table_length * 3), table_length, view_mut(out, pixel_count * 4)) }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_table_gray_rgba(codes: *const u16, pixel_count: usize, tables: *const u16, table_length: usize, out: *mut u8) {
    unsafe { precal::table_gray_rgba(view(codes, pixel_count * 3), view(tables, table_length * 3), table_length, view_mut(out, pixel_count * 4)) }
}

/// `analyzePrescan`: 12 values (low, high, balanced low, balanced high).
#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_analyze_prescan(
    pixels: *const u16,
    width: usize,
    height: usize,
    row0: usize,
    column0: usize,
    row1: usize,
    column1: usize,
    variant: u32,
    red: f64,
    green: f64,
    blue: f64,
    out: *mut f64,
) {
    unsafe {
        precal::analyze_prescan(
            view(pixels, width * height * 3),
            width,
            [row0, column0, row1, column1],
            variant,
            [red, green, blue],
            view_mut(out, 12),
        )
    }
}

/// `buildRenderedTables`: 3 tables of 2^bits entries.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn precal_rendered_tables(params: *const f64, length: usize, fixed: *const u16, gamma: *const u16, out: *mut u16) {
    unsafe {
        let params = view(params, length);
        let entries = 3usize << (params[0] as u32);
        precal::rendered_tables(params, view(fixed, 65536), view(gamma, 65536), view_mut(out, entries))
    }
}
