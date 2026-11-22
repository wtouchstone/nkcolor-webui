"""Saved scan settings keep every Scan tab control (user report, 2026-11-21:
"some settings are not saved by saved scan settings. make sure they are").
The preset store kept a fixed list that lacked overscan and full width."""

import re
from pathlib import Path

from nkcolor_webui.models.operations import SCAN_PRESET_SETTING_KEYS
from nkcolor_webui.presets import SCAN_SETTING_KEYS, ScanPresetStore

SCAN_JS = Path(__file__).resolve().parents[1] / "src/nkcolor_webui/static/features/scan.js"


def _js_list(name):
    text = SCAN_JS.read_text()
    body = re.search(rf"const {name} = Object\.freeze\(\[(.*?)\]\)", text, re.S).group(1)
    return re.findall(r"'([A-Za-z]+)'", body)


def test_scan_presets_keep_every_scan_control():
    controls = _js_list("SHARED_CONTROL_IDS")
    excluded = set(_js_list("SCAN_PRESET_EXCLUDED"))
    expected = [name for name in controls if name not in excluded]
    assert sorted(SCAN_SETTING_KEYS) == sorted(expected)
    assert SCAN_PRESET_SETTING_KEYS == SCAN_SETTING_KEYS


def test_a_saved_preset_keeps_overscan_and_full_width(tmp_path):
    store = ScanPresetStore(tmp_path)
    saved = store.save({"name": "Strip", "settings": {"overscan": "on", "fullWidth": True, "dpi": "4000"}})
    assert saved["settings"] == {"overscan": "on", "fullWidth": True, "dpi": "4000"}
    assert store.list()[0]["settings"]["fullWidth"] is True
