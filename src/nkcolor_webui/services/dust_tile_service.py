"""Fast full-resolution tiled reader/renderer and prefetch cache for Frame Dusting Mode.

Reads ONLY the rectangular tile (plus 20 px filter padding) directly from the
packed TIFF via ``tile_reader.read_tiff_tile`` — never loading or rendering the
full-resolution image during dusting mode. Prefetches tile ``i + 1`` in the
background so advancing with the Next hotkey is instant.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import math
import struct
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from nkcolor import native_codecs
from nkcolor.capture import to_nikon_exposures
from nkcolor.nikon import optical_heal
from nkcolor.nikon.edit import EditSettings
from nkcolor.nikon.tile_reader import read_tiff_tile, tiff_dimensions
from ..output_edit import OutputRenderer, OutputSettings, lch_is_identity, rgb16_to_rgb8
from ..render.geometry import geometry_metadata, recovery_raw_bounds


#: Minimum hidden padding (in raw pixels) around each tile; scaled dynamically
#: with ``coarse_stride`` so local median/opening/MAD/background-texture filters
#: never clip at tile seams.
TILE_FILTER_PAD = 64


def _tile_filter_pad(full_h: int, full_w: int) -> int:
    """Compute tile filter padding matching ``optical_heal`` coarse stride."""
    coarse_stride = max(1, int(round(max(full_h, full_w) / 2000.0)))
    return max(TILE_FILTER_PAD, 16 * coarse_stride)

#: Maximum density represented in the 16-bit quantized density buffer sent to
#: the client (matches -log10(1e-4) == 4.0 in optical_heal.py).
DENSITY_MAX = 4.0

#: Number of prepared full-res tiles kept in the server's in-memory LRU cache.
TILE_CACHE_MAX = 6


def orient_array(
    array: np.ndarray,
    quarter_turns: int,
    flip_horizontal: bool,
    flip_vertical: bool,
) -> np.ndarray:
    """Apply the axis-aligned orientation matching ``render.geometry.apply_geometry``."""
    q = int(quarter_turns) % 4
    result = np.rot90(array, q) if q else array
    if flip_horizontal:
        result = np.fliplr(result)
    if flip_vertical:
        result = np.flipud(result)
    return np.ascontiguousarray(result)


def oriented_rect_to_raw(
    ox0: int,
    oy0: int,
    ox1: int,
    oy1: int,
    full_h: int,
    full_w: int,
    quarter_turns: int,
    flip_horizontal: bool,
    flip_vertical: bool,
) -> Tuple[int, int, int, int]:
    """Map half-open ``[ox0, oy0, ox1, oy1)`` in oriented scan coords to raw scan coords.

    Returns ``(rx0, ry0, rx1, ry1)`` in raw uncropped scan pixel coordinates.
    """
    q = int(quarter_turns) % 4
    oh, ow = (full_h, full_w) if q % 2 == 0 else (full_w, full_h)
    x0, y0, x1, y1 = int(ox0), int(oy0), int(ox1), int(oy1)
    if flip_vertical:
        y0, y1 = oh - y1, oh - y0
    if flip_horizontal:
        x0, x1 = ow - x1, ow - x0
    if q == 0:
        rx0, ry0, rx1, ry1 = x0, y0, x1, y1
    elif q == 1:
        rx0, ry0, rx1, ry1 = full_w - y1, x0, full_w - y0, x1
    elif q == 2:
        rx0, ry0, rx1, ry1 = full_w - x1, full_h - y1, full_w - x0, full_h - y0
    else:  # q == 3
        rx0, ry0, rx1, ry1 = y0, full_h - x1, y1, full_h - x0
    rx0 = max(0, min(full_w, rx0))
    rx1 = max(rx0, min(full_w, rx1))
    ry0 = max(0, min(full_h, ry0))
    ry1 = max(ry0, min(full_h, ry1))
    return rx0, ry0, rx1, ry1


def plan_tiles(
    full_h: int,
    full_w: int,
    geometry_data: Mapping[str, object],
    detected_raw: Tuple[float, float, float, float],
    target_size: int = 1000,
) -> Dict[str, Any]:
    """Build a non-overlapping full-res tile grid covering the cropped frame."""
    q = int(geometry_data.get("quarter_turns", 0)) % 4
    fh = bool(geometry_data.get("flip_horizontal", False))
    fv = bool(geometry_data.get("flip_vertical", False))
    oh, ow = (full_h, full_w) if q % 2 == 0 else (full_w, full_h)

    meta = geometry_metadata(dict(geometry_data), detected_raw, (full_h, full_w))
    left, top, right, bottom = meta["real_crop"]
    rotation_deg = float(geometry_data.get("rotation", 0.0) or 0.0)
    if abs(rotation_deg) > 1e-6:
        radians = math.radians(rotation_deg)
        cosine, sine = math.cos(radians), math.sin(radians)
        out_h, out_w = (float(v) for v in meta["output_shape"])
        ox_pts, oy_pts = [], []
        for u, v in ((left, top), (right, top), (right, bottom), (left, bottom)):
            dx = u * out_w - out_w / 2.0
            dy = v * out_h - out_h / 2.0
            ox_pts.append(cosine * dx + sine * dy + ow / 2.0)
            oy_pts.append(-sine * dx + cosine * dy + oh / 2.0)
        cx0 = max(0, min(ow - 1, int(math.floor(min(ox_pts)))))
        cx1 = max(cx0 + 1, min(ow, int(math.ceil(max(ox_pts)))))
        cy0 = max(0, min(oh - 1, int(math.floor(min(oy_pts)))))
        cy1 = max(cy0 + 1, min(oh, int(math.ceil(max(oy_pts)))))
    else:
        cx0 = max(0, min(ow - 1, int(round(left * ow))))
        cx1 = max(cx0 + 1, min(ow, int(round(right * ow))))
        cy0 = max(0, min(oh - 1, int(round(top * oh))))
        cy1 = max(cy0 + 1, min(oh, int(round(bottom * oh))))

    crop_w = cx1 - cx0
    crop_h = cy1 - cy0
    target = max(512, min(1600, int(target_size)))
    cols = max(1, int(math.ceil(crop_w / float(target))))
    rows = max(1, int(math.ceil(crop_h / float(target))))

    # Evenly partition crop_w and crop_h so every tile has nearly identical size
    # and zero overlap.
    x_edges = [cx0 + int(round(i * crop_w / cols)) for i in range(cols + 1)]
    y_edges = [cy0 + int(round(j * crop_h / rows)) for j in range(rows + 1)]

    tiles: List[Dict[str, Any]] = []
    index = 0
    for r in range(rows):
        oy0, oy1 = y_edges[r], y_edges[r + 1]
        for c in range(cols):
            ox0, ox1 = x_edges[c], x_edges[c + 1]
            rx0, ry0, rx1, ry1 = oriented_rect_to_raw(
                ox0, oy0, ox1, oy1, full_h, full_w, q, fh, fv
            )
            tiles.append(
                {
                    "index": index,
                    "row": r,
                    "col": c,
                    "width": ox1 - ox0,
                    "height": oy1 - oy0,
                    "oriented_rect": [ox0, oy0, ox1, oy1],
                    "raw_rect": [rx0, ry0, rx1, ry1],
                    "crop_norm": [
                        (ox0 - cx0) / float(crop_w),
                        (oy0 - cy0) / float(crop_h),
                        (ox1 - cx0) / float(crop_w),
                        (oy1 - cy0) / float(crop_h),
                    ],
                }
            )
            index += 1

    return {
        "full_width": full_w,
        "full_height": full_h,
        "oriented_width": ow,
        "oriented_height": oh,
        "crop_rect": [cx0, cy0, cx1, cy1],
        "crop_width": crop_w,
        "crop_height": crop_h,
        "quarter_turns": q,
        "flip_horizontal": fh,
        "flip_vertical": fv,
        "filter_pad": _tile_filter_pad(full_h, full_w),
        "cols": cols,
        "rows": rows,
        "count": len(tiles),
        "tiles": tiles,
    }


def _pack_tile_packet(
    header: Dict[str, Any],
    rgb_jpeg: bytes,
    density_u16: np.ndarray,
    auto_mask_bytes: bytes = b"",
) -> bytes:
    """Pack ``[u32 header_len][json header][rgb jpeg][u16 density][packed auto_mask bits]``."""
    density_bytes = np.ascontiguousarray(density_u16, dtype="<u2").tobytes()
    header = dict(header)
    header["rgb_bytes"] = len(rgb_jpeg)
    header["density_bytes"] = len(density_bytes)
    header["auto_mask_bytes"] = len(auto_mask_bytes)
    header_bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(header_bytes)) + header_bytes + rgb_jpeg + density_bytes + auto_mask_bytes


class DustTileService:
    """Serves full-res tiles with an LRU cache and automatic next-tile prefetch."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: "OrderedDict[str, bytes]" = OrderedDict()
        self._inflight: Dict[str, threading.Event] = {}

    def _cache_key(
        self,
        capture_id: str,
        tile_index: int,
        geometry_data: Mapping[str, object],
        edit_payload: Mapping[str, object],
        target_size: int,
        editor: Any = None,
    ) -> str:
        # Exclude dust_strokes / optical_dust_detect because the client renders
        # strokes + fills interactively on top of the clean full-res tile.
        clean = {
            "capture_id": capture_id,
            "tile_index": tile_index,
            "target_size": target_size,
            "source_revision": getattr(editor, "source_revision", None),
            "geometry": {
                "quarter_turns": geometry_data.get("quarter_turns", 0),
                "flip_horizontal": bool(geometry_data.get("flip_horizontal", False)),
                "flip_vertical": bool(geometry_data.get("flip_vertical", False)),
                "rotation": geometry_data.get("rotation", 0.0),
                "crop": geometry_data.get("crop"),
                "autocrop": bool(geometry_data.get("autocrop", True)),
                "crop_modified": bool(geometry_data.get("crop_modified", False)),
                "autocrop_buffer": geometry_data.get("autocrop_buffer", 0),
            },
            "curves": edit_payload.get("curves"),
            "density_curves": edit_payload.get("density_curves"),
            "matrix": edit_payload.get("matrix"),
            "shadow_rolloff": edit_payload.get("shadow_rolloff", False),
            "analysis_rect": edit_payload.get("analysis_rect"),
            "density_bounds": edit_payload.get("density_bounds"),
            "cms": edit_payload.get("cms", True),
            "highlight_recovery": edit_payload.get("highlight_recovery", False),
            "highlight_recovery_knee": edit_payload.get("highlight_recovery_knee", 1.0),
            "enhancement": edit_payload.get("enhancement"),
            "inversion_balance": edit_payload.get("inversion_balance"),
            "ls5000_black": edit_payload.get("ls5000_black"),
            "output": edit_payload.get("output"),
            "optical_dust_model": optical_heal.normalize_optical_dust_model(
                edit_payload.get("optical_dust_model")
            ),
            "dmax_ceiling": (
                round(float(dmax_val), 4)
                if (dmax_val := (editor.optical_dmax_ceiling() if hasattr(editor, "optical_dmax_ceiling") else None)) is not None
                else None
            ),
            "ml_auto_mask": (
                optical_heal.normalize_optical_dust_model(
                    edit_payload.get("optical_dust_model")
                ) == "ml"
                and bool(edit_payload.get("optical_dust_detect", False))
            ),
        }
        return hashlib.sha256(
            json.dumps(clean, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()

    def build_plan(
        self,
        path: Path,
        geometry_data: Mapping[str, object],
        detected_raw: Tuple[float, float, float, float],
        target_size: int = 1000,
    ) -> Dict[str, Any]:
        full_h, full_w = tiff_dimensions(path)
        return plan_tiles(full_h, full_w, geometry_data, detected_raw, target_size=target_size)

    def _compute_tile_packet(
        self,
        path: Path,
        editor: Any,
        settings: EditSettings,
        output_settings: OutputSettings,
        plan: Dict[str, Any],
        tile_index: int,
        geometry_data: Mapping[str, object] = (),
        detected_raw: Tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    ) -> bytes:
        t0 = time.perf_counter()
        tile = plan["tiles"][tile_index]
        q = int(plan["quarter_turns"])
        fh = bool(plan["flip_horizontal"])
        fv = bool(plan["flip_vertical"])
        full_h = int(plan["full_height"])
        full_w = int(plan["full_width"])
        ox0, oy0, ox1, oy1 = tile["oriented_rect"]
        ow = int(plan["oriented_width"])
        oh = int(plan["oriented_height"])
        filter_pad = int(plan.get("filter_pad") or _tile_filter_pad(full_h, full_w))

        # Expand in oriented coordinates by filter_pad so local median/opening/MAD
        # filtering at full coarse_stride has real scan pixels right up to every tile border.
        pox0 = max(0, ox0 - filter_pad)
        poy0 = max(0, oy0 - filter_pad)
        pox1 = min(ow, ox1 + filter_pad)
        poy1 = min(oh, oy1 + filter_pad)
        pad_left = ox0 - pox0
        pad_top = oy0 - poy0
        pad_right = pox1 - ox1
        pad_bottom = poy1 - oy1

        prx0, pry0, prx1, pry1 = oriented_rect_to_raw(
            pox0, poy0, pox1, poy1, full_h, full_w, q, fh, fv
        )
        t_read0 = time.perf_counter()
        if getattr(editor, "_full_source", None) is not None:
            padded_src_u16 = np.ascontiguousarray(editor._full_source[pry0:pry1, prx0:prx1, :3])
        elif (
            getattr(editor, "_raw_transform", None) is not None
            or getattr(editor, "_source_transform", None) is not None
        ):
            padded_src_u16 = np.ascontiguousarray(editor.full_source[pry0:pry1, prx0:prx1, :3])
        else:
            padded_raw_u16, _, _ = read_tiff_tile(path, pry0, pry1, prx0, prx1)
            manifest = getattr(getattr(editor, "bundle", None), "manifest", None)
            padded_src_u16 = (
                np.ascontiguousarray(to_nikon_exposures(padded_raw_u16, manifest)[..., :3])
                if manifest is not None
                else np.ascontiguousarray(padded_raw_u16[..., :3])
            )
        read_ms = (time.perf_counter() - t_read0) * 1000.0

        # Orient the exposure-scaled padded tile so both display RGB and density match
        # the whole-frame Nikon pipeline and viewer's exact orientation.
        padded_oriented = orient_array(padded_src_u16, q, fh, fv)

        # Compute optical density (-log10(mean_rgb)) on the padded oriented tile
        # for client-side edge-snapping (exact match to optical_heal.py).
        mean_norm = padded_oriented.astype(np.float32).mean(axis=2) / 65535.0
        density = -np.log10(np.clip(mean_norm, 1e-4, 1.0))
        density_u16 = np.clip(
            np.round(density * (65535.0 / DENSITY_MAX)), 0.0, 65535.0
        ).astype(np.uint16)

        # Crop to the exact unpadded tile in raw orientation for Nikon inversion
        # (inversion is pixel-wise, so we only invert the visible tile!).
        tile_w = ox1 - ox0
        tile_h = oy1 - oy0
        unpadded_oriented_u16 = np.ascontiguousarray(
            padded_oriented[pad_top : pad_top + tile_h, pad_left : pad_left + tile_w, :3]
        )

        # Render ONLY this tile through the already-prepared frame's Nikon setup
        # (no full-image read, no dust removal here because client does live fill).
        clean_settings = dataclasses.replace(
            settings,
            infrared_dust="off",
            optical_dust_detect=False,
            dust_strokes=(),
        )
        rec_bounds = (
            recovery_raw_bounds(dict(geometry_data), detected_raw, (full_h, full_w))
            if settings.highlight_recovery and geometry_data
            else None
        )
        inv = editor.render_inversion_source(
            unpadded_oriented_u16, clean_settings, recovery_bounds=rec_bounds
        )[0]
        cms_rgb16 = editor.apply_cms_stage(inv, clean_settings)

        # Apply the frame's output tone/color adjustments to this tile only.
        renderer = OutputRenderer()
        prepared = renderer.prepare(output_settings)
        if prepared is not None or not lch_is_identity(output_settings):
            cms_rgb16 = np.ascontiguousarray(cms_rgb16)
            for row in range(0, cms_rgb16.shape[0], 128):
                cms_rgb16[row : row + 128] = renderer.apply(
                    cms_rgb16[row : row + 128], output_settings, prepared=prepared
                )

        rgb8 = np.ascontiguousarray(rgb16_to_rgb8(cms_rgb16), dtype=np.uint8)
        rgb_jpeg = native_codecs.encode_jpeg(rgb8, quality=94)

        auto_mask_bytes = b""
        auto_mask_model = "heuristic"
        if settings.optical_dust_model == "ml" and settings.optical_dust_detect:
            auto_mask_model = "ml"
            full_ml_mask = editor.full_optical_mask(model="ml")
            if full_ml_mask.shape[:2] == (full_h, full_w):
                rx0, ry0, rx1, ry1 = tile["raw_rect"]
                raw_tile_mask = np.asarray(full_ml_mask[ry0:ry1, rx0:rx1], dtype=bool)
                oriented_mask = orient_array(raw_tile_mask, q, fh, fv)
                if oriented_mask.shape[:2] == (tile_h, tile_w):
                    auto_mask_bytes = np.packbits(
                        oriented_mask.astype(np.uint8).ravel(), bitorder="big"
                    ).tobytes()

        total_ms = (time.perf_counter() - t0) * 1000.0
        dmax_ceiling = (
            editor.optical_dmax_ceiling()
            if hasattr(editor, "optical_dmax_ceiling")
            else None
        )

        header = {
            "index": tile_index,
            "row": tile["row"],
            "col": tile["col"],
            "width": tile_w,
            "height": tile_h,
            "pad_left": pad_left,
            "pad_top": pad_top,
            "pad_right": pad_right,
            "pad_bottom": pad_bottom,
            "density_width": int(density_u16.shape[1]),
            "density_height": int(density_u16.shape[0]),
            "density_max": DENSITY_MAX,
            "auto_mask_model": auto_mask_model,
            "full_width": full_w,
            "full_height": full_h,
            "oriented_width": ow,
            "oriented_height": oh,
            "oriented_rect": [ox0, oy0, ox1, oy1],
            "raw_rect": tile["raw_rect"],
            "quarter_turns": q,
            "flip_horizontal": fh,
            "flip_vertical": fv,
            "read_ms": round(read_ms, 1),
            "render_ms": round(total_ms, 1),
        }
        if dmax_ceiling is not None:
            header["dmax_ceiling"] = float(dmax_ceiling)
        return _pack_tile_packet(header, rgb_jpeg, density_u16, auto_mask_bytes=auto_mask_bytes)

    def get_tile(
        self,
        capture_id: str,
        path: Path,
        editor: Any,
        settings: EditSettings,
        output_settings: OutputSettings,
        geometry_data: Mapping[str, object],
        edit_payload: Mapping[str, object],
        detected_raw: Tuple[float, float, float, float],
        tile_index: int,
        target_size: int = 1000,
        prefetch_next: bool = True,
    ) -> bytes:
        plan = self.build_plan(path, geometry_data, detected_raw, target_size=target_size)
        if tile_index < 0 or tile_index >= plan["count"]:
            raise ValueError(f"tile index {tile_index} out of range (0..{plan['count'] - 1})")

        key = self._cache_key(
            capture_id, tile_index, geometry_data, edit_payload, target_size, editor=editor
        )
        packet = self._get_or_compute(
            key,
            lambda: self._compute_tile_packet(
                path, editor, settings, output_settings, plan, tile_index,
                geometry_data=geometry_data, detected_raw=detected_raw,
            ),
        )

        # Prefetch tile_index + 1 in the background so Next is instant!
        next_index = tile_index + 1
        if prefetch_next and next_index < plan["count"]:
            next_key = self._cache_key(
                capture_id, next_index, geometry_data, edit_payload, target_size, editor=editor
            )
            with self._lock:
                need_prefetch = next_key not in self._cache and next_key not in self._inflight
            if need_prefetch:
                thread = threading.Thread(
                    target=self._prefetch_worker,
                    args=(
                        next_key,
                        path,
                        editor,
                        settings,
                        output_settings,
                        plan,
                        next_index,
                        dict(geometry_data),
                        detected_raw,
                    ),
                    daemon=True,
                )
                thread.start()

        return packet

    def _prefetch_worker(
        self,
        key: str,
        path: Path,
        editor: Any,
        settings: EditSettings,
        output_settings: OutputSettings,
        plan: Dict[str, Any],
        tile_index: int,
        geometry_data: Mapping[str, object] = (),
        detected_raw: Tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    ) -> None:
        try:
            self._get_or_compute(
                key,
                lambda: self._compute_tile_packet(
                    path, editor, settings, output_settings, plan, tile_index,
                    geometry_data=geometry_data, detected_raw=detected_raw,
                ),
            )
        except Exception:
            pass

    def _get_or_compute(self, key: str, compute_fn) -> bytes:
        while True:
            with self._lock:
                cached = self._cache.get(key)
                if cached is not None:
                    self._cache.move_to_end(key)
                    return cached
                event = self._inflight.get(key)
                if event is None:
                    event = threading.Event()
                    self._inflight[key] = event
                    break
            event.wait(timeout=30.0)

        try:
            data = compute_fn()
            with self._lock:
                self._cache[key] = data
                self._cache.move_to_end(key)
                while len(self._cache) > TILE_CACHE_MAX:
                    self._cache.popitem(last=False)
            return data
        finally:
            with self._lock:
                ev = self._inflight.pop(key, None)
                if ev is not None:
                    ev.set()
