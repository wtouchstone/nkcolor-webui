from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
import hashlib
import inspect
import os
import signal
import subprocess
import sys
from pathlib import Path
import tempfile
import threading
import textwrap
import time

import numpy as np
import pytest

import nkcolor_webui.services.scan_service as scan_module
from nkcolor_webui.services.scan_service import (
    ScanJob,
    ScannerEphemeraReset,
    ScanService,
    exact_nikon_warning,
    prepare_preview_capture_options,
    rotate_scanner_image,
    scanner_quarter_turns,
    write_frame_placement,
)


class _Job:
    def __init__(self, state=None):
        self.value = state or {"state": "idle", "log": [], "items": []}

    def status(self, include_log=True):
        result = dict(self.value)
        if not include_log:
            result.pop("log", None)
        return result


class _Direct:
    def __init__(self, *, available=True, loaded=True):
        self.available = available
        self.loaded = loaded
        self.media_calls = []
        self.lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.frames = []
        self.thumbnail = None
        self.thumbnail_bounds = None
        self.thumbnail_frames = None
        self.base_density = None
        self.device_rows = [{"name": "direct", "location": "usb:1"}]
        self.close_calls = 0

    def media_loaded(self, location):
        self.media_calls.append(location)
        if isinstance(self.loaded, Exception):
            raise self.loaded
        return self.loaded

    def devices(self):
        return list(self.device_rows)

    def close(self):
        self.close_calls += 1

    def capabilities(self, location):
        return {"product": "LS-50 ED", "location": location}


class _Cli:
    def devices(self):
        return [{"name": "cli", "location": "usb:fallback"}]


def _service(job=None, direct=None, cli=None, **options):
    return ScanService(
        job or _Job(),
        direct or _Direct(),
        cli or _Cli(),
        display_negative=options.pop("display_negative", lambda image, **_options: image),
        encode_jpeg=options.pop("encode_jpeg", lambda image, **_options: image.tobytes()),
        **options,
    )


def _normalized_source(value) -> str:
    source = textwrap.dedent(inspect.getsource(value))
    return ast.dump(ast.parse(source), include_attributes=False)


def test_locked_finish_frame_source_is_unchanged():
    """Publication is delicate. Change this hash only with a reviewed change.

    2026-09-27: a frame writes over its earlier scan only when it asks for
    that same file name. A new scan index now writes a new file.
    2026-10-27: a scan with banding correction selected is corrected before
    it is packaged (user request: correct when the scan is written to disk).
    2026-10-31: a scan whose CCD record does not fit the banding calibration
    is saved uncorrected with a warning (user request: one calibration for
    every roll, keyed on the CCD).
    2026-11-01: the scan reads its frame's orientation when it lands, not
    from its request (user report: a turn made after Scan was pressed was
    lost).
    2026-11-03: the saved scan is no longer banding-corrected; every
    multi-line scan is queued for a banding record after it is saved (user
    request: banding correction in the Edit tab; record how much we correct).
    2026-11-11: the thumbnail reduction runs in the native library
    (``native_codecs.resize_area``, the same bytes as ``cv2.resize``; port
    step 4, user direction: all production code is Rust).
    2026-11-13: a slide scan's thumbnail renders with Nikon's slide tables,
    not with the negative pipeline (user request: rebuild Nikon's slide
    processing).
    2026-12-09: package_nkscan_frame keeps the IR TIFF external,
    pack_capture_tiff skips redundant re-verification (verified=True), and
    banding_records.submit runs after thumbnail + edit-cache finish so its
    360 MB read does not contend with building the pyramid on Windows disks.
    2026-12-27: full-scan thumbnail renders directly from the raw 480 px
    "thumbnail" pyramid level instead of rendering "display" (1000 px) and
    downscaling afterward (user direction).
    """
    source = (
        _normalized_source(ScanJob._finish_frame)
        + "\n"
        + _normalized_source(ScanJob._finish_frame_serial)
    ).encode()

    # ``ast.dump`` writes other text in other Python versions: the workspace
    # venv runs Python 3.8, the shipped build Python 3.13.
    assert hashlib.sha256(source).hexdigest() in {
        "51f05bd4104932271bf56df77b7fd57c58d7c20e201a63934035742a3c3a45e5",  # 3.8
        "e63b6e263c9f3f543a1a745044b1d91badd6e1e1b857bd2e8bf96b3974337a31",  # 3.13
    }


def test_scan_publication_logs_one_start_and_completion_boundary(
    tmp_path, monkeypatch, caplog
):
    job = ScanJob(_Cli(), tmp_path)
    monkeypatch.setattr(job, "_finish_frame", lambda *_args, **_options: str(tmp_path / "Scan (001).tiff"))

    with caplog.at_level("INFO", logger="nkcolor.webui"):
        result = job._finish_frame_logged(
            tmp_path, tmp_path / "session", tmp_path / "staging",
            1, "off", None, {}, None,
        )

    assert result.endswith("Scan (001).tiff")
    assert caplog.text.count("NKCOLOR_SCAN_PUBLISH") == 2
    assert '"stage":"start"' in caplog.text
    assert '"stage":"done"' in caplog.text


def test_extracted_scan_job_is_directly_constructible_and_tracks_eta(tmp_path):
    job = ScanJob(_Cli(), tmp_path)

    assert job.status() == {"state": "idle", "log": [], "items": [], "scan_folders": []}
    assert job._progress_eta(1, "scan", 100, 1000, now=10.0) is None
    assert job._progress_eta(1, "scan", 300, 1000, now=12.0) == 7.0
    job.close()


def test_eta_ignores_bursts_and_follows_a_slower_dense_negative(tmp_path):
    """User report, 2026-11-02: the ETA moved between 38 s and 1 m 3 s.

    nkscan's lines arrive in bursts: here ten lines at once every second, the
    same 1000 bytes per second throughout.
    """
    job = ScanJob(_Cli(), tmp_path)
    total = 200_000
    estimates = []
    done = 0
    for second in range(1, 41):
        for burst in range(10):
            done += 100
            eta = job._progress_eta(1, "scan", done, total, now=second + burst * 0.001)
        estimates.append(eta)
    steady = estimates[20:]
    for second, eta in zip(range(21, 41), steady):
        assert eta == pytest.approx((total - second * 1000) / 1000, rel=0.02)
    # A dense part halves the speed; the ETA follows within the window.
    for second in range(41, 71):
        for burst in range(10):
            done += 50
            eta = job._progress_eta(1, "scan", done, total, now=second + burst * 0.001)
    assert eta == pytest.approx((total - done) / 500, rel=0.03)
    job.close()


def test_banding_pair_progress_is_logged_once(tmp_path):
    job = ScanJob(_Cli(), tmp_path)
    job.progress_aux("scan", 10, 100, 1, log=False)
    job.progress_aux("scan", 20, 100, 1)
    lines = [line for line in job.status()["log"] if "NKSCAN_PROGRESS" in line]
    assert lines == ["NKSCAN_PROGRESS phase=scan pass=1 bytes=20 total=100"]
    job.close()


def test_nkscan_cancel_uses_safe_console_signals(monkeypatch):
    class Process:
        def __init__(self):
            self.signals = []

        def poll(self):
            return None

        def send_signal(self, value):
            self.signals.append(value)

    process = Process()
    monkeypatch.setattr(scan_module.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, raising=False)
    monkeypatch.setattr(scan_module.signal, "CTRL_BREAK_EVENT", 99, raising=False)

    assert scan_module._nkscan_creation_flags("nt") == 512
    assert scan_module._nkscan_creation_flags("posix") == 0
    assert scan_module._request_nkscan_cancel(process, "nt") is True
    assert scan_module._request_nkscan_cancel(process, "posix") is True
    assert process.signals == [99, signal.SIGINT]


def test_scan_cancel_waits_for_nkscan_cleanup_and_never_terminates_it(tmp_path):
    class Process:
        def __init__(self):
            self.signals = []

        def poll(self):
            return None

        def send_signal(self, value):
            self.signals.append(value)

        def terminate(self):
            raise AssertionError("nkscan must not be terminated")

        def kill(self):
            raise AssertionError("nkscan must not be killed once it has started")

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("nkscan", timeout)

    job = ScanJob(_Cli(), tmp_path)
    process = Process()
    job.state = {
        "state": "scanning",
        "log": [],
        "items": [{"frame": 1, "state": "scanning", "progress": 0.5}],
    }
    job.attach(process)
    # A scanning nkscan has written its lines
    job.process_spoke = True

    job.cancel()
    stopping = job.status()

    expected_signal = signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT
    assert process.signals == [expected_signal]
    assert stopping["state"] == "cancelling"
    assert stopping["items"][0]["state"] == "cancelling"
    assert stopping["items"][0]["phase"] == "stopping at the next safe point"
    assert job.progress_aux("scan", 60, 100) is False

    job._finish_cancelled()
    stopped = job.status()
    job.close()

    assert stopped["state"] == "cancelled"
    assert stopped["items"][0]["state"] == "cancelled"
    assert stopped["log"][-1] == "nkscan stopped safely and released the scanner."
    assert ".terminate(" not in inspect.getsource(ScanJob.cancel)
    # Once nkscan has spoken, the cancel never ends it
    assert job._end_if_never_started(process, grace=0.01) is False


def _silent_nkscan(ready: Path):
    """A child that ignores the stop request and writes nothing, as nkscan.exe
    did when Windows stopped it at start (error 0xc0000142, 2026-11-10).
    It touches ``ready`` once the stop request can no longer end it."""
    code = (
        "import pathlib, signal, sys, time\n"
        "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
        "if hasattr(signal, 'SIGBREAK'): signal.signal(signal.SIGBREAK, signal.SIG_IGN)\n"
        "pathlib.Path(sys.argv[1]).touch()\n"
        "time.sleep(60)\n"
    )
    process = scan_module._start_nkscan([sys.executable, "-c", code, str(ready)], dict(os.environ))
    deadline = time.monotonic() + 10
    while not ready.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ready.exists()
    return process


def test_cancel_ends_an_nkscan_that_never_started(tmp_path, monkeypatch):
    """User report (2026-11-10): nkscan.exe never started, the cancel waited
    for a safe point that never came, and the queue stayed "cancelling"."""
    monkeypatch.setattr(scan_module, "UNSTARTED_CANCEL_GRACE", 0.3)
    job = ScanJob(_Cli(), tmp_path)
    job.state = {"state": "starting", "log": [], "items": [{"frame": 1, "state": "queued"}]}
    process = _silent_nkscan(tmp_path / 'ready')
    job.attach(process)
    started = time.monotonic()
    job.cancel()
    code = process.wait(timeout=10)
    assert code != 0 and time.monotonic() - started < 5
    assert "nkscan did not start, so it was stopped. It had not opened the scanner." in job.status()["log"]
    job.close()


def test_cancel_leaves_an_nkscan_that_has_spoken_to_reach_its_safe_point(tmp_path, monkeypatch):
    monkeypatch.setattr(scan_module, "UNSTARTED_CANCEL_GRACE", 0.3)
    job = ScanJob(_Cli(), tmp_path)
    code = (
        "import signal, sys, time\n"
        "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
        "if hasattr(signal, 'SIGBREAK'): signal.signal(signal.SIGBREAK, signal.SIG_IGN)\n"
        "print('nkscan started', flush=True)\n"
        "time.sleep(1.5)\n"
    )
    process = scan_module._start_nkscan([sys.executable, "-c", code], dict(os.environ))
    job.attach(process)
    assert next(job.lines(process)).strip() == "nkscan started"
    job.state = {"state": "scanning", "log": [], "items": [{"frame": 1, "state": "scanning"}]}
    job.cancel()
    # It ends on its own, with its own exit code
    assert process.wait(timeout=10) == 0
    assert not any("did not start" in line for line in job.status()["log"])
    job.close()


def test_a_cancel_before_nkscan_starts_is_watched_too(tmp_path, monkeypatch):
    monkeypatch.setattr(scan_module, "UNSTARTED_CANCEL_GRACE", 0.3)
    job = ScanJob(_Cli(), tmp_path)
    job.state = {"state": "starting", "log": [], "items": []}
    job.cancel()
    process = _silent_nkscan(tmp_path / 'ready')
    job.attach(process)
    # The start sites ask a fresh process to stop when a cancel came first
    assert job.request_stop(process) is True
    assert process.wait(timeout=10) != 0
    job.close()


def test_nkscan_starts_with_no_windows_error_dialog(monkeypatch):
    calls = []

    class Kernel32:
        def SetErrorMode(self, value):
            calls.append(value)
            return 0

    class WinDLL:
        kernel32 = Kernel32()

    import ctypes

    monkeypatch.setattr(ctypes, "windll", WinDLL(), raising=False)
    assert scan_module._quiet_windows_error_dialogs("nt") is True
    # Critical errors, crash boxes and missing-file boxes stay off
    assert calls == [0x8003]
    assert scan_module._quiet_windows_error_dialogs("posix") is False
    assert calls == [0x8003]


def test_scanner_helpers_have_stable_results(tmp_path):
    options = {
        "film": "positive",
        "nikon_pipeline": True,
        "meter": False,
        "nikon_meter": False,
        "exposures": [1, 2, 3],
    }
    # A slide keeps its film and Nikon's slide tables; it needs no negative
    # meter (2026-11-13: before, an exact scan always metered as a negative)
    prepared, exact = prepare_preview_capture_options(options, "LS-50 ED")
    assert exact is False
    assert prepared == {
        "film": "positive",
        "nikon_pipeline": True,
        "meter": True,
        "nikon_meter": False,
    }
    prepared, exact = prepare_preview_capture_options({**options, "film": "negative"}, "LS-50 ED")
    assert exact is True
    assert prepared == {
        "film": "negative",
        "nikon_pipeline": True,
        "meter": True,
        "nikon_meter": True,
    }
    assert exact_nikon_warning("unknown") == (
        "Exact Nikon reconstruction is not verified for unknown. "
        "The scanner evidence is kept, and this image uses pixels-only emulation."
    )
    assert scanner_quarter_turns(None) == 3
    image = np.arange(18, dtype=np.uint8).reshape(2, 3, 3)
    np.testing.assert_array_equal(
        rotate_scanner_image(image, 3), np.rot90(image, 3)
    )

    capture = tmp_path / "capture"
    capture.mkdir()
    write_frame_placement(capture, 2, -7, [1, 2, 3, 4], 1)
    assert (capture / "nkcolor-frame-placement.json").read_text() == (
        '{\n  "frame": 2,\n  "adjustment": -7,\n  "rect": [\n'
        '    1,\n    2,\n    3,\n'
        '    4\n  ],\n  "quarter_turns": 1\n}\n'
    )


def test_each_service_owns_independent_activity_state():
    first = _service()
    second = _service()

    with first.operation():
        assert first.status("usb:first")["busy"] is True
        assert second.status("usb:second")["busy"] is False

    assert first.status("usb:first")["busy"] is False


def test_operation_count_balances_after_an_exception():
    service = _service()

    with pytest.raises(RuntimeError, match="stopped"):
        with service.operation():
            raise RuntimeError("stopped")

    result = service.status("usb:1")
    assert result["busy"] is False
    assert result["media_loaded"] is True


@pytest.mark.parametrize(
    "job_state", ["queued", "starting", "scanning", "processing", "cancelling"]
)
def test_active_work_status_does_not_probe_media(job_state):
    direct = _Direct(loaded=False)
    service = _service(job=_Job({"state": job_state, "items": []}), direct=direct)
    service.set_media_loaded(True)

    result = service.status("usb:busy")

    assert result == {
        "media_loaded": True,
        "busy": True,
        "job": {"state": job_state, "items": []},
    }
    assert direct.media_calls == []


def test_status_reports_unavailable_and_probe_errors_without_mutating_job_state():
    job = _Job({"state": "idle", "items": [{"frame": 1}], "log": ["kept"]})
    unavailable = _service(job=job, direct=_Direct(available=False))
    first = unavailable.status()
    first["job"]["items"][0]["frame"] = 99
    first["job"]["log"].append("changed")

    assert unavailable.status()["job"] == {
        "state": "idle",
        "items": [{"frame": 1}],
        "log": ["kept"],
    }
    assert unavailable.devices() == [{"name": "cli", "location": "usb:fallback"}]

    failed = _service(direct=_Direct(loaded=RuntimeError("not ready")))
    assert failed.status("usb:1") == {
        "media_loaded": None,
        "busy": False,
        "devices": [{"name": "direct", "location": "usb:1"}],
        "error": "not ready",
        "job": {"state": "idle", "log": [], "items": []},
    }


def test_idle_status_reenumerates_a_power_cycled_scanner():
    direct = _Direct()
    service = _service(direct=direct)
    direct.device_rows = []

    missing = service.status("usb:old")

    assert missing["devices"] == []
    assert missing["media_loaded"] is None
    assert direct.media_calls == []
    assert direct.close_calls == 1

    direct.device_rows = [{"name": "LS-8000 ED", "location": "usb:new"}]
    recovered = service.status("")

    assert recovered["devices"] == [
        {"name": "LS-8000 ED", "location": "usb:new"}
    ]
    assert recovered["media_loaded"] is True
    assert direct.media_calls == ["usb:new"]


def test_direct_devices_capabilities_and_scanner_options_return_copies():
    direct = _Direct()
    service = _service(direct=direct)
    devices = service.devices()
    caps = service.capabilities("usb:1")
    options = {"device": "usb:1", "nested": {"value": 1}}
    prepared = service.scanner_options(options)

    devices[0]["name"] = "changed"
    caps["product"] = "changed"
    prepared["nested"]["value"] = 2

    assert service.devices()[0]["name"] == "direct"
    assert service.capabilities("usb:1")["product"] == "LS-50 ED"
    assert options == {"device": "usb:1", "nested": {"value": 1}}
    assert prepared["scanner_model"] == "LS-50 ED"


def test_status_reports_the_holder_formats_and_a_fixed_format_wins():
    """User, 2026-12-04: report only the formats the holder accepts, and
    "if there is only one format (sa-21, fh-835), we should overwrite
    whatever is selected to that"."""
    direct = _Direct()
    fixed = {"fixed": "135", "choices": [], "used": True}
    direct.holder_formats = lambda location: dict(fixed)
    direct.capabilities = lambda location: {"product": "LS-50 ED", "holder_formats": dict(fixed)}
    service = _service(direct=direct)

    status = service.status("usb:1")
    options = service.scanner_options({"device": "usb:1", "format": "67"})

    assert status["holder_formats"] == fixed
    assert direct.media_calls == ["usb:1"]
    assert options["format"] == "135"


def test_a_holder_with_choices_keeps_the_chosen_format():
    direct = _Direct()
    brownie = {"fixed": None, "choices": ["645", "66", "67", "68", "69"], "used": True}
    direct.capabilities = lambda location: {"product": "LS-9000 ED", "holder_formats": brownie}
    service = _service(direct=direct)

    assert service.scanner_options({"device": "usb:1", "format": "67"})["format"] == "67"


def test_a_scan_queued_during_a_scan_does_not_open_the_scanner():
    """2026-11-11: a second Scan press opened the scanner while nkscan ran,
    and the unit answered "command sequence error"."""
    direct = _Direct()
    calls = []
    direct.capabilities = lambda location: calls.append(location) or {"product": "LS-8000 ED"}
    job = _Job()
    service = _service(job=job, direct=direct)

    assert service.scanner_options({"device": "usb:1"})["scanner_model"] == "LS-8000 ED"
    assert calls == ["usb:1"]

    job.value = {"state": "scanning", "log": [], "items": []}
    assert service.scanner_options({"device": "usb:1"})["scanner_model"] == "LS-8000 ED"
    assert calls == ["usb:1"]

    with service.operation():
        assert service.scanner_options({"device": "usb:1"})["scanner_model"] == "LS-8000 ED"
    assert calls == ["usb:1"]

    job.value = {"state": "idle", "log": [], "items": []}
    service.scanner_options({"device": "usb:1"})
    assert calls == ["usb:1", "usb:1"]


def test_strip_thumbnail_is_single_flight_and_cached():
    direct = _Direct()
    direct.thumbnail = np.full((8, 12, 3), 20000, dtype=np.uint16)
    calls = []
    started = threading.Event()
    release = threading.Event()

    def display(image, *, display_gamma, reference=None):
        calls.append(("display", image.copy(), display_gamma))
        started.set()
        assert release.wait(timeout=2)
        return np.full((8, 12, 3), 7, dtype=np.uint8)

    def encode(image, *, quality):
        calls.append(("encode", image.copy(), quality))
        return b"jpeg"

    service = _service(
        direct=direct,
        display_negative=display,
        encode_jpeg=encode,
    )
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(service.strip_thumbnail) for _index in range(4)]
        assert started.wait(timeout=2)
        release.set()
        results = [future.result(timeout=2) for future in futures]

    assert results == [b"jpeg"] * 4
    assert [call[0] for call in calls] == ["display", "encode"]
    assert calls[0][2] == 2.4
    assert calls[1][2] == 86
    direct.thumbnail[:] = 0
    assert service.strip_thumbnail() == b"jpeg"


def test_strip_callbacks_run_without_scanner_state_or_direct_locks():
    direct = _Direct()
    direct.thumbnail = np.ones((2, 3, 3), dtype=np.uint16)
    service = None

    def display(image, *, display_gamma, reference=None):
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(service.associate_scan, 1, "during-display").result(timeout=2)
        assert direct.lock.acquire(timeout=2)
        direct.lock.release()
        return image.astype(np.uint8)

    service = _service(direct=direct, display_negative=display)

    assert service.strip_thumbnail()
    assert service.owns_scan(1, "during-display")


def test_strip_thumbnail_and_eject_do_not_wait_while_a_scanner_command_runs():
    """A status poll can hold the scanner for a minute while the unit is busy.

    The strip is already in memory, so it must not wait for that command
    (user report, 2026-12-04: FH-835S thumbnails took a minute to appear).
    """
    direct = _Direct()
    direct.thumbnail = np.ones((2, 3, 3), dtype=np.uint16)
    direct.frames = [(0, 0, 3, 2)]
    service = _service(
        direct=direct,
        display_negative=lambda image, *, display_gamma, reference=None: image.astype(np.uint8),
    )
    assert direct.lock.acquire(timeout=2)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            assert executor.submit(service.strip_thumbnail).result(timeout=2)
            executor.submit(service.clear_ephemera).result(timeout=2)
    finally:
        direct.lock.release()
    assert direct.frames == []


def test_strip_thumbnail_discards_a_result_if_ephemera_reset_during_encoding():
    direct = _Direct()
    direct.thumbnail = np.ones((2, 3, 3), dtype=np.uint16)
    service = None

    def display(image, *, display_gamma, reference=None):
        service.clear_ephemera()
        return image.astype(np.uint8)

    service = _service(direct=direct, display_negative=display)

    assert service.strip_thumbnail() is None
    assert service.strip_thumbnail() is None


def test_preview_and_scan_capture_associations_are_isolated():
    service = _service()

    assert service.associate_preview(0, "preview-a") is None
    assert service.associate_preview(0, "preview-b") == "preview-a"
    assert service.preview_capture_id(0) == "preview-b"
    assert service.associate_scan(0, "scan-a") is None
    assert service.scan_capture_id(0) == "scan-a"
    assert service.owns_scan(0, "scan-a") is True
    assert service.owns_scan(0, "other") is False


def test_ephemera_reset_is_atomic_and_returns_only_safe_cleanup_targets(tmp_path):
    safe_root = Path(tempfile.mkdtemp(prefix="nkcolor-preview-service-"))
    unsafe_root = tmp_path / "nkcolor-preview-unsafe"
    unsafe_root.mkdir()
    direct = _Direct()
    direct.frames = [(1, 2, 3, 4)]
    direct.thumbnail = np.ones((2, 3, 3), dtype=np.uint16)
    direct.thumbnail_bounds = (0, 0, 2, 3)
    direct.thumbnail_frames = [(0, 3, 3)]
    callbacks = []
    service = None

    def on_reset(snapshot):
        # Reentry proves that the callback runs after the service lock is free.
        service.associate_scan(9, "callback")
        callbacks.append(snapshot)

    service = _service(direct=direct, on_ephemera_reset=on_reset)
    service.set_media_loaded(True)
    service.register_preview_root(safe_root)
    service.register_preview_root(unsafe_root)
    service.associate_preview(0, "preview-b")
    service.associate_preview(1, "preview-a")
    service.associate_scan(0, "scan")
    reset = service.clear_ephemera(media_ejected=True)

    assert reset == ScannerEphemeraReset(
        preview_ids=("preview-a", "preview-b"),
        temp_roots=(safe_root.resolve(),),
    )
    with pytest.raises(FrozenInstanceError):
        reset.preview_ids = ()
    assert callbacks == [reset]
    assert service.media_loaded is False
    assert service.preview_capture_id(0) is None
    assert service.scan_capture_id(0) is None
    assert direct.frames == []
    assert direct.thumbnail is None
    assert direct.thumbnail_bounds is None
    assert direct.thumbnail_frames is None
    assert service.owns_scan(9, "callback") is True
    assert safe_root.exists()
    assert unsafe_root.exists()

    safe_root.rmdir()


def test_idle_unloaded_status_resets_ephemera_and_calls_back_after_locks():
    direct = _Direct(loaded=False)
    callbacks = []
    service = None

    def on_reset(snapshot):
        service.associate_preview(4, "new-preview")
        callbacks.append(snapshot)

    service = _service(direct=direct, on_ephemera_reset=on_reset)
    service.associate_preview(0, "old-preview")

    result = service.status("usb:1")

    assert result["media_loaded"] is False
    assert result["busy"] is False
    assert callbacks[0].preview_ids == ("old-preview",)
    assert service.preview_capture_id(0) is None
    assert service.preview_capture_id(4) == "new-preview"


def test_external_ephemera_triggers_reset_when_internal_state_is_empty():
    callbacks = []
    service = _service(
        direct=_Direct(loaded=False),
        on_ephemera_reset=callbacks.append,
    )

    service.status("usb:1", external_ephemera=True)

    assert callbacks == [ScannerEphemeraReset(preview_ids=(), temp_roots=())]


def test_thumbnail_queue_returns_immediately_and_runs_requests_in_order(tmp_path):
    class Cli(_Cli):
        executable = "nkscan"

    class Direct(_Direct):
        def __init__(self):
            super().__init__()
            self.calls = []
            self.films = []
            self.first_started = threading.Event()
            self.release_first = threading.Event()

        def discover(self, location, film_format, progress=None, log=None, film="negative"):
            self.calls.append(location)
            self.films.append(film)
            if len(self.calls) == 1:
                self.first_started.set()
                assert self.release_first.wait(timeout=2)
            if log is not None:
                log(f"discover {location}")
            if progress is not None:
                progress("discover", 0, 1, 1)
            self.frames = [(10, 0, 30, 20)]
            self.thumbnail = np.ones((2, 4, 3), dtype=np.uint16)
            self.thumbnail_bounds = (0, 0, 40, 20)
            self.thumbnail_frames = [(1, 3, 20)]
            self.base_density = [0.416, 0.773, 1.062]
            return (
                list(self.frames),
                self.thumbnail,
                [0],
                self.thumbnail_bounds,
                list(self.thumbnail_frames),
            )

    direct = Direct()
    job = ScanJob(Cli(), tmp_path)
    service = _service(job=job, direct=direct)

    first = service.queue_thumbnails({"device": "first", "format": "135"})
    assert direct.first_started.wait(timeout=2)
    second = service.queue_thumbnails(
        {"device": "second", "format": "135", "film": "positive"}
    )

    assert first["state"] in ("queued", "scanning")
    assert second["state"] in ("queued", "scanning")
    assert direct.calls == ["first"]
    assert any(item["state"] == "queued" for item in second["items"])
    direct.release_first.set()
    deadline = time.monotonic() + 2
    while len(direct.calls) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    job.close()

    assert direct.calls == ["first", "second"]
    assert direct.films == ["negative", "positive"]
    assert service.media_loaded is True
    assert service.job_status()["state"] == "complete"
    # 2026-10-29: the thumbnail's film base goes to the browser with the frames
    assert job.status()["result"]["base_density"] == [0.416, 0.773, 1.062]


def test_capture_preview_publishes_through_injected_callback(tmp_path, monkeypatch):
    class Cli(_Cli):
        executable = "nkscan"

        def version(self):
            return "nkscan test"

    class Direct(_Direct):
        def __init__(self):
            super().__init__()
            self.frames = [(100, 0, 300, 200), (300, 0, 500, 200)]
            self.close_calls = 0

        def close(self):
            self.close_calls += 1

    class Process:
        stdout = iter(["NKSCAN_PROGRESS frame=1 phase=scan bytes=4 total=4\n"])

        def wait(self):
            return 0

    class Bundle:
        def __init__(self, capture, staging):
            self.root = capture
            self.manifest = {"scan": {"file": "scan_1.tiff"}}
            self._staging = staging

        def path(self, name):
            return self._staging / name

    class Editor:
        cms_supported = False
        full_source_shape = (6, 8, 3)
        sources = {"thumbnail": np.zeros((3, 4, 3), dtype=np.uint16)}

        def __init__(self, _path, _process, slide=None):
            assert slide is None

        def render(self, settings, quality):
            assert settings.cms is False
            assert quality == "thumbnail"
            return np.arange(3 * 4 * 3, dtype=np.uint8).reshape(3, 4, 3), {}

    def package(staging, capture, **options):
        capture.mkdir()
        (staging / "scan_1.tiff").write_bytes(b"scan")
        return Bundle(capture, staging)

    published = []
    direct = Direct()
    job = ScanJob(Cli(), tmp_path)

    def publish(capture, **options):
        assert job.lock.acquire(blocking=False)
        job.lock.release()
        published.append((capture, options))
        return "preview-id"

    service = _service(
        job=job,
        direct=direct,
        cli=Cli(),
        publish_capture=publish,
        encode_jpeg=lambda image, **_options: b"jpeg",
    )
    monkeypatch.setattr(scan_module.subprocess, "Popen", lambda *_args, **_kwargs: Process())
    monkeypatch.setattr(scan_module, "package_nkscan_frame", package)
    monkeypatch.setattr(scan_module, "has_complete_nikon_evidence", lambda _manifest: False)
    monkeypatch.setattr(scan_module, "FileEditSession", Editor)

    capture_id, shape = service.capture_preview(
        {
            "frame": 1,
            "frame_number": 2,
            "frame_adjustment": -7,
            "quarter_turns": 1,
            "frame_table_items": [
                {"frame": 1, "rect": [100, 0, 300, 200], "base_density": [0.416, 0.773, 1.062]},
                {"frame": 2, "rect": [300, 0, 500, 200], "base_density": [0.416, 0.773, 1.062]},
            ],
            "scanner_model": "unverified",
            "nikon_pipeline": False,
            "dust_driver": "off",
        }
    )
    job.close()

    assert capture_id == "preview-id"
    assert shape == (6, 8, 3)
    assert direct.close_calls == 1
    capture, options = published[0]
    assert capture.is_dir()
    assert options["thumbnail"].read_bytes() == b"jpeg"
    assert options["image"].name == "scan_1.tiff"
    assert options["frame"] == 1
    assert options["preview"] is True
    assert options["name"] == "Frame 2 preview"
    assert options["frame_offset"] == -7
    assert options["frame_rotation"] == 1
    command = scan_module.json.loads(
        (capture.parent / "staging" / "command.json").read_text()
    )
    assert command[command.index("--frames") + 1] == "2"
    assert command.count("--frame-rect-for") == 2
    assert "2:0:-7" in command
    # 2026-10-29 green raw scans: the thumbnail's film base reaches the meter
    at = command.index("--base-density")
    assert command[at + 1:at + 4] == ["0.416", "0.773", "1.062"]

    reset = service.clear_ephemera()
    for root in reset.temp_roots:
        scan_module.shutil.rmtree(root)


def test_queue_preview_uses_serial_job_and_returns_published_result(tmp_path):
    class Cli(_Cli):
        executable = "nkscan"

    job = ScanJob(Cli(), tmp_path)
    service = _service(job=job)
    calls = []

    def capture(options):
        calls.append(dict(options))
        return "preview-id", (4, 5, 3)

    service.capture_preview = capture

    result = service.queue_preview({"frame": 2, "quarter_turns": 5})
    job.close()

    assert result == ("preview-id", (4, 5, 3))
    assert calls == [{"frame": 2, "quarter_turns": 5}]
    assert service.media_loaded is True
    assert service.job_status()["state"] == "complete"
    assert service.job_status()["items"][0]["frame"] == 3


def test_queue_scan_delegates_one_validated_request():
    class Job(_Job):
        def __init__(self):
            super().__init__()
            self.requests = []

        def enqueue_scan(self, options):
            self.requests.append(options)
            return {"state": "queued", "items": []}

    job = Job()
    service = _service(job=job)
    request = {"frame_items": [{"frame": 2}], "scan_folder": "/roll"}

    assert service.queue_scan(request) == {"state": "queued", "items": []}
    assert job.requests == [request]


class _NamingProject:
    def __init__(self, root):
        self.root = Path(root)
        self.fallback_calls = 0

    def next_scan_image(self, default_name):
        self.fallback_calls += 1
        return self.root / default_name


def _naming_options(**extra):
    return {
        "name_prefix": "Scan (",
        "name_digits": 3,
        "name_suffix": ")",
        "starting_index": 1,
        **extra,
    }


def test_the_same_scan_index_writes_over_its_own_earlier_scan(tmp_path):
    project = _NamingProject(tmp_path)
    existing = tmp_path / "Scan (001).tiff"
    replacement = {"capture_id": "old", "image": str(existing), "capture": str(existing)}

    visible, replace, kept = scan_module.publication_target(
        _naming_options(), {"scan_index": 1}, 1, project, 0, replacement
    )

    assert visible == existing.resolve()
    assert replace == existing.resolve()
    assert kept is None


def test_a_new_scan_index_writes_a_new_file_and_keeps_the_earlier_scan(tmp_path):
    project = _NamingProject(tmp_path)
    existing = tmp_path / "Scan (001).tiff"
    replacement = {"capture_id": "old", "image": str(existing), "capture": str(existing)}

    visible, replace, kept = scan_module.publication_target(
        _naming_options(), {"scan_index": 2}, 1, project, 0, replacement
    )

    assert visible == (tmp_path / "Scan (002).tiff").resolve()
    assert replace is None
    assert kept == existing.resolve()
    assert project.fallback_calls == 0


def test_a_frame_without_names_keeps_the_wire_compatible_fallback(tmp_path):
    project = _NamingProject(tmp_path)

    visible, replace, kept = scan_module.publication_target(
        {}, {}, 3, project, 7, None
    )

    assert visible == tmp_path / "frame-07.tiff"
    assert replace is None
    assert kept is None
    assert project.fallback_calls == 1


def test_queued_and_active_scan_work_reports_the_folder_it_keeps(tmp_path):
    job = ScanJob(_Cli(), tmp_path)
    try:
        job.state = {
            "state": "scanning",
            "kind": "scan",
            "project": str(tmp_path / "roll-one"),
            "items": [{"frame": 1, "state": "scanning"}],
        }
        # The single worker runs the first operation, so the second one stays
        # in the queue while the check reads the status.
        holding = threading.Event()
        job.enqueue_operation("scan", [{"frame": 9}], holding.wait, folder="")
        job.enqueue_operation(
            "scan",
            [{"frame": 2}],
            lambda: None,
            folder=str(tmp_path / "roll-two"),
        )
        time.sleep(0.05)

        status = job.status(include_log=False)
        holding.set()

        assert status["scan_folders"] == [
            str(tmp_path / "roll-one"),
            str(tmp_path / "roll-two"),
        ]
        assert [item["state"] for item in status["items"]] == ["scanning", "queued"]
    finally:
        job.close()


def test_an_idle_job_with_no_queue_names_no_scan_folder(tmp_path):
    job = ScanJob(_Cli(), tmp_path)
    try:
        job.state = {
            "state": "idle",
            "project": str(tmp_path / "roll-one"),
            "items": [],
        }

        assert job.status(include_log=False)["scan_folders"] == []
    finally:
        job.close()


class _FocusDirect(_Direct):
    def __init__(self, result=None, error=None):
        super().__init__()
        self.result = result or {"outcome": "focused", "position": 143}
        self.error = error
        self.calls = []

    def focus_frame(self, location, rect, at=(0.5, 0.5)):
        self.calls.append((location, tuple(rect), tuple(at)))
        if self.error is not None:
            raise self.error
        return dict(self.result)


def test_queued_autofocus_runs_on_the_adjusted_frame_and_reports_the_position(tmp_path):
    direct = _FocusDirect()
    job = ScanJob(_Cli(), tmp_path)
    service = _service(job=job, direct=direct)
    try:
        status = service.queue_focus({
            "device": "usb:one",
            "frame": 1,
            "frame_number": 2,
            "frame_rect": [1000, 500, 2000, 1500],
            "frame_adjustment": 40,
        })
        assert status["state"] in ("queued", "scanning", "complete")
        job.operation_executor.shutdown(wait=True)

        final = service.job_status()
        assert direct.calls == [("usb:one", (1040, 500, 2040, 1500), (0.5, 0.5))]
        assert final["result"]["outcome"] == "focused"
        assert final["result"]["position"] == 143
        assert "Frame 2 focused at position 143." in str(final.get("message", final))
    finally:
        job.close()


def test_a_frame_that_did_not_reach_focus_says_so(tmp_path):
    direct = _FocusDirect({"outcome": "not-reached", "position": 12})
    job = ScanJob(_Cli(), tmp_path)
    service = _service(job=job, direct=direct)
    try:
        service.queue_focus({"device": "", "frame_number": 3, "frame_rect": [0, 0, 10, 10]})
        job.operation_executor.shutdown(wait=True)

        final = service.job_status()
        assert final["result"]["outcome"] == "not-reached"
        assert "did not reach focus" in str(final.get("message", final))
    finally:
        job.close()


def test_autofocus_without_a_rectangle_needs_a_thumbnail_pass(tmp_path):
    job = ScanJob(_Cli(), tmp_path)
    service = _service(job=job, direct=_FocusDirect())
    try:
        with pytest.raises(RuntimeError, match="Get thumbnails again"):
            service.queue_focus({"device": "", "frame": 4})
    finally:
        job.close()


def test_holder_strip_is_measured_on_the_frames_placed_by_scanner_address():
    """User report 2026-10-31: LS-8000 thumbnails were blown out.

    The LS-8000 has no perforation table, so the strip had no frame columns
    and the display stretch was measured over the open holder too, which is
    far brighter than film base. The frames now come from their scanner
    addresses on both axes.
    """
    from nkcolor_webui.image_primitives import display_negative

    direct = _Direct()
    thumbnail = np.full((20, 30, 3), 64000, dtype=np.uint16)  # open holder
    film = np.linspace(3000, 20000, 10 * 14 * 3).reshape(10, 14, 3).astype(np.uint16)
    thumbnail[5:15, 8:22] = film
    direct.thumbnail = thumbnail
    # Columns are feed addresses (increasing); rows are X addresses (decreasing)
    direct.thumbnail_column_addresses = [100 + 10 * c for c in range(30)]
    direct.thumbnail_row_addresses = [1000 - 10 * r for r in range(20)]
    # top, left, bottom, right: feed 180..320 covers columns 8..21,
    # X 860..960 covers rows 5..14
    direct.frames = [(180, 860, 320, 960)]
    seen = {}

    def display(image, *, display_gamma, reference=None):
        seen["reference"] = None if reference is None else reference.copy()
        return display_negative(image, display_gamma=display_gamma, reference=reference)

    service = _service(direct=direct, display_negative=display, encode_jpeg=lambda image, *, quality: b"jpeg")
    assert service.strip_thumbnail() == b"jpeg"

    reference = seen["reference"]
    assert reference is not None
    assert reference.reshape(-1, 3).max() <= 20000
    shown = display_negative(thumbnail, display_gamma=2.4, reference=reference)[5:15, 8:22]
    pale = display_negative(thumbnail, display_gamma=2.4)[5:15, 8:22]
    # Measured on the whole strip, the film sits in the pale top of the range
    assert shown.min() < 20 < pale.min()


def test_a_scan_reads_its_frame_orientation_when_it_lands(tmp_path, monkeypatch):
    # User report 2026-11-01: a turn made after Scan was pressed was lost,
    # because the scan kept the orientation from its request.
    asked = []
    recorded = {}

    class Stop(Exception):
        pass

    def placement(_capture, frame, _adjustment, _rect, quarter_turns):
        recorded["frame"] = frame
        recorded["quarter_turns"] = quarter_turns
        raise Stop()

    monkeypatch.setattr(scan_module, "package_nkscan_frame", lambda *_a, **_k: object())
    monkeypatch.setattr(scan_module, "write_frame_placement", placement)

    class Cli:
        def version(self):
            return "nkscan test"

    def orientation(frame, fallback):
        asked.append((frame, fallback))
        return 1

    job = ScanJob(Cli(), tmp_path / "library", frame_orientation=orientation)
    job.state = {"state": "processing", "items": [{"frame": 4, "slot": 1}], "log": []}
    project = tmp_path / "roll"
    project.mkdir()
    staging = tmp_path / "staging"
    staging.mkdir()
    try:
        with pytest.raises(Stop):
            job._finish_frame_serial(
                project, project / "metadata", staging, 1, "off", "LS-8000 ED",
                {"dpi": 4000, "frame_items": [{"frame": 4, "quarter_turns": 3}]},
            )
    finally:
        job.close()

    assert asked == [(4, 3)]
    assert recorded == {"frame": 4, "quarter_turns": 1}


def test_a_scan_job_without_an_orientation_owner_keeps_the_request():
    job = ScanJob(_Cli(), Path(tempfile.mkdtemp()))
    try:
        assert job.frame_orientation(2, 3) == 3
    finally:
        job.close()


@pytest.mark.parametrize("shared_queue", [False, True])
def test_a_failed_scan_fails_only_the_frames_that_did_not_finish(
    tmp_path, monkeypatch, shared_queue,
):
    """User report (LS-8000, 2026-11-10): nkscan ended frame 4 at 99.6 % with
    exit code 1. The job failed, but frame 4 stayed "scanning", so the
    queue looked hung. Frames 1 to 3 had finished and must stay complete."""
    code = (
        "import sys, time\n"
        "for frame in (1, 2, 3):\n"
        "    print(f'NKSCAN_PROGRESS frame={frame} phase=scan bytes=100 total=100', flush=True)\n"
        "    print(f'wrote scan_{frame:04d}.tiff', flush=True)\n"
        "print('NKSCAN_PROGRESS frame=4 phase=scan bytes=996 total=1000', flush=True)\n"
        "print('Error: scan ended after 185 blocks before the requested frame was complete', flush=True)\n"
        "sys.exit(1)\n"
    )
    start = scan_module._start_nkscan
    monkeypatch.setattr(
        scan_module, "_start_nkscan",
        lambda _command, environment: start([sys.executable, "-c", code], environment),
    )
    # The server processes scanned frames on its shared work queue, which
    # does not wait for them when the scan ends.
    work_queue = scan_module.PriorityWorkQueue(workers=1) if shared_queue else None
    job = ScanJob(_Cli(), tmp_path / "library", work_queue=work_queue)

    def finish_frame(_project, _session, _staging, number, *_args):
        # Frame 3 is still being processed when nkscan exits.
        if number == 3:
            time.sleep(0.5)
        capture = f"capture-{number}"
        job._update_item(number, state="complete", phase="complete", progress=1.0,
                         eta_seconds=0.0, capture_id=capture)
        with job.lock:
            job.state["captures"] = [*job.state.get("captures", []), capture]
        return capture

    monkeypatch.setattr(job, "_finish_frame_logged", finish_frame)
    job.state = {
        "state": "starting",
        "kind": "scan",
        "log": [],
        "items": [
            {"slot": slot, "frame": slot, "kind": "scan", "state": "queued", "progress": 0.0}
            for slot in (1, 2, 3, 4)
        ],
        "captures": [],
    }
    project = tmp_path / "roll"
    project.mkdir()
    staging = tmp_path / "staging"
    staging.mkdir()
    try:
        job._run(project, project / "metadata", staging, ["nkscan"], {"cms": False}, False)
        status = job.status()
    finally:
        job.close()
        if work_queue is not None:
            work_queue.shutdown()

    assert status["state"] == "failed"
    assert status["error"] == "nkscan stopped with exit code 1"
    assert [item["state"] for item in status["items"]] == [
        "complete", "complete", "complete", "failed",
    ]
    assert [item.get("capture_id") for item in status["items"][:3]] == [
        "capture-1", "capture-2", "capture-3",
    ]
    assert status["captures"] == ["capture-1", "capture-2", "capture-3"]
    failed = status["items"][3]
    assert failed["phase"] == "failed"
    assert failed["progress"] is None
    assert failed["eta_seconds"] is None


def test_a_failed_scanner_operation_stops_showing_progress(tmp_path):
    job = ScanJob(_Cli(), tmp_path)
    try:
        job.begin_aux("preview", 2, "starting preview")
        job.progress_aux("scan", 60, 100)
        job.fail_aux(RuntimeError("the scanner stopped answering"))
        status = job.status()
    finally:
        job.close()

    assert status["state"] == "failed"
    assert status["error"] == "the scanner stopped answering"
    item = status["items"][0]
    assert item["state"] == "failed"
    assert item["phase"] == "failed"
    assert item["error"] == "the scanner stopped answering"
    assert item["progress"] is None
    assert item["eta_seconds"] is None


def test_forget_capture_drops_frame_links_and_tells_the_job():
    """User report, 2026-11-18: a deleted image stayed linked to its frame."""
    forgotten = []

    class _ForgettingJob(_Job):
        def forget_capture(self, capture_id, capture=None):
            forgotten.append((capture_id, capture))

    service = _service(job=_ForgettingJob())
    service.associate_scan(1, "gone")
    service.associate_scan(2, "kept")
    service.associate_preview(1, "gone")
    service.forget_capture("gone", "frame.tiff")
    assert service.scan_capture_id(1) is None
    assert service.preview_capture_id(1) is None
    assert service.scan_capture_id(2) == "kept"
    assert forgotten == [("gone", "frame.tiff")]


def test_capabilities_never_open_the_unit_while_a_scan_runs():
    """User report, 2026-11-18: a browser that opened during a scan asked for
    the capabilities; the second session cut nkscan's meter pass short."""
    from nkcolor_webui.services.scan_service import SCANNER_BUSY_MESSAGE

    class _CountingDirect(_Direct):
        def __init__(self):
            super().__init__()
            self.capability_calls = 0

        def capabilities(self, location):
            self.capability_calls += 1
            return {"product": "LS-8000 ED", "location": location}

    direct = _CountingDirect()
    job = _Job()
    service = _service(job=job, direct=direct)
    assert service.capabilities("usb:1")["product"] == "LS-8000 ED"
    assert direct.capability_calls == 1

    job.value = {"state": "scanning", "log": [], "items": []}
    assert service.capabilities("usb:1")["product"] == "LS-8000 ED"
    assert direct.capability_calls == 1
    with pytest.raises(RuntimeError, match=SCANNER_BUSY_MESSAGE):
        service.capabilities("usb:2")
    assert direct.capability_calls == 1

    job.value = {"state": "complete", "log": [], "items": []}
    service.capabilities("usb:1")
    assert direct.capability_calls == 2


def test_nkscan_version_retries_after_timeout(monkeypatch):
    """A first-run Defender scan timeout must not permanently cache None."""
    import subprocess
    from nkcolor_webui.scanner import NkscanCli

    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return subprocess.CompletedProcess(command, 0, stdout="nkscan 0.21.1\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    cli = NkscanCli("/bin/nkscan")

    assert cli.version() is None
    assert cli.version() == "nkscan 0.21.1"
    assert cli.version() == "nkscan 0.21.1"
    assert len(calls) == 2
    assert calls[0][1]["timeout"] == 15


def test_devices_and_cached_devices_never_probe_scanner_while_scan_is_active():
    """2026-12-15 Windows trace: listing scanners during an active scan stalled
    5.5-21.7 s and held the GIL while nkscan held the scanner."""

    class Job:
        def __init__(self):
            self.value = {"state": "idle", "log": [], "items": []}

        def status(self, include_log=True):
            return dict(self.value)

    class Direct:
        available = True

        def __init__(self):
            self.device_calls = 0

        def devices(self):
            self.device_calls += 1
            return [{"location": r"\\.\Scanner0", "product": "LS-8000 ED"}]

    job = Job()
    direct = Direct()
    service = _service(job=job, direct=direct)

    first = service.cached_devices()
    assert len(first) == 1 and first[0]["product"] == "LS-8000 ED"
    assert direct.device_calls == 1

    # While scanning, neither devices() nor cached_devices() may open the scanner.
    job.value = {"state": "scanning", "log": [], "items": []}
    assert service.is_busy() is True
    assert service.devices() == first
    assert service.cached_devices() == first
    assert direct.device_calls == 1

    # Inside an operation() guard, devices() also reuses the cached list.
    job.value = {"state": "idle", "log": [], "items": []}
    with service.operation():
        assert service.is_busy() is True
        assert service.devices() == first
    assert direct.device_calls == 1


def test_banding_record_service_waits_until_scanner_is_idle(tmp_path):
    """2026-12-15 trace: background banding recording contended with active scan I/O."""
    import tifffile
    from banding_fixtures import banding_pair, write_ccd_record
    from nkcolor_webui.services.banding_record_service import BandingRecordService

    multi = banding_pair()[0]
    scan = tmp_path / "scan_1.tiff"
    tifffile.imwrite(scan, multi, photometric="rgb")
    write_ccd_record(scan, multi.shape[0])
    busy = [True]
    service = BandingRecordService(
        tmp_path / "records",
        is_busy=lambda: busy[0],
        idle_poll_seconds=0.05,
    )
    try:
        future = service.submit(scan, scan, {"scanner_model": "LS-8000 ED", "dpi": 4000})
        assert future is not None
        time.sleep(0.15)
        assert not future.done()
        busy[0] = False
        result = future.result(timeout=5)
        assert result is not None and result.is_file()
    finally:
        service.shutdown()


