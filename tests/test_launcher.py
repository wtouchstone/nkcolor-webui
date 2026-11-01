from pathlib import Path

from nkcolor_webui import launcher


def test_default_library_uses_override(monkeypatch):
    monkeypatch.setenv("NKCOLOR_DATA_DIR", "/tmp/nkcolor-data")
    assert launcher.default_library() == Path("/tmp/nkcolor-data")


def test_server_urls_include_loopback_and_lan(monkeypatch):
    monkeypatch.setattr(launcher, "lan_addresses", lambda: ["10.0.0.7", "192.168.1.20"])
    assert launcher.server_urls("0.0.0.0", 8765) == [
        "http://127.0.0.1:8765/",
        "http://10.0.0.7:8765/",
        "http://192.168.1.20:8765/",
    ]


def test_server_urls_respect_specific_host():
    assert launcher.server_urls("10.0.0.9", 9000) == ["http://10.0.0.9:9000/"]


def test_source_tree_finds_release_nkscan():
    path = Path(launcher.bundled_nkscan())
    assert path.name in ("nkscan", "nkscan.exe")


def test_browser_launch_is_opt_in():
    assert launcher.build_parser().parse_args([]).browser is False
    assert launcher.build_parser().parse_args(["--browser"]).browser is True


def test_shared_data_and_roll_folders_are_separate_options():
    args = launcher.build_parser().parse_args([
        "--data-folder", "/tmp/nkcolor-data", "--project", "/tmp/roll",
    ])
    assert args.data_folder == Path("/tmp/nkcolor-data")
    assert args.project == Path("/tmp/roll")


def test_acceleration_results_are_printed(capsys):
    class Native:
        cpu_threads = 6

    launcher.print_acceleration_results(
        Native(),
        {
            "fingerprint": {"gpu": "Test GPU", "gpu_compute": True},
            "operations": {
                "rgb16_lut": {
                    "backend": "gpu",
                    "minimum_pixels": 1_048_576,
                    "samples": [
                        {
                            "pixels": 1_048_576,
                            "cpu_ms": 2.5,
                            "gpu_ms": 1.25,
                            "exact": True,
                        }
                    ],
                },
                "rgb16_to_rgb8": {
                    "backend": "cpu",
                    "minimum_pixels": None,
                    "samples": [],
                },
            },
        },
    )

    output = capsys.readouterr().out
    assert "CPU threads: 6" in output
    assert "GPU: Test GPU" in output
    assert "CPU 2.500 ms, GPU 1.250 ms, exact yes" in output
    assert "16-bit color table selected: GPU from 1,048,576 pixels" in output
    assert "16-bit to 8-bit conversion selected: CPU" in output


def test_acceleration_results_explain_unsupported_gpu(capsys):
    class Native:
        cpu_threads = 4

    launcher.print_acceleration_results(
        Native(),
        {
            "fingerprint": {"gpu": "Old Intel GPU", "gpu_compute": False},
            "operations": {
                "rgb16_lut": {
                    "backend": "cpu",
                    "minimum_pixels": None,
                    "samples": [],
                }
            },
        },
    )

    output = capsys.readouterr().out
    assert "GPU: Old Intel GPU (compute shaders unavailable)" in output
    assert "16-bit color table selected: CPU" in output
