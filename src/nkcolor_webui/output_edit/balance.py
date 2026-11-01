"""RGB balance helpers for normal output edits."""

from __future__ import annotations

import numpy as np


def temperature_balance(value: float) -> np.ndarray:
    """Map one warm/cool value onto the three RGB balance values."""
    return np.asarray((0.35 * value, 0.0, -0.35 * value), dtype=np.float32)
