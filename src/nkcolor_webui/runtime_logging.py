"""Runtime log paths and standard logging setup."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import sys
from typing import Optional


def default_log_path() -> Path:
    override = os.environ.get("NKCOLOR_CRASH_LOG", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / "Pictures" / "nkcolor" / "logs" / "nkcolor-server.log"


def configure_logging(path: Optional[Path] = None) -> Path:
    log_path = Path(path or default_log_path()).expanduser()
    level_name = os.environ.get("NKCOLOR_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s.%(msecs)03d %(levelname)s %(threadName)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    root = logging.getLogger("nkcolor")
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(formatter)
    root.addHandler(stream)

    # The Windows launcher already mirrors stdout and stderr to this file.
    # Source launches need their own file handler.
    if not os.environ.get("NKCOLOR_CRASH_LOG", "").strip():
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.unlink(missing_ok=True)
        file_handler = logging.FileHandler(log_path, mode="w", encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    return log_path
