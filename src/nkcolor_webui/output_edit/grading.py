"""Tone-range color grading at 16-bit precision."""

from __future__ import annotations

from typing import Optional

import numpy as np


FS16 = 65535


def smoothstep(low: float, high: float, values: np.ndarray) -> np.ndarray:
    scaled = np.clip((values - low) / (high - low), 0.0, 1.0)
    return scaled * scaled * (3.0 - 2.0 * scaled)


def build_grading_offsets(grading: np.ndarray) -> Optional[np.ndarray]:
    controls = np.asarray(grading, dtype=np.float32).reshape(3, 2)
    if not np.any(controls[:, 1]):
        return None
    inputs = np.arange(FS16 + 1, dtype=np.float32) / FS16
    luma_weights = np.asarray((0.2126, 0.7152, 0.0722), dtype=np.float32)
    weights = (
        1.0 - smoothstep(0.0, 0.55, inputs),
        smoothstep(0.0, 0.5, inputs) * (1.0 - smoothstep(0.5, 1.0, inputs)),
        smoothstep(0.45, 1.0, inputs),
    )
    offsets = np.zeros((FS16 + 1, 3), dtype=np.float32)
    for index, weight in enumerate(weights):
        hue, amount = controls[index]
        if amount == 0.0:
            continue
        angle = np.deg2rad(float(hue))
        tint = np.cos(
            angle
            - np.asarray(
                (0.0, 2.0 * np.pi / 3.0, 4.0 * np.pi / 3.0),
                dtype=np.float32,
            )
        )
        tint -= np.dot(tint, luma_weights)
        offsets += (
            tint.reshape(1, 3)
            * weight.reshape(-1, 1)
            * np.float32(amount * 0.22 * FS16)
        )
    return np.rint(offsets).astype(np.int32)


def apply_tables_python(
    image: np.ndarray,
    tables: np.ndarray,
    grade_offsets: Optional[np.ndarray],
) -> np.ndarray:
    output = np.stack(
        [tables[channel, image[..., channel]] for channel in range(3)], axis=-1
    )
    if grade_offsets is not None:
        words = output.astype(np.uint32)
        luma = (
            words[..., 0] * np.uint32(13933)
            + words[..., 1] * np.uint32(46871)
            + words[..., 2] * np.uint32(4732)
            + np.uint32(32768)
        ) >> np.uint32(16)
        output = np.clip(
            output.astype(np.int32) + grade_offsets[luma], 0, FS16
        ).astype(np.uint16)
    return output
