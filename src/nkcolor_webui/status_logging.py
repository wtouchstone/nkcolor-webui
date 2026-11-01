"""Compact, searchable status records for important application operations."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Mapping


def _safe_value(value: object) -> object:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Path):
        return value.name
    if isinstance(value, str):
        return value[:500]
    if isinstance(value, Mapping):
        return {
            str(key)[:80]: _safe_value(item)
            for key, item in list(value.items())[:40]
        }
    if isinstance(value, (list, tuple)):
        return [_safe_value(item) for item in value[:40]]
    return str(value)[:500]


def status_line(operation: str, stage: str, **details: object) -> str:
    """Build one bounded JSON status record."""
    fields = {"stage": str(stage)[:80]}
    fields.update({str(key)[:80]: _safe_value(value) for key, value in details.items()})
    return f"{str(operation)[:80]} {json.dumps(fields, sort_keys=True, separators=(',', ':'))}"


def log_status(
    logger: logging.Logger,
    operation: str,
    stage: str,
    *,
    level: int = logging.INFO,
    **details: object,
) -> str:
    """Write one high-level status record and return the rendered line."""
    line = status_line(operation, stage, **details)
    logger.log(level, "%s", line)
    return line
