"""One answer to "does this capture carry complete Nikon evidence?".

Project discovery, completed scans, and the Web UI all need the same answer.
Each place had its own copy of this test, and the copies disagreed. Every
caller now reads this module.
"""

from __future__ import annotations

from typing import Mapping, Optional, Tuple

from nkcolor.nikon.pipeline import has_complete_nikon_evidence, supports_scanner_model


GENERIC_METER_WARNING = (
    "This capture used the generic meter. Exact Nikon reconstruction needs a "
    "Nikon negative meter or a captured Nikon builder record."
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
        return False, GENERIC_METER_WARNING
    return False, exact_nikon_warning(scanner_model)


__all__ = ("GENERIC_METER_WARNING", "exact_nikon_warning", "nikon_evidence")
