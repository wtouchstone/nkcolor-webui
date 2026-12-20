"""Dust strokes are stored in uncropped raw scan coordinates.

Changing the crop must not move a stroke. The tile grid follows the crop,
but each tile maps its pixels to the same raw point whatever the crop is.
"""

from __future__ import annotations

import pytest

from nkcolor_webui.services.dust_tile_service import plan_tiles

from test_dust_mode_parity import NODE, _run_node_json

FULL_H, FULL_W = 900, 1200
CROPS = (
    None,
    [0.1, 0.08, 0.92, 0.9],
    [0.3, 0.2, 0.6, 0.5],
    [0.0, 0.0, 0.5, 1.0],
)
POINTS = [[0.12, 0.2], [0.5, 0.5], [0.77, 0.9], [0.3, 0.05]]


def _metas(q: int, fh: bool, fv: bool, crop) -> list[dict]:
    geometry = {
        "quarter_turns": q,
        "flip_horizontal": fh,
        "flip_vertical": fv,
        "autocrop": False,
    }
    if crop is not None:
        geometry["crop"] = crop
    plan = plan_tiles(FULL_H, FULL_W, geometry, (0.0, 0.0, 1.0, 1.0), 1000)
    shared = {key: value for key, value in plan.items() if key != "tiles"}
    return [{**shared, **tile} for tile in plan["tiles"]]


@pytest.mark.skipif(NODE is None, reason="Node.js is required")
@pytest.mark.parametrize(
    "q,fh,fv",
    [(0, False, False), (1, False, False), (2, True, False), (3, False, True), (3, True, True)],
)
def test_crop_does_not_move_dust_stroke_coordinates(q, fh, fv):
    per_crop = [_metas(q, fh, fv, crop) for crop in CROPS]
    script = """
      const engine = sandbox.DustTileEngine;
      const out = [];
      for (const metas of input.per_crop) {
        const rows = [];
        for (const meta of metas) {
          for (const [rx, ry] of input.points) {
            const [tx, ty] = engine.rawNormToTilePixel(rx, ry, meta);
            const back = engine.tilePixelToRawNorm(tx, ty, meta);
            rows.push({
              oriented: [meta.oriented_rect[0] + tx, meta.oriented_rect[1] + ty],
              back,
              raw: [rx, ry],
              size: [meta.full_width, meta.full_height],
            });
          }
        }
        out.push(rows);
      }
      process.stdout.write(JSON.stringify({out}));
    """
    result = _run_node_json(script, {"per_crop": per_crop, "points": POINTS})["out"]

    reference = result[0][: len(POINTS)]
    for rows in result:
        # The scan size the brush size is a fraction of never depends on the crop.
        assert all(row["size"] == [FULL_W, FULL_H] for row in rows)
        for index, row in enumerate(rows):
            expected = reference[index % len(POINTS)]
            # The same raw point lands on the same oriented-canvas pixel.
            assert row["oriented"] == pytest.approx(expected["oriented"], abs=1e-6)
            # Painting there stores the same raw point back.
            assert row["back"] == pytest.approx(row["raw"], abs=1e-6)
