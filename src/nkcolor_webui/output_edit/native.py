"""Optional native kernels for the output-edit stage.

The output-edit stage runs in Python and numpy alone. Two numeric kernels can
run faster in native code: ``curve_f32`` (the monotone curve) and
``output_edit`` (three 16-bit tables plus grading offsets). Today these
kernels are in the native library that is built with nkcolor. This file is
the only place that reaches for them. Each kernel has a Python reference in
this package, and the tests prove that both give the same bytes.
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


def native_kernels() -> Optional[OutputKernels]:
    """Return the native kernels, or None when the library is not available."""
    try:
        from nkcolor.native_core import get_native_core
    except ImportError:
        return None
    return get_native_core()
