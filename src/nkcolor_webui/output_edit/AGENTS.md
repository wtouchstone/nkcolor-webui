> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Locked output-edit stage

Read the workspace `RULES.md` before each task.

This directory holds the output edits: tone curves with Nikon's Curves gamma,
brightness, contrast, RGB balance, temperature, luminance, saturation,
vibrance, hue, the LCH curves, and grading. The stage runs after the
inversion and Nikon CMS. It must not live in or depend on nkcolor (user
direction, 2026-10-09). Only `native.py` reaches for the optional native
kernels. Every kernel has a Python reference in this package.

This directory is locked. Change it only when the user explicitly asks to
change the output edits. Preserve the public interface in `COMPONENTS.toml`.

After an authorized change, run every `webui_output_edit` test from the
registry. Compare all saved output hashes. Keep the browser twin in
`static/features/edit-pixels.js` in step and run `test_curve_midpoint.py`.
