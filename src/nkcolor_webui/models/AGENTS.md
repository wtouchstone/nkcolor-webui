> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Locked Web UI models

Read the workspace `RULES.md` before each task.

This directory is locked. Change it only when the user explicitly asks to
change the Web UI API models. Preserve every public model and route contract
listed in `COMPONENTS.toml`.

After an authorized change, run every `webui_api_models` test from the
registry. Run the complete suites, build the macOS package, and run its smoke
test.
