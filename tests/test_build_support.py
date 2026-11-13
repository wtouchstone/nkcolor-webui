from pathlib import Path

from tools.build_support import remove_opencv_video_runtime


def test_video_runtime_pruning_keeps_non_video_opencv_files(tmp_path):
    video = tmp_path / "cv2" / "opencv_videoio_ffmpeg4110_64.dll"
    core = tmp_path / "cv2" / "cv2.pyd"
    video.parent.mkdir()
    video.write_bytes(b"video")
    core.write_bytes(b"core")

    removed = remove_opencv_video_runtime(tmp_path)

    assert removed == [video]
    assert not video.exists()
    assert core.exists()


def test_windows_build_sources_do_not_package_external_openice():
    root = Path(__file__).resolve().parents[1]
    sources = "\n".join(
        (root / path).read_text()
        for path in (
            "tools/build_windows_test.py",
            "tools/build_standalone.py",
            "packaging/windows-launcher/src/main.rs",
            "packaging/windows-onefile/src/main.rs",
        )
    ).lower()

    assert "openice" not in sources
    assert "remove_opencv_video_runtime" in sources


def test_standalone_only_requires_the_windows_video_runtime_on_windows():
    source = (
        Path(__file__).resolve().parents[1] / "tools" / "build_standalone.py"
    ).read_text()

    assert 'if os.name == "nt" and not removed_video:' in source


def test_windows_launchers_replace_the_previous_server_log():
    root = Path(__file__).resolve().parents[1]
    for path in (
        "packaging/windows-launcher/src/main.rs",
        "packaging/windows-onefile/src/main.rs",
    ):
        source = (root / path).read_text()
        assert "fs::remove_file(&log_path)" in source
        assert ".truncate(true)" in source
        assert ".append(true)" not in source


def test_windows_launchers_disable_quick_edit_before_starting_server():
    root = Path(__file__).resolve().parents[1]
    for path in (
        "packaging/windows-launcher/src/main.rs",
        "packaging/windows-onefile/src/main.rs",
    ):
        source = (root / path).read_text()
        setup = source.index("match disable_console_quick_edit()")
        spawn = source.index(".spawn()")

        assert "ENABLE_EXTENDED_FLAGS" in source
        assert "& !ENABLE_QUICK_EDIT_MODE" in source
        assert setup < spawn


def test_windows_launchers_turn_on_console_colour_before_starting_server():
    """The first-launch question is in colour (2026-11-13)."""
    root = Path(__file__).resolve().parents[1]
    for path in (
        "packaging/windows-launcher/src/main.rs",
        "packaging/windows-onefile/src/main.rs",
    ):
        source = (root / path).read_text()
        setup = source.index("if let Err(error) = enable_console_colour()")
        spawn = source.index(".spawn()")

        assert "mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING" in source
        assert setup < spawn
