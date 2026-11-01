"""The scan frame card holds its controls inside the card.

Reported defect: the buttons on each scan thumbnail overflowed the card.
"""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

from browser_harness import CHROME, running_blank_browser


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    source = "\n".join(
        (STATIC / name).read_text() for name in ("glyphs.js", "frame-card.js")
    )
    stylesheet = (STATIC / "styles" / "index.css").read_text()
    parts = re.findall(r'@import url\("([^"]+)"\);', stylesheet)
    css = "\n".join((STATIC / "styles" / name).read_text() for name in parts)
    with running_blank_browser(profile_prefix="nkcolor-scan-card-") as page:
        page.evaluate(
            f"""(() => {{
              document.documentElement.innerHTML = '<head></head><body></body>';
              document.body.style.margin = '0';
              const style = document.createElement('style');
              style.textContent = {json.dumps(css)};
              document.head.append(style);
              {source}
              globalThis.makeScanCard = (width, item = {{}}, actions = []) => {{
                document.body.replaceChildren();
                const grid = document.createElement('div');
                grid.className = 'scan-frame-grid';
                Object.assign(grid.style, {{width: `${{width}}px`, display: 'block'}});
                document.body.append(grid);
                const {{FrameCard, createScanModeAdapter}} = globalThis.NkcolorFrameCard;
                const adapter = createScanModeAdapter({{
                  createMedia: () => document.createElement('img'),
                  loadImage: () => {{}},
                  action: name => actions.push(name),
                }});
                const card = new FrameCard(adapter, {{
                  key: 'scan:1', frame: 1, scanIndex: 1, queued: true, offset: -12.25,
                  offsetUnit: 'mm', interactive: true, status: 'Queued', ...item,
                }});
                grid.append(card.element);
                return card;
              }};
              globalThis.controlsFit = card => {{
                const controls = card.element.querySelector('.scan-frame-controls');
                const outer = card.element.getBoundingClientRect();
                const children = [...controls.children].map(child => {{
                  const box = child.getBoundingClientRect();
                  return {{
                    tag: child.tagName.toLowerCase(),
                    overflowsLeft: box.left < outer.left - 0.5,
                    overflowsRight: box.right > outer.right + 0.5,
                  }};
                }});
                // Two children share a row when their vertical spans overlap.
                const boxes = [...controls.children].map(child => child.getBoundingClientRect());
                const rows = boxes.reduce((count, box, index) => (
                  index && box.top >= boxes[index - 1].bottom ? count + 1 : count
                ), 1);
                return {{
                  scrollWidth: controls.scrollWidth,
                  clientWidth: controls.clientWidth,
                  cardWidth: Math.round(outer.width),
                  rows,
                  children,
                }};
              }};
            }})()"""
        )
        yield page


# The scan grid never makes a card narrower than 210px.
@pytest.mark.parametrize("width", [200, 210, 240, 320, 420])
def test_the_controls_stay_inside_the_card(browser, width):
    result = browser.evaluate(f"(() => controlsFit(makeScanCard({width})))()")

    assert result["cardWidth"] == width
    # A row wider than its box is the overflow the user reported.
    assert result["scrollWidth"] <= result["clientWidth"] + 1, result
    assert [child for child in result["children"] if child["overflowsRight"]] == []
    assert [child for child in result["children"] if child["overflowsLeft"]] == []
    # One row, always. The actions never drop below the settings.
    assert result["rows"] == 1


def test_the_card_offers_an_autofocus_button_and_an_eye_preview(browser):
    result = browser.evaluate(
        """
        (() => {
          const actions = [];
          const card = makeScanCard(220, {}, actions);
          const buttons = [...card.element.querySelectorAll('[data-frame-action]')]
            .map(node => ({
              action: node.dataset.frameAction,
              label: node.getAttribute('aria-label'),
              title: node.title,
              glyph: node.dataset.glyph || '',
              text: node.textContent.trim(),
              icon: node.classList.contains('icon-button'),
              svg: Boolean(node.querySelector('svg')),
            }));
          card.element.querySelector('[data-frame-action="autofocus"]').click();
          card.element.querySelector('[data-frame-action="preview"]').click();
          return {buttons, actions};
        })()
        """
    )

    actions = [button["action"] for button in result["buttons"]]
    assert actions == ["rotate-left", "rotate-right", "autofocus", "preview"]

    focus = result["buttons"][2]
    preview = result["buttons"][3]
    # Both come from the shared glyph source, never from inline markup.
    assert focus["glyph"] == "autofocus"
    assert preview["glyph"] == "preview"
    assert focus["text"] == "AF"
    assert focus["svg"] is False
    assert preview["text"] == ""
    assert preview["svg"] is True
    assert [focus["icon"], preview["icon"]] == [True, True]
    assert focus["label"] == "Autofocus frame 1"
    assert preview["label"] == "Preview frame 1"
    assert focus["title"] == "Run autofocus on frame 1"
    assert preview["title"] == "Scan a quick preview of frame 1"
    assert result["actions"] == ["autofocus", "preview"]


def test_a_frame_without_a_rectangle_cannot_be_focused(browser):
    result = browser.evaluate(
        """
        (() => {
          const withRect = makeScanCard(220, {focusDisabled: false});
          const enabled = withRect.element
            .querySelector('[data-frame-action="autofocus"]').disabled;
          const withoutRect = makeScanCard(220, {focusDisabled: true});
          const disabled = withoutRect.element
            .querySelector('[data-frame-action="autofocus"]').disabled;
          return {enabled, disabled};
        })()
        """
    )

    assert result == {"enabled": False, "disabled": True}


def test_the_checkbox_and_frame_number_sit_over_the_thumbnail_corners(browser):
    result = browser.evaluate(
        """
        (() => {
          const card = makeScanCard(240, {frame: 7});
          const image = card.element.querySelector('.scan-frame-image');
          const box = image.getBoundingClientRect();
          const place = selector => {
            const node = card.element.querySelector(selector);
            const own = node.getBoundingClientRect();
            return {
              inside: own.top >= box.top - 0.5 && own.bottom <= box.bottom + 0.5
                && own.left >= box.left - 0.5 && own.right <= box.right + 0.5,
              left: own.left - box.left < box.width / 2,
              top: own.top - box.top < box.height / 2,
              text: node.textContent.trim(),
              title: node.title,
            };
          };
          return {
            queue: place('[data-frame-control="queue"]'),
            index: place('[data-frame-control="scan-index"]'),
            status: place('[data-frame-role="status"]'),
            controlChildren: [...card.element
              .querySelector('.scan-frame-controls').children]
              .map(child => child.className || child.tagName.toLowerCase()),
          };
        })()
        """
    )

    assert result["queue"]["inside"] is True
    assert (result["queue"]["left"], result["queue"]["top"]) == (True, True)
    # One number, not two. The editable index is the only one.
    assert result["index"]["inside"] is True
    assert (result["index"]["left"], result["index"]["top"]) == (False, True)
    assert result["status"]["top"] is False
    assert result["controlChildren"] == ["frame-offset-control", "scan-frame-actions"]


def test_every_scan_control_explains_itself_on_hover(browser):
    result = browser.evaluate(
        """
        (() => {
          const card = makeScanCard(240, {frame: 5, status: 'Scanned'});
          const nodes = [...card.element.querySelectorAll(
            '[data-frame-control],[data-frame-action],[data-frame-role]')];
          return nodes.map(node => [
            node.dataset.frameControl || node.dataset.frameAction
              || node.dataset.frameRole,
            node.title,
          ]);
        })()
        """
    )

    assert dict(result) == {
        "status": "Frame 5 state: Scanned",
        "queue": "Include frame 5 in the next scan",
        "offset": (
            "Frame 5 offset along the film in mm."
            " nkscan centers the full frame after metering."
        ),
        "scan-index": "Output file index for frame 5",
        "rotate-left": "Rotate frame 5 left",
        "rotate-right": "Rotate frame 5 right",
        "autofocus": "Run autofocus on frame 5",
        "preview": "Scan a quick preview of frame 5",
    }
    assert all(title for _name, title in result)


def test_the_millimetre_label_is_gone(browser):
    result = browser.evaluate(
        """
        (() => {
          const card = makeScanCard(240);
          const row = card.element.querySelector('.scan-frame-controls');
          return {
            unit: card.element.querySelectorAll('.frame-offset-unit').length,
            text: row.textContent.replace(/\\s+/g, ' ').trim(),
          };
        })()
        """
    )

    assert result["unit"] == 0
    assert "mm" not in result["text"]


def test_the_rotate_buttons_use_the_same_glyphs_as_the_rest_of_the_interface(browser):
    """Reported defect: the card drew its own rotate arrows."""
    result = browser.evaluate(
        """
        (() => {
          const card = makeScanCard(240);
          const read = selector => {
            const node = card.element.querySelector(selector);
            const path = node.querySelector('svg path');
            return {
              glyph: node.dataset.glyph || '',
              icon: node.classList.contains('icon-button'),
              outline: path ? path.getAttribute('d') : node.textContent.trim(),
            };
          };
          // The crop header marks its quarter-turn buttons the same way.
          const reference = document.createElement('button');
          reference.className = 'icon-button';
          reference.dataset.glyph = 'rotateLeft';
          document.body.append(reference);
          globalThis.NkcolorGlyphs.apply(reference);
          const canonical = reference.querySelector('svg path').getAttribute('d');
          reference.remove();
          return {
            left: read('[data-frame-action="rotate-left"]'),
            right: read('[data-frame-action="rotate-right"]'),
            canonical,
          };
        })()
        """
    )

    assert result["left"] == {
        "glyph": "rotateLeft", "icon": True, "outline": result["canonical"],
    }
    assert result["right"]["glyph"] == "rotateRight"
    assert result["right"]["icon"] is True
    # A drawn outline, like the flip pair, not a typed arrow.
    assert result["canonical"].startswith("M")


def test_the_queue_box_and_the_index_box_share_one_line(browser):
    """Reported defect: the index box did not line up with the checkbox."""
    result = browser.evaluate(
        """
        (() => {
          const card = makeScanCard(240, {frame: 7, scanIndex: 12});
          const bar = card.element.querySelector('.scan-frame-topbar');
          const middle = node => {
            const box = node.getBoundingClientRect();
            return Math.round((box.top + box.bottom) / 2 * 100) / 100;
          };
          const queue = card.element.querySelector('[data-frame-control="queue"]');
          const index = card.element.querySelector('[data-frame-control="scan-index"]');
          const image = card.element.querySelector('.scan-frame-image')
            .getBoundingClientRect();
          const queueBox = queue.getBoundingClientRect();
          const indexBox = index.getBoundingClientRect();
          return {
            sameLine: Math.abs(middle(queue) - middle(index)) <= 0.5,
            queueGap: Math.round(queueBox.left - image.left),
            indexGap: Math.round(image.right - indexBox.right),
            topGap: [Math.round(bar.getBoundingClientRect().top - image.top)],
            indexValue: index.value,
            indexFits: index.scrollWidth <= index.clientWidth + 1,
          };
        })()
        """
    )

    assert result["sameLine"] is True
    # Equal insets from each edge of the thumbnail.
    assert result["queueGap"] == result["indexGap"] == 7
    assert result["topGap"] == [7]
    assert result["indexValue"] == "12"
    assert result["indexFits"] is True


def test_an_unchecked_frame_shows_no_output_index(browser):
    """User direction 2026-10-30: an unchecked frame takes no number."""
    result = browser.evaluate(
        """(() => {
          const card = makeScanCard(300, {queued: false, scanIndex: '', scanIndexDisabled: true});
          const input = card.element.querySelector('[data-frame-control="scan-index"]');
          const unchecked = {value: input.value, disabled: input.disabled, title: input.title};
          card.update({key: 'scan:1', frame: 1, scanIndex: 4, queued: true, interactive: true, status: 'Queued'});
          return {unchecked, checked: {value: input.value, disabled: input.disabled, title: input.title}};
        })()"""
    )

    assert result["unchecked"] == {"value": "", "disabled": True, "title": ""}
    assert result["checked"] == {"value": "4", "disabled": False, "title": "Output file index for frame 1"}
