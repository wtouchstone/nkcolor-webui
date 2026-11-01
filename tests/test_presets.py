from nkcolor_webui.presets import PresetStore, ScanPresetStore


def test_saved_preset_is_listed_by_stock_and_development(tmp_path):
    store = PresetStore(tmp_path)
    saved = store.save(
        {
            "stock": "Portra 400",
            "development": "ECN-2",
            "curves": {},
            "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        }
    )
    assert saved["id"] == "portra-400-ecn-2"
    assert [item["id"] for item in store.list()] == ["neutral", "portra-400-ecn-2"]


def test_scan_settings_preset_keeps_scan_controls_but_not_machine_choices(tmp_path):
    store = ScanPresetStore(tmp_path)
    saved = store.save({
        "name": "Vision3 ECN-2",
        "settings": {
            "film": "negative",
            "dpi": "4000",
            "irDustRemoval": "during_scan",
            "dustQuality": "fine",
            "openiceKind": "9",
            "focusMode": "default",
            "device": "usb:1",
            "scanFolder": "/private/scans",
            "ejectAfterScan": True,
        },
    })

    assert saved["id"] == "vision3-ecn-2"
    assert saved["settings"]["irDustRemoval"] == "during_scan"
    assert saved["settings"]["dustQuality"] == "fine"
    assert "openiceKind" not in saved["settings"]
    assert saved["settings"]["focusMode"] == "default"
    assert "device" not in saved["settings"]
    assert "scanFolder" not in saved["settings"]
    assert "ejectAfterScan" not in saved["settings"]
    assert store.list()[0]["name"] == "Vision3 ECN-2"
