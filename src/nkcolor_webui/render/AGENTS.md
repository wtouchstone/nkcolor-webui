> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Locked render cache

Read the workspace `RULES.md` before each task.

This directory is locked. Change it only when the user explicitly asks to
change render caching or dependency keys. Preserve the public interfaces in
`COMPONENTS.toml`.

After an authorized change, run every `webui_render_cache` test. Compare exact
image outputs. Build and smoke-test the macOS package.
