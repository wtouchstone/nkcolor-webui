import logging

from nkcolor_webui import scanner


def test_device_list_is_logged_only_when_it_changes(caplog, monkeypatch):
    monkeypatch.setattr(scanner, "running_nkscan_processes", lambda: ["pid=42"])
    watch = scanner.DeviceListWatch("live binding")
    one = [{"name": "LS-50", "location": "usb:1"}]
    with caplog.at_level(logging.INFO, logger="nkcolor.scanner"):
        watch.observe(one)
        watch.observe(one)
        watch.observe([])
        watch.observe([])
    messages = [record.getMessage() for record in caplog.records]
    assert messages == [
        "scanner lifecycle: live binding scanner list at start: usb:1",
        "scanner lifecycle: live binding scanner list changed: no scanner",
        "scanner lifecycle: live binding found no scanner; nkscan processes running: pid=42",
    ]
