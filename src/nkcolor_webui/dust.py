"""Dust-removal selection for nkscan acquisitions."""

from __future__ import annotations

import re
from typing import Dict, Mapping


MODES = ("during_scan", "after_scan", "optical_ml", "none")


def nkscan_dust_supported(scanner_model: object) -> bool:
    """Return whether nkscan has a dust profile for the scanner."""
    compact = re.sub(r"[^A-Z0-9]", "", str(scanner_model).upper())
    return any(
        name in compact
        for name in (
            "LS50",
            "LS5000",
            "LS8000",
            "LS9000",
            "COOLSCANVED",
            "SUPERCOOLSCAN5000ED",
            "SUPERCOOLSCAN8000ED",
            "SUPERCOOLSCAN9000ED",
        )
    )


def selected_mode(options: Mapping[str, object]) -> str:
    """Return the one infrared and dust-removal mode."""
    value = options.get("ir_dust_removal")
    if value is None:
        # Accept an old request while saved settings migrate to the new field.
        driver = str(options.get("dust_driver", "")).lower()
        if not any(key in options for key in ("dust_driver", "clean", "infrared")):
            value = "during_scan"
        elif driver == "nkscan" or bool(options.get("clean", False)):
            value = "during_scan"
        elif bool(options.get("infrared", False)):
            value = "after_scan"
        else:
            value = "none"
    mode = str(value).lower()
    if mode not in MODES:
        raise ValueError(f"unknown IR dust-removal mode: {mode}")
    return mode


def prepare_scan_options(
    options: Mapping[str, object], preview: bool = False
) -> Dict[str, object]:
    """Set the nkscan flags required by the selected infrared mode."""
    result = dict(options)
    mode = selected_mode(result)
    result["ir_dust_removal"] = mode
    result["clean"] = mode == "during_scan"
    # nkscan always captures IR internally while it cleans. --ir means retain
    # the plane, so after-scan and optical (ML) with capture IR checked set it.
    result["infrared"] = mode == "after_scan" or (
        mode == "optical_ml" and bool(result.get("optical_capture_ir", False))
    )
    if mode == "optical_ml":
        result["optical_dust_detect"] = True
    result.pop("dust_driver", None)
    result.pop("preview_dust", None)
    return result
