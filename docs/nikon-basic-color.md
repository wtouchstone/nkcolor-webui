# Nikon Curves and Basic Color controls

The Web UI uses Nikon Scan's curve math for Brightness, Contrast, Red, Green,
Blue, and the Curves gamma. All addresses are in `NikonScan4.ds` (base
`0x10000000`). Nothing here was run live in Nikon Scan.

## MakeLut

`CNkLutChannel::MakeLut` at `0x10112350` builds every Nikon tone table (the
same function is at `Nikon Scan.exe:0x0044d060`). Order per input `x`:

1. Input levels: `x = (x - inBlack) / (inWhite - inBlack)` (`0x10112a8b`).
2. The spline through the stored points (`0x10112a9d`–`0x10112cc3`): a cubic
   Hermite spline with an explicit tangent per point. The Hermite family at
   `0x10112c49` is also the family of the unused asset
   `nkcolor/src/nkcolor/assets/emulation/nikon-ls50-negative-cmsoff-hermite.json`.
3. The Curves gamma term (`0x10112cc5`).
4. The brightness power `v = v^(2^(-g))` (`0x10112d37`).
5. Clamp to 0 to 1 (`0x10112d5f`), then the output range (`0x10112da3`).
6. The group's master channel, the same way.
7. Contrast: `(v - 0.5) * c + 0.5`, capped at `0.1 * v + 0.9`.

Each table acts on one channel alone.

## Brightness, Contrast and RGB balance

Nikon reads these five values at `0x10020CDF–0x10020D79`: channel 0 as
Brightness, the group value at `+0x18` as Contrast, channels 1, 2 and 3 as
Red, Green and Blue. The direct setters are at `0x1001F370` and `0x1001F3A0`.

A brightness value `g` uses the exponent `2^(-g)`, for the overall Brightness
and for each RGB balance control. Contrast:

```
adjusted = (value - 0.5) * contrast_factor + 0.5
highlight_limit = 0.1 * value + 0.9
result = min(adjusted, highlight_limit)
```

The Web UI maps its Contrast range from -100 through +100 to Nikon's factor
range from 0 through 2. The default factor is 1. Code:
`nkcolor_webui/output_edit/tones.py`.

## Curves gamma and the three triangles

Code: `nkcolor_webui/output_edit/curves.py` (`apply_curve_gamma`,
`midpoint_input`, `gamma_for_midpoint`), `output_edit/settings.py`
(`curve_gamma`), `static/features/edit-color.js`,
`static/features/edit-pixels.js`.

- The gamma adds `n^(1/g) - n`, with `n = (x - P0.x) / (Plast.x - P0.x)`,
  after the spline. The value is clamped to 0 to 1, and then the output range
  applies. So the gamma acts between the output black and white points.
- The grey triangle sits at `P0.x + (Plast.x - P0.x) * 0.5^g` (`0x1010cd40`).
  A moved black or white point keeps the gamma.
- A grey drag to fraction `m` sets `g = ln m / ln 0.5` (`0x10110bd0`),
  clamped to the Curves limits 0.45 and 3.0 (`0x100da104`–`0x100da11e`).
- A black drag sets `inBlack = min(x, inWhite - 2/w)`. A white drag sets
  `inWhite = max(x, inBlack + 2/w)` (`0x10111a54`, `0x10111ef2`; `w` is the
  graph width in pixels).
- A point is drawn at `y + n^(1/g) - n` for its own `x`. The end points take
  no gamma term. An interior point drag stores the pointer `y` minus that
  term, so the curve passes through the dragged point
  (`0x10111e29`–`0x10111e62`).

Not copied: Nikon's choice of triangle on a press, the grey drag limit, and
curve points stored relative to the input levels. In the Web UI the black and
white points are the first and last curve points.

## Hue editor

Nikon's LCH Hue tab is in `../../docs/research/32-nikon-hue-editor.md`.

## nkcolor controls without a Nikon source

- Temperature links the red and blue Nikon brightness values in opposite
  directions.
- The three colour-grading wheels run after the Nikon reconstruction. They
  keep brightness while they add colour to the selected tone range.
