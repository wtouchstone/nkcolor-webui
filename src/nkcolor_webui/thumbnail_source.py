"""Derived raw sources used for fast edited thumbnails."""

from __future__ import annotations

import os
from pathlib import Path
import uuid

import numpy as np
import tifffile


SOURCE_NAME = "thumbnail-source.npy"


def source_path(capture: Path) -> Path:
    return Path(capture) / SOURCE_NAME


def load(capture: Path):
    path = source_path(capture)
    if not path.is_file():
        return None
    try:
        image = np.load(path, mmap_mode="r", allow_pickle=False)
    except (OSError, ValueError):
        return None
    if image.dtype != np.uint16 or image.ndim != 3 or image.shape[2] < 3:
        return None
    return image[..., :3]


def save(capture: Path, image: np.ndarray) -> Path:
    path = source_path(capture)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("wb") as stream:
            np.save(stream, np.ascontiguousarray(image, dtype=np.uint16), allow_pickle=False)
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return path


def tiff_shape(path: Path):
    with tifffile.TiffFile(path) as source:
        shape = source.pages[0].shape
    if len(shape) < 2:
        raise ValueError("the TIFF has no image shape")
    return tuple(int(value) for value in shape)
