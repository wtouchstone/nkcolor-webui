from pathlib import Path

import threading
import tempfile
import time

import numpy as np
import pytest
import tifffile

from nkcolor.capture import CaptureBundle, package_nkscan_frame
from nkcolor.packed_tiff import is_packed_tiff, pack_capture_tiff

import nkcolor_webui.app as webapp
import nkcolor_webui.services.scan_service as scan_runtime
from nkcolor_webui.app import (
    ScanJob,
    State,
    prepare_preview_capture_options,
    rotate_scanner_image,
    scanner_quarter_turns,
)
from nkcolor_webui.project import Project
from nkcolor_webui.services import ProjectService
from nkcolor_webui.scanner import (
    DirectNkscan,
    exact_nikon_scan,
    NkscanCli,
    build_scan_command,
    frame_table_base_density,
    uses_nikon_negative_meter,
)


def _write_staged_frame(root: Path) -> None:
    tifffile.imwrite(
        root / "scan_1.tiff",
        np.ones((8, 10, 3), dtype=np.uint16),
        photometric="rgb",
    )
    tifffile.imwrite(
        root / "scan_1_meter_1.tiff",
        np.ones((281, 413, 3), dtype=np.uint16),
        photometric="rgb",
    )
    (root / "scan_1_meter.txt").write_text(
        "format=nkscan-meter-v2\n"
        "startup=red:10,green:20,blue:30\n"
        "pass=1 dpi=285 rows=281 cols=413 bits=14 channels=[1, 2, 3] "
        "complete=true exposures=red:16,green:80,blue:161\n"
        "selected=red:100,green:200,blue:300\n"
    )


def _write_packed_frame(path: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="nkcolor-test-stage-") as folder:
        staging = Path(folder)
        _write_staged_frame(staging)
        capture = staging / "capture"
        package_nkscan_frame(staging, capture, scanner_model="LS-50 ED")
        pack_capture_tiff(capture, path)


def test_scan_eta_uses_nkscan_byte_progress_and_resets_for_each_phase(tmp_path):
    job = ScanJob(NkscanCli("missing-nkscan"), tmp_path)

    assert job._progress_eta(1, "scan", 100, 1000, now=10.0) is None
    assert job._progress_eta(1, "scan", 300, 1000, now=12.0) == 7.0
    assert job._progress_eta(1, "meter", 50, 500, now=13.0) is None
    assert job._progress_eta(1, "meter", 500, 500, now=14.0) == 0.0
    job.close()


def test_scan_command_covers_nkscan_controls():
    command = build_scan_command(
        "nkscan",
        Path("/tmp/session/scan"),
        {
            "device": "usb:1",
            "film": "negative",
            "dpi": 4000,
            "overscan": 315,
            "full_width": True,
            "samples": 4,
            "frames": [1, 3],
            "format": "135",
            "white_balance": "unlocked",
            "lock_ae": True,
            "meter": True,
            "nikon_meter": True,
            "superfine": True,
            "ir_dust_removal": "during_scan",
            "dust_quality": "fine",
            "force_autofocus": True,
            "no_eject": True,
            "thumbnail": True,
            "focus_mode": "point",
            "focus": [.25, .75],
            "frame_offset": [-10, 20],
            "frame_offsets": [
                {"frame": 1, "offset": [4, -6]},
                {"frame": 3, "offset": [-8, 12]},
            ],
        },
    )
    assert command[:6] == ["nkscan", "scan", "--basename", "/tmp/session/scan", "--film", "negative"]
    for flag in (
        "--dpi", "--overscan", "--samples", "--frames", "--format", "--unlock-wb", "--lock-ae",
        "--meter", "--nikon-meter", "--superfine", "--clean", "--no-eject",
        "--thumbnail", "--focus", "--refocus-before-scan", "--frame-offset", "--frame-offset-for",
        "--clean-quality", "--full-width",
    ):
        assert flag in command
    assert "1:4:-6" in command
    assert "3:-8:12" in command
    assert command[command.index("--overscan") + 1] == "315"


def test_focus_position_uses_upstream_focus_flag():
    command = build_scan_command(
        "nkscan",
        Path("/tmp/session/scan"),
        {"film": "negative", "frames": [1], "focus_mode": "position", "focus_position": 120},
    )

    assert "--focus-position" not in command
    idx = command.index("--focus")
    assert command[idx : idx + 2] == ["--focus", "120"]


def test_after_scan_mode_captures_infrared_without_cleaning():
    command = build_scan_command(
        "nkscan",
        Path("/tmp/session/scan"),
        {"film": "negative", "frames": [1], "ir_dust_removal": "after_scan"},
    )

    assert "--ir" in command
    assert "--clean" not in command


def test_ls8000_scan_uses_its_nikon_meter_and_keeps_unmodified_rgb(tmp_path, monkeypatch):
    class Cli:
        executable = "nkscan"

    class Thread:
        def __init__(self, *, target, args, daemon):
            pass

        def start(self):
            pass

    monkeypatch.setattr(webapp.threading, "Thread", Thread)
    job = ScanJob(Cli(), tmp_path)

    status = job.start({
        "frames": [1],
        "frame_items": [{"frame": 1, "queued": True}],
        "scanner_model": "LS-8000 ED",
        "nikon_pipeline": True,
        "nikon_meter": True,
        "ir_dust_removal": "during_scan",
    })

    assert "--meter" in status["command"]
    assert "--nikon-meter" in status["command"]
    assert "--clean" in status["command"]
    assert "--ir" not in status["command"]
    assert not any("not verified for LS-8000 ED" in line for line in status["log"])


def test_ls8000_direct_preview_uses_the_nikon_meter():
    assert uses_nikon_negative_meter("LS-8000 ED", "negative")
    assert uses_nikon_negative_meter("LS-50 ED", "negative")
    assert not uses_nikon_negative_meter("LS-50 ED", "positive")


def test_black_and_white_uses_nikons_bw_meter_where_it_is_ported():
    """User request, 2026-11-09: "implement black and white"; LS-8000 / LS-4000 added 2026-12-15."""
    assert uses_nikon_negative_meter("LS-50 ED", "mono")
    assert uses_nikon_negative_meter("LS-5000 ED", "mono")
    assert uses_nikon_negative_meter("LS-8000 ED", "mono")
    assert uses_nikon_negative_meter("LS-9000 ED", "mono")
    assert uses_nikon_negative_meter("LS-4000 ED", "mono")
    assert uses_nikon_negative_meter("LS-40 ED", "mono")
    assert not uses_nikon_negative_meter("Epson V850", "mono")


def test_an_exact_black_and_white_scan_keeps_its_film_and_the_nikon_meter():
    for model in ("LS-50 ED", "LS-8000 ED"):
        options, exact = prepare_preview_capture_options(
            {"film": "mono", "nikon_pipeline": True, "ir_dust_removal": "none"}, model
        )
        assert exact is True
        assert (options["film"], options["meter"], options["nikon_meter"]) == ("mono", True, True)
        command = build_scan_command("nkscan", Path("/tmp/preview/scan"), options)
        assert command[command.index("--film") + 1] == "mono"
        assert "--nikon-meter" in command

    # An unsupported scanner falls back to the generic meter while keeping B&W
    options, exact = prepare_preview_capture_options(
        {"film": "mono", "nikon_pipeline": True, "ir_dust_removal": "none"}, "Epson V850"
    )
    assert exact is False
    assert (options["film"], options["nikon_meter"]) == ("mono", False)


def test_a_black_and_white_scan_job_meters_with_nikons_bw_rule(tmp_path, monkeypatch):
    class Cli:
        executable = "nkscan"

    class Thread:
        def __init__(self, *, target, args, daemon):
            pass

        def start(self):
            pass

    monkeypatch.setattr(webapp.threading, "Thread", Thread)
    job = ScanJob(Cli(), tmp_path)
    status = job.start({
        "film": "mono",
        "frames": [1],
        "frame_items": [{"frame": 1, "queued": True}],
        "scanner_model": "LS-50 ED",
        "nikon_pipeline": True,
        "ir_dust_removal": "none",
    })
    command = status["command"]
    assert command[command.index("--film") + 1] == "mono"
    assert "--meter" in command and "--nikon-meter" in command
    job.close()


@pytest.mark.parametrize(
    "model, film, expected",
    [
        ("LS-50 ED", "positive", ("positive", True, False)),
        ("LS-8000 ED", "kodachrome", ("kodachrome", True, False)),
        ("LS-9000 ED", "positive", ("positive", True, False)),
        ("LS-50 ED", "negative", ("negative", True, True)),
        ("LS-50 ED", "mono", ("mono", True, True)),
        ("Epson V850", "positive", ("positive", False, False)),
    ],
)
def test_an_exact_nikon_slide_keeps_its_film(model, film, expected):
    """User request, 2026-11-13: rebuild Nikon's slide processing. A slide on
    a scanner with Nikon's slide tables keeps its film and needs no
    negative meter."""
    assert exact_nikon_scan(model, film) == expected


def test_ls8000_full_nikon_preview_forces_fresh_nikon_autoexposure():
    options, exact = prepare_preview_capture_options(
        {
            "film": "negative",
            "meter": False,
            "nikon_meter": False,
            "nikon_pipeline": True,
            "exposures": [10, 20, 30],
        },
        "LS-8000 ED",
    )

    assert exact is True
    assert options["film"] == "negative"
    assert options["meter"] is True
    assert options["nikon_meter"] is True
    assert "exposures" not in options
    command = build_scan_command("nkscan", Path("/tmp/preview/scan"), options)
    assert "--meter" in command
    assert "--nikon-meter" in command
    assert "--exposure" not in command
    assert "--thumbnail" not in command


def test_scan_command_reuses_detected_frame_rectangles():
    command = build_scan_command(
        "nkscan",
        Path("/tmp/session/scan"),
        {
            "film": "negative",
            "frames": [2],
            "frame_rects": [{"frame": 2, "rect": [100, 20, 300, 220]}],
        },
    )

    assert "--frames" in command
    assert "--frame-rect-for" in command
    assert "2:100:20:300:220" in command


def test_scan_command_gives_the_meter_the_thumbnail_film_base():
    """2026-10-29: scans came in green. Every web UI scan reuses the thumbnail's
    rectangles, and nkscan then metered with Nikon Scan's default film base.
    Upstream meters with the base its thumbnail measured."""
    items = [
        {"frame": 1, "rect": [20, 0, 80, 40], "base_density": [0.416, 0.773, 1.062]},
        {"frame": 2, "rect": [80, 0, 140, 40], "base_density": [0.416, 0.773, 1.062]},
    ]
    assert frame_table_base_density(items) == [0.416, 0.773, 1.062]
    command = build_scan_command(
        "nkscan",
        Path("/tmp/session/scan"),
        {"film": "negative", "frame_rects": items, "base_density": frame_table_base_density(items)},
    )
    at = command.index("--base-density")
    assert command[at + 1:at + 4] == ["0.416", "0.773", "1.062"]

    # A table without a base, or with two, leaves nkscan's default
    assert frame_table_base_density([{"frame": 1, "rect": [20, 0, 80, 40]}]) is None
    assert frame_table_base_density(
        [items[0], {**items[1], "base_density": [0.3, 0.7, 0.9]}]
    ) is None
    # nkscan measures its own base when it takes its own thumbnail
    command = build_scan_command(
        "nkscan", Path("/tmp/session/scan"), {"film": "negative", "base_density": [0.4, 0.7, 1.0]}
    )
    assert "--base-density" not in command
    with pytest.raises(ValueError):
        build_scan_command(
            "nkscan", Path("/tmp/session/scan"),
            {"film": "negative", "frame_rects": items, "base_density": [0.4, float("nan"), 1.0]},
        )


def test_scan_command_keeps_signed_frame_adjustment_with_reused_rectangle():
    command = build_scan_command(
        "nkscan",
        Path("/tmp/session/scan"),
        {
            "film": "negative",
            "frame_rects": [{"frame": 1, "rect": [20, 0, 80, 40]}],
            "frame_offsets": [{"frame": 1, "offset": -10}],
        },
    )

    assert "1:0:-10" in command


def test_nkscan_finds_the_frames_again_when_it_finds_them_itself():
    # nkscan 0.19 reuses an earlier run's frames until it sees a medium change.
    # The Web UI's media polls can consume that report, so a run that finds
    # its own frames must not reuse a strip that left the unit (2026-11-11).
    command = build_scan_command(
        "nkscan", Path("/tmp/session/scan"), {"film": "negative", "frames": [2]}
    )

    assert "--rediscover" in command


def test_nkscan_reuses_no_discovery_when_the_frame_table_gives_rectangles():
    command = build_scan_command(
        "nkscan",
        Path("/tmp/session/scan"),
        {"film": "negative", "frame_rects": [{"frame": 1, "rect": [20, 0, 80, 40]}]},
    )

    assert "--rediscover" not in command
    assert "1:20:0:80:40" in command


def test_ls50_multisampling_reaches_the_scan_command_and_the_controls():
    # nkscan 0.18 reads the LS-50 up to 16 times a line, with or without
    # infrared, and reports max_samples 16 for it (user request, 2026-11-11)
    class Caps:
        vendor, product, revision, model = "Nikon", "LS-50 ED", "1.02", "LS-50"
        x_dpi_range = y_dpi_range = (1, 4000)
        optical_dpi, max_frames, thumbnail_dpi = 4000, 6, 500
        focus_range, max_samples = (0, 1000), 16
        framing, thumbnail, multi_line = "perforation", True, False
        eject, autofocus, hardware_metering = True, True, False
        interleavings = ["line"]

    class Session:
        capabilities = Caps()

    scanner = object.__new__(DirectNkscan)
    scanner.module = object()
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner._use = lambda _location, operation: operation(Session())

    assert scanner.capabilities("usb:ls-50")["max_samples"] == 16

    command = build_scan_command(
        "nkscan",
        Path("/tmp/session/scan"),
        {"film": "negative", "samples": 16, "ir_dust_removal": "after_scan"},
    )
    assert command[command.index("--samples") + 1] == "16"
    assert "--ir" in command
    with pytest.raises(ValueError, match="samples must be between 1 and 16"):
        build_scan_command("nkscan", Path("/tmp/session/scan"), {"samples": 17})


def test_frame_thumbnail_uses_scanner_coordinates():
    scanner = object.__new__(DirectNkscan)
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.frames = [(20, 0, 60, 40)]
    scanner.thumbnail_bounds = (0, 0, 100, 40)
    scanner.thumbnail = np.zeros((40, 100, 3), dtype=np.uint16)
    crop = scanner.frame_thumbnail(0, 0)
    assert crop.shape == (40, 40, 3)


def test_frame_thumbnail_offset_moves_only_along_strip():
    scanner = object.__new__(DirectNkscan)
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.frames = [(20, 0, 60, 40)]
    scanner.thumbnail_bounds = (0, 0, 100, 40)
    scanner.thumbnail = np.broadcast_to(
        np.arange(100, dtype=np.uint16)[None, :, None], (40, 100, 3)
    ).copy()
    crop = scanner.frame_thumbnail(0, 5)
    assert crop.shape == (40, 40, 3)
    assert np.all(crop[:, 0] == 25)


def test_frame_thumbnail_fallback_does_not_drift_down_a_long_strip():
    scanner = object.__new__(DirectNkscan)
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.frames = [(3200, 0, 3240, 40)]
    scanner.thumbnail_bounds = (0, 0, 4000, 40)
    scanner.thumbnail_frames = None
    scanner.thumbnail = np.broadcast_to(
        np.arange(400, dtype=np.uint16)[None, :, None], (40, 400, 3)
    ).copy()

    crop = scanner.frame_thumbnail(0, 0)

    assert crop.shape == (40, 4, 3)
    assert np.all(crop[:, 0] == 320)


def test_frame_thumbnail_takes_its_own_strip_in_a_two_strip_holder():
    """An FH-835S holds two strips side by side; each frame is one band of rows."""
    scanner = object.__new__(DirectNkscan)
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.frames = [(0, 0, 50, 40), (0, 60, 50, 100)]
    scanner.thumbnail_bounds = (0, 0, 100, 100)
    scanner.thumbnail_frames = None
    scanner.thumbnail = np.broadcast_to(
        np.arange(100, dtype=np.uint16)[:, None, None], (100, 100, 3)
    ).copy()

    first = scanner.frame_thumbnail(0, 0)
    second = scanner.frame_thumbnail(1, 0)

    # The first row is the highest X, so the low-X frame is at the bottom
    assert first.shape == (40, 50, 3)
    assert second.shape == (40, 50, 3)
    assert first[0, 0, 0] == 60 and first[-1, 0, 0] == 99
    assert second[0, 0, 0] == 0 and second[-1, 0, 0] == 39


def test_frame_thumbnail_rows_follow_nkscan_row_addresses():
    from nkcolor_webui.image_primitives import thumbnail_rows

    rows = [100 * index + 50 for index in reversed(range(10))]  # first row highest
    assert thumbnail_rows(300, 700, (0, 0, 10, 1000), 10, rows) == (3, 7)
    assert thumbnail_rows(100, 400, (0, 0, 10, 1000), 10, rows) == (6, 9)
    assert thumbnail_rows(100, 400, (0, 0, 10, 1000), 10) == (6, 9)
    assert thumbnail_rows(0, 2000, (0, 0, 10, 1000), 10) == (0, 10)


def test_frame_thumbnail_uses_nkscan_exact_full_gate_columns():
    scanner = object.__new__(DirectNkscan)
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.frames = [(20, 0, 60, 40)]
    scanner.thumbnail_bounds = (0, 0, 100, 40)
    scanner.thumbnail_frames = [(18, 78, 60)]
    scanner.thumbnail = np.broadcast_to(
        np.arange(100, dtype=np.uint16)[None, :, None], (40, 100, 3)
    ).copy()

    crop = scanner.frame_thumbnail(0, 5)

    assert crop.shape == (40, 60, 3)
    assert np.all(crop[:, 0] == 23)


def test_scanner_thumbnail_rotation_uses_the_selected_quarter_turns():
    image = np.arange(18, dtype=np.uint8).reshape(2, 3, 3)

    assert scanner_quarter_turns(None) == 3
    assert np.array_equal(rotate_scanner_image(image, 0), image)
    assert np.array_equal(rotate_scanner_image(image, 1), np.rot90(image, 1))
    assert rotate_scanner_image(image, 3).shape == (3, 2, 3)


def test_perforation_preview_passes_the_user_adjusted_rectangle():
    called = {}

    class Caps:
        framing = "perforation"
        y_boundary = 5782
        product = "LS-50 ED"

    class Result:
        colors = {
            "red": np.zeros((2, 2), dtype=np.uint16),
            "green": np.zeros((2, 2), dtype=np.uint16),
            "blue": np.zeros((2, 2), dtype=np.uint16),
        }

    class Session:
        capabilities = Caps()

        def scan_frame(self, frame, **options):
            called.update(frame=frame, options=options)
            return Result()

    scanner = object.__new__(DirectNkscan)
    scanner.module = object()
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.frames = [(2236, 0, 2236 + 5669, 3946)]
    scanner.base_density = [0.416, 0.773, 1.062]
    scanner._open = lambda _location: Session()

    scanner.preview("usb:1", 0, -40, 500, "negative", overscan=315)

    assert called["frame"] == (2196, 0, 2196 + 5669, 3946)
    # The thumbnail's film base reaches the meter (2026-10-29)
    assert called["options"]["base_density"] == (0.416, 0.773, 1.062)
    assert called["options"]["frame_offset"] == -40
    assert called["options"]["overscan"] == 315
    assert called["options"]["nikon_negative_meter"] is True
    assert "gate_margin" not in called["options"]


def test_ls8000_preview_requests_its_scanner_specific_nikon_meter():
    called = {}

    class Caps:
        product = "LS-8000 ED"

    class Result:
        colors = {
            "red": np.zeros((2, 2), dtype=np.uint16),
            "green": np.zeros((2, 2), dtype=np.uint16),
            "blue": np.zeros((2, 2), dtype=np.uint16),
        }

    class Session:
        capabilities = Caps()

        def scan_frame(self, frame, **options):
            called.update(frame=frame, options=options)
            return Result()

    scanner = object.__new__(DirectNkscan)
    scanner.module = object()
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.frames = [(100, 20, 300, 220)]
    scanner._open = lambda _location: Session()

    scanner.preview("firewire:1", 0, 0, 500, "negative")

    assert called["options"]["nikon_negative_meter"] is True


def test_direct_scanner_close_releases_session_for_cli_handoff():
    class Session:
        closed = False

        def close(self):
            self.closed = True

    scanner = object.__new__(DirectNkscan)
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.session = Session()
    scanner.location = "usb:1"
    session = scanner.session

    scanner.close()

    assert session.closed
    assert scanner.session is None
    assert scanner.location is None


def test_failed_media_probe_discards_session_before_the_next_idle_poll():
    class Session:
        def __init__(self, loaded):
            self.loaded = loaded
            self.close_calls = 0

        def media_loaded(self):
            if isinstance(self.loaded, Exception):
                raise self.loaded
            return self.loaded

        def close(self):
            self.close_calls += 1

    class Module:
        def __init__(self):
            self.sessions = []

        def Session(self, _location):
            loaded = RuntimeError("device disconnected") if not self.sessions else True
            session = Session(loaded)
            self.sessions.append(session)
            return session

    module = Module()
    scanner = object.__new__(DirectNkscan)
    scanner.module = module
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.session = None
    scanner.location = None

    with pytest.raises(RuntimeError, match="device disconnected"):
        scanner.media_loaded("usb:ls-8000")

    assert scanner.session is None
    assert module.sessions[0].close_calls == 1
    assert scanner.media_loaded("usb:ls-8000") is True
    assert scanner.session is module.sessions[1]


def test_loaded_scanner_status_does_not_serialize_unrelated_project_items():
    class ScanService:
        def status(self, _location, *, external_ephemera):
            assert external_ephemera is False
            return {
                "media_loaded": True,
                "busy": False,
                "devices": [{"name": "LS-8000 ED", "location": "usb:1"}],
                "job": {"state": "idle", "items": []},
            }

    class SharedState:
        @staticmethod
        def snapshot():
            return type("Snapshot", (), {"state": {"scan_frames": []}})()

    class Application:
        scan_service = ScanService()
        shared_state_service = SharedState()

        @staticmethod
        def library_items():
            raise AssertionError("a media-present poll must not serialize the project")

    result = State.scanner_status(Application(), "usb:1")

    assert result["media_loaded"] is True
    assert result["devices"] == [{"name": "LS-8000 ED", "location": "usb:1"}]
    assert "library" not in result


def test_invalid_project_item_does_not_block_unloaded_scanner_status(caplog):
    class ScanService:
        def status(self, _location, *, external_ephemera):
            assert external_ephemera is False
            return {
                "media_loaded": False,
                "busy": False,
                "devices": [],
                "job": {"state": "idle", "items": []},
            }

    class SharedState:
        @staticmethod
        def snapshot():
            return type("Snapshot", (), {"state": {"scan_frames": []}})()

    class Application:
        scan_service = ScanService()
        shared_state_service = SharedState()
        active_capture_id = "kept"
        editor = object()

        @staticmethod
        def library_items():
            raise TypeError("project item name must be a string")

    with caplog.at_level("ERROR"):
        result = State.scanner_status(Application(), "usb:1")

    assert result["media_loaded"] is False
    assert result["devices"] == []
    assert result["active_capture_id"] == "kept"
    assert result["editor"] is True
    assert result["project_error"] == "project item name must be a string"
    assert "library" not in result
    assert "scanner status could not serialize project items" in caplog.text


def test_holder_formats_follow_nkscan_and_a_fixed_format_reaches_discovery():
    """User, 2026-12-04: a holder that takes one format (SA-21, FH-835) sets
    it, whatever was chosen before."""
    from nkcolor_webui.scanner import formats_of_holder

    class Fixed:
        vendor = "Nikon"
        product = "LS-50 ED"
        revision = "1.02"
        model = "LS-50"
        x_dpi_range = (1, 4000)
        y_dpi_range = (1, 4000)
        optical_dpi = 4000
        max_frames = 6
        thumbnail_dpi = (97, 97)
        focus_range = (0, 1000)
        max_samples = 16
        framing = "perforation"
        thumbnail = True
        multi_line = True
        eject = True
        autofocus = True
        hardware_metering = False
        interleavings = []
        film_format = "135"
        film_formats = []

    class Brownie:
        framing = "thumbnail"
        film_format = None
        film_formats = ["645", "66", "67", "68", "69"]

    class Published:
        framing = "published"
        film_format = None
        film_formats = []

    class Old:
        framing = "thumbnail"

    assert formats_of_holder(Fixed()) == {"fixed": "135", "choices": [], "used": True}
    assert formats_of_holder(Brownie()) == {
        "fixed": None, "choices": ["645", "66", "67", "68", "69"], "used": True,
    }
    assert formats_of_holder(Published())["used"] is False
    assert formats_of_holder(Old()) is None

    class Discovery:
        frames = [(10, 20, 30, 40)]
        thumbnail = None
        thumbnail_bounds = None
        thumbnail_frames = None

    events = []

    class Session:
        @property
        def capabilities(self):
            events.append("capabilities")
            return Fixed()

        def media_loaded(self):
            events.append("media_loaded")
            return True

        def discover_frames(self, **options):
            self.options = options
            return Discovery()

        def close(self):
            pass

    class Module:
        def __init__(self):
            self.sessions = []

        def Session(self, location):
            self.sessions.append(Session())
            return self.sessions[-1]

    module = Module()
    scanner = object.__new__(DirectNkscan)
    scanner.module = module
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.session = None
    scanner.location = None
    scanner.frames = []
    scanner.thumbnail = None
    scanner.thumbnail_bounds = None
    scanner.thumbnail_frames = None

    # nkscan reads the holder again only when a command meets the unit's
    # change report, so the capabilities read sends one first.
    assert scanner.capabilities("usb:ls-50")["holder_formats"]["fixed"] == "135"
    assert events[:2] == ["media_loaded", "capabilities"]

    scanner.discover("usb:ls-50", "67")
    assert module.sessions[-1].options["format"] == "135"


def test_thumbnail_discovery_uses_one_fresh_session_without_calibration_or_eject():
    class Discovery:
        frames = [(10, 20, 30, 40)]
        thumbnail = None
        thumbnail_bounds = None
        thumbnail_frames = None

    class Caps:
        product = "LS-50 ED"
        framing = "perforation"
        thumbnail_dpi = (97, 97)
        x_boundary = 3946
        y_boundary = 5782

    class ClosedSession:
        def __init__(self):
            self.close_calls = 0

        def close(self):
            self.close_calls += 1

        def calibrate(self):
            raise RuntimeError("session is closed")

    class LiveSession:
        capabilities = Caps()

        def __init__(self):
            self.close_calls = 0

        def calibrate(self):
            raise AssertionError("thumbnail discovery must not calibrate shading")

        def eject(self):
            raise AssertionError("thumbnail discovery must not eject")

        def discover_frames(self, **options):
            self.options = options
            return Discovery()

        def close(self):
            self.close_calls += 1

    class Module:
        def __init__(self):
            self.opened = []
            self.sessions = []

        def Session(self, location):
            self.opened.append(location)
            session = LiveSession()
            self.sessions.append(session)
            return session

    stale = ClosedSession()
    module = Module()
    scanner = object.__new__(DirectNkscan)
    scanner.module = module
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.session = stale
    scanner.location = "usb:ls-50"
    scanner.frames = []
    scanner.thumbnail = None
    scanner.thumbnail_bounds = None
    scanner.thumbnail_frames = None

    lines = []
    frames, thumbnail, offsets, bounds, thumbnail_frames = scanner.discover(
        "usb:ls-50", "135", log=lines.append
    )

    assert frames == [(10, 20, 30, 40)]
    assert thumbnail is None
    assert offsets == [0]
    assert bounds is None
    assert thumbnail_frames is None
    assert stale.close_calls == 1
    assert module.opened == ["usb:ls-50"]
    assert module.sessions[0].close_calls == 1
    assert scanner.session is None
    assert any("opening device=usb:ls-50" in line for line in lines)
    assert any("product='LS-50 ED'" in line for line in lines)
    assert (
        "NKSCAN_THUMBNAIL_CALL "
        "session.discover_frames(format='135', film='negative', progress=None)"
    ) in lines
    # Without the film nkscan searches the strip as slide film (2026-10-28).
    assert module.sessions[0].options["film"] == "negative"
    assert any("complete frames=1" in line for line in lines)


@pytest.mark.parametrize(
    ("product", "framing"),
    [("LS-8000 ED", "thumbnail"), ("LS-50 ED", "perforation")],
)
def test_thumbnail_discovery_returns_pixels_for_both_nikon_framing_paths(
    product, framing
):
    red = np.array([[1, 2], [3, 4]], dtype=np.uint16)
    green = red + 10
    blue = red + 20

    class Discovery:
        frames = [(10, 20, 30, 40)]
        thumbnail = {"red": red, "green": green, "blue": blue}
        thumbnail_bounds = (0, 0, 40, 20)
        thumbnail_frames = [(0, 2, 20)]

    class Caps:
        thumbnail_dpi = (97, 97)
        x_boundary = 40
        y_boundary = 20

    Caps.product = product
    Caps.framing = framing

    class Session:
        capabilities = Caps()

        def discover_frames(self, **_options):
            return Discovery()

        def close(self):
            pass

    scanner = object.__new__(DirectNkscan)
    scanner.module = object()
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.session = None
    scanner.location = None
    scanner.frames = []
    scanner.thumbnail = None
    scanner.thumbnail_bounds = None
    scanner.thumbnail_frames = None
    scanner._open = lambda _location: Session()

    frames, thumbnail, offsets, bounds, thumbnail_frames = scanner.discover(
        "scanner", "135"
    )

    assert frames == [(10, 20, 30, 40)]
    assert offsets == [0]
    assert bounds == (0, 0, 40, 20)
    assert thumbnail_frames == [(0, 2, 20)]
    assert np.array_equal(thumbnail[..., 0], red)
    assert np.array_equal(thumbnail[..., 1], green)
    assert np.array_equal(thumbnail[..., 2], blue)


def test_thumbnail_discovery_retries_once_if_the_fresh_session_closes():
    class Discovery:
        frames = [(10, 20, 30, 40)]
        thumbnail = None
        thumbnail_bounds = None
        thumbnail_frames = None

    class Caps:
        product = "LS-50 ED"
        framing = "perforation"
        thumbnail_dpi = (97, 97)
        x_boundary = 3946
        y_boundary = 5782

    class Session:
        capabilities = Caps()

        def __init__(self, closed):
            self.closed = closed
            self.close_calls = 0

        def discover_frames(self, **_options):
            if self.closed:
                raise RuntimeError("session is closed")
            return Discovery()

        def close(self):
            self.close_calls += 1

    class Module:
        def __init__(self):
            self.sessions = []

        def Session(self, _location):
            session = Session(closed=not self.sessions)
            self.sessions.append(session)
            return session

    module = Module()
    scanner = object.__new__(DirectNkscan)
    scanner.module = module
    scanner.lock = threading.Lock()
    scanner.state_lock = threading.Lock()
    scanner.session = None
    scanner.location = None
    scanner.frames = []
    scanner.thumbnail = None
    scanner.thumbnail_bounds = None
    scanner.thumbnail_frames = None

    frames, _thumbnail, _offsets, _bounds, _thumbnail_frames = scanner.discover(
        "usb:ls-50", "135"
    )

    assert frames == [(10, 20, 30, 40)]
    assert len(module.sessions) == 2
    assert [session.close_calls for session in module.sessions] == [1, 1]


def test_failed_scanner_switch_does_not_keep_the_closed_old_session():
    class OldSession:
        closed = False

        def close(self):
            self.closed = True

    class Module:
        def Session(self, _location):
            raise RuntimeError("new scanner is not ready")

    old = OldSession()
    scanner = object.__new__(DirectNkscan)
    scanner.module = Module()
    scanner.session = old
    scanner.location = "usb:ls-8000"

    try:
        scanner._open("usb:ls-50")
    except RuntimeError as error:
        assert str(error) == "new scanner is not ready"
    else:
        raise AssertionError("a failed scanner open did not report its error")

    assert old.closed is True
    assert scanner.session is None
    assert scanner.location is None


def test_nkscan_version_is_queried_once(monkeypatch):
    calls = []

    class Result:
        returncode = 0
        stdout = "nkscan 1.0\n"

    def run(*args, **kwargs):
        calls.append((args, kwargs))
        return Result()

    monkeypatch.setattr("nkcolor_webui.scanner.subprocess.run", run)
    cli = NkscanCli("nkscan")

    assert cli.version() == "nkscan 1.0"
    assert cli.version() == "nkscan 1.0"
    assert len(calls) == 1


def test_encoded_strip_thumbnail_is_cached(tmp_path):
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    state.direct.thumbnail = np.full((12, 18, 3), 20000, dtype=np.uint16)

    first = state.scanner_strip_thumbnail()
    state.direct.thumbnail[:] = 0
    second = state.scanner_strip_thumbnail()

    assert first
    assert first == second


def test_eject_cleanup_removes_only_temporary_preview_files(tmp_path):
    preview = Path(tempfile.mkdtemp(prefix="nkcolor-preview-test-"))
    (preview / "capture.tiff").write_bytes(b"preview")
    state = State(
        None,
        str(tmp_path / "missing-nkscan"),
        tmp_path,
        open_library_project=False,
    )
    state.direct = object.__new__(DirectNkscan)
    state.direct.lock = threading.Lock()
    state.direct.state_lock = threading.Lock()
    state.direct.frames = [(0, 0, 1, 1)]
    state.direct.thumbnail = np.zeros((1, 1, 3), dtype=np.uint16)
    state.direct.thumbnail_bounds = (0, 0, 1, 1)
    state.direct.thumbnail_frames = []
    state.scanner_preview_ids = {0: "preview"}
    state.captures["preview"] = {"id": "preview", "preview": True}
    state.active_capture_id = "preview"
    state.preview_roots = {preview}
    state.shared_state_service.replace(
        {"scanner": {"dpi": "2000", "focusMode": "position"}},
        author="test-server",
        sanitize=False,
    )

    state.scanner_media_loaded = True
    state.clear_scanner_ephemera(media_ejected=True)

    assert state.direct.frames == []
    assert state.captures == {}
    assert state.active_capture_id is None
    assert state.shared_state_service.snapshot().state["scanner"] == {
        "dpi": "2000",
        "focusMode": "position",
    }
    assert state.scanner_media_loaded is False
    assert not preview.exists()
    state.close()


def test_delete_moves_a_completed_scan_to_project_trash(tmp_path):
    project = Project(tmp_path)
    image = tmp_path / "frame.tiff"
    image.write_bytes(b"scan")
    capture = project.capture_for(image)
    metadata = project.metadata_for(image)
    metadata.mkdir(parents=True)
    (metadata / "edits.json").write_text("{}")
    state = object.__new__(State)
    state.capture_lock = threading.RLock()
    state.library = tmp_path / "app-data"
    state.project_service = ProjectService(state.library)
    state.project = project
    state.captures = {
        "scan": {
            "id": "scan",
            "path": capture,
            "image": image,
            "metadata": project.metadata_for(image),
            "name": image.name,
            "preview": False,
        }
    }
    state.active_capture_id = None

    result = state.delete_capture("scan")

    assert not image.exists()
    assert not metadata.exists()
    assert Path(result["recoverable_from"]).is_dir()
    assert state.captures == {}


def test_delete_removes_the_image_from_the_scan_job(tmp_path):
    """User report, 2026-11-18: after a delete, the Scan tab frame showed
    black. The finished job still named the deleted image, and each status
    poll linked the frame back to it."""
    project = Project(tmp_path)
    image = tmp_path / "frame (001).tiff"
    image.write_bytes(b"scan")
    other = tmp_path / "frame (000).tiff"
    job = ScanJob(NkscanCli("missing-nkscan"), tmp_path / "app-data")
    job.state.update({
        "state": "complete",
        "items": [
            {"slot": 1, "frame": 1, "kind": "scan", "state": "complete",
             "capture": str(other), "capture_id": "kept"},
            {"slot": 2, "frame": 2, "kind": "scan", "state": "complete",
             "capture": str(image), "capture_id": "gone"},
        ],
        "captures": [str(other), str(image)],
    })

    class _Service:
        def __init__(self):
            self.calls = []

        def forget_capture(self, capture_id, capture=None):
            self.calls.append(capture_id)
            job.forget_capture(capture_id, capture)

    state = object.__new__(State)
    state.capture_lock = threading.RLock()
    state.library = tmp_path / "app-data"
    state.project_service = ProjectService(state.library)
    state.project = project
    state.scan_service = _Service()
    state.captures = {
        "gone": {"id": "gone", "path": project.capture_for(image), "image": image,
                 "metadata": project.metadata_for(image), "name": image.name, "preview": False},
    }
    state.active_capture_id = None

    state.delete_capture("gone")

    assert state.scan_service.calls == ["gone"]
    items = job.status(include_log=False)["items"]
    assert items[0]["capture_id"] == "kept"
    assert items[1]["capture_id"] is None and "capture" not in items[1]
    assert job.state["captures"] == [str(other)]


def test_finished_scan_uses_simple_roll_layout_without_a_scan_copy(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    roll = tmp_path / "roll"
    staging.mkdir()
    roll.mkdir()
    _write_staged_frame(staging)

    class Cli:
        def version(self):
            return "nkscan test"

    class Editor:
        def __init__(self, capture, source=None, verify=True):
            self.bundle = CaptureBundle.load(capture, verify=verify)
            self.sources = {"thumbnail": np.asarray(source, dtype=np.uint16)}

        def render(self, _settings, quality):
            assert quality == "thumbnail"
            return np.zeros((8, 10, 3), dtype=np.uint8), {}

    monkeypatch.setattr(scan_runtime, "NikonEditSession", Editor)
    real_package = scan_runtime.package_nkscan_frame
    package_calls = []

    def package_without_scan_copy(*args, **kwargs):
        package_calls.append(kwargs.get("copy_scan"))
        return real_package(*args, **kwargs)

    monkeypatch.setattr(scan_runtime, "package_nkscan_frame", package_without_scan_copy)
    registered = []

    def register_capture(
        capture,
        thumbnail,
        image,
        frame,
        *,
        frame_offset,
        frame_rotation,
        scanner_result,
        prepared_editor,
    ):
        registered.append(
            (
                (capture, thumbnail, image, frame),
                {
                    "frame_offset": frame_offset,
                    "frame_rotation": frame_rotation,
                    "scanner_result": scanner_result,
                    "prepared_editor": prepared_editor,
                },
            )
        )
        return "scan"

    job = ScanJob(Cli(), tmp_path, register_capture)
    job.state = {"state": "processing", "log": [], "items": [{"frame": 1}]}

    result = Path(job._finish_frame(
        roll,
        roll / "metadata",
        staging,
        1,
        "off",
        "LS-50 ED",
        {
            "dust_driver": "off",
            "frame_items": [
                {
                    "frame": 1,
                    "rect": [0, 0, 10, 8],
                    "adjustment": 27,
                    "quarter_turns": 1,
                }
            ],
        },
    ))
    job.operation_executor.shutdown(wait=True)

    assert result == roll / "frame-01.tiff"
    assert package_calls == [False]
    assert is_packed_tiff(result)
    assert not (roll / "metadata").exists()
    assert registered[0][0][0] == result
    assert Path(registered[0][0][1]).is_file()
    assert registered[0][0][2:] == (result, 0)
    assert registered[0][1]["frame_offset"] == 27
    assert registered[0][1]["frame_rotation"] == 1
    assert registered[0][1]["prepared_editor"].__class__ is Editor
    bundle = CaptureBundle.load(result, verify=True)
    assert bundle.path(bundle.manifest["scan"]["file"]) == result.resolve()


def test_ls8000_finished_scan_uses_its_nikon_editor_and_keeps_evidence(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    roll = tmp_path / "roll"
    staging.mkdir()
    roll.mkdir()
    _write_staged_frame(staging)

    class Cli:
        def version(self):
            return "nkscan test"

    class NikonEditor:
        cms_supported = True

        def __init__(self, capture, source=None, verify=True):
            self.bundle = CaptureBundle.load(capture, verify=verify)
            self.sources = {"thumbnail": np.asarray(source, dtype=np.uint16)}

        def render(self, settings, quality):
            assert quality == "thumbnail"
            assert settings.cms is False
            return np.zeros((8, 10, 3), dtype=np.uint8), {}

    monkeypatch.setattr(scan_runtime, "NikonEditSession", NikonEditor)
    registered = []
    job = ScanJob(Cli(), tmp_path, lambda *args, **kwargs: registered.append((args, kwargs)) or "scan")
    job.state = {"state": "processing", "log": [], "items": [{"frame": 1}]}

    result = Path(job._finish_frame(
        roll,
        roll / "metadata",
        staging,
        1,
        "off",
        "LS-8000 ED",
        {"dust_driver": "off", "frame_items": [{"frame": 1, "rect": [0, 0, 10, 8]}]},
    ))
    job.operation_executor.shutdown(wait=True)

    assert is_packed_tiff(result)
    assert not (roll / "metadata").exists()
    assert CaptureBundle.load(result, verify=True).manifest["scanner"]["model"] == "LS-8000 ED"


def test_completed_scan_is_saved_before_thumbnail_work(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    roll = tmp_path / "roll"
    staging.mkdir()
    roll.mkdir()
    _write_staged_frame(staging)

    class Cli:
        def version(self):
            return "nkscan test"

    class BrokenThumbnailEditor:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("thumbnail failed")

    monkeypatch.setattr(scan_runtime, "FileEditSession", BrokenThumbnailEditor)
    registered = []
    job = ScanJob(Cli(), tmp_path, lambda *args, **kwargs: registered.append((args, kwargs)) or "scan")
    job.state = {"state": "processing", "log": [], "items": [{"frame": 1}]}

    result = Path(job._finish_frame(
        roll,
        roll / "metadata",
        staging,
        1,
        "off",
        "unverified scanner",
        {"dust_driver": "off", "frame_items": [{"frame": 1, "rect": [0, 0, 10, 8]}]},
    ))
    job.close()

    assert result == roll / "frame-01.tiff"
    assert is_packed_tiff(result)
    assert registered[0][0][1] is None
    assert any("thumbnail failed; scan is saved" in line for line in job.state["log"])


def test_render_failure_keeps_prepared_pixels_for_registration_and_releases_them(
    tmp_path, monkeypatch
):
    staging = tmp_path / "staging"
    roll = tmp_path / "roll"
    staging.mkdir()
    roll.mkdir()
    _write_staged_frame(staging)

    class Cli:
        def version(self):
            return "nkscan test"

    class RenderFailureEditor:
        cms_supported = False

        def __init__(self, _capture, _process, source=None, slide=None):
            self.source = source
            self.sources = {"thumbnail": np.asarray(source, dtype=np.uint16)}
            self.released = False

        def render(self, _settings, quality):
            assert quality == "thumbnail"
            raise RuntimeError("render failed")

        def release_full_source(self):
            self.released = True
            self.source = None

    monkeypatch.setattr(scan_runtime, "FileEditSession", RenderFailureEditor)
    registered = []
    job = ScanJob(
        Cli(),
        tmp_path,
        lambda *args, **kwargs: registered.append((args, kwargs)) or "scan",
    )
    job.state = {"state": "processing", "log": [], "items": [{"frame": 1}]}

    job._finish_frame(
        roll,
        roll / "metadata",
        staging,
        1,
        "off",
        "unverified scanner",
        {"dust_driver": "off", "frame_items": [{"frame": 1}]},
    )
    job.close()

    prepared_editor = registered[0][1]["prepared_editor"]
    assert isinstance(prepared_editor, RenderFailureEditor)
    assert prepared_editor.released is True
    assert any("render failed; scan is saved" in line for line in job.state["log"])


def test_frame_publication_progress_never_moves_backward(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    roll = tmp_path / "roll"
    staging.mkdir()
    roll.mkdir()
    _write_staged_frame(staging)

    class Cli:
        def version(self):
            return "nkscan test"

    class Progress:
        def __init__(self):
            self.values = []

        def progress(self, value, _detail):
            if value is not None:
                self.values.append(value)

    progress = Progress()
    job = ScanJob(Cli(), tmp_path)
    job.state = {"state": "processing", "log": [], "items": [{"frame": 1}]}

    job._finish_frame(
        roll,
        roll / "metadata",
        staging,
        1,
        "off",
        "unverified scanner",
        {"dust_driver": "off", "frame_items": [{"frame": 1}]},
        progress,
    )
    job.close()

    assert progress.values == sorted(progress.values)
    assert progress.values[-1] == 1.0


def test_completed_frame_publication_is_serialized(tmp_path, monkeypatch):
    class Cli:
        pass

    job = ScanJob(Cli(), tmp_path)
    first_entered = threading.Event()
    release_first = threading.Event()
    second_entered = threading.Event()
    active = 0
    maximum_active = 0
    active_lock = threading.Lock()

    def publish(*args, **kwargs):
        nonlocal active, maximum_active
        number = args[3]
        with active_lock:
            active += 1
            maximum_active = max(maximum_active, active)
        if number == 1:
            first_entered.set()
            assert release_first.wait(timeout=2)
        else:
            second_entered.set()
        with active_lock:
            active -= 1
        return str(number)

    monkeypatch.setattr(job, "_finish_frame_serial", publish)
    arguments = (tmp_path, tmp_path, tmp_path, "off", None, {})

    def run(number):
        job._finish_frame(
            arguments[0], arguments[1], arguments[2], number, *arguments[3:]
        )

    first = threading.Thread(target=run, args=(1,))
    second = threading.Thread(target=run, args=(2,))
    first.start()
    assert first_entered.wait(timeout=2)
    second.start()
    assert not second_entered.wait(timeout=0.05)
    release_first.set()
    first.join(timeout=2)
    second.join(timeout=2)
    job.close()

    assert not first.is_alive()
    assert not second.is_alive()
    assert maximum_active == 1


def test_scan_pixel_mapping_closes_through_an_rgb_view(tmp_path):
    path = tmp_path / "pixels.dat"
    mapped = np.memmap(path, dtype=np.uint16, mode="w+", shape=(4, 5, 4))
    rgb_view = np.asarray(mapped)[..., :3]

    scan_runtime._close_memmap(rgb_view)

    assert mapped._mmap.closed


def test_successful_scan_removes_its_temporary_staging_folder(tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "scan_1.tiff").write_bytes(b"temporary scan")

    class Cli:
        def eject(self, _device):
            raise AssertionError("eject was not requested")

    class Process:
        stdout = iter(["wrote scan_1.tiff\n"])

        def wait(self):
            return 0

    monkeypatch.setattr(scan_runtime.subprocess, "Popen", lambda *args, **kwargs: Process())
    job = ScanJob(Cli(), tmp_path)
    job.state = {"state": "starting", "log": [], "items": [{"frame": 1}]}
    monkeypatch.setattr(job, "_finish_frame", lambda *args, **kwargs: "saved")

    job._run(
        tmp_path,
        tmp_path / "metadata",
        staging,
        ["nkscan"],
        {"frame_items": [{"frame": 1}], "device": "usb:1"},
        False,
    )
    job.operation_executor.shutdown(wait=True)

    assert job.state["state"] == "complete"
    assert not staging.exists()


def test_server_shutdown_waits_for_scan_publication_before_workers(tmp_path):
    calls = []

    class Job:
        def close(self):
            calls.append("scan")

    class WorkQueue:
        def shutdown(self, wait):
            calls.append(("workers", wait))

    state = object.__new__(State)
    state.job = Job()
    state.work_queue = WorkQueue()
    state.debug_lock = threading.Lock()
    state.debug_stream = None

    state.close()

    assert calls == ["scan", ("workers", True)]


def test_scan_job_keeps_nkscan_from_ejecting_until_server_requests_it(
    tmp_path, monkeypatch, caplog
):
    started = {}

    class Cli:
        executable = "nkscan"

    class Thread:
        def __init__(self, *, target, args, daemon):
            started.update(target=target, args=args, daemon=daemon)

        def start(self):
            started["started"] = True

    monkeypatch.setattr(webapp.threading, "Thread", Thread)
    job = ScanJob(Cli(), tmp_path)

    with caplog.at_level("INFO", logger="nkcolor.webui"):
        status = job.start({
            "frames": [1],
            "frame_items": [{"frame": 1, "queued": True}],
            "no_eject": False,
            "nikon_pipeline": False,
        })

    assert status["state"] == "starting"
    assert "--no-eject" in status["command"]
    assert status["log"][0].startswith("NKSCAN_CLI_COMMAND nkscan scan ")
    assert status["log"][1].startswith("NKCOLOR_COMMAND ")
    assert status["log"][2] == "NKCOLOR_SUBMITTED_FRAMES 1"
    assert status["log"][3].startswith("NKCOLOR_FRAME_RECTS ")
    assert "scanner NKSCAN_CLI_COMMAND nkscan scan " in caplog.text
    assert started["args"][-1] is True


def test_scan_job_keeps_raw_nkscan_lines_in_the_sidebar_without_server_log_spam(
    tmp_path, caplog
):
    job = ScanJob(type("Cli", (), {"executable": "nkscan"})(), tmp_path)

    with caplog.at_level("INFO", logger="nkcolor.webui"):
        job._append("2026-09-22T12:00:00Z INFO connected to scanner")
        job._append("2026-09-22T12:00:01Z WARN scanner retry")

    assert job.status()["log"][-2:] == [
        "2026-09-22T12:00:00Z INFO connected to scanner",
        "2026-09-22T12:00:01Z WARN scanner retry",
    ]
    assert "connected to scanner" not in caplog.text
    assert "scanner retry" in caplog.text


def test_scan_job_reuses_rectangles_only_when_every_selected_frame_has_one(tmp_path, monkeypatch):
    started = {}

    class Cli:
        executable = "nkscan"

    class Thread:
        def __init__(self, *, target, args, daemon):
            started.update(target=target, args=args, daemon=daemon)

        def start(self):
            started["started"] = True

    monkeypatch.setattr(webapp.threading, "Thread", Thread)
    job = ScanJob(Cli(), tmp_path)
    status = job.start({
        "frames": [1, 2],
        "frame_items": [
            {"frame": 1, "queued": True, "rect": [10, 20, 30, 40]},
            {"frame": 2, "queued": True},
        ],
        "nikon_pipeline": False,
    })

    assert "--frames" in status["command"]
    assert "--frame-rect-for" not in status["command"]


def test_scan_job_sends_detected_rectangle_and_user_offset_separately(tmp_path, monkeypatch):
    class Cli:
        executable = "nkscan"

    class Thread:
        def __init__(self, *, target, args, daemon):
            pass

        def start(self):
            pass

    monkeypatch.setattr(webapp.threading, "Thread", Thread)
    job = ScanJob(Cli(), tmp_path)
    status = job.start({
        "frames": [2],
        "frame_items": [{
            "frame": 2,
            "queued": True,
            "rect": [100, 20, 300, 220],
            "adjustment": -12,
        }],
        "nikon_pipeline": False,
    })

    assert "2:100:20:300:220" in status["command"]
    assert "2:0:-12" in status["command"]


def test_scan_job_sends_complete_frame_table_and_selects_requested_frame(tmp_path, monkeypatch):
    class Cli:
        executable = "nkscan"

    class Thread:
        def __init__(self, *, target, args, daemon):
            pass

        def start(self):
            pass

    monkeypatch.setattr(webapp.threading, "Thread", Thread)
    job = ScanJob(Cli(), tmp_path)
    status = job.start({
        # A stale duplicate field must not replace the submitted frame list.
        "frames": [1],
        "frame_rects": [
            {"frame": 1, "rect": [10, 0, 110, 40]},
            {"frame": 2, "rect": [110, 0, 210, 40]},
            {"frame": 3, "rect": [210, 0, 310, 40]},
        ],
        "frame_items": [
            {"frame": 3, "queued": True, "rect": [210, 0, 310, 40]},
        ],
        "nikon_pipeline": False,
    })

    assert status["command"][status["command"].index("--frames") + 1] == "3"
    assert status["command"].count("--frame-rect-for") == 3
    assert "NKCOLOR_SUBMITTED_FRAMES 3" in status["log"]


def test_scan_job_keeps_nonconsecutive_source_frames_for_completed_outputs(tmp_path, monkeypatch):
    started = {}

    class Cli:
        executable = "nkscan"

    class Thread:
        def __init__(self, *, target, args, daemon):
            started["args"] = args

        def start(self):
            pass

    monkeypatch.setattr(webapp.threading, "Thread", Thread)
    job = ScanJob(Cli(), tmp_path)
    job.start({
        "frame_items": [
            {"frame": 2, "queued": True, "rect": [100, 0, 200, 40], "adjustment": 8},
            {"frame": 5, "queued": True, "rect": [400, 0, 500, 40], "adjustment": -3},
            {"frame": 6, "queued": True, "rect": [500, 0, 600, 40], "adjustment": -5},
        ],
        "nikon_pipeline": False,
    })

    assert [item["frame"] for item in job.state["items"]] == [2, 5, 6]
    run_options = started["args"][4]
    assert [item["frame"] for item in run_options["frame_items"]] == [2, 5, 6]


def test_scan_queue_refuses_a_stale_frames_field_without_submitted_items(tmp_path):
    class Cli:
        executable = "nkscan"

    job = ScanJob(Cli(), tmp_path)
    with pytest.raises(ValueError, match="select at least one frame"):
        job.enqueue_scan({"frames": [1], "frame_items": []})
    job.operation_executor.shutdown(wait=True)


def test_only_a_scan_from_the_current_strip_can_be_replaced(tmp_path):
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    image = tmp_path / "frame-01.tiff"
    _write_packed_frame(image)
    capture = state.project.capture_for(image)
    state.captures["old"] = {
        "id": "old",
        "path": capture,
        "image": image,
        "metadata": state.project.metadata_for(image),
        "preview": False,
        "frame": 0,
    }
    state.job.enqueue_scan = lambda options: options
    request = {
        "scan_folder": str(tmp_path),
        "nikon_pipeline": False,
        "frame_items": [{
            "frame": 1,
            "queued": True,
            "rect": [10, 0, 110, 40],
            "replace_scan_capture_id": "old",
        }],
    }

    first = state.start_scan(request)
    assert "_replacement" not in first["frame_items"][0]

    state.scanner_scan_ids[0] = "old"
    second = state.start_scan(request)
    assert second["frame_items"][0]["_replacement"]["capture_id"] == "old"
    state.close()


def test_confirmed_named_overwrite_clears_the_open_file_before_scan(tmp_path):
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    image = tmp_path / "Scan (001).tiff"
    _write_packed_frame(image)
    state.captures["old"] = {
        "id": "old",
        "path": image,
        "image": image,
        "metadata": state.project.metadata_for(image),
        "preview": False,
        "frame": 4,
    }
    state.project_service.select("old")
    removed = []
    state.editor_service.remove_context = removed.append
    state.job.enqueue_scan = lambda options: options

    result = state.start_scan({
        "scan_folder": str(tmp_path),
        "name_prefix": "Scan (",
        "name_digits": 3,
        "name_suffix": ")",
        "starting_index": 1,
        "overwrite_existing": True,
        "frame_items": [{"frame": 1, "scan_index": 1}],
    })

    assert result["frame_items"][0]["scan_index"] == 1
    assert state.active_capture_id is None
    assert removed == ["old"]
    state.close()


def test_scanner_operations_run_in_submission_order(tmp_path):
    class Cli:
        executable = "nkscan"

    job = ScanJob(Cli(), tmp_path)
    first_started = threading.Event()
    release_first = threading.Event()
    order = []

    def first():
        order.append("first-start")
        first_started.set()
        assert release_first.wait(2)
        order.append("first-end")

    def second():
        order.append("second")

    _, first_future = job.enqueue_operation("preview", [{"frame": 1}], first)
    assert first_started.wait(2)
    _, second_future = job.enqueue_operation("preview", [{"frame": 2}], second)

    queued = job.status()
    assert any(item["frame"] == 2 and item["state"] == "queued" for item in queued["items"])
    release_first.set()
    first_future.result(timeout=2)
    second_future.result(timeout=2)
    job.operation_executor.shutdown(wait=True)

    assert order == ["first-start", "first-end", "second"]


def test_thumbnail_request_returns_while_one_direct_discovery_runs(tmp_path):
    started = threading.Event()
    release = threading.Event()

    class Direct:
        available = True

        def __init__(self):
            self.lock = threading.Lock()
            self.state_lock = threading.Lock()
            self.frames = []
            self.thumbnail = None
            self.thumbnail_bounds = None
            self.thumbnail_frames = None
            self.calls = 0

        def discover(self, location, film_format, progress=None, log=None, film="negative"):
            self.calls += 1
            assert location == "usb:ls-50"
            assert film_format == "135"
            if log is not None:
                log("NKSCAN_THUMBNAIL discovering frames")
            started.set()
            assert release.wait(2)
            self.frames = [(10, 20, 30, 40)]
            self.thumbnail = np.ones((2, 3, 3), dtype=np.uint16)
            self.thumbnail_bounds = (0, 0, 100, 40)
            self.thumbnail_frames = [(4, 24, 20)]
            if progress is not None:
                progress("discover", 0, 50, 100)
            return (
                self.frames,
                self.thumbnail,
                [0],
                self.thumbnail_bounds,
                self.thumbnail_frames,
            )

    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    state.direct = Direct()

    queued = state.queue_scanner_thumbnails({"device": "usb:ls-50", "format": "135"})

    assert started.wait(2)
    assert queued["state"] in ("queued", "scanning")
    assert "result" not in queued
    release.set()
    deadline = time.monotonic() + 2
    while state.job.status()["state"] != "complete" and time.monotonic() < deadline:
        time.sleep(0.01)
    complete = state.job.status()
    state.close()

    assert state.direct.calls == 1
    assert complete["state"] == "complete"
    assert complete["result"]["frames"] == [(10, 20, 30, 40)]
    assert complete["result"]["thumbnail"] is True
    assert any("discovering frames" in line for line in complete["log"])
    assert any("bytes=50 total=100" in line for line in complete["log"])


def test_a_changed_scan_index_does_not_claim_the_earlier_scan(tmp_path):
    """Reported defect: the workaround overwrote the file at the old index."""
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    image = tmp_path / "Scan (001).tiff"
    _write_packed_frame(image)
    capture = state.project.capture_for(image)
    state.captures["old"] = {
        "id": "old",
        "path": capture,
        "image": image,
        "metadata": state.project.metadata_for(image),
        "preview": False,
        "frame": 0,
    }
    state.scanner_scan_ids[0] = "old"
    state.job.enqueue_scan = lambda options: options

    def request(scan_index):
        return {
            "scan_folder": str(tmp_path),
            "nikon_pipeline": False,
            "name_prefix": "Scan (",
            "name_digits": 3,
            "name_suffix": ")",
            "starting_index": 1,
            "frame_items": [{
                "frame": 1,
                "queued": True,
                "rect": [10, 0, 110, 40],
                "scan_index": scan_index,
                "replace_scan_capture_id": "old",
            }],
        }

    same = state.start_scan(request(1))
    moved = state.start_scan(request(2))

    assert same["frame_items"][0]["_replacement"]["capture_id"] == "old"
    assert "_replacement" not in moved["frame_items"][0]
    assert image.is_file()
    state.close()


def test_a_rescan_of_the_open_frame_opens_it_again(tmp_path):
    """User report, 2026-12-02: after a rescan "raw negative button is NOT
    working". Scan start closed the open frame and nothing opened it again."""
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    image = tmp_path / "Scan (001).tiff"
    _write_packed_frame(image)
    capture = state.project.capture_for(image)
    capture_id = state._capture_id(image)
    state.captures[capture_id] = {
        "id": capture_id,
        "path": capture,
        "image": image,
        "metadata": state.project.metadata_for(image),
        "preview": False,
        "frame": 0,
    }
    state.scanner_scan_ids[0] = capture_id
    state.active_capture_id = capture_id
    state.job.enqueue_scan = lambda options: options
    submitted = []
    state.work_queue.submit = lambda label, priority, work, **options: submitted.append(options["key"])

    started = state.start_scan({
        "scan_folder": str(tmp_path),
        "nikon_pipeline": False,
        "name_prefix": "Scan (",
        "name_digits": 3,
        "name_suffix": ")",
        "starting_index": 1,
        "frame_items": [{
            "frame": 1,
            "queued": True,
            "rect": [10, 0, 110, 40],
            "scan_index": 1,
            "replace_scan_capture_id": capture_id,
        }],
    })
    assert started["frame_items"][0]["_replacement"]["capture_id"] == capture_id
    assert state.active_capture_id is None

    # The new scan is in under the same name, so the same ID
    assert state.register_capture(capture, image=image, frame=0, scanner_result=True) == capture_id
    assert any(key.startswith("open-after-scan:") for key in submitted)
    submitted.clear()
    # Only once: a later scan of the frame, not open, opens nothing
    state.register_capture(capture, image=image, frame=0, scanner_result=True)
    assert not any(key.startswith("open-after-scan:") for key in submitted)
    state.close()


def test_a_changed_scan_index_reports_no_name_conflict(tmp_path):
    state = State(None, str(tmp_path / "missing-nkscan"), tmp_path)
    image = tmp_path / "Scan (001).tiff"
    _write_packed_frame(image)
    state.captures["old"] = {
        "id": "old",
        "path": state.project.capture_for(image),
        "image": image,
        "metadata": state.project.metadata_for(image),
        "preview": False,
        "frame": 0,
    }
    state.scanner_scan_ids[0] = "old"
    options = {
        "scan_folder": str(tmp_path),
        "name_prefix": "Scan (",
        "name_digits": 3,
        "name_suffix": ")",
        "starting_index": 1,
        "frame_items": [{
            "frame": 1,
            "scan_index": 2,
            "replace_scan_capture_id": "old",
        }],
    }

    assert state.scan_name_conflicts(options) == ()
    state.close()


def test_no_scanner_gives_a_plain_message_instead_of_an_index_error():
    """Reported: with the scanner gone, every request failed with IndexError."""
    from nkcolor_webui import scanner as scanner_module

    direct = scanner_module.DirectNkscan.__new__(scanner_module.DirectNkscan)
    direct.session = None
    direct.location = None

    class Module:
        @staticmethod
        def list_devices():
            return []

    direct.module = Module()
    with pytest.raises(RuntimeError, match="No scanner found"):
        direct._open("")


def test_thumbnail_film_pixels_leave_out_an_empty_holder_window():
    """Bare light through an empty FH-835S window must not set the stretch."""
    from nkcolor_webui.image_primitives import thumbnail_film_pixels

    thumbnail = np.zeros((20, 40, 3), dtype=np.uint16)
    thumbnail[:, :20] = (9000, 3000, 1500)  # film: base and picture
    thumbnail[:, 20:] = 16383  # an empty window, bare light
    columns = list(range(40))
    rows = list(range(20))
    frames = [(0, 0, 20, 20), (20, 0, 40, 20)]

    pixels = thumbnail_film_pixels(thumbnail, frames, columns, rows, inset=0.0)

    assert pixels.shape == (20 * 20, 3)
    assert np.all(pixels == (9000, 3000, 1500))
    empty_only = thumbnail_film_pixels(thumbnail, frames[1:], columns, rows, inset=0.0)
    assert empty_only is None


def test_thumbnail_film_pixels_keep_only_the_frames_inside_their_trim():
    from nkcolor_webui.image_primitives import thumbnail_film_pixels

    # The bright holder gaps around the film are what the trim leaves out
    thumbnail = np.full((10, 20, 3), 100, dtype=np.uint16)
    thumbnail[2:8, 4:16] = 7
    columns = list(range(0, 200, 10))          # feed addresses
    rows = list(range(90, -10, -10))           # X addresses, decreasing
    frames = [(40, 20, 160, 80)]               # columns 4..15, rows 2..7

    pixels = thumbnail_film_pixels(thumbnail, frames, columns, rows, inset=0.0)
    trimmed = thumbnail_film_pixels(thumbnail, frames, columns, rows, inset=0.1)

    assert pixels.shape == (6 * 12, 3) and np.all(pixels == 7)
    assert 0 < trimmed.shape[0] < pixels.shape[0] and np.all(trimmed == 7)
    assert thumbnail_film_pixels(thumbnail, frames, None, rows) is None
    assert thumbnail_film_pixels(thumbnail, frames, columns[:-1], rows) is None
