"""Real-browser behavior checks for the shared FrameCard primitive."""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    with running_browser() as page:
        page.evaluate(
            """
            (async () => {
              if (globalThis.NkcolorFrameCard) return;
              const glyphs = await fetch('/static/glyphs.js').then(response => response.text());
              (0, eval)(glyphs);
              const source = await fetch('/static/frame-card.js').then(response => response.text());
              (0, eval)(source);
            })()
            """
        )
        yield page


def test_each_mode_renders_and_routes_its_current_events(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter, createEditModeAdapter,
            createPrecalModeAdapter} = globalThis.NkcolorFrameCard;
          const events = [];
          const action = (name, item, value) => events.push([name, item.key, value ?? null]);
          const loadImage = (image, source) => { image.dataset.loaded = source; };
          const host = document.createElement('div');
          document.body.append(host);

          const scan = new FrameCard(createScanModeAdapter({action, loadImage}), {
            key: 'frame:1', frame: 1, queued: true, offset: 4,
            image: {source: 'scan-one', alt: 'Frame 1'}, status: 'Queued',
          });
          const edit = new FrameCard(createEditModeAdapter({action, loadImage}), {
            key: 'capture:a', captureId: 'a', active: true, selected: true,
            image: {source: 'edit-a', alt: ''}, caption: 'Frame A', interactive: true,
          });
          const precal = new FrameCard(createPrecalModeAdapter({action, loadImage}), {
            key: 'capture:b', captureId: 'b', image: {source: 'precal-b', alt: 'Frame B'},
            caption: 'Frame B', interactive: true,
          });
          host.append(scan.element, edit.element, precal.element);

          const queue = scan.element.querySelector('[data-frame-control="queue"]');
          queue.checked = false;
          queue.dispatchEvent(new Event('change', {bubbles: true}));
          const offset = scan.element.querySelector('[data-frame-control="offset"]');
          offset.value = '9';
          offset.dispatchEvent(new Event('input', {bubbles: true}));
          scan.element.querySelector('[data-frame-action="rotate-left"]').click();
          scan.element.querySelector('[data-frame-action="preview"]').click();
          scan.element.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true}));
          edit.element.querySelector('[data-frame-role="caption"]').click();
          edit.element.querySelector('[data-frame-action="toggle-selection"]').click();
          edit.element.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}));
          edit.element.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true}));
          precal.element.querySelector('[data-frame-role="caption"]').click();
          precal.element.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true}));

          const answer = {
            frozen: Object.isFrozen(globalThis.NkcolorFrameCard),
            scanClass: scan.element.className,
            scanStatus: scan.element.querySelector('[data-frame-role="status"]').textContent,
            scanImage: scan.element.querySelector('img').dataset.loaded,
            editClass: edit.element.className,
            editCaption: edit.element.querySelector('[data-frame-role="caption"]').textContent,
            precalClass: precal.element.className,
            precalCaption: precal.element.querySelector('[data-frame-role="caption"]').textContent,
            events,
          };
          scan.dispose(); edit.dispose(); precal.dispose(); host.remove();
          return answer;
        })()
        """
    )

    assert result["frozen"] is True
    assert result["scanClass"] == "scan-frame-card selected"
    assert result["scanStatus"] == "Queued"
    assert result["scanImage"] == "scan-one"
    assert result["editClass"] == "edit-frame-card active batch-selected"
    assert result["editCaption"] == "Frame A"
    assert result["precalClass"] == "precalibration-card"
    assert result["precalCaption"] == "Frame B"
    assert result["events"] == [
        ["queue", "frame:1", False],
        ["offset-input", "frame:1", "9"],
        ["rotate-left", "frame:1", None],
        ["preview", "frame:1", None],
        ["context", "frame:1", None],
        ["activate", "capture:a", None],
        ["toggle-selection", "capture:a", None],
        ["activate", "capture:a", None],
        ["context", "capture:a", None],
        ["activate", "capture:b", None],
    ]


def test_updates_reuse_nodes_preserve_focus_and_replace_image_content(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const loads = [], releases = [];
          const card = new FrameCard(createScanModeAdapter({
            loadImage: (image, source) => { loads.push(source); image.dataset.loaded = source; },
            releaseImage: image => releases.push(image.dataset.loaded),
          }), {
            key: 'frame:2', frame: 2, queued: true, offset: 2,
            image: {source: 'first', alt: 'Frame 2'}, status: 'Queued',
          });
          document.body.append(card.element);
          const element = card.element;
          const image = element.querySelector('img');
          const offset = element.querySelector('[data-frame-control="offset"]');
          offset.focus();
          offset.value = '17';
          card.update({
            key: 'frame:2', frame: 2, queued: false, offset: 9,
            image: {source: 'second', alt: 'Updated frame 2'}, status: 'Complete',
          });
          const focusedValue = offset.value;
          const focused = document.activeElement === offset;
          offset.blur();
          card.update({
            key: 'frame:2', frame: 2, queued: false, offset: 9,
            image: {source: 'second', alt: 'Updated frame 2'}, status: 'Complete',
          });
          const answer = {
            sameCard: element === card.element,
            sameImage: image === element.querySelector('img'),
            sameOffset: offset === element.querySelector('[data-frame-control="offset"]'),
            focused,
            focusedValue,
            settledValue: offset.value,
            source: image.dataset.loaded,
            alt: image.alt,
            status: element.querySelector('[data-frame-role="status"]').textContent,
            selected: element.classList.contains('selected'),
            loads,
            releasesBeforeDispose: releases.slice(),
          };
          card.dispose();
          answer.releasesAfterDispose = releases.slice();
          answer.connected = element.isConnected;
          return answer;
        })()
        """
    )

    assert result == {
        "sameCard": True,
        "sameImage": True,
        "sameOffset": True,
        "focused": True,
        "focusedValue": "17",
        "settledValue": "9",
        "source": "second",
        "alt": "Updated frame 2",
        "status": "Complete",
        "selected": False,
        "loads": ["first", "second"],
        "releasesBeforeDispose": [],
        "releasesAfterDispose": ["second"],
        "connected": False,
    }


def test_pending_and_warning_updates_keep_the_card_identity(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = globalThis.NkcolorFrameCard;
          const card = new FrameCard(createEditModeAdapter(), {
            key: 'capture:pending', captureId: 'pending', preparing: true,
            placeholder: {text: '…', className: 'edit-frame-placeholder preparing'},
            caption: 'Pending · Preparing', interactive: false,
          });
          document.body.append(card.element);
          const element = card.element;
          card.update({
            key: 'capture:pending', captureId: 'pending', unreadable: true,
            placeholder: {text: '!', className: 'edit-frame-placeholder unreadable'},
            caption: 'Pending · Could not open', warning: 'Could not open', interactive: false,
          });
          const answer = {
            same: card.element === element,
            className: element.className,
            tabIndex: element.tabIndex,
            placeholder: element.querySelector('[data-frame-role="placeholder"]').textContent,
            caption: element.querySelector('[data-frame-role="caption"]').textContent,
            warning: element.querySelector('[data-frame-role="warning"]').title,
          };
          card.dispose();
          return answer;
        })()
        """
    )

    assert result == {
        "same": True,
        "className": "edit-frame-card unreadable",
        "tabIndex": -1,
        "placeholder": "!",
        "caption": "Pending · Could not open",
        "warning": "Could not open",
    }


def test_interactive_edit_card_can_hide_its_selection_control(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = globalThis.NkcolorFrameCard;
          const actions = [];
          const card = new FrameCard(createEditModeAdapter({
            action: name => actions.push(name),
          }), {
            key: 'frame:pending', caption: 'Frame 1 · Queued',
            interactive: true, selectable: false,
          });
          document.body.append(card.element);
          const selector = card.element.querySelector('[data-frame-action="toggle-selection"]');
          const initial = {
            tabIndex: card.element.tabIndex,
            hidden: selector.hidden,
            disabled: selector.disabled,
          };
          card.element.querySelector('[data-frame-role="caption"]').click();
          selector.click();
          card.update({
            key: 'frame:pending', caption: 'Frame 1 · Complete',
            interactive: true, selectable: true,
          });
          const selectable = {hidden: selector.hidden, disabled: selector.disabled};
          selector.click();
          card.dispose();
          return {initial, selectable, actions};
        })()
        """
    )

    assert result == {
        "initial": {"tabIndex": 0, "hidden": True, "disabled": True},
        "selectable": {"hidden": False, "disabled": False},
        "actions": ["activate", "toggle-selection"],
    }


def test_canvas_media_reuses_its_node_and_can_change_back_to_an_image(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const loads = [], releases = [];
          const card = new FrameCard(createScanModeAdapter({
            loadImage: (media, source, item) => {
              loads.push([media.localName, source ?? null, item.image.version ?? null]);
              media.dataset.rendered = String(item.image.version ?? source);
            },
            releaseImage: media => releases.push([media.localName, media.dataset.rendered]),
          }), {
            key: 'frame:canvas', frame: 3, status: 'Ready',
            image: {kind: 'canvas', version: 1, alt: 'Frame 3'},
          });
          document.body.append(card.element);
          const canvas = card.element.querySelector('canvas');
          card.update({
            key: 'frame:canvas', frame: 3, status: 'Adjusted',
            image: {kind: 'canvas', version: 2, alt: 'Adjusted frame 3'},
          });
          const reusedCanvas = canvas === card.element.querySelector('canvas');
          const canvasRole = canvas.getAttribute('role');
          const canvasLabel = canvas.getAttribute('aria-label');
          card.update({
            key: 'frame:canvas', frame: 3, status: 'Preview',
            image: {kind: 'image', source: 'preview-3', alt: 'Preview frame 3'},
          });
          const image = card.element.querySelector('img');
          const answer = {
            reusedCanvas,
            canvasRole,
            canvasLabel,
            canvasRemoved: !canvas.isConnected,
            imageAlt: image.alt,
            loads,
            releasesBeforeDispose: releases.slice(),
          };
          card.dispose();
          answer.releasesAfterDispose = releases.slice();
          return answer;
        })()
        """
    )

    assert result == {
        "reusedCanvas": True,
        "canvasRole": "img",
        "canvasLabel": "Adjusted frame 3",
        "canvasRemoved": True,
        "imageAlt": "Preview frame 3",
        "loads": [
            ["canvas", None, 1],
            ["canvas", None, 2],
            ["img", "preview-3", None],
        ],
        "releasesBeforeDispose": [["canvas", "2"]],
        "releasesAfterDispose": [["canvas", "2"], ["img", "preview-3"]],
    }


def test_forced_update_repaints_a_canvas_with_the_same_version(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const loads = [];
          const item = {
            key: 'frame:canvas-retry', frame: 4, status: 'Ready',
            image: {kind: 'canvas', version: 'strip-1', alt: 'Frame 4'},
          };
          const card = new FrameCard(createScanModeAdapter({
            loadImage: (_media, _source, value) => loads.push(value.image.version),
          }), item);
          card.update(item);
          card.update(item, undefined, {forceCanvas: true});
          return {loads, sameCanvas: card.element.querySelectorAll('canvas').length === 1};
        })()
        """
    )

    assert result == {"loads": ["strip-1", "strip-1"], "sameCanvas": True}


def test_queue_pointer_and_keyboard_actions_end_once_without_global_listeners(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const actions = [], captures = [], releases = [];
          const originalAdd = window.addEventListener;
          let globalAdds = 0;
          window.addEventListener = function (...args) {
            globalAdds += 1;
            return originalAdd.apply(this, args);
          };
          const card = new FrameCard(createScanModeAdapter({
            action: (name, item, value, event) => actions.push([name, event?.type ?? null]),
          }), {key: 'frame:queue', frame: 4, queued: true, status: 'Queued'});
          window.addEventListener = originalAdd;
          document.body.append(card.element);
          const queue = card.element.querySelector('[data-frame-control="queue"]');
          const held = new Set();
          queue.setPointerCapture = pointerId => { held.add(pointerId); captures.push(pointerId); };
          queue.hasPointerCapture = pointerId => held.has(pointerId);
          queue.releasePointerCapture = pointerId => { held.delete(pointerId); releases.push(pointerId); };

          queue.dispatchEvent(new PointerEvent('pointerdown', {pointerId: 11, button: 0}));
          queue.dispatchEvent(new PointerEvent('pointerup', {pointerId: 12, button: 0}));
          queue.dispatchEvent(new PointerEvent('pointercancel', {pointerId: 11}));
          queue.dispatchEvent(new PointerEvent('lostpointercapture', {pointerId: 11}));

          queue.dispatchEvent(new PointerEvent('pointerdown', {pointerId: 21, button: 0}));
          held.delete(21);
          queue.dispatchEvent(new PointerEvent('lostpointercapture', {pointerId: 21}));

          queue.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', bubbles: true}));
          queue.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', repeat: true, bubbles: true}));
          queue.dispatchEvent(new FocusEvent('blur'));
          queue.dispatchEvent(new KeyboardEvent('keyup', {key: ' ', bubbles: true}));

          queue.dispatchEvent(new PointerEvent('pointerdown', {pointerId: 31, button: 0}));
          card.dispose();
          queue.dispatchEvent(new PointerEvent('pointerup', {pointerId: 31, button: 0}));
          return {actions, captures, releases, held: Array.from(held), globalAdds};
        })()
        """
    )

    assert result == {
        "actions": [
            ["queue-begin", "pointerdown"],
            ["queue-end", "pointercancel"],
            ["queue-begin", "pointerdown"],
            ["queue-end", "lostpointercapture"],
            ["queue-begin", "keydown"],
            ["queue-end", "blur"],
            ["queue-begin", "pointerdown"],
            ["queue-end", None],
        ],
        "captures": [11, 21, 31],
        "releases": [11, 31],
        "held": [],
        "globalAdds": 0,
    }


def test_disposal_stops_event_routing_and_runs_adapter_cleanup(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = globalThis.NkcolorFrameCard;
          const actions = [], disposed = [];
          const card = new FrameCard(createEditModeAdapter({
            action: name => actions.push(name),
            dispose: item => disposed.push(item.key),
          }), {
            key: 'capture:dispose', captureId: 'dispose', caption: 'Dispose', interactive: true,
          });
          document.body.append(card.element);
          const element = card.element;
          card.dispose();
          element.click();
          element.dispatchEvent(new KeyboardEvent('keydown', {key: ' ', bubbles: true}));
          element.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true}));
          return {actions, disposed, connected: element.isConnected};
        })()
        """
    )

    assert result == {
        "actions": [],
        "disposed": ["capture:dispose"],
        "connected": False,
    }


def test_thirty_eight_item_update_creates_no_new_nodes(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = globalThis.NkcolorFrameCard;
          const host = document.createElement('div');
          document.body.append(host);
          const original = document.createElement.bind(document);
          let created = 0;
          document.createElement = (...args) => { created += 1; return original(...args); };
          const adapter = createEditModeAdapter({loadImage: (image, source) => { image.dataset.loaded = source; }});
          const cards = Array.from({length: 38}, (_, index) => new FrameCard(adapter, {
            key: `capture:${index}`, captureId: String(index), caption: `Frame ${index + 1}`,
            image: {source: `one-${index}`, alt: ''}, interactive: true, selected: index % 2 === 0,
          }));
          host.append(...cards.map(card => card.element));
          const initialCreated = created;
          const elements = cards.map(card => card.element);
          created = 0;
          cards.forEach((card, index) => card.update({
            key: `capture:${index}`, captureId: String(index), caption: `Updated ${index + 1}`,
            image: {source: `two-${index}`, alt: ''}, interactive: true, selected: index % 2 !== 0,
          }));
          const answer = {
            count: cards.length,
            initialCreated,
            updateCreated: created,
            reused: cards.filter((card, index) => card.element === elements[index]).length,
            childCount: host.children.length,
          };
          document.createElement = original;
          for (const card of cards) card.dispose();
          host.remove();
          return answer;
        })()
        """
    )

    assert result["count"] == 38
    # Each card has a badge bar with a light toggle (the chart toggle was
    # removed with the chart detection, 2026-11-03) and a test chart flag
    # (2026-11-18).
    assert result["initialCreated"] == 304
    assert result["updateCreated"] == 0
    assert result["reused"] == 38
    assert result["childCount"] == 38
