# Nikon Basic Color controls

The Web UI uses Nikon Scan's curve math for Brightness, Contrast, Red, Green,
and Blue.

The Nikon Scan module reads these five values at
`NikonScan4.ds:0x10020CDF–0x10020D79`. It reads channel 0 as Brightness. It then
reads the group value at offset `+0x18` as Contrast. It reads channels 1, 2,
and 3 as Red, Green, and Blue. The direct setters are at `0x1001F370` and
`0x1001F3A0`.

`CNkLutChannel::MakeLut` at `0x10112350` applies them. A brightness value `g`
uses the exponent `2^(-g)`. This applies to the overall Brightness control and
to each RGB balance control. Contrast uses this rule:

```
adjusted = (value - 0.5) * contrast_factor + 0.5
highlight_limit = 0.1 * value + 0.9
result = min(adjusted, highlight_limit)
```

The Web UI maps its Contrast range from -100 through +100 to Nikon's direct
factor range from 0 through 2. The default factor is 1.

The Temperature control is an nkcolor control. Nikon Scan does not provide
this control. It links the red and blue Nikon brightness values in opposite
directions.

The three color-grading wheels are also nkcolor controls. They operate after
the Nikon reconstruction. They preserve brightness while they add color to
the selected tone range.
