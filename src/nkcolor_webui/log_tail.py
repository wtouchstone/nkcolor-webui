"""Read the end of a growing text log for the diagnostic routes.

A developer on another machine reads the server log and the trace over the
network while the server writes them (user request, 2026-11-10). A first
read asks for the last lines. Each later read passes the offset that the
previous reply gave, and gets the lines written since then.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

#: Lines in a reply when the request does not name a number.
DEFAULT_LINES = 200
#: The most lines one reply holds.
MAX_LINES = 5000
#: The most bytes one reply holds, so one request cannot send a whole large file.
MAX_BYTES = 2 * 1024 * 1024
_CHUNK = 64 * 1024


@dataclass(frozen=True)
class LogTail:
    """Lines from a log file and the offset where the next read starts."""

    body: bytes
    #: The byte offset after the last line in ``body``. Pass it as ``since``.
    offset: int
    #: The size of the file when it was read.
    size: int
    #: True when ``since`` was past the end of the file, so the read started
    #: at the beginning. A new or restarted file causes this.
    reset: bool = False


def read_tail(path: Path, lines: int = DEFAULT_LINES, since: Optional[int] = None) -> LogTail:
    """Read the last ``lines`` lines, or the first ``lines`` lines after ``since``.

    A read from ``since`` returns only complete lines. A line that the server
    is still writing waits for the next read.
    """
    count = max(1, min(MAX_LINES, int(lines)))
    with Path(path).open("rb") as stream:
        stream.seek(0, 2)
        size = stream.tell()
        if since is None:
            return LogTail(_last_lines(stream, size, count), size, size)
        reset = int(since) > size
        start = 0 if reset else max(0, int(since))
        stream.seek(start)
        data = stream.read(min(size - start, MAX_BYTES))
    parts = data.splitlines(keepends=True)
    kept = []
    for part in parts[:count]:
        if not part.endswith(b"\n"):
            break
        kept.append(part)
    if not kept and parts and len(data) >= MAX_BYTES:
        # One line is longer than the byte limit: send that part of it
        kept = [parts[0]]
    body = b"".join(kept)
    return LogTail(body, start + len(body), size, reset)


def _last_lines(stream, size: int, count: int) -> bytes:
    position = size
    data = b""
    while position > 0 and data.count(b"\n") <= count and len(data) < MAX_BYTES:
        step = min(_CHUNK, position)
        position -= step
        stream.seek(position)
        data = stream.read(step) + data
    parts = data.splitlines(keepends=True)
    if position > 0 and parts:
        # The first part can begin in the middle of a line
        parts = parts[1:]
    kept = parts[-count:]
    total = 0
    for index in range(len(kept) - 1, -1, -1):
        total += len(kept[index])
        if total > MAX_BYTES:
            kept = kept[index + 1:]
            break
    return b"".join(kept)


__all__ = ("DEFAULT_LINES", "LogTail", "MAX_BYTES", "MAX_LINES", "read_tail")
