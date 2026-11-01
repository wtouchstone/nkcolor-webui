> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Locked browser styles

Read the workspace `RULES.md` before each task.

This directory is locked. Change it only when the user explicitly asks to
change browser styles. `styles/index.css` is the public entry point.

After an authorized change, run `test_css_boundaries.py`,
`test_phase9_dom_snapshots.py`, and `test_browser_behavior.py`. Compare all
computed-style and layout hashes. Build and smoke-test the macOS package.
