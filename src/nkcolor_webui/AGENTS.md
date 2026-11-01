> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Locked Web UI persistence component

Read the workspace `RULES.md` before each task.

`state_store.py` and the `nkcolor-image-edits-v1` saved format are locked.
Change them only when the user explicitly asks to change the saved edit
component. Run `test_state_store.py`, `test_shared_state.py`,
`test_project.py`, and `test_phase0_contracts.py` after an authorized change.

The scan publication transaction moved to `services/scan_service.py`. Its
local `AGENTS.md` locks `ScanJob._finish_frame`.

Other files in this directory are not locked by this instruction.

`work_queue.py`, `scanner.py`, `dust.py`, and `runtime_logging.py` are locked.
Change one only when the user explicitly asks to change its named component.
Preserve the public interfaces in `COMPONENTS.toml`. Run every listed focused
and consumer test after an authorized change.
