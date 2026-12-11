"""Real-browser checks for scan frame-list and activity controllers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from browser_harness import CHROME, running_browser


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"
SCAN_FRAMES = STATIC / "features" / "scan-frames.js"

pytestmark = pytest.mark.skipif(not CHROME.is_file(), reason="Google Chrome is required")


@pytest.fixture(scope="module")
def browser():
    sources = [
        (STATIC / "glyphs.js").read_text(),
        (STATIC / "browser-state.js").read_text(),
        (STATIC / "frame-card.js").read_text(),
        (STATIC / "scrub-number.js").read_text(),
        (STATIC / "features" / "scan.js").read_text(),
        SCAN_FRAMES.read_text(),
    ]
    with running_browser() as page:
        page.evaluate(f"(0, eval)({json.dumps(chr(10).join(sources))})")
        yield page


def test_queue_pointer_defers_poll_refresh_and_flushes_once(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const {KeyedList} = globalThis.NkcolorBrowserState;
          const {ScanFrameListFeature} = globalThis.NkcolorScanFramesFeature;
          const grid = document.createElement('div');
          const summary = document.createElement('span');
          document.body.append(grid);
          const frames = [{index: 0, frame: 1, queued: true, offset: 0, status: 'Queued'}];
          const notices = [], deferred = [];
          const feature = new ScanFrameListFeature({
            elements: {grid, summary},
            components: {FrameCard, KeyedList, createScanModeAdapter, ScrubNumber},
            frames: {
              list: () => frames,
              view: model => ({
                key: `frame:${model.index}`, sourceItem: model, frame: model.frame,
                queued: model.queued, offset: model.offset, status: model.status,
              }),
              resolve: view => frames.find(item => item.frame === view.frame),
              clampOffset: (_model, value) => Math.round(value),
            },
            notify: (type, detail) => notices.push([type, detail?.frame ?? null]),
            defer: callback => { deferred.push(callback); return deferred.length; },
            cancelDeferred: () => {},
          });
          feature.render();
          const card = grid.firstElementChild;
          const queue = card.querySelector('[data-frame-control="queue"]');
          const held = new Set();
          queue.setPointerCapture = id => held.add(id);
          queue.hasPointerCapture = id => held.has(id);
          queue.releasePointerCapture = id => held.delete(id);
          queue.dispatchEvent(new PointerEvent('pointerdown', {pointerId: 7, button: 0}));
          queue.checked = false;
          queue.dispatchEvent(new Event('change', {bubbles: true}));
          frames[0].status = 'Polling update';
          const renderedDuringPointer = feature.render();
          const statusDuringPointer = card.querySelector('[data-frame-role="status"]').textContent;
          queue.dispatchEvent(new PointerEvent('pointerup', {pointerId: 7, button: 0}));
          const scheduledEnds = deferred.length;
          deferred.shift()();
          const answer = {
            renderedDuringPointer,
            statusDuringPointer,
            statusAfterPointer: card.querySelector('[data-frame-role="status"]').textContent,
            sameCard: grid.firstElementChild === card,
            queued: frames[0].queued,
            selected: card.classList.contains('selected'),
            summary: summary.textContent,
            activeAfter: feature.active,
            pendingAfter: feature.pending,
            scheduledEnds,
            notices: notices.map(item => item[0]),
          };
          feature.dispose();
          grid.remove();
          return answer;
        })()
        """
    )

    assert result == {
        "renderedDuringPointer": False,
        "statusDuringPointer": "Queued",
        "statusAfterPointer": "Polling update",
        "sameCard": True,
        "queued": False,
        "selected": False,
        "summary": "1 frame · 0 queued",
        "activeAfter": False,
        "pendingAfter": False,
        "scheduledEnds": 1,
        "notices": [
            "control-begin",
            "queue-change",
            "render-deferred",
            "control-end",
        ],
    }


def test_offset_input_and_commits_use_the_injected_clamp(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const {KeyedList} = globalThis.NkcolorBrowserState;
          const {ScanFrameListFeature} = globalThis.NkcolorScanFramesFeature;
          const grid = document.createElement('div');
          const summary = document.createElement('span');
          document.body.append(grid);
          const frames = [{index: 3, frame: 4, queued: true, offset: 2, status: 'Queued'}];
          const clamps = [], notices = [];
          let clock = 100;
          const feature = new ScanFrameListFeature({
            elements: {grid, summary},
            components: {FrameCard, KeyedList, createScanModeAdapter, ScrubNumber},
            frames: {
              list: () => frames,
              view: model => ({
                key: `frame:${model.index}`, sourceItem: model, frame: model.frame,
                queued: model.queued, offset: model.offset, status: model.status,
              }),
              resolve: view => frames.find(item => item.frame === view.frame),
              clampOffset: (model, value) => {
                clamps.push([model.frame, value]);
                return Math.max(-10, Math.min(10, Math.round(value)));
              },
            },
            notify: (type, detail) => notices.push([type, {
              frame: detail?.frame, value: detail?.value, reason: detail?.reason,
              before: detail?.before, after: detail?.after,
            }]),
            now: () => ++clock,
            defer: callback => { callback(); return 1; },
            cancelDeferred: () => {},
          });
          feature.render();
          const card = grid.firstElementChild;
          const offset = card.querySelector('[data-frame-control="offset"]');
          offset.dispatchEvent(new FocusEvent('focus'));
          offset.value = '14.4';
          offset.dispatchEvent(new Event('input', {bubbles: true}));
          const afterInput = [frames[0].offset, offset.value, frames[0].version ?? null];
          offset.dispatchEvent(new Event('change', {bubbles: true}));
          const afterChange = [frames[0].offset, offset.value, frames[0].version];
          offset.dispatchEvent(new FocusEvent('blur'));
          const afterBlur = [frames[0].offset, offset.value, frames[0].version];
          const answer = {
            afterInput,
            afterChange,
            afterBlur,
            clamps,
            commits: notices.filter(item => item[0] === 'offset-commit'),
            controls: notices.filter(item => item[0].startsWith('control-')).map(item => item[0]),
            sameCard: grid.firstElementChild === card,
          };
          feature.dispose();
          grid.remove();
          return answer;
        })()
        """
    )

    assert result == {
        "afterInput": [10, "10", None],
        "afterChange": [10, "10", 101],
        "afterBlur": [10, "10", 102],
        "clamps": [[4, 14.4]],
        "commits": [
            ["offset-commit", {"frame": 4, "value": 10, "reason": "change", "before": 10, "after": 10}],
            ["offset-commit", {"frame": 4, "value": 10, "reason": "blur", "before": 10, "after": 10}],
        ],
        "controls": ["control-begin", "control-end"],
        "sameCard": True,
    }


def test_offset_can_display_millimetres_while_model_keeps_scanner_units(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const {KeyedList} = globalThis.NkcolorBrowserState;
          const {ScanFrameListFeature} = globalThis.NkcolorScanFramesFeature;
          const grid=document.createElement('div'),summary=document.createElement('span');
          document.body.append(grid);
          const frames=[{index:0,frame:1,queued:true,offset:2000,status:'Ready'}];
          const feature=new ScanFrameListFeature({
            elements:{grid,summary},
            components:{FrameCard,KeyedList,createScanModeAdapter,ScrubNumber},
            frames:{
              list:()=>frames,
              view:model=>({key:`frame:${model.index}`,sourceItem:model,frame:model.frame,
                queued:model.queued,offset:model.offset,status:model.status}),
              resolve:view=>frames.find(item=>item.frame===view.frame),
              clampOffset:(_model,value)=>Math.round(value),
              formatOffset:value=>((Number(value)||0)*25.4/4000).toFixed(2),
              parseOffset:value=>Math.round((Number(value)||0)*4000/25.4),
              offsetDragStep:.1,
              offsetUnit:'mm',
            },
          });
          feature.render();
          const input=grid.querySelector('[data-frame-control="offset"]');
          const initial={display:input.value,unit:input.title.includes('in mm'),
            raw:frames[0].offset,inputMode:input.inputMode};
          input.focus();input.value='6.35';input.dispatchEvent(new Event('input',{bubbles:true}));
          const edited={display:input.value,raw:frames[0].offset};
          feature.dispose();grid.remove();return{initial,edited};
        })()
        """
    )
    assert result == {
        # The unit is no longer printed. The hover text still names it.
        "initial": {"display": "12.70", "unit": True, "raw": 2000, "inputMode": "decimal"},
        "edited": {"display": "6.35", "raw": 1000},
    }


def test_rounded_offset_display_does_not_change_raw_value_on_blur(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter}=NkcolorFrameCard;
          const {ScrubNumber}=NkcolorScrubNumber,{KeyedList}=NkcolorBrowserState;
          const {ScanFrameListFeature}=NkcolorScanFramesFeature;
          const grid=document.createElement('div'),summary=document.createElement('span');
          document.body.append(grid);
          const frames=[{index:0,frame:1,queued:true,offset:2001,status:'Ready'}];
          const feature=new ScanFrameListFeature({elements:{grid,summary},
            components:{FrameCard,KeyedList,createScanModeAdapter,ScrubNumber},frames:{
              list:()=>frames,
              view:model=>({key:'frame:0',sourceItem:model,frame:1,queued:true,
                offset:model.offset,status:'Ready'}),
              resolve:()=>frames[0],clampOffset:(_model,value)=>Math.round(value),
              formatOffset:value=>((Number(value)||0)*25.4/4000).toFixed(2),
              parseOffset:value=>Math.round((Number(value)||0)*4000/25.4),
              offsetDragStep:.05,offsetUnit:'mm'}});
          feature.render();
          const input=grid.querySelector('[data-frame-control="offset"]');
          const shown=input.value;input.focus();input.blur();
          const answer={shown,raw:frames[0].offset};feature.dispose();grid.remove();return answer;
        })()
        """
    )
    assert result == {"shown": "12.71", "raw": 2001}


def test_forced_render_repaints_loaded_framing_canvas_without_an_offset_change(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const {KeyedList} = globalThis.NkcolorBrowserState;
          const {ScanFrameListFeature} = globalThis.NkcolorScanFramesFeature;
          const grid = document.createElement('div');
          const summary = document.createElement('span');
          const frames = [{index: 0, frame: 1, queued: true, offset: 0}];
          let stripReady = false;
          const paints = [];
          const feature = new ScanFrameListFeature({
            elements: {grid, summary},
            components: {FrameCard, KeyedList, createScanModeAdapter, ScrubNumber},
            frames: {
              list: () => frames,
              view: model => ({
                key: `frame:${model.index}`, sourceItem: model, frame: model.frame,
                queued: model.queued, offset: model.offset, status: 'Ready',
                image: {kind: 'canvas', version: 'strip-1', alt: 'Frame 1'},
              }),
              resolve: view => view.sourceItem,
              clampOffset: (_model, value) => value,
            },
            media: {
              load: (_canvas, _source, view) => paints.push({
                version: view.image.version,
                stripReady,
              }),
            },
          });
          feature.render();
          feature.render();
          stripReady = true;
          feature.render({force: true});
          return {paints, cards: grid.children.length};
        })()
        """
    )

    assert result == {
        "paints": [
            {"version": "strip-1", "stripReady": False},
            {"version": "strip-1", "stripReady": True},
        ],
        "cards": 1,
    }


def test_keyed_render_preserves_scroll_empty_state_and_exact_disposal(browser):
    result = browser.evaluate(
        """
        (() => {
          const {FrameCard, createScanModeAdapter} = globalThis.NkcolorFrameCard;
          const {ScrubNumber} = globalThis.NkcolorScrubNumber;
          const {KeyedList} = globalThis.NkcolorBrowserState;
          const {ScanFrameListFeature} = globalThis.NkcolorScanFramesFeature;
          const workspace = document.createElement('div');
          workspace.style.cssText = 'width:200px;height:80px;overflow:auto';
          const grid = document.createElement('div');
          grid.style.cssText = 'width:500px;min-height:300px';
          const summary = document.createElement('span');
          workspace.append(grid);
          document.body.append(workspace);
          const frames = [
            {index: 0, frame: 1, queued: true, offset: 0, status: 'Queued'},
            {index: 1, frame: 2, queued: false, offset: 1, status: 'Not queued'},
          ];
          let disposals = 0;
          const feature = new ScanFrameListFeature({
            elements: {grid, summary},
            components: {FrameCard, KeyedList, createScanModeAdapter, ScrubNumber},
            frames: {
              list: () => frames,
              view: model => ({
                key: `frame:${model.index}`, sourceItem: model, frame: model.frame,
                queued: model.queued, offset: model.offset, status: model.status,
              }),
              resolve: view => frames.find(item => item.frame === view.frame) || view.sourceItem,
              clampOffset: (_model, value) => value,
            },
            media: {dispose: () => { disposals += 1; }},
          });
          feature.render();
          const first = feature.card('frame:0').element;
          const second = feature.card('frame:1').element;
          workspace.scrollTop = 70;
          workspace.scrollLeft = 25;
          grid.scrollTop = 11;
          grid.scrollLeft = 9;
          frames.reverse();
          frames[0].status = 'Scanning';
          feature.render();
          const reordered = [...grid.children];
          const scrollAfterReorder = [workspace.scrollTop, workspace.scrollLeft,
            grid.scrollTop, grid.scrollLeft];
          frames.splice(1, 1);
          feature.render();
          const remainingIdentity = grid.firstElementChild === second;
          frames.length = 0;
          feature.render();
          const empty = grid.firstElementChild;
          const emptyState = {
            count: grid.children.length,
            className: empty.className,
            text: empty.textContent,
            size: feature.size,
          };
          feature.render();
          const sameEmpty = grid.firstElementChild === empty;
          feature.dispose();
          feature.dispose();
          const answer = {
            reverseIdentity: reordered[0] === second && reordered[1] === first,
            updatedStatus: reordered[0].querySelector('[data-frame-role="status"]').textContent,
            remainingIdentity,
            cardCount: feature.size,
            disposals,
            summary: summary.textContent,
            scrollAfterReorder,
            emptyState,
            sameEmpty,
            childrenAfterDispose: grid.children.length,
          };
          workspace.remove();
          return answer;
        })()
        """
    )

    assert result == {
        "reverseIdentity": True,
        "updatedStatus": "Scanning",
        "remainingIdentity": True,
        "cardCount": 0,
        "disposals": 2,
        "summary": "Get thumbnails to begin.",
        "scrollAfterReorder": [70, 25, 0, 0],
        "emptyState": {
            "count": 1,
            "className": "scan-frame-empty",
            "text": "Get thumbnails to find frames.",
            "size": 0,
        },
        "sameEmpty": True,
        "childrenAfterDispose": 0,
    }


def test_activity_view_renders_progress_queue_timings_and_eta(browser):
    result = browser.evaluate(
        """
        (() => {
          const {scanEta} = globalThis.NkcolorScanFeature;
          const {ScannerActivityView} = globalThis.NkcolorScanFramesFeature;
          const root = document.createElement('details');
          const dot = document.createElement('span');
          const text = document.createElement('span');
          const track = document.createElement('span');
          const progressBar = document.createElement('span');
          const taskList = document.createElement('div');
          track.append(progressBar);
          root.append(dot, text, track, taskList);
          const view = new ScannerActivityView({
            elements: {root, dot, text, progressBar, taskList},
            eta: scanEta,
          });
          const summary = view.render({
            state: 'scanning',
            items: [
              {frame: 2, state: 'scanning', phase: 'scan', progress: 0.42,
               eta_seconds: 125, processing_times: {meter: 1500, pack: 250}},
              {frame: 3, state: 'queued', phase: 'waiting'},
            ],
          }, true);
          const busy = {
            summary,
            text: text.textContent,
            dotClass: dot.className,
            width: progressBar.style.width,
            indeterminate: track.classList.contains('indeterminate'),
            queue: root.classList.contains('has-queue'),
            rows: [...taskList.children].map(row => ({
              name: row.children[0].textContent,
              status: row.children[1].textContent,
              title: row.children[1].title,
            })),
          };
          view.render({state: 'failed', error: 'Scanner stopped now', items: []}, false);
          return {
            busy,
            failed: {
              text: text.textContent,
              dotClass: dot.className,
              width: progressBar.style.width,
              empty: taskList.textContent,
              queue: root.classList.contains('has-queue'),
            },
          };
        })()
        """
    )

    assert result == {
        "busy": {
            "summary": {"active": True, "busy": True, "failed": False, "queued": 1},
            "text": "Frame 2 · scan · 2m 5s",
            "dotClass": "scanner-activity-dot busy",
            "width": "42%",
            "indeterminate": False,
            "queue": True,
            "rows": [
                {
                    "name": "Frame 2",
                    "status": "scan · 42% · 2m 5s · meter\u00a01.50s · pack\u00a00.25s",
                    "title": "meter 1.50s · pack 0.25s",
                },
                {"name": "Frame 3", "status": "waiting", "title": ""},
            ],
        },
        "failed": {
            "text": "Scanner stopped",
            "dotClass": "scanner-activity-dot failed",
            "width": "0%",
            "empty": "Scanner stopped now",
            "queue": False,
        },
    }
