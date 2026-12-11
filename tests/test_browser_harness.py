import subprocess
from pathlib import Path

from browser_harness import CHROME, _chrome_command, _select_chrome, shutdown_browser


class _Page:
    def __init__(self, events, close_error=None):
        self.events = events
        self.close_error = close_error

    def call(self, method):
        self.events.append(("call", method))
        if self.close_error is not None:
            raise self.close_error

    def close(self):
        self.events.append(("page", "close"))


class _Process:
    args = ["Chromium"]

    def __init__(self, events, waits=None, running=True):
        self.events = events
        self.waits = list(waits or [0])
        self.running = running

    def poll(self):
        return None if self.running else 0

    def wait(self, timeout):
        self.events.append(("process", "wait"))
        outcome = self.waits.pop(0)
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(self.args, timeout)
        self.running = False
        return outcome

    def terminate(self):
        self.events.append(("process", "terminate"))

    def kill(self):
        self.events.append(("process", "kill"))


class _Profile:
    def __init__(self, events):
        self.events = events

    def cleanup(self):
        self.events.append(("profile", "cleanup"))


def test_shutdown_requests_browser_close_and_waits_before_profile_cleanup():
    events = []
    shutdown_browser(_Page(events), _Process(events), _Profile(events))

    assert events == [
        ("call", "Browser.close"),
        ("page", "close"),
        ("process", "wait"),
        ("profile", "cleanup"),
    ]


def test_shutdown_uses_process_signals_only_after_graceful_close_times_out():
    events = []
    process = _Process(events, waits=["timeout", "timeout", 0])
    shutdown_browser(_Page(events, RuntimeError("socket closed")), process, _Profile(events))

    assert events == [
        ("call", "Browser.close"),
        ("page", "close"),
        ("process", "wait"),
        ("process", "terminate"),
        ("process", "wait"),
        ("process", "kill"),
        ("process", "wait"),
        ("profile", "cleanup"),
    ]


def test_chromium_command_disables_crash_reporting():
    command = _chrome_command(9222, "/tmp/profile")

    assert "--disable-crash-reporter" in command
    assert "--disable-crashpad" in command


def test_browser_selection_prefers_isolated_test_chromium(tmp_path):
    system_chrome = tmp_path / "Google Chrome"
    system_chrome.touch()
    old_playwright_chrome = Path("/cache/chromium-112/Chromium")

    assert _select_chrome(system_chrome, [old_playwright_chrome]) == old_playwright_chrome


def test_browser_selection_uses_playwright_fallback_when_system_chrome_is_absent(tmp_path):
    system_chrome = tmp_path / "missing Google Chrome"
    playwright_chrome = Path("/cache/chromium-112/Chromium")

    assert _select_chrome(system_chrome, [playwright_chrome]) == playwright_chrome


def test_this_mac_uses_cached_test_chromium_when_available():
    installed = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    cached = list(
        (Path.home() / "Library" / "Caches" / "ms-playwright").glob(
            "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium"
        )
    )
    if cached:
        assert CHROME in cached
    elif installed.is_file():
        assert CHROME == installed


def test_cached_chromium_command_uses_legacy_headless_mode(monkeypatch):
    import browser_harness

    cached = Path("/cache/chromium-112/Chromium")
    monkeypatch.setattr(browser_harness, "_PLAYWRIGHT_CHROMIUM", [cached])
    command = _chrome_command(9222, "/tmp/profile", browser_path=cached)

    assert "--headless" in command
    assert "--headless=new" not in command


def test_system_chrome_fallback_uses_current_headless_mode():
    command = _chrome_command(
        9222,
        "/tmp/profile",
        browser_path=Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    )

    assert "--headless=new" in command
    assert "--single-process" not in command
    assert "--no-zygote" not in command
