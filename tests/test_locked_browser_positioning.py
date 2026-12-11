from __future__ import annotations

import hashlib
from pathlib import Path


APP = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "app.js"
)

PROTECTED_FUNCTIONS = (
    "frameQuarterTurns",
    "frameAdjustmentLimits",
    "clampFrameAdjustment",
    "adjustedFrameRect",
    "drawFramingThumbnail",
    "previewFrame",
    "scannerFrameRequest",
    "scannerFrameTableItem",
    "createDiscoveredFrames",
    "updatePreviewJob",
    "resolveScanJobFrame",
)


def test_locked_ls50_ls5000_browser_positioning_adapter_is_unchanged():
    prefixes = tuple(
        prefix
        for name in PROTECTED_FUNCTIONS
        for prefix in (f"function {name}(", f"async function {name}(")
    )
    source = "".join(
        line
        for line in APP.read_text(encoding="utf-8").splitlines(keepends=True)
        if line.startswith(prefixes)
    ).encode()

    assert len(source.splitlines()) == len(PROTECTED_FUNCTIONS)
    assert hashlib.sha256(source).hexdigest() == (
        "30254ef624309dc8b81a74778c2d9a349eb3873c4ebc224ad309885bbe891147"
    )
