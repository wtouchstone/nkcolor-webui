> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Locked browser foundations and shared components

Read the workspace `RULES.md` before each task.

The browser foundation and shared component files in `COMPONENTS.toml` are
locked. Change one only when the user explicitly asks to change that
component. Preserve its public interface and run every listed test.

The LS-50 and LS-5000 positioning adapter in `app.js` is also locked. The
protected functions are `frameQuarterTurns`, `frameAdjustmentLimits`,
`clampFrameAdjustment`, `adjustedFrameRect`, `drawFramingThumbnail`,
`previewFrame`, `scannerFrameRequest`, `scannerFrameTableItem`,
`createDiscoveredFrames`, `updatePreviewJob`, and `resolveScanJobFrame`.
`test_locked_browser_positioning.py` stores their exact source hash. Do not
change them unless the user explicitly reopens LS-50 or LS-5000 positioning.

Other `app.js` assembly code remains open. Feature and style directories have
their own instructions.
