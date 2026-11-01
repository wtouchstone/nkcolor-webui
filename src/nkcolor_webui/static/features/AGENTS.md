> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Locked browser features

Read the workspace `RULES.md` before each task.

This directory is locked. Change it only when the user explicitly asks to
change the affected browser feature. Use only the public feature interfaces
listed in `COMPONENTS.toml`. Do not read another feature's private state.

After an authorized change, run that feature's listed tests, all browser
workflow tests, both complete suites, the component checker, the macOS build,
and the packaged smoke test.
