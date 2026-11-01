import json
from concurrent.futures import ThreadPoolExecutor

from nkcolor_webui.state_store import AtomicJsonStore


def test_atomic_json_store_handles_concurrent_writers(tmp_path):
    store = AtomicJsonStore("test")
    path = tmp_path / "state.json"

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda value: store.write(path, {"value": value}), range(32)))

    assert json.loads(path.read_text())["value"] in range(32)
    assert not list(tmp_path.glob("*.tmp"))


def test_atomic_json_store_reads_missing_and_saved_files(tmp_path):
    store = AtomicJsonStore("test")
    path = tmp_path / "state.json"

    assert store.read(path) is None
    store.write(path, {"ready": True})
    assert store.read(path) == {"ready": True}
