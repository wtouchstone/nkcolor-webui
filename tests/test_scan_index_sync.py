"""The frame cards show the indexes that the Scan sidebar's starting index gives.

User report (2026-11-10): "just had a situation where the sidebar in scan
updated the index but the indices were not updated on the individual frames".
The scan feature renumbered the frames, but its notice went to a handler that
ignored it, so the cards kept the old indexes until something else redrew
them. A starting index from shared state did not renumber at all. These tests
run the whole page.
"""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")

HELPERS = r"""
(() => {
  let strip = 0;
  globalThis.testStrip = count => ({id: `strip-${++strip}`,
    frames: Array.from({length: count}, (_, index) => [100 + 6100 * index, 0, 6059 + 6100 * index, 3945]),
    thumbnail: false, thumbnail_bounds: [0, 0, 6100 * count + 200, 3945], thumbnail_frames: null,
    default_offsets: Array(count).fill(0)});
  globalThis.discover = count => {
    // Scan frames show only while a scanner is connected (2026-11-18)
    writeApplicationRuntime({scannerConnected: true});
    scanWorkspace.applyJob({state: 'complete', kind: 'thumbnail', transient: true, items: [],
      result: testStrip(count)});
  };
  globalThis.typeStartingIndex = value => {
    const input = $('startingIndex');
    input.value = String(value);
    input.dispatchEvent(new Event('input', {bubbles: true}));
    input.dispatchEvent(new Event('change', {bubbles: true}));
  };
  globalThis.cardIndexes = () => [...document.querySelectorAll(
    '#scanFrameGrid [data-frame-control="scan-index"]')].map(input => input.value);
  globalThis.otherPageEnvelope = change => {
    const state = sessionFeature.snapshot();
    change(state);
    return {server_id: sessionFeature.serverId, revision: sessionFeature.revision + 1,
      author: 'other-page', state, library: libraryItems,
      job: {state: 'idle', kind: '', log: [], items: []},
      work: {active: [], queued: [], failed: []}, project_path: '', active_capture_id: null};
  };
  globalThis.settled = () => !sessionFeature.dirty && !sessionFeature._saveCancel;
  return true;
})()
"""


@pytest.fixture(scope="module")
def page():
    with running_browser() as browser:
        browser.evaluate(HELPERS)
        yield browser


@pytest.fixture
def browser(page):
    page.evaluate("typeStartingIndex(1); discover(3); true")
    page.wait_for("settled() && cardIndexes().join() === '1,2,3'")
    return page


def test_typing_a_starting_index_renumbers_the_frame_cards(browser):
    browser.evaluate("typeStartingIndex(12); true")

    assert browser.evaluate("cardIndexes()") == ["12", "13", "14"]


def test_checking_a_frame_renumbers_the_other_cards(browser):
    browser.evaluate(
        "document.querySelector('#scanFrameGrid [data-frame-control=\"queue\"]').click(); true"
    )

    assert browser.evaluate("cardIndexes()") == ["", "1", "2"]


def test_new_thumbnails_show_the_suggested_starting_index_on_every_card(browser):
    result = browser.evaluate(
        """
        (async () => {
          const request = scanFeature._request;
          scanFeature._request = async (path, body) => {
            if (path === '/api/scanner/job') {
              return {state: 'complete', kind: 'thumbnail', items: [], log: [], result: testStrip(4)};
            }
            if (path === '/api/scanner/name-suggestion') {
              await new Promise(resolve => setTimeout(resolve, 50));
              return {starting_index: 42, example: '', matches: []};
            }
            // A thumbnail job runs on a connected scanner
            if (path === '/api/status') return {...await request(path, body), devices: [{name: 'Test scanner'}]};
            return request(path, body);
          };
          try {
            await scanFeature.pollJob();
            const deadline = Date.now() + 3000;
            while ($('startingIndex').value !== '42' && Date.now() < deadline) {
              await new Promise(resolve => setTimeout(resolve, 20));
            }
            await new Promise(resolve => setTimeout(resolve, 50));
            return {sidebar: $('startingIndex').value, cards: cardIndexes()};
          } finally {
            scanFeature._request = request;
          }
        })()
        """
    )

    assert result == {"sidebar": "42", "cards": ["42", "43", "44", "45"]}


def test_a_starting_index_from_another_page_numbers_this_pages_checked_frames(browser):
    browser.evaluate(
        "document.querySelectorAll('#scanFrameGrid [data-frame-control=\"queue\"]')[1].click(); true"
    )
    browser.wait_for("settled() && cardIndexes().join() === '1,,2'")

    # The other page has every frame checked, so it numbered them 7, 8, 9.
    result = browser.evaluate(
        """
        (async () => {
          await applySharedState(otherPageEnvelope(state => {
            state.scanner.startingIndex = '7';
            state.scan_frames.forEach((frame, index) => { frame.scanIndex = 7 + index; });
          }));
          return {sidebar: $('startingIndex').value, cards: cardIndexes()};
        })()
        """
    )

    assert result == {"sidebar": "7", "cards": ["7", "", "8"]}


def test_frames_a_reloaded_page_checks_again_take_new_numbers(browser):
    # Saved from a page with x x 0 1 x 2. A reloaded page has no check
    # marks of its own, so every frame is checked again.
    browser.evaluate("discover(6); true")
    browser.wait_for("settled() && cardIndexes().length === 6")
    result = browser.evaluate(
        """
        (async () => {
          const envelope = otherPageEnvelope(state => {
            state.scanner.startingIndex = '0';
            [3, 4, 0, 1, 5, 2].forEach((value, index) => { state.scan_frames[index].scanIndex = value; });
          });
          scanWorkspace.clearFrames();
          await applySharedState(envelope);
          return {sidebar: $('startingIndex').value, cards: cardIndexes()};
        })()
        """
    )

    assert result == {"sidebar": "0", "cards": ["0", "1", "2", "3", "4", "5"]}


def test_an_index_typed_on_one_card_stays_until_the_starting_index_changes(browser):
    browser.evaluate(
        """
        (() => {
          const input = document.querySelectorAll('#scanFrameGrid [data-frame-control="scan-index"]')[1];
          input.value = '40';
          input.dispatchEvent(new Event('change', {bubbles: true}));
          return true;
        })()
        """
    )
    browser.wait_for("settled() && cardIndexes().join() === '1,40,3'")

    kept = browser.evaluate(
        """
        (async () => {
          await applySharedState(otherPageEnvelope(state => { state.scan_frames[0].quarterTurns = 1; }));
          return cardIndexes();
        })()
        """
    )
    browser.evaluate("typeStartingIndex(5); true")

    assert kept == ["1", "40", "3"]
    assert browser.evaluate("cardIndexes()") == ["5", "6", "7"]


def test_a_frame_that_a_scanner_job_adds_takes_the_next_number(browser):
    browser.evaluate(
        "document.querySelectorAll('#scanFrameGrid [data-frame-control=\"queue\"]')[1].click(); true"
    )
    browser.wait_for("settled() && cardIndexes().join() === '1,,2'")

    browser.evaluate(
        """
        (() => {
          syncJob({state: 'scanning', kind: 'scan', log: [], items: [
            {kind: 'scan', frame: 4, state: 'scanning', progress: 0}]});
          return true;
        })()
        """
    )

    assert browser.evaluate("cardIndexes()") == ["1", "", "2", "3"]
