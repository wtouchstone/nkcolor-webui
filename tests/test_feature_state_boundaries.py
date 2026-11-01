"""Source boundaries for feature-controller state."""

from __future__ import annotations

from pathlib import Path
import re

import pytest


APP = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
    / "app.js"
)


@pytest.mark.parametrize(
    "controller",
    ("editFeature", "editPreviewFeature", "editGeometryFeature"),
)
def test_app_does_not_read_private_feature_fields(controller):
    source = APP.read_text()
    private_access = re.compile(rf"\b{re.escape(controller)}(?:\?\.|\.)_[A-Za-z]")

    assert private_access.search(source) is None
