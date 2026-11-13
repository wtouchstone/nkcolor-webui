"""The status polls cost less and answer the same (2026-11-12).

User, 2026-11-12: "fix all of them", about the Windows server profile
(`diagnostics/perf-profile/FINDINGS.md`): each open page asked for the whole
shared state and listed the USB scanners about once a second.
"""

from __future__ import annotations

import math
import random
from types import MappingProxyType
from typing import Mapping

import pytest

from nkcolor_webui import app
from nkcolor_webui.models._values import freeze_json, thaw_json
from nkcolor_webui.services import scan_service as scan_module

from test_scan_service import _Direct, _service


def _reference_freeze(value, name="value"):
    """``freeze_json`` as it was before 2026-11-12."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{name} must contain finite numbers")
        return value
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError(f"{name} keys must be strings")
        return MappingProxyType({key: _reference_freeze(item, f"{name}.{key}") for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_reference_freeze(item, name) for item in value)
    raise TypeError(f"{name} must contain JSON values")


def _reference_thaw(value):
    if isinstance(value, Mapping):
        return {key: _reference_thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_reference_thaw(item) for item in value]
    return value


def _value(rng, depth=0):
    choice = rng.randrange(8 if depth < 4 else 5)
    if choice == 0:
        return None
    if choice == 1:
        return rng.choice([True, False])
    if choice == 2:
        return rng.randrange(-1000, 1000)
    if choice == 3:
        return rng.uniform(-5, 5)
    if choice == 4:
        return rng.choice(["", "a", "frame"])
    if choice == 5:
        return [_value(rng, depth + 1) for _ in range(rng.randrange(4))]
    if choice == 6:
        return tuple(_value(rng, depth + 1) for _ in range(rng.randrange(3)))
    return {f"k{index}": _value(rng, depth + 1) for index in range(rng.randrange(4))}


def test_freeze_and_thaw_match_the_old_functions():
    rng = random.Random(20261112)
    for _ in range(300):
        value = _value(rng)
        frozen = freeze_json(value, "state")
        assert frozen == _reference_freeze(value, "state")
        assert type(frozen) is type(_reference_freeze(value, "state"))
        assert thaw_json(frozen) == _reference_thaw(frozen)


@pytest.mark.parametrize("value", [
    {"a": {"b": [1, float("nan")]}},
    {"a": {1: 2}},
    {"a": [{"b": object()}]},
    {"a": {"b": {"c": set()}}},
])
def test_freeze_errors_name_the_same_value(value):
    with pytest.raises((TypeError, ValueError)) as expected:
        _reference_freeze(value, "state")
    with pytest.raises(type(expected.value)) as actual:
        freeze_json(value, "state")
    assert str(actual.value) == str(expected.value)


def test_scanner_list_is_reused_between_polls(monkeypatch):
    direct = _Direct()
    calls = []
    original = direct.devices

    def devices():
        calls.append(1)
        return original()

    direct.devices = devices
    service = _service(direct=direct)
    clock = [100.0]
    monkeypatch.setattr(scan_module.time, "monotonic", lambda: clock[0])

    first = service.status("usb:1")
    service.status("usb:1")
    assert first["devices"] == [{"name": "direct", "location": "usb:1"}]
    assert len(calls) == 1
    clock[0] += scan_module.DEVICE_LIST_SECONDS + 0.1
    service.status("usb:1")
    assert len(calls) == 2


def test_ui_state_answers_no_state_for_a_known_revision(tmp_path):
    state = app.State(None, str(tmp_path / "missing-nkscan"), tmp_path / "data", open_library_project=False)
    try:
        state.update_shared_ui_state({
            "author": "test",
            "state": {"schema": app.SHARED_STATE_SCHEMA, "edit": {"brightness": 3}},
        })
        full = state.shared_ui_envelope().to_mapping()
        assert full["state"]["edit"]["brightness"] == 3
        revision = full["revision"]

        same = state.shared_ui_envelope(state.server_id, revision).to_mapping()
        assert same["state"] == {}
        assert {key: value for key, value in same.items() if key != "state"} == {
            key: value for key, value in full.items() if key != "state"
        }
        assert state.shared_ui_envelope("another-server", revision).to_mapping()["state"] == full["state"]
        assert state.shared_ui_envelope(state.server_id, revision - 1).to_mapping()["state"] == full["state"]
        assert state.shared_ui_state() == full
    finally:
        state.close()


def test_snapshot_reuses_one_frozen_copy_until_the_state_changes(tmp_path):
    state = app.State(None, str(tmp_path / "missing-nkscan"), tmp_path / "data", open_library_project=False)
    try:
        service = state.shared_state_service
        first = service.snapshot()
        assert service.snapshot().state is first.state
        state.update_shared_ui_state({
            "author": "test",
            "state": {"schema": app.SHARED_STATE_SCHEMA, "edit": {"brightness": 4}},
        })
        changed = service.snapshot()
        assert changed.state is not first.state
        assert changed.state["edit"]["brightness"] == 4
    finally:
        state.close()
