"""Real-browser checks for the Edit rail and its thumbnail pipeline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_blank_browser


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
MODULE = STATIC / "features" / "frame-library.js"

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    sources = [
        (STATIC / "glyphs.js").read_text(),
        (STATIC / "nikon-evidence.js").read_text(),
        (STATIC / "frame-status.js").read_text(),
        (STATIC / "browser-resources.js").read_text(),
        (STATIC / "browser-state.js").read_text(),
        (STATIC / "image-thumbnail.js").read_text(),
        (STATIC / "frame-card.js").read_text(),
        MODULE.read_text(),
    ]
    with running_blank_browser(profile_prefix="nkcolor-frame-library-feature-") as page:
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(sources))})")
        yield page


def test_preview_to_scan_keeps_the_logical_card_and_uses_scan_first(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const list = document.createElement('div');
          document.body.append(list);
          const loads = [];
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {
              load: (image, source) => { image.dataset.loaded = source; loads.push(source); },
              release: image => { delete image.dataset.loaded; },
            },
          });
          const preview = {
            id: 'preview-a', name: 'Preview', preview: true, process: 'ready',
            cache_ready: true, thumbnail_version: 1,
          };
          const frame = {
            index: 0, frame: 1, preview_capture_id: 'preview-a',
            hasThumbnail: true, queued: true,
          };
          feature.update({scanFrames: [frame], libraryItems: [preview]});
          const card = list.firstElementChild;
          const previewSource = card.querySelector('img').dataset.loaded;
          const previewCaption = card.textContent.trim();
          const scan = {
            id: 'scan-a', name: 'Scan', process: 'ready', cache_ready: true,
            thumbnail_version: 2,
          };
          frame.scan_capture_id = 'scan-a';
          feature.update({scanFrames: [frame], libraryItems: [preview, scan]}, {force: true});
          const answer = {
            sameCard: list.firstElementChild === card,
            cardCount: list.children.length,
            captureId: card.dataset.captureId,
            previewSource,
            scanSource: card.querySelector('img').dataset.loaded,
            previewCaption,
            scanCaption: card.textContent.trim(),
            precalibration: feature.precalibrationEntries().map(entry => [
              entry.key, entry.capture.id,
            ]),
          };
          feature.dispose();
          list.remove();
          return answer;
        })()
        """
    )

    assert result["sameCard"] is True
    assert result["cardCount"] == 1
    assert result["captureId"] == "scan-a"
    assert "id=preview-a" in result["previewSource"]
    assert "id=scan-a" in result["scanSource"]
    assert result["precalibration"] == [["frame:0", "scan-a"]]
    # A scanned frame shows its strip number, then its file name (user
    # direction, 2026-12-04: "put (1) at the beginning then the full name").
    # A preview has no file of its own yet.
    assert "Frame 1 · Preview" in result["previewCaption"]
    assert "(1) Scan · Scanned" in result["scanCaption"]


def test_38_item_refresh_reuses_nodes_and_preserves_scroll_and_focus(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const panel = document.createElement('aside');
          const list = document.createElement('div');
          panel.append(list);document.body.append(panel);
          panel.style.height = '120px';panel.style.overflow = 'auto';
          list.style.height = '2000px';
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list, editPanel: panel},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {
              load: (image, source) => { image.dataset.loaded = source; },
              release: () => {},
            },
          });
          const items = Array.from({length: 38}, (_, index) => ({
            id: `capture-${index}`, name: `Frame ${index + 1}`,
            process: 'ready', cache_ready: true, thumbnail_version: 1,
          }));
          feature.update({libraryItems: items, activeCaptureId: 'capture-12'});
          const nodes = [...list.children];
          const focused = nodes[12];
          focused.focus();
          panel.scrollTop = 413;
          const refreshed = items.map(item => ({...item}));
          refreshed[7].thumbnail_version = 2;
          refreshed[12].name = 'Frame 13 updated';
          feature.update({libraryItems: refreshed, activeCaptureId: 'capture-12'}, {force: true});
          const after = [...list.children];
          const answer = {
            count: after.length,
            allSame: after.every((node, index) => node === nodes[index]),
            focusSame: document.activeElement === focused,
            panelScroll: panel.scrollTop,
            activeCount: list.querySelectorAll('.active').length,
            changedSource: after[7].querySelector('img').dataset.loaded,
            caption: after[12].querySelector('[data-frame-role="caption"]').textContent,
          };
          feature.dispose();panel.remove();
          return answer;
        })()
        """
    )

    assert result == {
        "count": 38,
        "allSame": True,
        "focusSame": True,
        "panelScroll": 413,
        "activeCount": 1,
        "changedSource": result["changedSource"],
        "caption": "Frame 13 updated",
    }
    assert "id=capture-7" in result["changedSource"]


def test_reveal_capture_scrolls_only_the_frame_rail(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const outer = document.createElement('div');
          const rail = document.createElement('aside');
          const list = document.createElement('div');
          const other = document.createElement('aside');
          outer.append(rail, other);rail.append(list);document.body.append(outer);
          outer.style.cssText = 'height:100px;overflow:auto';
          rail.style.cssText = 'width:220px;height:120px;overflow-y:auto;overflow-x:hidden';
          other.style.cssText = 'height:120px;overflow:auto';
          other.append(document.createElement('div'));
          other.firstElementChild.style.height = '1000px';
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => {}, release: () => {}},
          });
          const items = Array.from({length: 12}, (_, index) => ({
            id: `capture-${index}`, name: `Frame ${index + 1}`,
            process: 'ready', cache_ready: true,
          }));
          feature.update({libraryItems: items});
          [...list.children].forEach(card => {card.style.height = '80px';});
          rail.scrollTop = 0;rail.scrollLeft = 0;other.scrollTop = 73;outer.scrollTop = 0;
          const width = rail.getBoundingClientRect().width;
          const revealed = feature.revealCapture('capture-9');
          const card = [...list.children].find(node => node.dataset.captureId === 'capture-9');
          const railBounds = rail.getBoundingClientRect();
          const cardBounds = card.getBoundingClientRect();
          const answer = {
            revealed,
            visible: cardBounds.top >= railBounds.top && cardBounds.bottom <= railBounds.bottom,
            railTop: rail.scrollTop,
            railLeft: rail.scrollLeft,
            railWidth: rail.getBoundingClientRect().width,
            expectedWidth: width,
            otherTop: other.scrollTop,
            outerTop: outer.scrollTop,
          };
          feature.dispose();outer.remove();return answer;
        })()
        """
    )

    assert result["revealed"] is True
    assert result["visible"] is True
    assert result["railTop"] > 0
    assert result["railLeft"] == 0
    assert result["railWidth"] == result["expectedWidth"]
    assert result["otherTop"] == 73
    assert result["outerTop"] == 0


def test_saved_crop_invalidation_changes_version_and_old_load_stays_stale(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const {ImageThumbnail, ThumbnailBlobLoader} = NkcolorImageThumbnail;
          const {ObjectUrlStore} = NkcolorBrowserResources;
          const deferred = new Map(), requested = [], revoked = [];
          const pipeline = new NkcolorFrameLibraryFeature.ThumbnailPipeline({
            components: {ImageThumbnail, ThumbnailBlobLoader, ObjectUrlStore},
            concurrency: 2, maxEntries: 4, maxBytes: 100,
            visibility: {observe: (_image, action) => { action(); return () => {}; }},
            urlApi: {
              createObjectURL: blob => `blob:${blob.label}`,
              revokeObjectURL: url => revoked.push(url),
            },
            loadBlob: (source, {signal}) => new Promise(resolve => {
              requested.push(source);deferred.set(source, {resolve, signal});
            }),
          });
          const list = document.createElement('div');document.body.append(list);
          let crop = [0, 0, 1, 1];
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: pipeline,
            readEdit: () => ({geometry: {crop}}),
          });
          const item = {
            id: 'crop-a', name: 'Crop', process: 'ready', cache_ready: true,
            thumbnail_version: 3,
          };
          feature.update({libraryItems: [item]});
          const card = list.firstElementChild;
          const image = card.querySelector('img');
          const first = image.dataset.thumbnailUrl;
          await new Promise(resolve => setTimeout(resolve, 0));
          crop = [0.1, 0.1, 0.9, 0.9];
          feature.invalidateCapture(item.id);
          feature.update({libraryItems: [item]}, {force: true});
          const second = image.dataset.thumbnailUrl;
          await new Promise(resolve => setTimeout(resolve, 0));
          deferred.get(second).resolve({size: 8, label: 'new-crop'});
          await new Promise(resolve => setTimeout(resolve, 0));
          deferred.get(first).resolve({size: 8, label: 'old-crop'});
          await new Promise(resolve => setTimeout(resolve, 0));
          const answer = {
            sameCard: list.firstElementChild === card,
            first, second, changed: first !== second,
            firstAborted: deferred.get(first).signal.aborted,
            src: image.getAttribute('src'), requested, revoked,
          };
          feature.dispose();pipeline.dispose();list.remove();
          return answer;
        })()
        """
    )

    assert result["sameCard"] is True
    assert result["changed"] is True
    assert result["firstAborted"] is True
    assert result["src"] == "blob:new-crop"
    assert result["requested"] == [result["first"], result["second"]]
    assert "blob:old-crop" not in result["revoked"]


def test_thumbnail_pipeline_bounds_38_loads_and_evicts_old_cache_entries(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ImageThumbnail, ThumbnailBlobLoader} = NkcolorImageThumbnail;
          const {ObjectUrlStore} = NkcolorBrowserResources;
          let active = 0, maximum = 0, calls = 0;
          const pipeline = new NkcolorFrameLibraryFeature.ThumbnailPipeline({
            components: {ImageThumbnail, ThumbnailBlobLoader, ObjectUrlStore},
            concurrency: 4, maxEntries: 5, maxBytes: 50,
            visibility: {observe: (_image, action) => { action(); return () => {}; }},
            urlApi: {createObjectURL: blob => `blob:${blob.label}`, revokeObjectURL: () => {}},
            loadBlob: source => new Promise(resolve => {
              calls += 1;active += 1;maximum = Math.max(maximum, active);
              setTimeout(() => {active -= 1;resolve({size: 10, label: source.slice(1)});}, 1);
            }),
          });
          const images = Array.from({length: 38}, () => document.createElement('img'));
          images.forEach((image, index) => pipeline.load(image, `/thumb-${index}`));
          while (pipeline.active || pipeline.queued) {
            await new Promise(resolve => setTimeout(resolve, 2));
          }
          const afterFirst = {
            maximum, calls, cachedEntries: pipeline.cachedEntries,
            cachedBytes: pipeline.cachedBytes,
          };
          const repeat = document.createElement('img');
          pipeline.load(repeat, '/thumb-0');
          while (pipeline.active || pipeline.queued) {
            await new Promise(resolve => setTimeout(resolve, 2));
          }
          const answer = {
            afterFirst,
            callsAfterEvictedReload: calls,
            finalEntries: pipeline.cachedEntries,
            finalBytes: pipeline.cachedBytes,
          };
          images.forEach(image => pipeline.release(image));
          pipeline.release(repeat);pipeline.dispose();
          return answer;
        })()
        """
    )

    assert result == {
        "afterFirst": {
            "maximum": 4,
            "calls": 38,
            "cachedEntries": 5,
            "cachedBytes": 50,
        },
        "callsAfterEvictedReload": 39,
        "finalEntries": 5,
        "finalBytes": 50,
    }


def test_selection_and_context_actions_stay_separate_from_open_image(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const panel = document.createElement('div');
          panel.innerHTML = `<div class="hidden" id="bar"><span id="count"></span>
            <button id="all"></button><label><input id="batch" type="checkbox"></label></div>
            <div id="list"></div><div id="menu" class="hidden">
            <button data-frame-action="preview"></button><button data-frame-action="scan"></button>
            <button data-frame-action="delete"></button></div>`;
          document.body.append(panel);
          const events = [];
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {
              editList: panel.querySelector('#list'), selectionBar: panel.querySelector('#bar'),
              selectionCount: panel.querySelector('#count'), selectAllButton: panel.querySelector('#all'),
              batchToggle: panel.querySelector('#batch'), contextMenu: panel.querySelector('#menu'),
            },
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => {}, release: () => {}},
            actions: {
              activate: item => events.push(['activate', item.id]),
              preview: item => events.push(['preview', item.frame]),
              scan: item => events.push(['scan', item.frame]),
              remove: item => events.push(['remove', item.id || item.frame]),
              selectionChanged: state => events.push(['selection', state.selected.map(item => item.id), state.batchEdits]),
            },
          });
          const items = ['a', 'b', 'c'].map(id => ({
            id, name: id, process: 'ready', cache_ready: true,
          }));
          const frame = {index: 0, frame: 1, scan_capture_id: 'a', hasThumbnail: true};
          feature.update({scanFrames: [frame], libraryItems: items, activeCaptureId: 'a'});
          const cards = [...panel.querySelector('#list').children];
          cards[1].querySelector('[data-frame-action="toggle-selection"]').click();
          cards[2].querySelector('[data-frame-action="toggle-selection"]').click();
          panel.querySelector('#batch').checked = true;
          panel.querySelector('#batch').dispatchEvent(new Event('change', {bubbles: true}));
          cards[0].click();
          feature.openContextMenu({preventDefault() {}, clientX: 5, clientY: 6}, frame);
          const enabled = [...panel.querySelectorAll('#menu button')].map(button => !button.disabled);
          panel.querySelector('[data-frame-action="delete"]').click();
          const answer = {
            active: feature.card('frame:0').element.classList.contains('active'),
            selected: feature.selectedCaptures().map(item => item.id),
            batch: feature.batchEdits,
            count: panel.querySelector('#count').textContent,
            enabled, events,
          };
          feature.dispose();panel.remove();
          return answer;
        })()
        """
    )

    assert result["active"] is True
    assert result["selected"] == ["a", "b", "c"]
    assert result["batch"] is True
    assert result["count"] == "3 selected"
    assert result["enabled"] == [True, True, True]
    assert ["activate", "a"] in result["events"]
    # Delete removes the scanned image of the frame, not the scanner frame
    assert ["remove", "a"] in result["events"]


def test_delete_removes_the_image_the_card_shows(browser):
    """User report, 2026-11-18: "i deleted one and nothing happened". The
    menu sent the scanner frame with the card's frame number. A frame with no
    scan made Delete do nothing; a frame with another scan named that one."""
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const panel = document.createElement('div');
          panel.innerHTML = `<div id="list"></div><div id="menu" class="hidden">
            <button data-frame-action="preview"></button><button data-frame-action="scan"></button>
            <button data-frame-action="delete"></button></div>`;
          document.body.append(panel);
          const removed = [];
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: panel.querySelector('#list'), contextMenu: panel.querySelector('#menu')},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => {}, release: () => {}},
            actions: {remove: item => removed.push(item.id || `frame ${item.frame}`)},
          });
          const old = {id: 'old', name: 'old', process: 'ready', cache_ready: true, frame: 1};
          const lone = {id: 'lone', name: 'lone', process: 'ready', cache_ready: true, frame: 2};
          const newer = {id: 'newer', name: 'newer', process: 'ready', cache_ready: true, frame: 1};
          const frames = [
            {index: 1, frame: 2, scan_capture_id: 'newer', hasThumbnail: true},
            {index: 2, frame: 3, hasThumbnail: false},
          ];
          feature.update({scanFrames: frames, libraryItems: [old, lone, newer]});
          const menu = panel.querySelector('#menu');
          const deleteFrom = item => {
            feature.openContextMenu({preventDefault() {}, clientX: 1, clientY: 1}, item);
            menu.querySelector('[data-frame-action="delete"]').click();
          };
          deleteFrom(old);
          deleteFrom(lone);
          feature.dispose();panel.remove();
          return removed;
        })()
        """
    )

    assert result == ["old", "lone"]


def test_pending_and_unreadable_cards_block_open_and_selection(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const list = document.createElement('div');document.body.append(list);
          let opens = 0, loads = 0;
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => { loads += 1; }, release: () => {}},
            actions: {activate: () => { opens += 1; }},
          });
          feature.update({libraryItems: [
            {id: 'pending', name: 'Pending', process: 'pending', cache_ready: false},
            {id: 'bad', name: 'Bad', process: 'unreadable', cache_ready: false, warning: 'Could not open'},
          ]});
          const cards = [...list.children];
          cards.forEach(card => card.click());
          const answer = cards.map(card => ({
            tabIndex: card.tabIndex,
            selector: card.querySelector('[data-frame-action="toggle-selection"]').hidden,
            placeholder: card.querySelector('[data-frame-role="placeholder"]').textContent,
            caption: card.querySelector('[data-frame-role="caption"]').textContent,
          }));
          const pendingCard = cards[0];
          const ready = {id: 'pending', name: 'Pending', process: 'ready', cache_ready: true};
          feature.update({libraryItems: [ready, {
            id: 'bad', name: 'Bad', process: 'unreadable', cache_ready: false,
            warning: 'Could not open',
          }]}, {force: true});
          const prepared = {
            sameCard: list.firstElementChild === pendingCard,
            interactive: pendingCard.tabIndex === 0,
            hasImage: Boolean(pendingCard.querySelector('img')),
            loads,
          };
          feature.dispose();list.remove();
          return {opens, cards: answer, prepared};
        })()
        """
    )

    assert result == {
        "opens": 0,
        "cards": [
            {"tabIndex": -1, "selector": True, "placeholder": "…", "caption": "Pending · Preparing"},
            {"tabIndex": -1, "selector": True, "placeholder": "!", "caption": "Bad · Could not open"},
        ],
        "prepared": {"sameCard": True, "interactive": True, "hasImage": True, "loads": 1},
    }


def test_a_complete_capture_carries_no_warning_glyph(browser):
    """Reported defect: fresh scans showed the warning glyph."""
    result = browser.evaluate(
        """
        (()=>{
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const list = document.createElement('div');
          document.body.append(list);
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => {}, release: () => {}},
          });
          feature.update({
            scanFrames:[],
            libraryItems:[
              {id:'complete',name:'A',process:'negative',cache_ready:true,
                nikon_available:true,warning:'stale text',cache_error:null},
              {id:'emulated',name:'B',process:'negative',cache_ready:true,
                nikon_available:false,warning:'Generic meter',cache_error:null},
              {id:'cached',name:'C',process:'negative',cache_ready:true,
                nikon_available:true,warning:null,cache_error:'Preview fallback'},
            ],
            activeCaptureId:null,editorAvailable:true,
          },{force:true});
          const marks=[...list.querySelectorAll('[data-frame-role="warning"]')]
            .map(node=>({hidden:node.hidden,title:node.title}));
          list.remove();
          return marks;
        })()
        """
    )

    assert [mark["hidden"] for mark in result] == [True, False, False]
    assert result[1]["title"] == "Generic meter"
    assert result[2]["title"] == "Preview fallback"


def test_a_new_server_changes_every_thumbnail_url(browser):
    # User report, 2026-10-30: thumbnails are cached by URL for a year and the
    # server's thumbnail versions restart with each server, so a new server
    # showed images an older one had rendered.
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const list = document.createElement('div');document.body.append(list);
          let server = 'server-a';
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => {}, release: () => {}},
            readEdit: () => ({}),
            readServerId: () => server,
          });
          const item = {id: 'a', name: 'A', process: 'ready', cache_ready: true, thumbnail_version: 1};
          const first = feature.thumbnailSource(item);
          const again = feature.thumbnailSource(item);
          server = 'server-b';
          const restarted = feature.thumbnailSource(item);
          feature.dispose();list.remove();
          return {first, again, restarted};
        })()
        """
    )

    assert result["first"] == result["again"]
    assert result["restarted"] != result["first"]


def test_the_same_edit_in_another_key_order_keeps_the_thumbnail_url(browser):
    # Windows drive, 2026-11-18: the server sends a frame's edit with sorted
    # keys and the page writes it in its own order. The thumbnail address
    # hashed the JSON text, so each open of a frame and each return of the
    # shared state gave unchanged frames new addresses, and every thumbnail
    # loaded again.
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const list = document.createElement('div');document.body.append(list);
          let edit = {cms: true, output: {brightness: -0.31, contrast: 0.11}, geometry: {quarter_turns: 0}};
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => {}, release: () => {}},
            readEdit: () => edit,
            readServerId: () => 'server',
          });
          const item = {id: 'a', name: 'A', process: 'ready', cache_ready: true, thumbnail_version: 1};
          const first = feature.thumbnailSource(item);
          edit = {geometry: {quarter_turns: 0}, output: {contrast: 0.11, brightness: -0.31}, cms: true};
          const reordered = feature.thumbnailSource(item);
          edit = {geometry: {quarter_turns: 0}, output: {contrast: 0.12, brightness: -0.31}, cms: true};
          const changed = feature.thumbnailSource(item);
          feature.dispose();list.remove();
          return {first, reordered, changed};
        })()
        """
    )

    assert result["reordered"] == result["first"]
    assert result["changed"] != result["first"]


def test_the_precalibration_preview_sets_nikon_balance_on_the_thumbnail_url(browser):
    # User direction, 2026-11-27: "Preview without Nikon color balance" in the
    # Pre-calibration header overrides each frame's own setting; the saved
    # edit stays and the Edit list keeps its own address.
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const list = document.createElement('div');document.body.append(list);
          const edit = {inversion_balance: {nikon: true}};
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => {}, release: () => {}},
            readEdit: () => edit,
            readServerId: () => 'server',
          });
          const item = {id: 'a', name: 'A', process: 'ready', cache_ready: true, thumbnail_version: 1};
          const saved = feature.thumbnailSource(item);
          const on = feature.thumbnailSource(item, {nikonBalance: true});
          const off = feature.thumbnailSource(item, {nikonBalance: false});
          const again = feature.thumbnailSource(item);
          feature.dispose();list.remove();
          return {saved, on, off, again, nikon: edit.inversion_balance.nikon};
        })()
        """
    )

    assert "nikon_balance" not in result["saved"] and result["again"] == result["saved"]
    assert result["on"].endswith("&nikon_balance=1")
    assert result["off"].endswith("&nikon_balance=0")
    assert len({result["saved"], result["on"], result["off"]}) == 3
    assert result["nikon"] is True


def test_the_thumbnail_query_reads_the_nikon_balance_view():
    from nkcolor_webui.models.http_boundaries import EditedThumbnailQuery

    assert EditedThumbnailQuery.from_mapping({"id": "a", "v": "1"}).nikon_balance is None
    assert EditedThumbnailQuery.from_mapping({"id": "a", "v": "1", "nikon_balance": "1"}).nikon_balance is True
    assert EditedThumbnailQuery.from_mapping({"id": "a", "v": "1", "nikon_balance": "0"}).nikon_balance is False
    import pytest
    with pytest.raises(ValueError):
        EditedThumbnailQuery.from_mapping({"id": "a", "v": "1", "nikon_balance": "off"})


def test_a_rescan_of_the_same_file_changes_the_thumbnail_url(browser):
    # User, 2026-12-02: "every scan is showing me the same image". A rescan
    # keeps the frame's ID and thumbnail_version; only its pixels' hash moves.
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createEditModeAdapter} = NkcolorFrameCard;
          const {KeyedList} = NkcolorBrowserState;
          const list = document.createElement('div');document.body.append(list);
          const feature = new NkcolorFrameLibraryFeature.FrameLibraryFeature({
            elements: {editList: list},
            components: {FrameCard, KeyedList, createEditModeAdapter},
            thumbnails: {load: () => {}, release: () => {}},
            readEdit: () => ({}),
            readServerId: () => 'server',
          });
          const item = {id: 'a', name: 'A', process: 'ready', cache_ready: true, thumbnail_version: 2};
          const first = feature.thumbnailSource({...item, scan_hash: 'one'});
          const same = feature.thumbnailSource({...item, scan_hash: 'one'});
          const rescan = feature.thumbnailSource({...item, scan_hash: 'two'});
          feature.dispose();list.remove();
          return {first, same, rescan};
        })()
        """
    )

    assert result["same"] == result["first"]
    assert result["rescan"] != result["first"]


def test_sidebar_thumbnails_load_after_unhiding_scrolling_and_transient_failure(browser):
    """Reported Safari defect: sidebar thumbnails only partially loaded when
    IntersectionObserver missed display:none->block / rail scrolling or after
    a transient load error."""
    result = browser.evaluate(
        """
        (async () => {
          const {ImageThumbnail, ThumbnailBlobLoader} = NkcolorImageThumbnail;
          const {ObjectUrlStore} = NkcolorBrowserResources;
          const {ThumbnailPipeline} = NkcolorFrameLibraryFeature;
          const NativeObserver = window.IntersectionObserver;
          // Simulate Safari missing IntersectionObserver callbacks completely.
          window.IntersectionObserver = class SilentObserver {
            observe() {}
            unobserve() {}
            disconnect() {}
          };
          const rail = document.createElement('aside');
          rail.style.cssText = 'position:fixed;top:0;left:0;width:220px;height:240px;overflow-y:scroll;display:none';
          const list = document.createElement('div');
          rail.append(list);
          document.body.append(rail);
          const attempts = new Map();
          const loaded = [];
          const pipeline = new ThumbnailPipeline({
            components: {ImageThumbnail, ThumbnailBlobLoader, ObjectUrlStore},
            concurrency: 4,
            loadBlob: async url => {
              const count = (attempts.get(url) || 0) + 1;
              attempts.set(url, count);
              // Fail the second card once to prove automatic retry recovers it.
              if (url === '/thumb/1.jpg' && count === 1) throw new Error('temporary drop');
              loaded.push(url);
              return new Blob(['ok'], {type: 'image/jpeg'});
            },
          });
          pipeline._retryDelaysMs = [20, 40];
          const images = [];
          for (let i = 0; i < 12; i += 1) {
            const card = document.createElement('article');
            card.style.cssText = 'width:200px;height:200px;margin-bottom:10px';
            const img = document.createElement('img');
            card.append(img);
            list.append(card);
            images.push(img);
            pipeline.load(img, `/thumb/${i}.jpg`);
          }
          await new Promise(resolve => setTimeout(resolve, 40));
          const whileHidden = loaded.length;

          // Unhide the rail (like switching from Scan/Pre-calibration to Edit).
          rail.style.display = 'block';
          pipeline.checkVisibility();
          await new Promise(resolve => setTimeout(resolve, 100));
          const afterUnhide = loaded.slice().sort();

          // Scroll through the middle and bottom of the rail so every card enters the 600px margin.
          rail.scrollTop = Math.floor(rail.scrollHeight / 2);
          rail.dispatchEvent(new Event('scroll', {bubbles: false}));
          await new Promise(resolve => setTimeout(resolve, 80));
          rail.scrollTop = rail.scrollHeight;
          rail.dispatchEvent(new Event('scroll', {bubbles: false}));
          await new Promise(resolve => setTimeout(resolve, 100));
          const afterScroll = loaded.slice().sort();

          pipeline.dispose();
          rail.remove();
          window.IntersectionObserver = NativeObserver;
          return {
            whileHidden,
            afterUnhideCount: afterUnhide.length,
            retriedThumb1: attempts.get('/thumb/1.jpg'),
            afterScrollCount: afterScroll.length,
          };
        })()
        """
    )

    assert result["whileHidden"] == 0
    assert result["afterUnhideCount"] >= 4
    assert result["retriedThumb1"] == 2
    assert result["afterScrollCount"] == 12


def test_idle_backfill_prioritizes_visible_thumbnails_then_updates_offscreen_when_idle(browser):
    result = browser.evaluate(
        """
        (async () => {
          const {ImageThumbnail, ThumbnailBlobLoader} = NkcolorImageThumbnail;
          const {ObjectUrlStore} = NkcolorBrowserResources;
          const {ThumbnailPipeline} = NkcolorFrameLibraryFeature;
          const NativeObserver = window.IntersectionObserver;
          window.IntersectionObserver = class SilentObserver {
            observe() {}
            unobserve() {}
            disconnect() {}
          };
          const rail = document.createElement('aside');
          rail.style.cssText = 'position:fixed;top:0;left:0;width:220px;height:240px;overflow-y:scroll;display:block';
          const list = document.createElement('div');
          rail.append(list);
          document.body.append(rail);
          let idle = false;
          const order = [];
          const pipeline = new ThumbnailPipeline({
            components: {ImageThumbnail, ThumbnailBlobLoader, ObjectUrlStore},
            concurrency: 4,
            isIdle: () => idle,
            idleDelayMs: 25,
            idleStepMs: 10,
            loadBlob: async url => {
              order.push(url);
              return new Blob(['ok'], {type: 'image/jpeg'});
            },
          });
          for (let i = 0; i < 12; i += 1) {
            const card = document.createElement('article');
            card.style.cssText = 'width:200px;height:200px;margin-bottom:10px';
            const img = document.createElement('img');
            card.append(img);
            list.append(card);
            pipeline.load(img, `/thumb/${i}.jpg`);
          }
          await new Promise(resolve => setTimeout(resolve, 90));
          const whileBusy = order.slice();

          // Software becomes idle: off-screen thumbnails should now backfill in order.
          idle = true;
          pipeline.notifyIdle();
          for (let step = 0; step < 30 && order.length < 12; step += 1) {
            await new Promise(resolve => setTimeout(resolve, 25));
          }
          const afterIdle = order.slice();

          pipeline.dispose();
          rail.remove();
          window.IntersectionObserver = NativeObserver;
          return {whileBusy, afterIdle};
        })()
        """
    )

    # While busy, only visible + 600px-margin cards loaded (first ~5 of 12).
    assert 4 <= len(result["whileBusy"]) < 12
    assert result["whileBusy"][0] == "/thumb/0.jpg"
    # Once idle, all 12 thumbnails finish in order of closeness to the visible rail.
    assert len(result["afterIdle"]) == 12
    assert result["afterIdle"] == [f"/thumb/{i}.jpg" for i in range(12)]


