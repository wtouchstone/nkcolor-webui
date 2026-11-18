"""One answer to "does this capture carry complete Nikon evidence?".

Project discovery, completed scans, and the Web UI all need the same answer.
Each place had its own copy of this test, and the copies disagreed. Every
caller now reads this module.
"""

from __future__ import annotations

from typing import Mapping, Optional, Tuple

from nkcolor.nikon.pipeline import (
    MONOCHROME_NEGATIVE,
    capture_pipeline,
    has_complete_nikon_evidence,
    meter_passes_complete,
    supports_scanner_model,
)


GENERIC_METER_WARNING = (
    "This capture used the generic meter. Exact Nikon reconstruction needs a "
    "Nikon negative meter or a captured Nikon builder record."
)


# The wording waits for the user's approval (2026-11-18).
INCOMPLETE_METER_WARNING = (
    "The meter scan of this frame ended early, so exact Nikon reconstruction "
    "cannot run. This image uses pixels-only emulation. Scan the frame again."
)


def exact_nikon_warning(scanner_model: object) -> Optional[str]:
    """Explain why a captured scan cannot use the verified Nikon reconstruction."""
    if supports_scanner_model(scanner_model):
        return None
    model = str(scanner_model or "this scanner").strip()
    return (
        f"Exact Nikon reconstruction is not verified for {model}. "
        "The scanner evidence is kept, and this image uses pixels-only emulation."
    )


def nikon_evidence(manifest: object) -> Tuple[bool, Optional[str]]:
    """Return whether the capture is complete, and the text to show if not.

    The second value is ``None`` for a complete capture.
    """
    data = dict(manifest) if isinstance(manifest, Mapping) else {}
    scanner = data.get("scanner", {})
    scanner_model = scanner.get("model") if isinstance(scanner, Mapping) else None
    if has_complete_nikon_evidence(data):
        return True, None
    if supports_scanner_model(scanner_model):
        if not meter_passes_complete(data):
            return False, INCOMPLETE_METER_WARNING
        return False, GENERIC_METER_WARNING
    return False, exact_nikon_warning(scanner_model)


def nikon_note(manifest: object) -> Optional[str]:
    """The text that marks an exact Nikon capture as not validated, or None.

    User direction, 2026-11-13: a pipeline ported from Nikon's code that no
    Nikon Scan output has been compared with is marked as not validated.
    """
    data = dict(manifest) if isinstance(manifest, Mapping) else {}
    if not has_complete_nikon_evidence(data):
        return None
    pipeline = capture_pipeline(data)
    if pipeline is None or pipeline.validated:
        return None
    return (
        f"The {pipeline.name} reconstruction follows Nikon's code. It has not "
        "been compared with Nikon Scan output."
    )


def nikon_monochrome(manifest: object) -> bool:
    """Whether the exact Nikon pipeline renders this capture as a black and
    white negative, which ends in Nikon Scan's Grayscale mix (2026-11-17)."""
    data = dict(manifest) if isinstance(manifest, Mapping) else {}
    if not has_complete_nikon_evidence(data):
        return False
    pipeline = capture_pipeline(data)
    return pipeline is not None and pipeline.film == MONOCHROME_NEGATIVE


def slide_note(slide) -> str:
    """The text that marks a slide scan's Nikon slide tables as not
    validated (2026-11-13): no Nikon Scan slide output was compared."""
    return (
        f"The {slide.family.name} slide reconstruction follows Nikon's code. It "
        "has not been compared with Nikon Scan output."
    )


__all__ = (
    "GENERIC_METER_WARNING",
    "exact_nikon_warning",
    "nikon_evidence",
    "nikon_note",
    "slide_note",
)
