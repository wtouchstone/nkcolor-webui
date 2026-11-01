"""Real-browser checks for the shared interface glyph catalog."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


def test_catalog_renders_text_svg_static_elements_and_css_values():
    source = (STATIC / "glyphs.js").read_text()
    with running_browser(wait_for_app=False) as page:
        page.call("Page.navigate", {"url": "about:blank"})
        page.wait_for("document.readyState === 'complete'")
        result = page.evaluate(
            f"""
            (() => {{
              document.body.innerHTML='<button data-glyph="rotateLeft"></button>';
              (0, eval)({json.dumps(source)});
              const staticButton=document.querySelector('button');
              const dynamicButton=document.createElement('button');
              NkcolorGlyphs.render(dynamicButton,'flipHorizontal');
              return {{
                frozen:Object.isFrozen(NkcolorGlyphs)&&Object.isFrozen(NkcolorGlyphs.GLYPHS),
                rotateLeft:NkcolorGlyphs.path('rotateLeft'),
                rotateRight:NkcolorGlyphs.path('rotateRight'),
                staticText:staticButton.querySelector('path').getAttribute('d'),
                svgPath:dynamicButton.querySelector('path').getAttribute('d'),
                disclosure:getComputedStyle(document.documentElement)
                  .getPropertyValue('--glyph-disclosure-closed'),
              }};
            }})()
            """
        )
    assert result == {
        "frozen": True,
        # Rotation is a drawn outline, like the flip pair.
        "rotateLeft": "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5",
        "rotateRight": "M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8M21 3v5h-5",
        "staticText": "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5",
        "svgPath": "M12 3v18M9 6 4 12l5 6V6Zm6 0 5 6-5 6V6Z",
        "disclosure": '"▾"',
    }


def test_full_page_resolves_every_declared_static_glyph():
    with running_browser() as page:
        result = page.evaluate(
            """
            (() => ({
              scriptBeforeApp:[...document.scripts].findIndex(item=>item.src.endsWith('/glyphs.js'))
                < [...document.scripts].findIndex(item=>item.src.endsWith('/app.js')),
              unresolved:[...document.querySelectorAll('[data-glyph]')]
                .filter(item=>!NkcolorGlyphs.GLYPHS[item.dataset.glyph]
                  || (!item.textContent && !item.querySelector('svg')))
                .map(item=>item.dataset.glyph),
              rotate:[document.querySelector('#rotateCcw svg path').getAttribute('d'),
                document.querySelector('#rotateCw svg path').getAttribute('d')],
              labels:[document.querySelector('#rotateCcw').getAttribute('aria-label'),
                document.querySelector('#rotateCw').getAttribute('aria-label')],
            }))()
            """
        )
    assert result == {
        "scriptBeforeApp": True,
        "unresolved": [],
        "rotate": [
            "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5",
            "M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8M21 3v5h-5",
        ],
        "labels": ["Rotate counterclockwise", "Rotate clockwise"],
    }
