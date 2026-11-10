"""Output edits: the stage after the inversion and Nikon CMS.

The quick tone sliders (whites, highlights, mids, shadows, and blacks), tone
curves (master, red, green, blue, with Nikon's Curves gamma), brightness,
contrast, RGB balance, temperature, luminance, saturation, vibrance, hue, the
LCH curves, and color grading. The stage takes the post-CMS 16-bit RGB image
and the ``output`` object of a saved edit. It does not import nkcolor. Only
``native.py`` reaches for the optional native kernels.
"""

from .balance import temperature_balance
from .curves import (
    GAMMA_MAX,
    GAMMA_MIN,
    apply_curve_gamma,
    gamma_for_midpoint,
    hue_curve_shift,
    hue_curve_table,
    midpoint_input,
)
from .grading import apply_tables_python, build_grading_offsets, smoothstep
from .lch import apply_hue_curve, apply_lch_edits, lch_is_identity
from .renderer import (
    OutputRenderer,
    PreparedOutput,
    apply_output_edits,
    default_output_renderer,
    rgb16_to_rgb8,
)
from .settings import TONE_CHANNELS, OutputSettings, coerce_output_settings
from .tones import build_tone_tables


__all__ = (
    "GAMMA_MAX",
    "GAMMA_MIN",
    "OutputRenderer",
    "OutputSettings",
    "PreparedOutput",
    "TONE_CHANNELS",
    "apply_curve_gamma",
    "apply_hue_curve",
    "apply_lch_edits",
    "apply_output_edits",
    "apply_tables_python",
    "build_grading_offsets",
    "build_tone_tables",
    "coerce_output_settings",
    "default_output_renderer",
    "gamma_for_midpoint",
    "hue_curve_shift",
    "hue_curve_table",
    "lch_is_identity",
    "midpoint_input",
    "rgb16_to_rgb8",
    "smoothstep",
    "temperature_balance",
)
