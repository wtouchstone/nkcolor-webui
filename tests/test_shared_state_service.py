from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
import copy
import time

import pytest

from nkcolor_webui.services import SharedStateService


def _sanitize(value):
    value = copy.deepcopy(dict(value)) if isinstance(value, dict) else {}
    preferences = value.get("preferences", {})
    preferences = preferences if isinstance(preferences, dict) else {}
    value["preferences"] = {
        **preferences,
        "memoryLimitMb": int(preferences.get("memoryLimitMb", 1024)),
    }
    return value


def _merge(current, base, submitted):
    if submitted == base:
        return copy.deepcopy(current)
    if isinstance(current, dict) and isinstance(base, dict) and isinstance(submitted, dict):
        result = copy.deepcopy(current)
        for key in base.keys() - submitted.keys():
            if key in current and current[key] == base[key]:
                result.pop(key, None)
        for key, value in submitted.items():
            if key not in base:
                result[key] = copy.deepcopy(value)
            else:
                result[key] = _merge(current.get(key), base[key], value)
        return result
    return copy.deepcopy(submitted)


def _service(initial=None, **options):
    return SharedStateService(initial or {}, _sanitize, _merge, **options)


def test_initial_revision_is_restart_safe_and_identity_is_unique():
    before = int(time.time() * 1000)
    first = _service()
    second = _service()
    after = int(time.time() * 1000)

    assert before <= first.snapshot().revision <= after
    assert before <= second.snapshot().revision <= after
    assert first.server_id
    assert first.server_id != second.server_id


def test_snapshot_and_change_records_are_immutable_isolated_copies():
    initial = {"scanner": {"scanFolder": "/roll"}, "items": [{"value": 1}]}
    service = _service(initial, server_id="server", initial_revision=10)
    initial["scanner"]["scanFolder"] = "/changed"
    snapshot = service.snapshot()

    assert snapshot.state["scanner"]["scanFolder"] == "/roll"
    assert service.scanner_folder() == "/roll"
    with pytest.raises(TypeError):
        snapshot.state["scanner"]["scanFolder"] = "/mutated"
    with pytest.raises(AttributeError):
        snapshot.state["items"].append({"value": 2})
    with pytest.raises(FrozenInstanceError):
        snapshot.revision = 11

    mapped = snapshot.to_mapping()
    mapped["state"]["scanner"]["scanFolder"] = "/copy"
    assert service.scanner_folder() == "/roll"

    change = service.update({"author": "client", "state": {"new": [1, 2]}})
    with pytest.raises(TypeError):
        change.state["new"] = ()
    with pytest.raises(AttributeError):
        change.state["new"].append(3)


def test_stale_server_id_and_invalid_or_oversized_updates_are_rejected():
    service = _service(server_id="current", initial_revision=10)

    with pytest.raises(ValueError, match="server restarted"):
        service.update({"server_id": "old", "state": {}})
    with pytest.raises(TypeError, match="update must be an object"):
        service.update([])
    with pytest.raises(ValueError, match="shared state must be an object"):
        service.update({"state": []})
    with pytest.raises(ValueError, match="shared base state must be an object"):
        service.update({"base_state": [], "state": {}})
    with pytest.raises(ValueError, match="shared state is too large"):
        service.update({"state": {"large": "x" * 1_000_001}})


def test_no_op_update_keeps_revision_and_author():
    service = _service(
        _sanitize({"edit": {"brightness": 0.25}}),
        server_id="server",
        initial_revision=40,
        author="first",
    )
    current = service.snapshot().to_mapping()["state"]

    result = service.update(
        {
            "server_id": "server",
            "author": "duplicate",
            "base_state": current,
            "state": current,
        }
    )

    assert result.changed is False
    assert result.revision == 40
    assert result.author == "first"
    assert result.changed_crop_ids == ()


def test_sequential_stale_clients_merge_changes_to_different_controls():
    original = {"edit": {"brightness": 0}, "scanner": {"dpi": "4000"}}
    service = _service(original, initial_revision=100)

    first = service.update(
        {
            "author": "editor",
            "base_state": original,
            "state": {"edit": {"brightness": 20}, "scanner": {"dpi": "4000"}},
        }
    )
    second = service.update(
        {
            "author": "scanner",
            "base_state": original,
            "state": {"edit": {"brightness": 0}, "scanner": {"dpi": "2000"}},
        }
    )

    assert first.revision == 101
    assert second.revision == 102
    assert second.state["edit"] == {"brightness": 20}
    assert second.state["scanner"]["dpi"] == "2000"


def test_concurrent_clients_publish_complete_updates_without_loss():
    service = _service({}, initial_revision=0)

    def update(index):
        key = f"client-{index}"
        return service.update(
            {"author": key, "base_state": {}, "state": {key: index}}
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(update, range(32)))

    snapshot = service.snapshot()
    assert snapshot.revision == 32
    assert {key: snapshot.state[key] for key in snapshot.state if key.startswith("client-")} == {
        f"client-{index}": index for index in range(32)
    }
    assert sorted(result.revision for result in results) == list(range(1, 33))


def test_update_reports_exact_crop_changes_without_a_memory_change_signal():
    initial = {
        "frame_edits": {
            "capture:first": {"geometry": {"crop": [0, 0, 1, 1]}},
            "capture:second": {"geometry": {"crop": [0, 0, 1, 1]}},
        },
        "preferences": {"memoryLimitMb": 512},
    }
    service = _service(initial, initial_revision=5)
    submitted = copy.deepcopy(initial)
    submitted["frame_edits"]["capture:first"]["geometry"]["crop"] = [0.1, 0, 1, 1]
    submitted["frame_edits"]["capture:second"]["output"] = {"brightness": 0.2}
    submitted["frame_edits"]["capture:third"] = {
        "geometry": {"crop": [0, 0, 0.9, 1]}
    }
    submitted["preferences"]["memoryLimitMb"] = 2048

    result = service.update(
        {"author": "editor", "base_state": initial, "state": submitted}
    )

    assert result.changed is True
    assert result.changed_crop_ids == ("first", "third")
    assert not hasattr(result, "memory_limit_mb")
    assert result.revision == 6


def test_media_removal_clears_scan_frames_as_part_of_the_update():
    initial = {
        "scan_frames": [{"frame": 1}, {"frame": 2}],
        "scanner": {"scanFolder": "/roll"},
    }
    service = _service(initial, initial_revision=8, author="server")

    result = service.update(
        {
            "author": "browser",
            "base_state": initial,
            "state": initial,
        },
        media_loaded=False,
    )

    assert result.changed is True
    assert result.state["scan_frames"] == ()
    assert result.revision == 9
    assert result.author == "browser"
    assert service.scanner_folder() == "/roll"


def test_replace_sanitizes_state_and_advances_revision():
    service = _service({}, initial_revision=2)
    source = {"preferences": {"memoryLimitMb": 256}, "value": [1]}

    result = service.replace(source)
    source["value"].append(2)

    assert result.revision == 3
    assert result.author == "server"
    assert result.state["value"] == (1,)


def test_unsynced_client_with_negative_base_revision_cannot_overwrite_populated_state():
    """2026-12-15 Windows bug: a stale tab stuck at base_revision=-1 with
    base_state={} after a server restart overwrote scanFolder and namePrefix."""
    initial = {
        "scanner": {
            "scanFolder": "/new-roll",
            "namePrefix": "new-roll (",
        }
    }
    service = _service(initial, initial_revision=12, author="server")

    with pytest.raises(ValueError, match="has not synced"):
        service.update(
            {
                "server_id": service.server_id,
                "author": "stale-tab",
                "base_revision": -1,
                "base_state": {},
                "state": {
                    "scanner": {
                        "scanFolder": "/old-roll",
                        "namePrefix": "old-roll (",
                    }
                },
            }
        )

    assert service.snapshot().state["scanner"]["scanFolder"] == "/new-roll"
    assert service.snapshot().state["scanner"]["namePrefix"] == "new-roll ("


def test_update_never_changes_scan_folder_only_explicit_command_does():
    service = SharedStateService(
        initial_state={
            "scanner": {
                "scanFolder": "/active-roll",
                "namePrefix": "active (",
            }
        },
        initial_revision=10,
        sanitize=_sanitize,
        merge=_merge,
    )

    # Even a synced client pushing a new scanFolder through /api/ui-state
    # cannot change scanner.scanFolder.
    service.update(
        {
            "server_id": service.server_id,
            "author": "other-tab",
            "base_revision": 10,
            "base_state": {
                "scanner": {"scanFolder": "/active-roll", "namePrefix": "active ("}
            },
            "state": {
                "scanner": {"scanFolder": "/wrong-roll", "namePrefix": "renamed ("}
            },
        }
    )
    assert service.scanner_folder() == "/active-roll"
    assert service.snapshot().state["scanner"]["namePrefix"] == "renamed ("

    # Only the explicit UI command changes scanner.scanFolder.
    snapshot = service.set_scanner_folder("/explicit-roll")
    assert snapshot.state["scanner"]["scanFolder"] == "/explicit-roll"
    assert service.scanner_folder() == "/explicit-roll"
