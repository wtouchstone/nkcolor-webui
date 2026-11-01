> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Locked Web UI routes

Read the workspace `RULES.md` before each task.

This directory is locked. Change it only when the user explicitly asks to
change the Web UI routes or transport. Keep routes free of image, project,
scanner, export, and persistence behavior. Preserve the public interfaces in
`COMPONENTS.toml`.

After an authorized change, run every `webui_http_transport` and
`webui_routes` test. Run the complete suites, build the macOS package, and run
its smoke test.
