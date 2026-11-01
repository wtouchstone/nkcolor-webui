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
        "ccb84ab6059ef9a9e0d750973a3809decd3fbe261395e6e22b1a80e3da4c2a5c"
    )
