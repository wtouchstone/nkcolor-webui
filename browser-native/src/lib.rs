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
