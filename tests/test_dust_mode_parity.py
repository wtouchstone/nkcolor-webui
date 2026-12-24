"""End-to-end parity tests between Frame Dusting Mode and whole-frame optical heal."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import tifffile

from nkcolor.capture import package_nkscan_frame
from nkcolor.nikon import optical_heal
from nkcolor.nikon.edit import EditSettings, NikonEditSession
from nkcolor.packed_tiff import pack_capture_tiff
from nkcolor_webui.app import State
from nkcolor_webui.output_edit import coerce_output_settings
from nkcolor_webui.render.geometry import apply_geometry, geometry_metadata
from nkcolor_webui.routes import HttpRequest
from nkcolor_webui.routes import project as project_routes
from nkcolor_webui.services.dust_tile_service import DustTileService, orient_array, plan_tiles
from nkcolor_webui.work_queue import WorkPriority


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"


def _find_node() -> str | None:
    node = shutil.which("node")
    if node:
        return node
    win_default = Path(r"C:\Program Files\nodejs\node.exe")
    if win_default.is_file():
        return str(win_default)
    return None


NODE = _find_node()


def _make_textured_scan(h: int, w: int, *, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, 260.0, size=(h, w, 1))
    base = np.clip(42_000.0 + noise, 8_000.0, 58_000.0)
    return np.repeat(np.rint(base).astype(np.uint16), 3, axis=2)


def _write_nikon_packed_scan(
    tmp_path: Path,
    rgb: np.ndarray,
    *,
    name: str = "frame-01.tiff",
    exposures: str = "red:90000,green:140000,blue:190000",
    selected: str = "red:150000,green:140000,blue:120000",
) -> Path:
    staging = tmp_path / f".staging-{Path(name).stem}"
    staging.mkdir(parents=True, exist_ok=True)
    steps = np.linspace(4000, 50000, 413, dtype=np.float64)
    meter = np.repeat(np.repeat(steps[None, :, None], 281, axis=0), 3, axis=2)
    meter = np.rint(meter * 16383 / 65535).astype(np.uint16)
    tifffile.imwrite(staging / "scan_1.tiff", np.ascontiguousarray(rgb, dtype=np.uint16), photometric="rgb")
    tifffile.imwrite(staging / "scan_1_meter_1.tiff", meter, photometric="rgb")
    (staging / "scan_1_meter.txt").write_text(
        "format=nkscan-meter-v2\n"
        "method=nikon-monochrome-negative\n"
        "startup=red:50000,green:50000,blue:50000\n"
        f"pass=1 dpi=285 rows=281 cols=413 bits=14 channels=[1, 2, 3] complete=true exposures={exposures}\n"
        f"selected={selected}\n"
    )
    (staging / "scan_1_scan_windows.bin").write_bytes(b"window")
    bundle = package_nkscan_frame(
        staging,
        tmp_path / f".bundle-{Path(name).stem}",
        nkscan_version="0.21.1",
        scanner_model="LS-50 ED",
    )
    packed = tmp_path / name
    pack_capture_tiff(bundle.root, packed)
    shutil.rmtree(bundle.root)
    shutil.rmtree(staging)
    return packed


def _unpack_tile_packet(packet: bytes):
    header_len = struct.unpack(">I", packet[:4])[0]
    header = json.loads(packet[4 : 4 + header_len].decode("utf-8"))
    rgb_off = 4 + header_len
    dens_off = rgb_off + header["rgb_bytes"]
    dens_bytes = packet[dens_off : dens_off + header["density_bytes"]]
    density_u16 = np.frombuffer(dens_bytes, dtype="<u2").reshape(
        header["density_height"], header["density_width"]
    )
    return header, density_u16


def _run_node_json(script_body: str, payload: dict) -> dict:
    assert NODE is not None, "Node.js is required for DustTileEngine/DustModeFeature JS parity tests"
    engine_path = (STATIC / "features" / "dust-tile-engine.js").as_posix()
    mode_path = (STATIC / "features" / "dust-mode.js").as_posix()
    wrapped = (
        "const fs = require('fs');\n"
        "const vm = require('vm');\n"
        "const input = JSON.parse(fs.readFileSync(0, 'utf8'));\n"
        "class ImageDataPoly {\n"
        "  constructor(dataOrW, wOrH, hOpt) {\n"
        "    if (dataOrW instanceof Uint8ClampedArray) {\n"
        "      this.data = dataOrW; this.width = wOrH; this.height = hOpt;\n"
        "    } else {\n"
        "      this.width = dataOrW; this.height = wOrH;\n"
        "      this.data = new Uint8ClampedArray(this.width * this.height * 4);\n"
        "    }\n"
        "  }\n"
        "}\n"
        "const sandbox = {window: {}, document: {}, ImageData: ImageDataPoly, Uint8Array, Uint16Array, Uint32Array, Int32Array, Float32Array, Uint8ClampedArray, Number, Array, Object, Math, JSON, TextDecoder, DataView, Blob: class {}, setTimeout, clearTimeout, fetch: async () => ({ok: true, json: async () => ({}), arrayBuffer: async () => new ArrayBuffer(0)})};\n"
        "sandbox.window = sandbox;\n"
        "sandbox.globalThis = sandbox;\n"
        "vm.runInNewContext(fs.readFileSync(" + json.dumps(engine_path) + ", 'utf8'), sandbox);\n"
        "vm.runInNewContext(fs.readFileSync(" + json.dumps(mode_path) + ", 'utf8'), sandbox);\n"
        + script_body
    )
    proc = subprocess.run(
        [NODE, "-e", wrapped],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise AssertionError(f"Node script failed ({proc.returncode}):\n{proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


def _node_tile_masks(tiles_spec: list[dict], strokes: list[dict], *, auto_detect: bool) -> list[dict]:
    script = """
      const engine = sandbox.DustTileEngine;
      const results = [];
      for (const t of input.tiles) {
        const raw = Buffer.from(t.density_b64, 'base64');
        const u16 = new Uint16Array(raw.buffer, raw.byteOffset, raw.byteLength / 2);
        const det = input.auto_detect ? engine.detectTileMask(u16, t.meta) : null;
        const raster = engine.rasterizeTileStrokes(input.strokes, t.meta);
        const refined = engine.refineTileMask(u16, t.meta, raster, undefined, undefined, undefined, det);
        results.push({
          mask_b64: Buffer.from(refined.mask).toString('base64'),
          light_b64: Buffer.from(refined.lightMask).toString('base64'),
          dark_b64: Buffer.from(refined.darkMask).toString('base64'),
        });
      }
      process.stdout.write(JSON.stringify({results}));
    """
    return _run_node_json(script, {"tiles": tiles_spec, "strokes": strokes, "auto_detect": auto_detect})["results"]


def _decode_mask_b64(b64: str, h: int, w: int) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype=np.uint8).reshape(h, w).astype(bool)


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
@pytest.mark.parametrize(
    "q,fh,fv",
    [
        (0, False, False),
        (0, True, False),
        (0, False, True),
        (1, False, False),
        (1, True, False),
        (2, False, True),
        (3, False, False),
        (3, True, True),
    ],
)
def test_pixel_exact_parity_across_all_orientations_and_flips(tmp_path, q, fh, fv):
    h, w = 180, 140
    raw = _make_textured_scan(h, w, seed=101)
    # Asymmetric dense light hair and bright dark pinhole.
    raw[36:40, 28:68, :] = 10_000
    raw[120:128, 92:100, :] = 63_000
    packed = _write_nikon_packed_scan(tmp_path, raw)

    session = NikonEditSession(packed, draft_size=48, display_size=64, editor_size=96)
    session.release_full_source()

    strokes = [
        {"points": [[48 / w, 38 / h]], "size": 0.12, "erase": False},
        {"points": [[96 / w, 124 / h]], "size": 0.10, "erase": False, "polarity": "dark"},
        {"points": [[64 / w, 38 / h]], "size": 0.04, "erase": True},
        {"points": [[96 / w, 124 / h]], "size": 0.06, "erase": False, "polarity": "dark"},
    ]
    geometry_data = {
        "quarter_turns": q,
        "flip_horizontal": fh,
        "flip_vertical": fv,
        "autocrop": False,
        "crop": [0.1, 0.08, 0.92, 0.9],
    }
    edit_payload = {"infrared_dust": "off", "optical_dust_detect": False, "dust_strokes": strokes, "cms": False}
    settings = EditSettings.from_mapping(edit_payload)
    detected_raw = (0.0, 0.0, 1.0, 1.0)

    service = DustTileService()
    plan = service.build_plan(packed, geometry_data, detected_raw, target_size=1000)
    assert plan["count"] == 1
    packet = service.get_tile(
        "cap-1",
        packed,
        session,
        settings,
        coerce_output_settings({}),
        geometry_data,
        edit_payload,
        detected_raw,
        0,
        target_size=1000,
        prefetch_next=False,
    )
    header, density_u16 = _unpack_tile_packet(packet)
    js_res = _node_tile_masks(
        [{"meta": header, "density_b64": base64.b64encode(density_u16.astype("<u2").tobytes()).decode()}],
        strokes,
        auto_detect=False,
    )[0]
    tile_light = _decode_mask_b64(js_res["light_b64"], header["height"], header["width"])
    tile_dark = _decode_mask_b64(js_res["dark_b64"], header["height"], header["width"])

    full_light, full_dark = session.full_optical_polarity_masks(settings)
    ox0, oy0, ox1, oy1 = header["oriented_rect"]
    expected_light = orient_array(full_light, q, fh, fv)[oy0:oy1, ox0:ox1]
    expected_dark = orient_array(full_dark, q, fh, fv)[oy0:oy1, ox0:ox1]

    assert tile_light.any()
    assert tile_dark.any()
    assert np.array_equal(tile_light, expected_light)
    assert np.array_equal(tile_dark, expected_dark)


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_seam_crossing_stroke_and_autodetect_parity_at_coarse_stride(tmp_path):
    # Width 7200 -> coarse_stride = round(7200 / 2000) = 4, filter_pad = max(48, 16 * 4) = 64.
    h, w = 280, 7200
    raw = _make_textured_scan(h, w, seed=202)
    # Plant a 60-px dense hair strictly across the Tile 0 / Tile 1 seam at x = 1200!
    raw[138:142, 1170:1230, :] = 9_000
    # Plant a dark pinhole crossing the same seam.
    raw[80:88, 1195:1205, :] = 63_000
    packed = _write_nikon_packed_scan(tmp_path, raw)

    session = NikonEditSession(packed, draft_size=48, display_size=64, editor_size=96)
    session.release_full_source()

    strokes = [
        # Stroke crossing x=1200, preceded by an erase over the dark pinhole.
        {"points": [[1198 / w, 84 / h]], "size": 0.004, "erase": True},
        {"points": [[1200 / w, 84 / h]], "size": 0.003, "erase": False, "polarity": "dark"},
        {"points": [[1175 / w, 140 / h], [1225 / w, 140 / h]], "size": 0.005, "erase": False},
    ]
    geometry_data = {"quarter_turns": 0, "flip_horizontal": False, "flip_vertical": False, "autocrop": False}
    edit_payload = {"infrared_dust": "off", "optical_dust_detect": True, "optical_dust_model": "heuristic", "dust_strokes": strokes, "cms": False}
    settings = EditSettings.from_mapping(edit_payload)
    detected_raw = (0.0, 0.0, 1.0, 1.0)

    service = DustTileService()
    plan = service.build_plan(packed, geometry_data, detected_raw, target_size=1200)
    assert plan["filter_pad"] == 64
    assert plan["cols"] == 6
    assert plan["tiles"][0]["oriented_rect"] == [0, 0, 1200, h]
    assert plan["tiles"][1]["oriented_rect"] == [1200, 0, 2400, h]

    packets = [
        service.get_tile(
            "cap-seam",
            packed,
            session,
            settings,
            coerce_output_settings({}),
            geometry_data,
            edit_payload,
            detected_raw,
            idx,
            target_size=1200,
            prefetch_next=False,
        )
        for idx in (0, 1)
    ]
    unpacked = [_unpack_tile_packet(p) for p in packets]
    js_results = _node_tile_masks(
        [
            {"meta": hdr, "density_b64": base64.b64encode(dens.astype("<u2").tobytes()).decode()}
            for hdr, dens in unpacked
        ],
        strokes,
        auto_detect=True,
    )
    stitched_light = np.concatenate(
        [_decode_mask_b64(res["light_b64"], unpacked[i][0]["height"], unpacked[i][0]["width"]) for i, res in enumerate(js_results)],
        axis=1,
    )
    stitched_dark = np.concatenate(
        [_decode_mask_b64(res["dark_b64"], unpacked[i][0]["height"], unpacked[i][0]["width"]) for i, res in enumerate(js_results)],
        axis=1,
    )

    full_light, full_dark = session.full_optical_polarity_masks(settings)
    ref_light = full_light[:, :2400]
    ref_dark = full_dark[:, :2400]

    # Auto-detect and seam-crossing stroke must detect the hair cleanly across BOTH tiles.
    assert stitched_light[137:143, 1170:1200].any()
    assert stitched_light[137:143, 1200:1230].any()
    assert stitched_dark[80:88, 1197:1203].any()

    inter_l = np.logical_and(stitched_light, ref_light).sum()
    union_l = np.logical_or(stitched_light, ref_light).sum()
    inter_d = np.logical_and(stitched_dark, ref_dark).sum()
    union_d = np.logical_or(stitched_dark, ref_dark).sum()
    # Allow <=1% coarse-stride grid phase difference when a long stroke crosses out of the padded tile edge.
    assert inter_l / max(1, union_l) >= 0.98
    assert inter_d / max(1, union_d) >= 0.99

    # Auto-detect alone (no tile-clipped strokes) must match pixel-for-pixel across tiles.
    auto_settings = EditSettings.from_mapping({"infrared_dust": "off", "optical_dust_detect": True, "optical_dust_model": "heuristic", "dust_strokes": (), "cms": False})
    auto_js = _node_tile_masks(
        [
            {"meta": hdr, "density_b64": base64.b64encode(dens.astype("<u2").tobytes()).decode()}
            for hdr, dens in unpacked
        ],
        [],
        auto_detect=True,
    )
    auto_stitched = np.concatenate(
        [_decode_mask_b64(res["light_b64"], unpacked[i][0]["height"], unpacked[i][0]["width"]) for i, res in enumerate(auto_js)],
        axis=1,
    )
    auto_ref, _ = session.full_optical_polarity_masks(auto_settings)
    assert np.array_equal(auto_stitched, auto_ref[:, :2400])


def test_fine_rotation_tile_plan_and_cache_key_invalidation():
    full_h, full_w = 1000, 1500
    geom = {"quarter_turns": 0, "flip_horizontal": False, "flip_vertical": False, "rotation": 4.0, "autocrop": False, "crop": [0.1, 0.1, 0.9, 0.9]}
    detected_raw = (0.0, 0.0, 1.0, 1.0)
    plan = plan_tiles(full_h, full_w, geom, detected_raw, target_size=1000)

    # Fine rotation expands output_shape; rotated corners of real_crop inside oriented_shape
    # span a slightly wider/taller box than [150..1350, 100..900] when mapped back to (ow, oh).
    cx0, cy0, cx1, cy1 = plan["crop_rect"]
    assert 0 <= cx0 < 150 and 1350 < cx1 <= full_w
    assert 0 <= cy0 < 100 and 900 < cy1 <= full_h

    svc = DustTileService()
    ed1 = SimpleNamespace(source_revision=1)
    ed2 = SimpleNamespace(source_revision=2)
    base_edit = {"highlight_recovery_knee": 1.0, "enhancement": None}
    k_base = svc._cache_key("c1", 0, geom, base_edit, 1000, editor=ed1)
    assert k_base != svc._cache_key("c1", 0, {**geom, "rotation": 1.0}, base_edit, 1000, editor=ed1)
    assert k_base != svc._cache_key("c1", 0, geom, {"highlight_recovery_knee": 0.65, "enhancement": None}, 1000, editor=ed1)
    assert k_base != svc._cache_key("c1", 0, geom, {"highlight_recovery_knee": 1.0, "enhancement": {"dee": {"amount": 20}}}, 1000, editor=ed1)
    assert k_base != svc._cache_key("c1", 0, geom, base_edit, 1000, editor=ed2)


def test_capture_dust_mask_preserves_full_res_hair_and_no_store_cache(tmp_path):
    h, w = 240, 2400  # editor preview downsamples 2400 -> 1800, dust-mask <= 1600
    raw = _make_textured_scan(h, w, seed=303)
    raw[120, 1000:1080, :] = 10_000  # 1-px tall dense hair across 80 columns
    raw[160, 1400:1412, :] = 63_000  # 1-px tall bright pinhole across 12 columns

    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    packed = _write_nikon_packed_scan(roll, raw, name="hair-scan.tiff")
    session = NikonEditSession(packed, draft_size=120, display_size=180, editor_size=240)
    session.release_full_source()

    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        state.open_project(roll, select_first=False, as_scan_folder=False)
        items = state.library_items()
        assert len(items) == 1
        cid = items[0]["id"]
        saved_payload = {
            "infrared_dust": "off",
            "optical_dust_detect": False,
            "dust_strokes": [
                {"points": [[1040 / w, 120 / h]], "size": 0.04, "erase": False},
                {"points": [[1406 / w, 160 / h]], "size": 0.015, "erase": False, "polarity": "dark"},
            ],
            "geometry": {"autocrop": False},
        }
        state.resolve_capture_context = lambda _cid: (
            packed,
            {"editor": session, "autocrop": SimpleNamespace(bounds=(0.0, 0.0, 1.0, 1.0))},
        )
        state._edited_thumbnail_payload = lambda _cid, **_kw: saved_payload
        state.work_queue = SimpleNamespace(
            run=lambda _name, _prio, fn, **_kw: fn(None),
            shutdown=lambda wait=True: None,
        )

        response = project_routes.get(
            HttpRequest("GET", "/api/library/dust-mask.jpg", {"id": cid, "v": "1"}),
            state,
        )
        assert response is not None
        assert response.headers["Cache-Control"] == "no-store"

        rgba = cv2.imdecode(np.frombuffer(response.body, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        assert rgba is not None and rgba.shape[2] == 4
        red_pixels = np.argwhere((rgba[..., 0] > 200) & (rgba[..., 2] < 100) & (rgba[..., 3] > 0))
        blue_pixels = np.argwhere((rgba[..., 2] > 200) & (rgba[..., 0] < 100) & (rgba[..., 3] > 0))
        assert len(red_pixels) > 0, "1-px full-res hair must remain visible in dust-mask.jpg"
        assert len(blue_pixels) > 0, "1-px dark pinhole must remain visible in dust-mask.jpg"
    finally:
        state.close()


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_inpaint_tile_rgb_applies_2px_cross_skirt():
    script = """
      const engine = sandbox.DustTileEngine;
      const w = 15, h = 15;
      const img = new sandbox.ImageData(w, h);
      for (let i = 0; i < w * h; i++) {
        const p = i * 4;
        img.data[p] = 240; img.data[p + 1] = 240; img.data[p + 2] = 240; img.data[p + 3] = 255;
      }
      // Make L1<=2 around (7,7) dark (defect + 2px halo skirt), plus one sentinel dark pixel at (10,7) (L1=3).
      for (let dy = -2; dy <= 2; dy++) {
        for (let dx = -2; dx <= 2; dx++) {
          if (Math.abs(dx) + Math.abs(dy) <= 2) {
            const p = ((7 + dy) * w + (7 + dx)) * 4;
            img.data[p] = 10; img.data[p + 1] = 10; img.data[p + 2] = 10;
          }
        }
      }
      const sent = (7 * w + 10) * 4;
      img.data[sent] = 10; img.data[sent + 1] = 10; img.data[sent + 2] = 10;
      const mask = new Uint8Array(w * h);
      mask[7 * w + 7] = 1;
      const healed = engine.inpaintTileRGB(img, mask);
      const val = (x, y) => healed.data[(y * w + x) * 4];
      process.stdout.write(JSON.stringify({
        l1_0: val(7, 7),
        l1_2: val(9, 7),
        l1_3: val(10, 7),
      }));
    """
    out = _run_node_json(script, {})
    assert out["l1_2"] > 10, "2-px cross skirt neighbor (|dx|+|dy|=2) must be healed"
    assert out["l1_3"] == 10, "pixel at |dx|+|dy|=3 must stay outside 2-px cross skirt"


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_dust_mode_feature_syncs_optical_dust_detect_without_fake_strokes():
    h, w = 80, 80
    raw = _make_textured_scan(h, w, seed=404)
    for k in range(44):
        raw[18 + k : 20 + k, 20 + k // 3, :] = 9_000
    dens = -np.log10(np.clip(raw.astype(np.float32).mean(axis=2) / 65535.0, 1e-4, 1.0))
    dens_u16 = np.clip(np.round(dens * (65535.0 / 4.0)), 0, 65535).astype(np.uint16)
    meta = {
        "index": 0, "row": 0, "col": 0,
        "width": w, "height": h,
        "pad_left": 0, "pad_top": 0, "pad_right": 0, "pad_bottom": 0,
        "density_width": w, "density_height": h, "density_max": 4.0,
        "full_width": w, "full_height": h,
        "oriented_width": w, "oriented_height": h,
        "oriented_rect": [0, 0, w, h],
        "raw_rect": [0, 0, w, h],
        "quarter_turns": 0, "flip_horizontal": False, "flip_vertical": False,
    }
    script = """
      const noop = () => {};
      const makeBtn = () => ({classList: {toggle: noop, add: noop, remove: noop}, disabled: false, addEventListener: noop});
      const autoDetectCheckbox = {checked: false, _listeners: {}, addEventListener(t, fn) { this._listeners[t] = fn; }, blur: noop};
      const imageCanvas = {width: 0, height: 0, parentElement: {style: {}, parentElement: {clientWidth: 800, clientHeight: 800}}, getContext: () => ({putImageData: noop})};
      const overlayCanvas = {width: 0, height: 0, addEventListener: noop, getContext: () => ({clearRect: noop, putImageData: noop, save: noop, restore: noop, beginPath: noop, arc: noop, stroke: noop})};
      const state = {
        optical_dust_detect: true,
        optical_dust_model: 'heuristic',
        dust_strokes: [],
        highlight_recovery_knee: 0.72,
        enhancement: {dee: {amount: 15}},
        geometry: {},
      };
      const feat = new sandbox.DustModeFeature({
        state,
        elements: {
          autoDetectCheckbox,
          imageCanvas,
          overlayCanvas,
          counterText: {},
          statusText: {},
          undoButton: makeBtn(),
          contrastButton: makeBtn(),
          maskButton: makeBtn(),
          lightButton: makeBtn(),
          darkButton: makeBtn(),
        },
        services: {activeCaptureId: () => 'cap-1', syncDustCount: noop, saveStrokesAsync: noop},
      });
      feat.bind();
      const raw = Buffer.from(input.density_b64, 'base64');
      const u16 = new Uint16Array(raw.buffer, raw.byteOffset, raw.byteLength / 2);
      const cleanImg = new sandbox.ImageData(input.w, input.h);
      for (let i = 0; i < input.w * input.h * 4; i++) cleanImg.data[i] = 200;
      feat.active = true;
      feat._plan = {count: 1, cols: 1, tiles: [{index: 0, row: 0, col: 0}]};
      feat._tileCache.set(0, {meta: input.meta, cleanImageData: cleanImg, densityU16: u16});
      feat._current = {...feat._tileCache.get(0), mask: null, lightMask: null, darkMask: null};
      feat._recomputeTileHeal();
      const initialMaskHits = feat._current.mask ? feat._current.mask.reduce((a, b) => a + b, 0) : 0;
      const strokesAfterDetect = state.dust_strokes.length;

      // Toggle checkbox off via DOM handler -> must update state.optical_dust_detect and clear auto mask.
      autoDetectCheckbox.checked = false;
      autoDetectCheckbox._listeners.change();
      const offMaskHits = feat._current.mask ? feat._current.mask.reduce((a, b) => a + b, 0) : 0;

      process.stdout.write(JSON.stringify({
        initialChecked: true,
        toggledState: state.optical_dust_detect,
        initialMaskHits,
        offMaskHits,
        strokesAfterDetect,
        payload: feat._editPayloadForTile(),
      }));
    """
    out = _run_node_json(
        script,
        {"w": w, "h": h, "meta": meta, "density_b64": base64.b64encode(dens_u16.astype("<u2").tobytes()).decode()},
    )
    assert out["strokesAfterDetect"] == 0, "auto-detect must NOT inject fake strokes into state.dust_strokes"
    assert out["initialMaskHits"] > 0
    assert out["toggledState"] is False
    assert out["offMaskHits"] == 0
    assert out["payload"]["highlight_recovery_knee"] == pytest.approx(0.72)
    assert out["payload"]["enhancement"] == {"dee": {"amount": 15}}


def test_precalibration_key_distinguishes_raw_and_dark_polarity_strokes():
    from nkcolor_webui.render.dependencies import PrecalibrationKey, SourceKey

    source = SourceKey("cap-1", "rev-1", "editor")
    pts = [[0.25, 0.25], [0.30, 0.30]]
    k_light = PrecalibrationKey.from_payload(
        source, {"dust_strokes": [{"points": pts, "size": 0.01, "erase": False}]}
    )
    k_dark = PrecalibrationKey.from_payload(
        source,
        {"dust_strokes": [{"points": pts, "size": 0.01, "erase": False, "polarity": "dark"}]},
    )
    k_raw = PrecalibrationKey.from_payload(
        source,
        {"dust_strokes": [{"points": pts, "size": 0.01, "erase": False, "raw": True}]},
    )
    assert k_light != k_dark
    assert k_light != k_raw
    assert k_dark != k_raw


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
@pytest.mark.parametrize("q,fh,fv", [(2, False, False), (1, False, False), (3, True, False)])
def test_autodetect_stride2_parity_under_rotations_and_odd_crop(tmp_path, q, fh, fv):
    # Long edge 3200 -> stride=2; even dimensions + q=2 flips raw even indices to odd oriented indices.
    h, w = 280, 3200
    raw = _make_textured_scan(h, w, seed=505)
    # Plant a hair near the center that must be detected identically in JS tiles and Rust full frame.
    for k in range(52):
        raw[110 + k : 112 + k, 1540 + k // 2, :] = 9_500
    packed = _write_nikon_packed_scan(tmp_path, raw, name="rot-auto.tiff")

    session = NikonEditSession(packed, draft_size=48, display_size=64, editor_size=96)
    session.release_full_source()

    geometry_data = {
        "quarter_turns": q,
        "flip_horizontal": fh,
        "flip_vertical": fv,
        "autocrop": False,
        "crop": [0.03, 0.03, 0.97, 0.97],
    }
    edit_payload = {"infrared_dust": "off", "optical_dust_detect": True, "optical_dust_model": "heuristic", "dust_strokes": [], "cms": False}
    settings = EditSettings.from_mapping(edit_payload)
    detected_raw = (0.0, 0.0, 1.0, 1.0)

    service = DustTileService()
    plan = service.build_plan(packed, geometry_data, detected_raw, target_size=1000)
    oh, ow = plan["oriented_height"], plan["oriented_width"]
    stitched = np.zeros((oh, ow), dtype=bool)
    covered = np.zeros((oh, ow), dtype=bool)
    for idx, tile in enumerate(plan["tiles"]):
        packet = service.get_tile(
            "cap-rot",
            packed,
            session,
            settings,
            coerce_output_settings({}),
            geometry_data,
            edit_payload,
            detected_raw,
            idx,
            target_size=1000,
            prefetch_next=False,
        )
        hdr, dens = _unpack_tile_packet(packet)
        res = _node_tile_masks(
            [{"meta": hdr, "density_b64": base64.b64encode(dens.astype("<u2").tobytes()).decode()}],
            [],
            auto_detect=True,
        )[0]
        ox0, oy0, ox1, oy1 = hdr["oriented_rect"]
        stitched[oy0:oy1, ox0:ox1] = _decode_mask_b64(res["light_b64"], hdr["height"], hdr["width"])
        covered[oy0:oy1, ox0:ox1] = True

    full_light, _ = session.full_optical_polarity_masks(settings)
    expected = orient_array(full_light, q, fh, fv) & covered
    assert expected.any()
    inter = int((stitched & expected).sum())
    union = int((stitched | expected).sum())
    assert inter / max(1, union) >= 0.98, f"orientation ({q},{fh},{fv}) IoU={inter/max(1,union):.3f}"


def test_capture_dust_mask_covers_all_editor_preview_healed_pixels(tmp_path):
    """Every pixel modified by editor-preview optical heal must be covered by dust-mask.jpg."""
    h, w = 500, 500
    raw = _make_textured_scan(h, w, seed=606)
    raw[:250, :, :] = 52_000
    raw[250:, :, :] = 18_000
    raw[260:266, 240:250, :] = 6_000

    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    packed = _write_nikon_packed_scan(roll, raw, name="mask-cover.tiff")
    session = NikonEditSession(packed, draft_size=50, display_size=80, editor_size=100)
    session.release_full_source()

    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        state.open_project(roll, select_first=False, as_scan_folder=False)
        cid = state.library_items()[0]["id"]
        saved_payload = {
            "infrared_dust": "off",
            "optical_dust_detect": False,
            "dust_strokes": [{"points": [[245 / w, 263 / h]], "size": 0.03, "erase": False}],
            "geometry": {"autocrop": False},
        }
        state.resolve_capture_context = lambda _cid: (
            packed,
            {"editor": session, "autocrop": SimpleNamespace(bounds=(0.0, 0.0, 1.0, 1.0))},
        )
        state._edited_thumbnail_payload = lambda _cid, **_kw: saved_payload
        state.work_queue = SimpleNamespace(
            run=lambda _name, _prio, fn, **_kw: fn(None),
            shutdown=lambda wait=True: None,
        )

        response = project_routes.get(
            HttpRequest("GET", "/api/library/dust-mask.jpg", {"id": cid, "v": "1"}),
            state,
        )
        rgba = cv2.imdecode(np.frombuffer(response.body, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        shown_mask = rgba[..., 3] > 0

        settings = EditSettings.from_mapping(saved_payload)
        orig_editor = session.sources["editor"].copy()
        healed_editor = session.source_for(settings, "editor")
        changed = np.any(healed_editor != orig_editor, axis=2)

        assert changed.any()
        assert not (changed & ~shown_mask).any(), "healed pixels fell outside served dust-mask.jpg"
    finally:
        state.close()


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_inpaint_tile_rgb_avoids_step_edge_smear_near_long_hair(tmp_path):
    """Long hair near a sharp high-contrast step edge must not transplant the edge."""
    h, w = 220, 200
    rng = np.random.default_rng(707)
    img = np.clip(40 + rng.normal(0, 6, size=(h, w, 3)), 0, 255).astype(np.uint8)
    # Sharp bright white block on the left up to x=96 (20 px from the hair).
    img[:, :96, :] = np.clip(225 + rng.normal(0, 5, size=(h, 96, 3)), 0, 255).astype(np.uint8)
    # Long curved/vertical bright hair inside the dark region at x=118..122, y=20..200.
    mask = np.zeros((h, w), dtype=np.uint8)
    mask[20:200, 118:123] = 1
    img[mask > 0] = 200

    rgba = np.dstack([img, np.full((h, w), 255, dtype=np.uint8)])
    p_rgba = tmp_path / "rgba.bin"
    p_mask = tmp_path / "mask.bin"
    p_out = tmp_path / "out.bin"
    p_rgba.write_bytes(rgba.tobytes())
    p_mask.write_bytes(mask.tobytes())

    engine_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "nkcolor_webui"
        / "static"
        / "features"
        / "dust-tile-engine.js"
    )
    script = (
        "const fs = require('fs');"
        "global.window = global;"
        "global.ImageData = class { constructor(d, w, h) { this.data = d; this.width = w; this.height = h; } };"
        f"eval(fs.readFileSync({json.dumps(str(engine_path))}, 'utf8'));"
        "const w = parseInt(process.argv[1]), h = parseInt(process.argv[2]);"
        "const rgba = fs.readFileSync(process.argv[3]);"
        "const mask = fs.readFileSync(process.argv[4]);"
        "const im = new ImageData(new Uint8ClampedArray(rgba.buffer, rgba.byteOffset, rgba.byteLength), w, h);"
        "const out = global.DustTileEngine.inpaintTileRGB(im, new Uint8Array(mask.buffer, mask.byteOffset, mask.byteLength));"
        "fs.writeFileSync(process.argv[5], Buffer.from(out.data.buffer, out.data.byteOffset, out.data.byteLength));"
    )
    subprocess.run(
        [NODE, "-e", script, str(w), str(h), str(p_rgba), str(p_mask), str(p_out)],
        check=True,
    )
    healed = np.frombuffer(p_out.read_bytes(), dtype=np.uint8).reshape(h, w, 4)[..., :3]
    filled_vals = healed[mask > 0].astype(np.float32)
    # Filled pixels must stay dark (~40 +/- grain), never jump toward 0 or 180+ from edge smear.
    assert abs(float(filled_vals.mean()) - 40.0) < 8.0, f"mean={filled_vals.mean():.1f}"
    assert float(filled_vals.max()) < 90.0, f"max={filled_vals.max():.1f}"
    assert float(filled_vals.min()) > 5.0, f"min={filled_vals.min():.1f}"


def test_scan_feature_shared_controls_include_scan_optical_dust():
    scan_js = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "nkcolor_webui"
        / "static"
        / "features"
        / "scan.js"
    ).read_text(encoding="utf-8")
    start = scan_js.index("SHARED_CONTROL_IDS")
    end = scan_js.index("]", start)
    assert "'scanOpticalDust'" in scan_js[start:end] or '"scanOpticalDust"' in scan_js[start:end]


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_dust_tile_ml_auto_mask_packing_and_js_parity(tmp_path):
    from nkcolor_webui.services.dust_tile_service import (
        DustTileService,
        _pack_tile_packet,
        orient_array,
        plan_tiles,
    )

    full_h, full_w = 120, 160
    svc = DustTileService()
    geom = {
        "quarter_turns": 1,
        "flip_horizontal": False,
        "flip_vertical": False,
        "crop": [0, 0, 1, 1],
        "autocrop": False,
    }
    base_edit = {"highlight_recovery_knee": 1.0, "enhancement": None, "optical_dust_detect": True}
    k_heur = svc._cache_key("c1", 0, geom, {**base_edit, "optical_dust_model": "heuristic"}, 1000)
    k_ml_on = svc._cache_key("c1", 0, geom, {**base_edit, "optical_dust_model": "ml"}, 1000)
    k_ml_off = svc._cache_key(
        "c1",
        0,
        geom,
        {"highlight_recovery_knee": 1.0, "enhancement": None, "optical_dust_detect": False, "optical_dust_model": "ml"},
        1000,
    )
    assert len({k_heur, k_ml_on, k_ml_off}) == 3

    plan = plan_tiles(full_h, full_w, geom, (0.0, 0.0, 1.0, 1.0), target_size=1000)
    tile = plan["tiles"][0]
    rx0, ry0, rx1, ry1 = tile["raw_rect"]
    full_mask = np.zeros((full_h, full_w), dtype=bool)
    full_mask[17:24, 30:41] = True
    full_mask[99, 123] = True
    expected_oriented = orient_array(full_mask[ry0:ry1, rx0:rx1], 1, False, False)
    tile_h, tile_w = expected_oriented.shape
    packed_bits = np.packbits(expected_oriented.astype(np.uint8).ravel(), bitorder="big").tobytes()
    density = np.zeros((tile_h, tile_w), dtype=np.uint16)
    packet = _pack_tile_packet(
        {
            "width": tile_w,
            "height": tile_h,
            "auto_mask_model": "ml",
        },
        b"\xff\xd8\xff\xd9",
        density,
        auto_mask_bytes=packed_bits,
    )
    pkt_file = tmp_path / "packet.bin"
    pkt_file.write_bytes(packet)

    engine_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "nkcolor_webui"
        / "static"
        / "features"
        / "dust-tile-engine.js"
    )
    script = (
        "const fs = require('fs');"
        "global.window = global;"
        "global.Blob = class { constructor(parts, opts) { this.size = parts.reduce((a, b) => a + b.length, 0); } };"
        f"eval(fs.readFileSync({json.dumps(str(engine_path))}, 'utf8'));"
        "const raw = fs.readFileSync(process.argv[1]);"
        "const ab = raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength);"
        "const parsed = global.DustTileEngine.parseTilePacket(ab);"
        "process.stdout.write(JSON.stringify({"
        "  model: parsed.autoMaskModel,"
        "  len: parsed.autoMask.length,"
        "  ones: Array.from(parsed.autoMask).reduce((a, v, idx) => (v ? a.concat(idx) : a), [])"
        "}));"
    )
    res = subprocess.run([NODE, "-e", script, str(pkt_file)], capture_output=True, text=True, check=True)
    parsed = json.loads(res.stdout)
    assert parsed["model"] == "ml"
    assert parsed["len"] == tile_w * tile_h
    expected_ones = np.flatnonzero(expected_oriented.ravel()).tolist()
    assert parsed["ones"] == expected_ones

    # Verify DustTileService._compute_tile_packet packs the ML full_optical_mask slice end-to-end
    raw = _make_textured_scan(full_h, full_w, seed=91)
    for k in range(30, 90):
        raw[60, k, :] = 10_000
    roll = tmp_path / "ml_tile_roll"
    roll.mkdir()
    packed = _write_nikon_packed_scan(roll, raw, name="ml-tile.tiff")
    session = NikonEditSession(packed, draft_size=60, display_size=90, editor_size=120)
    settings_ml = EditSettings.from_mapping(
        {"optical_dust_detect": True, "optical_dust_model": "ml"}
    )
    out_settings = coerce_output_settings({})
    tile_pkt = svc._compute_tile_packet(
        packed,
        session,
        settings_ml,
        out_settings,
        plan,
        0,
        geometry_data=geom,
        detected_raw=(0.0, 0.0, 1.0, 1.0),
    )
    pkt_file.write_bytes(tile_pkt)
    res2 = subprocess.run([NODE, "-e", script, str(pkt_file)], capture_output=True, text=True, check=True)
    parsed2 = json.loads(res2.stdout)
    expected_full_ml = session.full_optical_mask(model="ml")
    expected_tile_ml = orient_array(expected_full_ml[ry0:ry1, rx0:rx1], 1, False, False)
    assert parsed2["model"] == "ml"
    assert parsed2["ones"] == np.flatnonzero(expected_tile_ml.ravel()).tolist()


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_dust_mode_ignores_key_repeat_on_navigation_and_discrete_actions():
    dust_mode_js = (STATIC / "features" / "dust-mode.js").read_text(encoding="utf-8")
    script = (
        "const fs = require('fs');"
        "global.window = global;"
        "global.window.addEventListener = () => {};"
        "global.window.removeEventListener = () => {};"
        "global.document = {getElementById(){ return null; }};"
        f"eval(fs.readFileSync({json.dumps(str(STATIC / 'features' / 'dust-mode.js'))}, 'utf8'));"
        "const feat = new global.DustModeFeature({state: {}, elements: {}, services: {}});"
        "feat.active = true;"
        "feat._isTextInput = () => false;"
        "const counts = {step1: 0, stepNeg1: 0, undo: 0, clear: 0, pol: 0, exit: 0, size: 0};"
        "feat.step = (d) => { if (d > 0) counts.step1++; else counts.stepNeg1++; };"
        "feat.undo = () => { counts.undo++; };"
        "feat.clearCurrentTile = () => { counts.clear++; };"
        "feat._setPolarity = () => { counts.pol++; feat._polarity = feat._polarity === 'light' ? 'dark' : 'light'; };"
        "feat.exit = () => { counts.exit++; };"
        "feat._setBrushSize = () => { counts.size++; };"
        "const fire = (key, repeat) => {"
        "  let prevented = false, stopped = false;"
        "  feat._handleKeyDown({key, repeat, target: null, preventDefault(){prevented=true;}, stopPropagation(){stopped=true;}});"
        "  return prevented && stopped;"
        "};"
        "for (const k of ['d', 'ArrowRight', ' ', 'a', 'ArrowLeft', 'z', 'x', 'r', 'Escape']) {"
        "  if (!fire(k, false) || !fire(k, true) || !fire(k, true)) throw new Error('missing prevent/stop on ' + k);"
        "}"
        "fire('w', false); fire('w', true);"
        "process.stdout.write(JSON.stringify(counts));"
    )
    res = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    counts = json.loads(res.stdout)
    assert counts["step1"] == 3, f"expected 1 step per discrete d/ArrowRight/Space press, got {counts}"
    assert counts["stepNeg1"] == 2, f"expected 1 step per discrete a/ArrowLeft press, got {counts}"
    assert counts["undo"] == 1
    assert counts["clear"] == 1
    assert counts["pol"] == 1
    assert counts["exit"] == 1
    assert counts["size"] == 2, "brush size adjustment should stay repeatable"


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_dust_mode_uses_native_custom_cursor_and_skips_hover_redraw():
    css_text = (STATIC / "styles" / "layout-overrides.css").read_text(encoding="utf-8")
    assert "#dustModeOverlayCanvas{" in css_text
    overlay_rule = css_text.split("#dustModeOverlayCanvas{", 1)[1].split("}", 1)[0]
    assert "cursor:none" not in overlay_rule
    assert "cursor:crosshair" in overlay_rule

    script = (
        "const fs = require('fs');"
        "global.window = global;"
        "global.window.addEventListener = () => {};"
        "global.window.removeEventListener = () => {};"
        "global.ImageData = class { constructor(w, h) { this.width = w; this.height = h; this.data = new Uint8ClampedArray(w * h * 4); } };"
        "let cursorDraws = 0;"
        "global.document = {"
        "  getElementById() { return null; },"
        "  createElement(tag) {"
        "    if (tag !== 'canvas') return {};"
        "    return {"
        "      width: 0, height: 0,"
        "      getContext() { return { clearRect(){}, beginPath(){}, arc(){}, stroke(){}, setLineDash(){}, drawImage(){}, putImageData(){}, createImageData(w,h){ return new global.ImageData(w,h); } }; },"
        "      toDataURL() { cursorDraws++; return 'data:image/png;base64,FAKE_' + this.width + '_' + cursorDraws; },"
        "    };"
        "  },"
        "};"
        f"eval(fs.readFileSync({json.dumps(str(STATIC / 'features' / 'dust-mode.js'))}, 'utf8'));"
        "const overlayCanvas = {"
        "  width: 1000, height: 1000, style: { cursor: '' }, parentElement: { style: { width: '500px' } },"
        "  getBoundingClientRect() { return { left: 0, top: 0, width: 500, height: 500 }; },"
        "  getContext() { return { clearRect(){}, save(){}, restore(){}, beginPath(){}, arc(){}, stroke(){}, fill(){}, setLineDash(){}, drawImage(){}, putImageData(){}, createImageData(w,h){ return new global.ImageData(w,h); } }; },"
        "  setPointerCapture(){}, releasePointerCapture(){},"
        "};"
        "const feat = new global.DustModeFeature({state: {optical_dust_detect: false, dust_strokes: []}, elements: {overlayCanvas, sizeInput: {value: '0.004', min: '0.001', max: '0.025'}}, services: {}});"
        "feat.active = true;"
        "feat._current = { meta: { width: 1000, height: 1000, full_width: 4000, full_height: 6000 }, cleanImageData: new global.ImageData(10, 10) };"
        "feat._updateCursor();"
        "const initialCursor = overlayCanvas.style.cursor;"
        "const initialNative = feat._nativeCursorActive;"
        "feat._setPolarity('dark');"
        "const darkCursor = overlayCanvas.style.cursor;"
        "feat._eraseHold = true; feat._updateCursor();"
        "const eraseCursor = overlayCanvas.style.cursor;"
        "feat._eraseHold = false; feat._updateCursor();"
        "let overlayRedraws = 0;"
        "feat._renderOverlay = () => { overlayRedraws++; };"
        "feat._pointerMove({ clientX: 120, clientY: 140 });"
        "feat._pointerMove({ clientX: 160, clientY: 180 });"
        "const hoverRedraws = overlayRedraws;"
        "feat.elements.sizeInput.value = '0.05';"
        "feat._updateCursor();"
        "const oversizedCursor = overlayCanvas.style.cursor;"
        "const oversizedNative = feat._nativeCursorActive;"
        "process.stdout.write(JSON.stringify({initialCursor, initialNative, darkCursor, eraseCursor, hoverRedraws, oversizedCursor, oversizedNative, cursorDraws}));"
    )
    res = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(res.stdout)
    assert out["initialNative"] is True
    assert out["initialCursor"].startswith('url("data:image/png;base64,')
    assert out["initialCursor"].endswith(", crosshair")
    assert out["darkCursor"] != out["initialCursor"]
    assert out["eraseCursor"] != out["darkCursor"]
    assert out["hoverRedraws"] == 0, "hover move should not redraw canvas overlay when native cursor is active"
    assert out["oversizedNative"] is False
    assert out["oversizedCursor"] == "crosshair"


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_dust_mode_clears_ghost_circle_when_shrinking_from_large_to_small_brush():
    script = (
        "const fs = require('fs');"
        "global.window = global;"
        "global.window.addEventListener = () => {};"
        "global.window.removeEventListener = () => {};"
        "global.ImageData = class { constructor(w, h) { this.width = w; this.height = h; this.data = new Uint8ClampedArray(w * h * 4); } };"
        "global.document = {"
        "  getElementById() { return null; },"
        "  createElement(tag) {"
        "    if (tag !== 'canvas') return {};"
        "    return {"
        "      width: 0, height: 0,"
        "      getContext() { return { clearRect(){}, beginPath(){}, arc(){}, stroke(){}, setLineDash(){} }; },"
        "      toDataURL() { return 'data:image/png;base64,FAKE_' + this.width; },"
        "    };"
        "  },"
        "};"
        f"eval(fs.readFileSync({json.dumps(str(STATIC / 'features' / 'dust-mode.js'))}, 'utf8'));"
        "let clears = 0; let arcs = 0;"
        "const overlayCtx = {"
        "  clearRect() { clears++; },"
        "  save() {}, restore() {}, beginPath() {},"
        "  arc() { arcs++; },"
        "  stroke() {}, fill() {}, setLineDash() {}, drawImage() {}, putImageData() {},"
        "  createImageData(w, h) { return new global.ImageData(w, h); },"
        "};"
        "let displayW = 500;"
        "const stage = { clientWidth: 1000, clientHeight: 1000 };"
        "const wrap = { style: { width: '500px', height: '500px' }, parentElement: stage };"
        "const imageCanvas = { width: 1000, height: 1000, parentElement: wrap };"
        "const overlayCanvas = {"
        "  width: 1000, height: 1000, style: { cursor: '' }, parentElement: wrap,"
        "  getBoundingClientRect() { return { left: 0, top: 0, width: displayW, height: displayW }; },"
        "  getContext() { return overlayCtx; },"
        "  addEventListener() {},"
        "  setPointerCapture() {}, releasePointerCapture() {},"
        "};"
        "const sizeListeners = {};"
        "const sizeInput = { value: '0.025', min: '0.001', max: '0.05', addEventListener(t, fn) { sizeListeners[t] = fn; }, blur() {} };"
        "const feat = new global.DustModeFeature({"
        "  state: { optical_dust_detect: false, dust_strokes: [] },"
        "  elements: { imageCanvas, overlayCanvas, sizeInput },"
        "  services: {},"
        "});"
        "feat.bind();"
        "feat.active = true;"
        "feat._current = { meta: { width: 1000, height: 1000, full_width: 4000, full_height: 6000 }, cleanImageData: new global.ImageData(10, 10) };"
        "feat._cursor = { x: 250, y: 250 };"
        # Start with oversized brush (fallback ring drawn on overlay canvas).
        "feat._setBrushSize(0.05);"
        "const bigNative = feat._nativeCursorActive;"
        "const bigArcs = arcs;"
        # Shrink brush via _setBrushSize -> must clear overlay canvas and draw NO fallback arc.
        "clears = 0; arcs = 0;"
        "feat._setBrushSize(0.004);"
        "const shrinkNative = feat._nativeCursorActive;"
        "const shrinkClears = clears;"
        "const shrinkArcs = arcs;"
        # Small -> small resize must skip redundant overlay redraw.
        "clears = 0; arcs = 0;"
        "feat._setBrushSize(0.006);"
        "const smallToSmallClears = clears;"
        # Large -> small via range slider 'input' event must also clear overlay canvas.
        "feat._setBrushSize(0.05);"
        "clears = 0; arcs = 0;"
        "sizeInput.value = '0.004';"
        "sizeListeners.input();"
        "const sliderShrinkClears = clears;"
        "const sliderShrinkArcs = arcs;"
        "const sliderShrinkNative = feat._nativeCursorActive;"
        # Window/wrap shrink via _fitCanvasWrap crossing from fallback to native must clear overlay canvas.
        "displayW = 1000;"
        "feat._setBrushSize(0.025);"
        "const beforeFitNative = feat._nativeCursorActive;"
        "stage.clientWidth = 424; stage.clientHeight = 424; displayW = 400;"
        "clears = 0; arcs = 0;"
        "feat._fitCanvasWrap();"
        "const afterFitNative = feat._nativeCursorActive;"
        "const afterFitClears = clears;"
        "const afterFitArcs = arcs;"
        "process.stdout.write(JSON.stringify({bigNative, bigArcs, shrinkNative, shrinkClears, shrinkArcs, smallToSmallClears, sliderShrinkClears, sliderShrinkArcs, sliderShrinkNative, beforeFitNative, afterFitNative, afterFitClears, afterFitArcs}));"
    )
    res = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(res.stdout)
    assert out["bigNative"] is False and out["bigArcs"] == 1
    assert out["shrinkNative"] is True
    assert out["shrinkClears"] == 1
    assert out["shrinkArcs"] == 0
    assert out["smallToSmallClears"] == 0
    assert out["sliderShrinkNative"] is True
    assert out["sliderShrinkClears"] == 1
    assert out["sliderShrinkArcs"] == 0
    assert out["beforeFitNative"] is False
    assert out["afterFitNative"] is True
    assert out["afterFitClears"] == 1
    assert out["afterFitArcs"] == 0


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_dust_mode_source_peek_hotkey_and_button():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="dustModeSource"' in html

    script = (
        "const fs = require('fs');"
        "global.window = global;"
        "global.window.addEventListener = () => {};"
        "global.window.removeEventListener = () => {};"
        "global.document = { getElementById() { return null; } };"
        "global.ImageData = class { constructor(w, h) { this.width = w; this.height = h; this.data = new Uint8ClampedArray(w * h * 4); } };"
        "let inpaintCalls = 0;"
        "global.DustTileEngine = {"
        "  rasterizeTileStrokes() { return { anyLight: true, anyDark: false, anyRaw: false }; },"
        "  refineTileMask() { return { mask: new Uint8Array(4), lightMask: new Uint8Array(4), darkMask: new Uint8Array(4) }; },"
        "  inpaintTileRGB(img) { inpaintCalls++; const out = new global.ImageData(img.width, img.height); out.data.fill(200); return out; },"
        "};"
        f"eval(fs.readFileSync({json.dumps(str(STATIC / 'features' / 'dust-mode.js'))}, 'utf8'));"
        "const drawn = [];"
        "const makeBtn = () => ({ classes: new Set(), handlers: {}, addEventListener(t, fn){ this.handlers[t]=fn; }, classList: { toggle(k, on){ if(on) this.p.classes.add(k); else this.p.classes.delete(k); } } });"
        "const sourceButton = makeBtn(); sourceButton.classList.p = sourceButton;"
        "const contrastButton = makeBtn(); contrastButton.classList.p = contrastButton;"
        "const imageCanvas = { width: 2, height: 2, getContext() { return { putImageData(im) { drawn.push(im.data[0]); } }; } };"
        "const feat = new global.DustModeFeature({state: {optical_dust_detect: false, dust_strokes: []}, elements: {sourceButton, contrastButton, imageCanvas}, services: {}});"
        "feat.bind();"
        "feat.active = true;"
        "const clean = new global.ImageData(2, 2); clean.data.fill(50);"
        "feat._current = { meta: {width: 2, height: 2, full_width: 2, full_height: 2}, cleanImageData: clean, densityU16: new Uint16Array(4), boostedCleanData: null, boostedHealedData: null };"
        "feat._recomputeTileHeal();"
        "const afterHeal = drawn[drawn.length - 1];"
        "const fire = (type, key, repeat=false) => feat[type === 'down' ? '_handleKeyDown' : '_handleKeyUp']({key, repeat, target: null, preventDefault(){}, stopPropagation(){}});"
        "fire('down', 'e', false); const duringE = drawn[drawn.length - 1]; const eBtnOn = sourceButton.classes.has('active');"
        "fire('up', 'e', false); const afterE = drawn[drawn.length - 1];"
        "fire('down', 'f', false); const duringF = drawn[drawn.length - 1]; const fBtnOn = sourceButton.classes.has('active');"
        "fire('up', 'f', false); const afterF = drawn[drawn.length - 1];"
        "fire('down', '\\\\', false); const duringBs = drawn[drawn.length - 1];"
        "feat._clearHoldStates(); const afterBlur = drawn[drawn.length - 1];"
        "sourceButton.handlers.click(); const toggledOn = drawn[drawn.length - 1];"
        "contrastButton.handlers.click();"
        "contrastButton.handlers.click();"
        "sourceButton.handlers.click(); const toggledOff = drawn[drawn.length - 1];"
        "process.stdout.write(JSON.stringify({inpaintCalls, afterHeal, duringE, eBtnOn, afterE, duringF, fBtnOn, afterF, duringBs, afterBlur, toggledOn, toggledOff}));"
    )
    res = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(res.stdout)
    assert out["inpaintCalls"] == 1, "peeking or toggling contrast must not re-run inpainting"
    assert out["afterHeal"] == 200
    assert out["duringE"] == 50
    assert out["eBtnOn"] is True
    assert out["afterE"] == 200
    assert out["duringF"] == 50
    assert out["fBtnOn"] is True
    assert out["afterF"] == 200
    assert out["duringBs"] == 50
    assert out["afterBlur"] == 200
    assert out["toggledOn"] == 50
    assert out["toggledOff"] == 200


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_dust_mode_shift_click_erases():
    script = (
        "const fs = require('fs');"
        "global.window = global;"
        "global.window.addEventListener = () => {};"
        "global.window.removeEventListener = () => {};"
        "global.document = { getElementById() { return null; } };"
        "global.ImageData = class { constructor(w, h) { this.width = w; this.height = h; this.data = new Uint8ClampedArray(w * h * 4); } };"
        "global.DustTileEngine = {"
        "  tilePixelToRawNorm(x, y, meta) { return [x / meta.width, y / meta.height]; },"
        "  rasterizeTileStrokes() { return { anyLight: false, anyDark: false, anyRaw: false }; },"
        "  refineTileMask() { return { mask: new Uint8Array(4), lightMask: new Uint8Array(4), darkMask: new Uint8Array(4) }; },"
        "  inpaintTileRGB(img) { return img; },"
        "};"
        f"eval(fs.readFileSync({json.dumps(str(STATIC / 'features' / 'dust-mode.js'))}, 'utf8'));"
        "const ctx = { clearRect(){}, save(){}, restore(){}, beginPath(){}, arc(){}, stroke(){}, fill(){}, setLineDash(){}, putImageData(){} };"
        "const overlayCanvas = {"
        "  width: 100, height: 100, style: { cursor: '' },"
        "  getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; },"
        "  getContext() { return ctx; },"
        "  setPointerCapture(){}, releasePointerCapture(){},"
        "};"
        "const imageCanvas = { width: 100, height: 100, getContext() { return ctx; } };"
        "const state = { optical_dust_detect: false, dust_strokes: [] };"
        "const feat = new global.DustModeFeature({state, elements: {overlayCanvas, imageCanvas, sizeInput: {value: '0.004'}}, services: {}});"
        "feat.active = true;"
        "feat._current = { meta: {width: 100, height: 100, full_width: 100, full_height: 100}, cleanImageData: new global.ImageData(2, 2), densityU16: new Uint16Array(4) };"
        "feat._handleKeyDown({key: 'Shift', repeat: false, target: null, preventDefault(){}, stopPropagation(){}});"
        "const holdOnShift = feat._eraseHold;"
        "feat._handleKeyUp({key: 'Shift'});"
        "const holdAfterShiftUp = feat._eraseHold;"
        "feat._pointerDown({button: 0, shiftKey: true, altKey: false, clientX: 25, clientY: 50, pointerId: 1, preventDefault(){}});"
        "feat._pointerUp({pointerId: 1});"
        "const stroke = state.dust_strokes[0];"
        "process.stdout.write(JSON.stringify({holdOnShift, holdAfterShiftUp, stroke}));"
    )
    res = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(res.stdout)
    assert out["holdOnShift"] is True
    assert out["holdAfterShiftUp"] is False
    assert out["stroke"]["erase"] is True
    assert "raw" not in out["stroke"]


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_edit_heal_clears_dust_mask_immediately_on_selection_begin():
    script = (
        "const fs = require('fs');"
        "const listeners = {};"
        "const makeEl = () => ({"
        "  style: { display: '' }, dataset: {}, src: '', attrs: {},"
        "  append(){}, addEventListener(){}, setAttribute(k, v){ this.attrs[k]=v; },"
        "  removeAttribute(k){ if(k==='src') this.src=''; delete this.attrs[k]; },"
        "  classList: { toggle(){} }, clientWidth: 100, clientHeight: 100,"
        "});"
        "const fetched = [];"
        "let abortedCount = 0;"
        "class AbortCtrl {"
        "  constructor() { this.signal = { aborted: false }; }"
        "  abort() { this.signal.aborted = true; abortedCount++; }"
        "}"
        "const revoked = [];"
        "global.AbortController = AbortCtrl;"
        "global.addEventListener = () => {};"
        "global.removeEventListener = () => {};"
        "global.URL = { createObjectURL: () => 'blob:mask-' + fetched.length, revokeObjectURL: (u) => revoked.push(u) };"
        "global.fetch = (url) => { fetched.push(url); return new Promise(() => {}); };"
        "global.document = {"
        "  getElementById() { return null; },"
        "  createElement() { return makeEl(); },"
        "  addEventListener(name, fn) { (listeners[name] = listeners[name] || []).push(fn); },"
        "};"
        "global.globalThis = global;"
        f"eval(fs.readFileSync({json.dumps(str(STATIC / 'features' / 'edit-heal.js'))}, 'utf8'));"
        "let activeId = 'frame-a';"
        "const state = { optical_dust_detect: true, optical_dust_model: 'heuristic', dust_strokes: [] };"
        "const feat = new global.NkcolorEditHealFeature.EditHealFeature({"
        "  state, elements: { imageFrame: makeEl() },"
        "  services: { displayedGeometry: () => ({}), cropGeometry: () => ({}), activeCapture: () => activeId, commit: async () => {} },"
        "});"
        "feat.bind();"
        "feat.toggleEye(true);"
        "const fetchesAfterA = fetched.length;"
        "for (const fn of listeners['nkcolor:selection-begin']) fn();"
        "const hiddenDuringSwitch = feat._mask.style.display === 'none' && !feat._mask.src;"
        "const abortedOnSwitch = abortedCount;"
        "activeId = 'frame-b';"
        "state.optical_dust_detect = false;"
        "for (const fn of listeners['nkcolor:preview-ready']) fn();"
        "const fetchesOnCleanB = fetched.length;"
        "state.optical_dust_detect = true;"
        "feat.refreshEye();"
        "const fetchesOnDustyB = fetched.length;"
        "process.stdout.write(JSON.stringify({fetchesAfterA, hiddenDuringSwitch, abortedOnSwitch, fetchesOnCleanB, fetchesOnDustyB, lastUrl: fetched[fetched.length-1]}));"
    )
    res = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(res.stdout)
    assert out["fetchesAfterA"] == 1
    assert out["hiddenDuringSwitch"] is True
    assert out["abortedOnSwitch"] >= 1
    assert out["fetchesOnCleanB"] == 1, "clean frame with no dust detection or strokes must skip mask fetch"
    assert out["fetchesOnDustyB"] == 2
    assert "frame-b" in out["lastUrl"]


def test_capture_dust_mask_fast_paths_and_deferred_cold_optical_dust(tmp_path):
    from nkcolor_webui.app import _EMPTY_TRANSPARENT_PNG, OPTICAL_DUST_DEFER_MIN_PIXELS
    from nkcolor_webui.routes import editor as editor_routes

    # _EMPTY_TRANSPARENT_PNG must decode cleanly as a 1x1 transparent RGBA PNG.
    empty_rgba = cv2.imdecode(np.frombuffer(_EMPTY_TRANSPARENT_PNG, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    assert empty_rgba is not None and empty_rgba.shape == (1, 1, 4)
    assert int(empty_rgba[0, 0, 3]) == 0

    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    data.mkdir()
    roll.mkdir()
    raw = _make_textured_scan(120, 160, seed=404)
    raw[60, 40:100, :] = 10_000
    packed = _write_nikon_packed_scan(roll, raw, name="defer-test.tiff")
    session = NikonEditSession(packed, draft_size=60, display_size=90, editor_size=120)
    session.release_full_source()

    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        state.open_project(roll, select_first=False, as_scan_folder=False)
        cid = state.library_items()[0]["id"]

        # 1. Empty dust settings return _EMPTY_TRANSPARENT_PNG immediately.
        state._edited_thumbnail_payload = lambda _cid, **_kw: {
            "infrared_dust": "off", "optical_dust_detect": False, "dust_strokes": []
        }
        assert state.capture_dust_mask(cid) == _EMPTY_TRANSPARENT_PNG

        # 2. Cached PNG reuse on repeated dust-mask request.
        state._edited_thumbnail_payload = lambda _cid, **_kw: {
            "infrared_dust": "off", "optical_dust_detect": True, "dust_strokes": [], "geometry": {"autocrop": False}
        }
        ctx = {"editor": session, "autocrop": SimpleNamespace(bounds=(0.0, 0.0, 1.0, 1.0))}
        state.resolve_capture_context = lambda _cid: (packed, ctx)
        png1 = state.capture_dust_mask(cid)
        png2 = state.capture_dust_mask(cid)
        assert png1 == png2 and "dust_mask_png_cache" in ctx

        # 3. defer_cold_optical_dust defers cold large fast previews and skips warm/full.
        calls = []
        class _FakeLargeEditor:
            source_revision = "raw"
            full_source_shape = (OPTICAL_DUST_DEFER_MIN_PIXELS // 1000, 1000, 3)
            def __init__(self):
                self._cached = False
            def _has_readable_full_source(self):
                return True
            def has_cached_full_optical_mask(self, model="ml"):
                return self._cached
            def full_optical_mask(self, model="ml"):
                calls.append(model)
                self._cached = True
                return np.zeros((10, 10), dtype=bool)

        fake_ed = _FakeLargeEditor()
        fake_ctx = {"editor": fake_ed}

        # Full resolution never defers.
        d_full, pend_full = state.defer_cold_optical_dust(
            {"optical_dust_detect": True, "preview_resolution": "full", "infrared_dust": "off"},
            cid, fake_ctx,
        )
        assert pend_full is False and d_full["optical_dust_detect"] is True

        # Cold fast preview defers and warms in background.
        d_fast, pend_fast = state.defer_cold_optical_dust(
            {"optical_dust_detect": True, "preview_resolution": "fast", "infrared_dust": "off"},
            cid, fake_ctx,
        )
        assert pend_fast is True and d_fast["optical_dust_detect"] is False
        state._optical_dust_warm_futures[(cid, "ml")].result(timeout=5)
        assert calls == ["ml"]

        # Warm fast preview does not defer.
        d_warm, pend_warm = state.defer_cold_optical_dust(
            {"optical_dust_detect": True, "preview_resolution": "fast", "infrared_dust": "off"},
            cid, fake_ctx,
        )
        assert pend_warm is False and d_warm["optical_dust_detect"] is True

        # Verify routes/editor.py emits X-Nkcolor-Optical-Dust-Pending: 1 when deferred.
        fake_ed._cached = False
        class _FakePreviewCache:
            def get(self, payload, apply_output=False):
                assert payload["optical_dust_detect"] is False
                return b"jpeg", {"render_ms": 1.0, "quality": "editor", "shape": [10, 10, 3]}
        fake_ctx["editor_preview_cache"] = _FakePreviewCache()
        state.active_capture_id = cid
        state.active_context_snapshot = lambda: (cid, fake_ctx)
        state.resolve_capture_context = lambda _cid: (cid, fake_ctx)
        state.render_payload = lambda p: p
        resp = editor_routes.post(
            HttpRequest("POST", "/api/crop-source.jpg", {}, {"capture_id": cid, "optical_dust_detect": True, "infrared_dust": "off"}),
            state,
            geometry_handler=lambda *_a, **_k: {},
            timing_header=lambda _m: "total;dur=1",
        )
        assert resp.headers.get("X-Nkcolor-Optical-Dust-Pending") == "1"
    finally:
        state.close()


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_dmax_ceiling_header_and_js_rust_autodetect_parity(tmp_path):
    h, w = 220, 220
    yy, xx = np.mgrid[:h, :w]
    wave = 0.5 * (np.sin(xx * 0.45) + np.cos(yy * 0.37))
    tex = np.rint(18_000.0 + wave * 6_500.0).astype(np.uint16)
    raw = np.repeat(tex[..., None], 3, axis=2)
    raw[108:112, 108:112, :] = 600
    packed = _write_nikon_packed_scan(tmp_path, raw, name="dmax-frame.tiff")

    # Use matching exposures so to_nikon_exposures keeps raw codes intact.
    session = NikonEditSession(packed, draft_size=48, display_size=64, editor_size=96)
    session.release_full_source()
    # Set normalized roll dmax so optical_dmax_ceiling() evaluates to ~0.90.
    scan_exp = np.array(
        [float(session.bundle.manifest["scan"]["exposures"][c]) for c in ("red", "green", "blue")]
    )
    target_dmax_norm = 0.90 + np.log10(scan_exp)
    session.set_roll_dmax(target_dmax_norm)
    ceiling = session.optical_dmax_ceiling()
    assert ceiling is not None and abs(ceiling - 0.90) < 1e-4

    geometry_data = {"quarter_turns": 0, "flip_horizontal": False, "flip_vertical": False, "autocrop": False, "crop": [0.0, 0.0, 1.0, 1.0]}
    edit_payload = {"infrared_dust": "off", "optical_dust_detect": True, "optical_dust_model": "heuristic", "dust_strokes": [], "cms": False}
    settings = EditSettings.from_mapping(edit_payload)
    service = DustTileService()
    packet = service.get_tile(
        "cap-dmax", packed, session, settings, coerce_output_settings({}),
        geometry_data, edit_payload, (0.0, 0.0, 1.0, 1.0), 0, target_size=1000, prefetch_next=False,
    )
    header, density_u16 = _unpack_tile_packet(packet)
    assert "dmax_ceiling" in header and abs(header["dmax_ceiling"] - ceiling) < 1e-6

    js_res = _node_tile_masks(
        [{"meta": header, "density_b64": base64.b64encode(density_u16.astype("<u2").tobytes()).decode()}],
        [],
        auto_detect=True,
    )[0]
    tile_mask = _decode_mask_b64(js_res["mask_b64"], header["height"], header["width"])
    full_light, _ = session.full_optical_polarity_masks(settings)
    assert tile_mask.any(), "expected JS super-Dmax detector to flag the opaque speck"
    assert np.array_equal(tile_mask, full_light), "JS and Rust super-Dmax masks must match pixel-for-pixel"


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
def test_tiny_1px_speck_js_rust_autodetect_parity(tmp_path):
    h, w = 160, 160
    raw = np.full((h, w, 3), 12_000, dtype=np.uint16)
    raw[80, 80, :] = 3_000
    packed = _write_nikon_packed_scan(tmp_path, raw, name="tiny-1px.tiff")

    session = NikonEditSession(packed, draft_size=48, display_size=64, editor_size=96)
    session.release_full_source()
    geometry_data = {"quarter_turns": 0, "flip_horizontal": False, "flip_vertical": False, "autocrop": False, "crop": [0.0, 0.0, 1.0, 1.0]}
    edit_payload = {"infrared_dust": "off", "optical_dust_detect": True, "optical_dust_model": "heuristic", "dust_strokes": [], "cms": False}
    settings = EditSettings.from_mapping(edit_payload)
    service = DustTileService()
    packet = service.get_tile(
        "cap-tiny1px", packed, session, settings, coerce_output_settings({}),
        geometry_data, edit_payload, (0.0, 0.0, 1.0, 1.0), 0, target_size=1000, prefetch_next=False,
    )
    header, density_u16 = _unpack_tile_packet(packet)
    js_res = _node_tile_masks(
        [{"meta": header, "density_b64": base64.b64encode(density_u16.astype("<u2").tobytes()).decode()}],
        [],
        auto_detect=True,
    )[0]
    tile_mask = _decode_mask_b64(js_res["mask_b64"], header["height"], header["width"])
    full_light, _ = session.full_optical_polarity_masks(settings)
    assert tile_mask[80, 80], "expected JS tiny-pinpoint pass to catch 1-px speck"
    assert int(tile_mask.sum()) == 1
    assert np.array_equal(tile_mask, full_light), "JS and Rust tiny-pinpoint masks must match pixel-for-pixel"


def test_export_uses_roll_dmax_and_matches_full_preview(tmp_path):
    import imagecodecs
    from nkcolor_webui.app import FullBaseCache, render_output_preview
    from nkcolor_webui.routes.status import _status_response as status_response

    h, w = 220, 220
    yy, xx = np.mgrid[:h, :w]
    wave = 0.5 * (np.sin(xx * 0.45) + np.cos(yy * 0.37))
    tex = np.rint(18_000.0 + wave * 6_500.0).astype(np.uint16)
    raw = np.repeat(tex[..., None], 3, axis=2)
    raw[108:112, 108:112, :] = 600

    data = tmp_path / "app-data"
    roll = tmp_path / "roll"
    out_dir = tmp_path / "exports"
    data.mkdir()
    roll.mkdir()
    out_dir.mkdir()
    packed = _write_nikon_packed_scan(roll, raw, name="export-dmax.tiff")

    state = State(None, str(tmp_path / "missing-nkscan"), data, open_library_project=False)
    try:
        state.open_project(roll, select_first=False, as_scan_folder=False)
        cid = state.library_items()[0]["id"]

        preview_session = NikonEditSession(packed, draft_size=60, display_size=90, editor_size=120)
        scan_exp = np.array(
            [float(preview_session.bundle.manifest["scan"]["exposures"][c]) for c in ("red", "green", "blue")]
        )
        dmax_norm = 0.90 + np.log10(scan_exp)
        state.roll_negative_service.dmax = lambda: dmax_norm

        edit_payload = {
            "infrared_dust": "off",
            "optical_dust_detect": True,
            "optical_dust_model": "heuristic",
            "dust_strokes": [],
            "cms": False,
            "banding_correction": False,
            "geometry": {"quarter_turns": 0, "autocrop": False, "crop": [0, 0, 1, 1]},
        }
        state.ensure_optical_dust_dmax(preview_session, edit_payload)
        assert preview_session.optical_dmax_ceiling() is not None
        assert abs(preview_session.optical_dmax_ceiling() - 0.90) < 1e-4

        base_cache = FullBaseCache(preview_session, (0.0, 0.0, 1.0, 1.0))
        base_img, _base_jpeg, _meta = base_cache.get(edit_payload)
        preview_rgb8, _ = render_output_preview(base_img, edit_payload)

        export_req = {
            "items": [{"id": cid, "edit": edit_payload}],
            "folder": str(out_dir),
            "format": "jxl",
            "bit_depth": 16,
            "encoding": {"lossless": True, "distance": 0.0, "effort": 1},
        }
        snapshot = state.snapshot_export_context(export_req)
        assert snapshot["roll_dmax"] is not None
        result = state.export_images(export_req, snapshot=snapshot)
        exported_path = Path(result["files"][0]["path"])
        exported16 = imagecodecs.jpegxl_decode(exported_path.read_bytes())
        exported8 = ((exported16.astype(np.uint32) * 255 + 32767) // 65535).astype(np.uint8)
        assert np.array_equal(exported8, preview_rgb8)

        # Also check status response reports ML v6 default and versioned label.
        status = status_response(state).to_mapping()
        assert status["optical_dust_default_model"] == "ml"
        assert status["optical_dust_ml_version"] == 6
        assert status["optical_dust_ml_label"] == "ML v6"
    finally:
        state.close()

    # Check index.html defaults both optical detector dropdowns to ML v6.
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "DustPatchNet v2" not in html
    assert '<option value="ml" selected>ML v6</option>' in html
    assert html.count('<option value="ml" selected>ML v6</option>') == 2


def test_closing_dust_dropdown_disables_brush():
    script = (
        "const fs = require('fs');"
        "function makeEl() {"
        "  const attrs = {};"
        "  const classes = new Set();"
        "  const handlers = {};"
        "  return {"
        "    style: {}, dataset: {}, children: [], hidden: false,"
        "    clientWidth: 200, clientHeight: 150, width: 0, height: 0,"
        "    classList: {"
        "      toggle(name, on) { if (on) classes.add(name); else classes.delete(name); },"
        "      contains(name) { return classes.has(name); },"
        "    },"
        "    setAttribute(k, v) { attrs[k] = String(v); },"
        "    getAttribute(k) { return attrs[k] ?? null; },"
        "    removeAttribute(k) { delete attrs[k]; },"
        "    append(...nodes) { this.children.push(...nodes); },"
        "    addEventListener(name, fn) { (handlers[name] = handlers[name] || []).push(fn); },"
        "    dispatch(name, event = {}) { for (const fn of (handlers[name] || [])) fn(event); },"
        "    getBoundingClientRect() { return { left: 0, top: 0, width: 200, height: 150 }; },"
        "    getContext() { return { clearRect() {}, save() {}, restore() {}, beginPath() {}, arc() {}, stroke() {}, fill() {}, moveTo() {}, lineTo() {} }; },"
        "  };"
        "}"
        "const dustSection = makeEl();"
        "dustSection.open = true;"
        "const brush = makeEl();"
        "const hint = makeEl();"
        "const imageFrame = makeEl();"
        "global.addEventListener = () => {};"
        "global.removeEventListener = () => {};"
        "global.document = {"
        "  getElementById(id) { return id === 'dustRemovalSection' ? dustSection : null; },"
        "  createElement() { return makeEl(); },"
        "  addEventListener() {},"
        "};"
        "global.globalThis = global;"
        f"eval(fs.readFileSync({json.dumps(str(STATIC / 'features' / 'edit-heal.js'))}, 'utf8'));"
        "const state = { optical_dust_detect: false, optical_dust_model: 'ml', dust_strokes: [] };"
        "const feat = new global.NkcolorEditHealFeature.EditHealFeature({"
        "  state,"
        "  elements: { imageFrame, brush, hint },"
        "  services: { displayedGeometry: () => ({}), cropGeometry: () => ({}), activeCapture: () => 'frame-a', commit: async () => {} },"
        "});"
        "feat.bind();"
        "feat.toggleBrush(true);"
        "const before = {"
        "  brushActive: feat.brushActive,"
        "  pressed: brush.getAttribute('aria-pressed'),"
        "  activeClass: brush.classList.contains('active'),"
        "  display: feat._canvas.style.display,"
        "  pointerEvents: feat._canvas.style.pointerEvents,"
        "  hintHidden: hint.hidden,"
        "};"
        "dustSection.open = false;"
        "dustSection.dispatch('toggle');"
        "feat._canvas.dispatch('pointerdown', { button: 0, clientX: 50, clientY: 50, preventDefault() {}, stopPropagation() {} });"
        "const after = {"
        "  brushActive: feat.brushActive,"
        "  pressed: brush.getAttribute('aria-pressed'),"
        "  activeClass: brush.classList.contains('active'),"
        "  display: feat._canvas.style.display,"
        "  pointerEvents: feat._canvas.style.pointerEvents,"
        "  hintHidden: hint.hidden,"
        "  strokeStarted: feat._stroke !== null,"
        "};"
        "process.stdout.write(JSON.stringify({ before, after }));"
    )
    res = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(res.stdout)
    assert out["before"] == {
        "brushActive": True,
        "pressed": "true",
        "activeClass": True,
        "display": "block",
        "pointerEvents": "auto",
        "hintHidden": False,
    }
    assert out["after"] == {
        "brushActive": False,
        "pressed": "false",
        "activeClass": False,
        "display": "none",
        "pointerEvents": "none",
        "hintHidden": True,
        "strokeStarted": False,
    }



