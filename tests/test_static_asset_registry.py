"""Every static file the page loads must be served.

Regression: the roll-negative feature added static/features/roll-negative.js
to index.html but not to the served-asset lists. The server answered 400 and
the Web UI did not load (Windows test package, 2026-10-02).
"""

import re
from pathlib import Path

from nkcolor_webui.models.http_boundaries import STATIC_ASSETS
from nkcolor_webui.routes import status

STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
REFERENCE = re.compile(r"""/static/([A-Za-z0-9_./-]+?)(?:\?[^"'\s]*)?["'\s)]""")


def _referenced(path: Path) -> set:
    return set(REFERENCE.findall(path.read_text(encoding="utf-8")))


def test_every_asset_index_html_loads_is_served():
    referenced = _referenced(STATIC / "index.html")
    assert referenced, "index.html references no static assets"
    missing = sorted(name for name in referenced if name not in STATIC_ASSETS)
    assert not missing, f"index.html loads assets the server does not serve: {missing}"


def test_every_asset_a_script_or_style_loads_is_served():
    referenced = set()
    for path in list(STATIC.rglob("*.js")) + list(STATIC.rglob("*.css")):
        referenced |= _referenced(path)
    missing = sorted(name for name in referenced if name not in STATIC_ASSETS)
    assert not missing, f"static files load assets the server does not serve: {missing}"


def test_every_served_asset_has_a_content_type_and_exists():
    types = status._STATIC_TYPES
    no_type = sorted(name for name in STATIC_ASSETS if name not in types)
    assert not no_type, f"served assets without a content type: {no_type}"
    absent = sorted(name for name in STATIC_ASSETS if not (STATIC / name).is_file())
    assert not absent, f"served assets missing from static/: {absent}"


def test_the_roll_negative_feature_script_is_served():
    assert "features/roll-negative.js" in STATIC_ASSETS
    assert "features/roll-negative.js" in status._STATIC_TYPES
