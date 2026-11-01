> **Unlocked (user direction, 2026-10-10: "remove the lock from the ui").**
> The Web UI components in this folder are open in `COMPONENTS.toml`.
> The lock text below is history. Keep its tests passing.

# Service component locks

Read the workspace `RULES.md` before each task.

## Locked scan publication transaction

`ScanJob._finish_frame` in `scan_service.py` is locked. Change it only when the
user explicitly asks to change scan publication.

Before an authorized change, run the focused `scan_publication` tests from
`COMPONENTS.toml`. After the change, update the exact source hash in
`test_scan_service.py`, run all scanner tests, run both complete Python suites,
build the macOS package, and run the packaged smoke test.

The LS-50/LS-5000 positioning component remains separately locked. Do not
change `nkscan` positioning while changing this service.

## Locked service components

`editor_service.py`, `thumbnail_service.py`, `shared_state_service.py`, and
`export_service.py` are locked. Change one only when the user explicitly asks
to change that service. Preserve its public interface from `COMPONENTS.toml`.
Run every listed focused and consumer test after an authorized change.

`project_service.py` and the parts of `scan_service.py` outside the locked scan
publication transaction remain stable while `State` compatibility properties
still use them. Remove those properties in a later application-facade change.
