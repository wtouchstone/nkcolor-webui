"""The page follows another writer's image selection only when it is newer."""

from __future__ import annotations

import pytest

from browser_harness import CHROME, running_browser


pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture()
def browser():
    # A fresh page: an image selection left running by another test would
    # correctly stop the page from following.
    with running_browser() as page:
        yield page


def test_the_page_follows_only_selections_newer_than_any_it_has_seen(browser):
    """User report 2026-10-30: edits dropped on changing images.

    A poll answer that left the server before the page's own selection
    named the image the page had left. The page opened that image again, and
    the next edit landed on it.
    """
    result = browser.evaluate(
        """
        (async () => {
          // Following is off by default (2026-11-18); this page follows
          followSession = true;
          const original = selectLibraryItem, opened = [];
          selectLibraryItem = (item, show) => { opened.push([item.id, show]); return Promise.resolve(true); };
          try {
            const library = ['follow-a', 'follow-b'].map((id, index) => ({
              id, name: `Frame ${index + 1}`, process: 'ready', cache_ready: true,
              thumbnail_version: 1, nikon_available: true,
            }));
            const envelope = (id, serial) => ({
              server_id: sessionFeature.serverId || 'browser-test', revision: sessionFeature.revision,
              author: 'server', state: null, project_path: '/tmp/follow-roll', active_capture_id: id,
              active_serial: serial, library, job: {state: 'idle', kind: '', log: [], items: []},
            });
            const seen = [];
            for (const [id, serial] of [['follow-b', 1000], ['follow-a', 999], ['follow-a', 1000], ['follow-a', 1001]]) {
              await applySharedState(envelope(id, serial));
              seen.push(opened.length);
            }
            return {opened, seen};
          } finally {
            selectLibraryItem = original;
          }
        })()
        """
    )

    assert result == {
        "opened": [["follow-b", False], ["follow-a", False]],
        "seen": [1, 1, 1, 2],
    }


def test_a_crop_draft_stays_in_its_page(browser):
    """User direction, 2026-12-07: "do not apply unapplied crop work on
    refresh. it should revert to what it was before". A crop draft is not
    saved or shared. Shared state from another writer still leaves it alone
    (user report, 2026-10-30: another writer's state replaced it)."""
    result = browser.evaluate(
        """
        (async () => {
          const original = sessionFeature.scheduleSave.bind(sessionFeature);
          let scheduled = 0;
          sessionFeature.scheduleSave = () => { scheduled++; return original(); };
          try {
            editGeometryFeature.drafts = {'capture:x': {rotation: 1, crop: [0, 0, 1, 1]}};
            editGeometryFeature.services.onDraft({key: 'capture:x', geometry: {rotation: 1}});
            const snapshot = sessionFeature.snapshot();
            await applySharedState({
              server_id: sessionFeature.serverId || 'browser-test', revision: (sessionFeature.revision || 0) + 1,
              author: 'other-window', project_path: null, active_capture_id: null, active_serial: 0, library: [],
              job: {state: 'idle', kind: '', log: [], items: []},
              state: {...snapshot, preferences: {...snapshot.preferences, histogramScale: 'linear'},
                geometry_drafts: {'capture:x': {rotation: 7}}},
            });
            return {scheduled, shared: 'geometry_drafts' in snapshot,
              applied: sessionFeature.snapshot().preferences.histogramScale,
              kept: editGeometryFeature.drafts['capture:x']?.rotation};
          } finally {
            sessionFeature.scheduleSave = original;
          }
        })()
        """
    )

    assert result == {"scheduled": 0, "shared": False, "applied": "linear", "kept": 1}
