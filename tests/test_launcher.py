from pathlib import Path

import pytest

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


def test_browser_flags_are_unset_by_default():
    assert launcher.build_parser().parse_args([]).browser is None
    assert launcher.build_parser().parse_args(["--browser"]).browser is True
    assert launcher.build_parser().parse_args(["--no-browser"]).browser is False


class _Console:
    def __init__(self, tty):
        self.tty = tty

    def isatty(self):
        return self.tty


def _person_present(monkeypatch, tty=True, desktop=True):
    monkeypatch.setattr(launcher, "has_desktop_session", lambda: desktop)
    monkeypatch.setattr(launcher.sys, "stdin", _Console(tty))
    monkeypatch.delenv("NO_COLOR", raising=False)


def test_first_launch_asks_in_colour_and_saves_the_answer(tmp_path, monkeypatch, capsys):
    """User, 2026-11-13: ask on first launch, in a colour that stands out."""
    _person_present(monkeypatch)
    questions = []
    monkeypatch.setattr("builtins.input", lambda text: questions.append(text) or "n")

    assert launcher.browser_choice(None, tmp_path) is False
    assert len(questions) == 1
    assert questions[0].startswith("\033[1;33m") and questions[0].endswith("\033[0m")
    assert "default browser" in questions[0]
    assert "Delete" in capsys.readouterr().out

    # The next start uses the saved answer and does not ask again
    monkeypatch.setattr("builtins.input", lambda text: pytest.fail("asked twice"))
    assert launcher.browser_choice(None, tmp_path) is False


def test_enter_means_yes_and_other_text_asks_again(tmp_path, monkeypatch):
    _person_present(monkeypatch)
    answers = iter(["maybe", ""])
    monkeypatch.setattr("builtins.input", lambda text: next(answers))
    assert launcher.browser_choice(None, tmp_path) is True
    assert launcher.browser_choice(None, tmp_path) is True


def test_flags_decide_one_start_without_a_question(tmp_path, monkeypatch):
    _person_present(monkeypatch)
    monkeypatch.setattr("builtins.input", lambda text: pytest.fail("asked"))
    assert launcher.browser_choice(True, tmp_path) is True
    assert launcher.browser_choice(False, tmp_path) is False
    assert not (tmp_path / launcher.BROWSER_CHOICE_FILE).exists()


def test_no_question_without_a_console_or_a_desktop(tmp_path, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda text: pytest.fail("asked"))
    _person_present(monkeypatch, tty=False)
    assert launcher.browser_choice(None, tmp_path) is False
    _person_present(monkeypatch, desktop=False)
    assert launcher.browser_choice(None, tmp_path) is False
    assert not (tmp_path / launcher.BROWSER_CHOICE_FILE).exists()


def test_closed_input_opens_no_browser_and_saves_nothing(tmp_path, monkeypatch):
    _person_present(monkeypatch)

    def closed(text):
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert launcher.browser_choice(None, tmp_path) is False
    assert not (tmp_path / launcher.BROWSER_CHOICE_FILE).exists()


def test_no_color_turns_the_colour_off(tmp_path, monkeypatch):
    _person_present(monkeypatch)
    monkeypatch.setenv("NO_COLOR", "1")
    questions = []
    monkeypatch.setattr("builtins.input", lambda text: questions.append(text) or "y")
    assert launcher.browser_choice(None, tmp_path) is True
    assert "\033[" not in questions[0]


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
