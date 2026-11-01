from pathlib import Path
import logging

from nkcolor_webui.runtime_logging import configure_logging, default_log_path
from nkcolor_webui.status_logging import status_line


def test_default_log_is_under_pictures(monkeypatch, tmp_path):
    monkeypatch.delenv("NKCOLOR_CRASH_LOG", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    assert default_log_path() == tmp_path / "Pictures" / "nkcolor" / "logs" / "nkcolor-server.log"


def test_logging_creates_the_requested_file(monkeypatch, tmp_path):
    monkeypatch.delenv("NKCOLOR_CRASH_LOG", raising=False)
    path = tmp_path / "logs" / "server.log"
    path.parent.mkdir()
    path.write_text("old run\n")

    configured = configure_logging(path)
    logging.getLogger("nkcolor.test").info("startup message")

    assert configured == path
    assert path.is_file()
    text = path.read_text()
    assert "old run" not in text
    assert "INFO" in text
    assert "nkcolor.test startup message" in text


def test_status_line_is_searchable_json_and_bounds_external_text():
    line = status_line(
        "NKCOLOR_IMAGE_OPEN",
        "failed",
        capture_id="frame-a",
        error="x" * 900,
    )

    prefix, payload = line.split(" ", 1)
    assert prefix == "NKCOLOR_IMAGE_OPEN"
    assert '"stage":"failed"' in payload
    assert '"capture_id":"frame-a"' in payload
    assert len(payload) < 700
