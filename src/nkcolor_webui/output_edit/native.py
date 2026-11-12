"""Native kernels for the output-edit stage.

Two numeric kernels of the output-edit stage run in native code: ``curve_f32`` (the monotone curve) and
``output_edit`` (three 16-bit tables plus grading offsets). Today these
kernels are in the native library that is built with nkcolor. This file is
the only place that reaches for them. Each kernel has a Python reference in
this package, and the tests prove that both give the same bytes. The shipped
server always runs the native kernels; the references are for the tests.
"""

from __future__ import annotations

from typing import Optional, Protocol

import numpy as np


class OutputKernels(Protocol):
    def curve_f32(self, values: np.ndarray, points) -> np.ndarray: ...

    def output_edit(
        self,
        image: np.ndarray,
        tables: np.ndarray,
        grade_offsets: Optional[np.ndarray],
    ) -> np.ndarray: ...

    def lch(self, image: np.ndarray, **settings) -> np.ndarray: ...


def native_kernels(step: str) -> Optional[OutputKernels]:
    """Return the native kernels for ``step`` ("curve", "output_edit" or "lch").

    None means that a test selects the Python reference. When the native
    library did not load, this raises ``NativeCoreUnavailable``
    (2026-11-11: the server does not change to Python without a word).
    """
    from nkcolor.native_core import get_native_core

    return get_native_core(step)
