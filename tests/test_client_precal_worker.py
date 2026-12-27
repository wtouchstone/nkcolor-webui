import json
import hashlib
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest
from nkcolor.nikon import EditSettings, NikonEditSession


WORKER = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "precal-worker.js"
)
WASM = WORKER.with_name("nkcolor-native.wasm")


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required to run the browser worker")
def test_client_worker_keeps_the_identity_precalibration_scan_code_path_exact():
    source = np.asarray(
        [[[0, 257, 1024], [16384, 32768, 65535], [4123, 23123, 53123]]],
        dtype=np.uint16,
    )
    native_max = 16383
    table = np.rint(
        np.arange(native_max + 1, dtype=np.float32) * (65535.0 / native_max)
    ).astype(np.uint16)
    tables = np.tile(table, (3, 1))
    source_codes = np.floor(
        source.astype(np.float32) * np.float32(native_max / 65535.0)
    ).astype(np.uint16)
    expected16 = np.stack(
        [tables[channel, source_codes[..., channel]] for channel in range(3)], axis=-1
    )
    expected = ((expected16.astype(np.uint32) + 128) // 257).astype(np.uint8)

    script = f"""
const fs=require('fs'),vm=require('vm');
let answer=null;
const context={{self:{{postMessage:value=>answer=value}},console,Math,Float32Array,Uint16Array,Uint8ClampedArray,ArrayBuffer}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(WORKER))},'utf8'),context);
const source=new Uint16Array({json.dumps(source.reshape(-1).tolist())});
const one=[];for(let i=0;i<={native_max};i++)one.push(Math.round(i*65535/{native_max}));
const tables=new Uint16Array([...one,...one,...one]);
context.self.onmessage({{data:{{job:1,sourceBuffer:source.buffer,tableBuffer:tables.buffer,width:3,height:1,nativeBits:14,capturedExposures:[1,1,1],selectedExposures:[1,1,1],finalReference:[0,0,0],densityBounds:[[0,1],[0,1],[0,1]],curves:{{red:[[0,0],[1,1]],green:[[0,0],[1,1]],blue:[[0,0],[1,1]]}},matrix:[[1,0,0],[0,1,0],[0,0,1]]}}}});
process.stdout.write(JSON.stringify(Array.from(new Uint8ClampedArray(answer.rgba))));
"""
    completed = subprocess.run(
        [shutil.which("node"), "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    rgba = np.asarray(json.loads(completed.stdout), dtype=np.uint8).reshape(1, 3, 4)

    assert np.array_equal(rgba[..., :3], expected)
    assert np.all(rgba[..., 3] == 255)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required to run the browser worker")
def test_client_worker_applies_density_curves_and_crosstalk_like_the_server():
    source = np.random.default_rng(47).integers(
        0, 65536, size=(1, 512, 3), dtype=np.uint16
    )
    captured = np.asarray((110000, 210000, 310000), dtype=np.float32)
    selected = np.asarray((125000, 198000, 355000), dtype=np.float32)
    reference = np.asarray((0.12, 0.21, 0.29), dtype=np.float32)
    bounds = np.asarray(((-0.15, 1.2), (-0.2, 1.25), (-0.1, 1.35)), dtype=np.float32)
    curves = {
        "red": [[0, 0], [0.4, 0.46], [1, 1]],
        "green": [[0, 0], [0.6, 0.55], [1, 1]],
        "blue": [[0, 0], [0.5, 0.5], [1, 1]],
    }
    matrix = [[1, 0.08, -0.04], [-0.03, 1, 0.02], [0.05, -0.06, 1]]
    settings = EditSettings.from_mapping(
        {"cms": False, "curves": curves, "matrix": matrix, "density_bounds": bounds}
    )
    session = object.__new__(NikonEditSession)
    session.native_bits = 14
    session.native_max = 16383
    session.captured_exposures = captured
    session.span = np.ones(3, dtype=np.float32)
    codes = session._corrected_codes(source, settings, selected, reference)
    table = np.rint(
        np.arange(16384, dtype=np.float32) * (65535.0 / 16383.0)
    ).astype(np.uint16)
    expected16 = np.stack([table[codes[..., channel]] for channel in range(3)], axis=-1)
    expected = ((expected16.astype(np.uint32) + 128) // 257).astype(np.int16)

    script = f"""
const fs=require('fs'),vm=require('vm');let answer=null;
const context={{self:{{postMessage:value=>answer=value}},console,Math,Float32Array,Uint16Array,Uint8ClampedArray,ArrayBuffer}};
vm.createContext(context);vm.runInContext(fs.readFileSync({json.dumps(str(WORKER))},'utf8'),context);
const source=new Uint16Array({json.dumps(source.reshape(-1).tolist())});
const one=[];for(let i=0;i<=16383;i++)one.push(Math.round(i*65535/16383));
const tables=new Uint16Array([...one,...one,...one]);
context.self.onmessage({{data:{{job:1,sourceBuffer:source.buffer,tableBuffer:tables.buffer,width:{source.shape[1]},height:1,nativeBits:14,capturedExposures:{json.dumps(captured.tolist())},selectedExposures:{json.dumps(selected.tolist())},finalReference:{json.dumps(reference.tolist())},densityBounds:{json.dumps(bounds.tolist())},curves:{json.dumps(curves)},matrix:{json.dumps(matrix)}}}}});
process.stdout.write(JSON.stringify(Array.from(new Uint8ClampedArray(answer.rgba))));
"""
    completed = subprocess.run(
        [shutil.which("node"), "-e", script], check=True, capture_output=True, text=True
    )
    actual = np.asarray(json.loads(completed.stdout), dtype=np.uint8).reshape(1, source.shape[1], 4)

    assert np.array_equal(actual[..., :3].astype(np.int16), expected)
    assert not np.array_equal(actual[..., :3], source[..., :3].astype(np.uint8))


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is required to run the browser worker")
@pytest.mark.parametrize(
    "capture",
    [
        Path(__file__).resolve().parents[2] / "images/verification/ls50/complete-20260902",
        Path(__file__).resolve().parents[2]
        / "images/verification/ls8000/Packed Nikon Captures"
        / "LS-8000 Frame 2 - packed.tiff",
    ],
    ids=["ls5000", "ls8000"],
)
def test_client_worker_builds_exact_tables_and_cml4_pixels_from_meter_data(tmp_path, capture):
    if not capture.exists():
        pytest.skip("the complete Nikon capture is not available")
    editor = NikonEditSession(capture, thumbnail_size=128, editor_size=160)
    bounds = editor.absolute_density_bounds()
    raw = {
        "cms": True,
        "curves": {
            "red": [[0, 0], [0.42, 0.47], [1, 1]],
            "green": [[0, 0], [0.58, 0.54], [1, 1]],
            "blue": [[0, 0], [1, 1]],
        },
        "matrix": [[1, 0.04, -0.02], [-0.01, 1, 0.03], [0.02, -0.03, 1]],
        "density_bounds": bounds.tolist(),
    }
    settings = EditSettings.from_mapping(raw)
    model = editor.precalibration_builder.build(settings)
    expected_codes = editor.nikon_renderer.corrected_codes(editor.sources["thumbnail"], model)
    base, _metadata = editor.render_preview_base(settings, quality="thumbnail")
    expected = ((base.astype(np.uint32) + 128) // 257).astype(np.uint8)
    assets = editor.precalibration_builder.assets
    asset_bytes = b"".join((
        np.ascontiguousarray(assets.master, dtype="<f8").tobytes(),
        np.ascontiguousarray(assets.templates, dtype="<f8").tobytes(),
        np.ascontiguousarray(assets.fixed, dtype="<u2").tobytes(),
        np.ascontiguousarray(assets.gamma, dtype="<u2").tobytes(),
    ))
    asset_path = tmp_path / "assets.bin"
    cml4_path = tmp_path / "cml4.bin"
    meter_path = tmp_path / "meter.bin"
    source_path = tmp_path / "source.bin"
    asset_path.write_bytes(asset_bytes)
    cml4 = editor.nikon_renderer._cms_instance()
    cml4_parts = (
        np.ascontiguousarray(cml4.atan, dtype="<u2").tobytes(),
        np.ascontiguousarray(cml4.sincos, dtype="<i2").tobytes(),
        np.ascontiguousarray(cml4.reciprocal, dtype="<u2").tobytes(),
        np.ascontiguousarray(cml4.s1_input, dtype="<u2").tobytes(),
        np.ascontiguousarray(cml4.s1_clut, dtype="<u2").tobytes(),
        np.ascontiguousarray(cml4.s1_output, dtype="<u2").tobytes(),
        np.ascontiguousarray(cml4.s2_input, dtype="<u2").tobytes(),
        np.ascontiguousarray(cml4.s2_clut, dtype="<u2").tobytes(),
        np.ascontiguousarray(cml4.s2_output, dtype="<u2").tobytes(),
    )
    cml4_path.write_bytes(b"".join(cml4_parts))
    meter_path.write_bytes(np.ascontiguousarray(editor.meter_pixels, dtype="<u2").tobytes())
    source_path.write_bytes(np.ascontiguousarray(editor.sources["thumbnail"], dtype="<u2").tobytes())
    context = editor.frame_context
    metadata = {
        "profile": context.profile.name,
        "variant": context.profile.variant.native_id,
        "nativeBits": context.native_bits,
        "width": context.meter_pixels.shape[1],
        "height": context.meter_pixels.shape[0],
        "analysisRect": list(context.analysis_rect),
        "startupExposures": context.startup_exposures.tolist(),
        "meterExposures": context.meter_exposures.tolist(),
        "exposureBits": int(context.meter_exposures.dtype.itemsize * 8),
        "reference": context.reference.tolist(),
        "span": context.span.tolist(),
    }
    source = editor.sources["thumbnail"]
    script = """
const fs=require('fs'),vm=require('vm'),{performance}=require('perf_hooks'),crypto=require('crypto');
let pending=new Map();const self={postMessage:value=>{const done=pending.get(value.job);if(done){pending.delete(value.job);done(value)}}};
const sandbox={self,console,Math,Float32Array,Float64Array,Int16Array,Uint16Array,Uint8Array,Uint8ClampedArray,ArrayBuffer,DataView,Map,Promise,WebAssembly,performance};
vm.createContext(sandbox);vm.runInContext(fs.readFileSync(__WORKER__,'utf8'),sandbox);
let job=0;const send=data=>new Promise((resolve,reject)=>{const id=++job;pending.set(id,value=>value.error?reject(new Error(value.error)):resolve(value));sandbox.self.onmessage({data:{...data,job:id}})});
const ab=path=>{const value=fs.readFileSync(path);return value.buffer.slice(value.byteOffset,value.byteOffset+value.byteLength)};
(async()=>{
  await send({action:'load-assets',profile:__PROFILE__,lengths:[256,768,131072,131072],assetsBuffer:ab(__ASSETS__)});
  const cml4Benchmark=await send({action:'load-cml4-assets',profile:__PROFILE__,nativeBits:__BITS__,lengths:__CML4_LENGTHS__,assetsBuffer:ab(__CML4__),wasmBuffer:ab(__WASM__)});
  await send({action:'load-context',captureKey:'capture',context:__CONTEXT__,contextBuffer:ab(__METER__)});
  await send({action:'load-source',captureKey:'capture',sourceKey:'source',sourceBuffer:ab(__SOURCE__),width:__WIDTH__,height:__HEIGHT__,nativeBits:__BITS__,capturedExposures:__CAPTURED__});
  const result=await send({action:'render',captureKey:'capture',sourceKey:'source',curves:__CURVES__,matrix:__MATRIX__,densityBounds:__BOUNDS__,analysisRect:null,cms:true,returnTables:true,returnCodes:true,backend:'cpu'});
  const digest=value=>crypto.createHash('sha256').update(Buffer.from(value)).digest('hex');
  // A CMS toggle keeps the corrected scan codes of the inversion.
  const codesBefore=vm.runInContext('lastCorrectedCodes.codes',sandbox);
  const off=await send({action:'render',captureKey:'capture',sourceKey:'source',curves:__CURVES__,matrix:__MATRIX__,densityBounds:__BOUNDS__,analysisRect:null,cms:false,backend:'cpu'});
  const again=await send({action:'render',captureKey:'capture',sourceKey:'source',curves:__CURVES__,matrix:__MATRIX__,densityBounds:__BOUNDS__,analysisRect:null,cms:true,backend:'cpu'});
  const codesReused=vm.runInContext('lastCorrectedCodes.codes',sandbox)===codesBefore;
  process.stdout.write(JSON.stringify({tables:digest(result.tables),codes:digest(result.codes),rgba:digest(result.rgba),off:digest(off.rgba),again:digest(again.rgba),codesReused,cml4Benchmark}));
})().catch(error=>{console.error(error);process.exit(1)});
"""
    replacements = {
        "__WORKER__": json.dumps(str(WORKER)),
        "__PROFILE__": json.dumps(context.profile.name),
        "__ASSETS__": json.dumps(str(asset_path)),
        "__CML4__": json.dumps(str(cml4_path)),
        "__WASM__": json.dumps(str(WASM)),
        "__CML4_LENGTHS__": json.dumps([len(part) for part in cml4_parts]),
        "__CONTEXT__": json.dumps(metadata),
        "__METER__": json.dumps(str(meter_path)),
        "__SOURCE__": json.dumps(str(source_path)),
        "__WIDTH__": str(source.shape[1]),
        "__HEIGHT__": str(source.shape[0]),
        "__BITS__": str(context.native_bits),
        "__CAPTURED__": json.dumps(context.captured_exposures.tolist()),
        "__CURVES__": json.dumps(raw["curves"]),
        "__MATRIX__": json.dumps(raw["matrix"]),
        "__BOUNDS__": json.dumps(raw["density_bounds"]),
    }
    for marker, value in replacements.items():
        script = script.replace(marker, value)
    completed = subprocess.run(
        [shutil.which("node"), "-e", script], check=True, capture_output=True, text=True
    )
    actual = json.loads(completed.stdout)
    assert actual["tables"] == hashlib.sha256(model.rendered_tables.tobytes()).hexdigest()
    assert actual["codes"] == hashlib.sha256(expected_codes.tobytes()).hexdigest()
    rgba = np.empty((*expected.shape[:2], 4), dtype=np.uint8)
    rgba[..., :3] = expected
    rgba[..., 3] = 255
    assert actual["rgba"] == hashlib.sha256(rgba.tobytes()).hexdigest()
    assert actual["again"] == actual["rgba"]
    assert actual["codesReused"] is True
    off_settings = EditSettings.from_mapping({**raw, "cms": False})
    off_base, _metadata = editor.render_preview_base(off_settings, quality="thumbnail")
    off_rgba = np.empty((*off_base.shape[:2], 4), dtype=np.uint8)
    off_rgba[..., :3] = ((off_base.astype(np.uint32) + 128) // 257).astype(np.uint8)
    off_rgba[..., 3] = 255
    assert actual["off"] == hashlib.sha256(off_rgba.tobytes()).hexdigest()
    assert actual["cml4Benchmark"]["exact"] is True, actual["cml4Benchmark"]
    assert actual["cml4Benchmark"]["implementation"] == "wasm"
    assert actual["cml4Benchmark"]["jsMs"] > 0
    assert actual["cml4Benchmark"]["wasmMs"] > 0
    assert actual["cml4Benchmark"]["wasmMs"] < actual["cml4Benchmark"]["jsMs"]
