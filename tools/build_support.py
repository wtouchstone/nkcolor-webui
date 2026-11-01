"""Shared helpers for standalone package assembly."""

from __future__ import annotations

from pathlib import Path


def remove_opencv_video_runtime(root: Path) -> list[Path]:
    """Remove OpenCV's unused FFmpeg video library from a package tree."""
    removed = []
    for path in Path(root).rglob("opencv_videoio_ffmpeg*"):
        if path.is_file():
            path.unlink()
            removed.append(path)
    return removed
