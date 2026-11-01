# Remaining `app.js` decomposition audit

## Scope

This audit first inspected `static/app.js` at SHA-256
`b8a4e0e9fe007ff56a8d7daca52b7d39f0fb8e324eac451dbf458bb4871de86d`.
`EditPreviewFeature` was integrated during the audit. The current file at the
end of the audit is identified in the validation section. Function names are
the stable extraction anchors. The listed line ranges refer to the current
file at that final hash.

This plan does not change the Nikon pixel path. It does not change scanner
positioning. The accepted LS-50 and LS-5000 path remains locked by Rule 194.

The target is a small `app.js` that does only these tasks:

1. Read the browser component globals.
2. Collect the required page elements.
3. Construct shared services and feature controllers.
4. Connect feature events.
5. Start the session and register one page cleanup action.

The target file should contain no image math, crop math, scanner placement
math, card rendering, request queue, polling loop, or direct control handler.
A useful size limit is 150 physical lines.

## What already exists

The current feature files have useful boundaries:

| File | Current owner |
| --- | --- |
| `features/preferences.js` | Preferences dialog state and list controls |
| `features/export.js` | Export controls and requests |
| `features/edit.js` | Image selection order and stale-selection control |
| `features/precalibration.js` | Roll-card refresh and histogram-source selection |
| `features/scan.js` | Scanner settings, capability state, and scan job requests |
| `features/scan-frames.js` | Scan cards, offset input lifetime, queue input lifetime, and scanner activity display |
| `features/edit-preview.js` | Fast and full preview requests, raw view, stale-result control, and view preservation |

`scan-frames.js` is present and has focused browser tests. `index.html` does not
load it yet. `app.js` still contains the older scan-card and scanner-activity
code. Treat its integration as pending work.

The shared browser controls are also separate. These include `FrameCard`,
`CurveEditor`, `HistogramView`, `RangeControl`, `RectangleTool`, `ScrubNumber`,
`ImageViewport`, `ImageThumbnail`, `KeyedList`, and `AppStore`.

## Current ownership problems

`app.js` holds several copies of the same state. The main examples are
`state`, `frameEdits`, page controls, and `appStore`. `appStore` receives writes
at lines 140-142, but no production code reads it. Keep one source of truth
before more features use it.

The file also binds page events as soon as each block loads. Tests cannot
construct or dispose most blocks in isolation. The page cleanup block must know
details from the thumbnail worker, pop-out editor, shared state, and object URL
store.

The largest remaining coupling is the frame list. `renderFrameLists()` at line
740 knows scanner frames, library items, selection, pre-calibration, crop edit
versions, scan pointer state, and three page layouts. This function can cause
an unrelated state update to touch the Edit rail.

The second largest coupling is the editor. Draft rendering, browser pixel work,
histograms, curves, grading, crop drafts, guides, viewport adapters, and pixel
inspection still share the global fields declared near the start of the file.

## Smallest safe set of new modules

Six new feature modules are sufficient. Two small shared services keep
repeated low-level work out of those modules. A smaller set would combine
independent lifetimes or would create another large feature file.

### 1. `features/project.js`

Move lines 244-286 here. This module owns the File menu, folder dialog, folder
creation, path navigation, and project-open request.

Use this interface:

```js
new ProjectFeature({
  elements,
  request,
  serializers: {openFolder, createFolder},
  readStartPath,
  notify,
})
```

Expose `bind()`, `open(mode)`, `setProject(path, library)`, and `dispose()`.
Emit `opening`, `opened`, and `error`. The controller must close the dialog and
emit `opening` before it waits for the server.

Dependencies: the API request function and folder request serializers. It must
not depend on the editor, scanner, or card views.

Regression tests:

- The dialog lists places, path parts, folders, and an empty state.
- Project, scan, and export modes update the correct path.
- Open closes the dialog before the request resolves.
- Open emits the provisional library without a page reload.
- A failed packed TIFF reports its server error.
- A new folder refreshes the browser at the new path.

### 2. `features/session.js`

Move lines 126-149, 174-210, the shared-state parts of `refreshStatus()` at
line 808, and the page-hide state send at line 822 here. This module owns the server identity,
revision, delayed save, polling, restart reset, and conflict guards.

Use this interface:

```js
new SessionFeature({
  request,
  serializeUpdate,
  clientId,
  sections: {edit, project, scan, precalibration, preferences},
  guards: {hasGeometryDraft, hasPrecalibrationDrag},
  activity: {renderWork, renderServerRender},
  reportError,
  schedule,
})
```

Each section supplies `snapshot()` and `apply(value, envelope)`. This removes
the large cross-feature assignment in `applySharedState()`. Expose `hydrate()`,
`scheduleSave()`, `saveNow()`, `startPolling()`, and `flushOnPageHide()`.

Dependencies: feature state adapters and the shared-state serializer. It must
not query page controls.

Regression tests:

- A new server identity resets the old revision.
- A state from this client does not apply twice.
- A pending crop draft blocks remote edit replacement.
- A pre-calibration drag blocks remote curve replacement.
- A newer local change stays dirty while an older save completes.
- Scanner queue selection stays local during a card action.
- Browser-only tab, zoom, pan, and panel state never enters the snapshot.
- The page-hide send contains the last edit and crop draft.

### 3. `features/frame-library.js`

Move source association at lines 668-671. Move card and view code at lines
685-721. Move `renderFrameLists()` and selection at lines 745-747. Move the
context menu at lines 751-753. This module owns logical frame-to-capture
association, Edit cards, Pre-calibration card input, selection, context menus,
and stable keyed lists. It also owns the frame-list signature. The locked code
at lines 672-684 stays in place.

Use this interface:

```js
new FrameLibraryFeature({
  elements,
  components: {FrameCard, KeyedList, createEditModeAdapter,
    createPrecalModeAdapter},
  thumbnails,
  readEdit,
  actions: {activate, preview, scan, remove, selectionChanged},
  reportError,
})
```

Expose `update(model, {force})`, `renderEdit()`, `precalibrationEntries()`,
`selectedCaptures()`, `invalidateCapture(id)`, and `dispose()`.

Dependencies: the thumbnail service below, card components, and injected
actions. The module receives scanner frames as data. It does not calculate or
change scanner positions.

Regression tests:

- A scan replaces its matching preview without replacing the card node.
- An unrelated image update preserves the rail node and scroll position.
- Source order is completed scan, preview, then framing thumbnail.
- A saved crop changes the thumbnail version and rejects the older response.
- Open state and batch selection remain independent.
- Batch apply updates only selected images.
- Pending and unreadable images keep the correct actions.
- The context menu enables Preview, Scan, and Delete from the actual source.
- The same logical frame appears once in each list.

### 4. `features/edit-color.js`

Move lines 436-564 here. Also move the editor-control part of line 147 and the
exact-output labels at lines 295-298 here. This module owns output curves,
balance controls, the top histogram, the curve histogram, LCH controls,
grading wheels, clipping indicators, and completed color edits.

Use this interface:

```js
new EditColorFeature({
  elements,
  state,
  components: {CurveEditor, HistogramView, RangeControl, ScrubNumber},
  pixels,
  readCropPixels,
  preview,
  commit,
})
```

Expose `bind()`, `sync()`, `clear()`, `setHistograms(source, live, lch)`,
`sample(point)`, and `dispose()`.

Dependencies: the pure pixel service below and shared control classes. It must
not send API requests or change scanner state.

Regression tests:

- Every curve uses `CurveEditor` for add, move, capture, delete, and commit.
- A point added on the straight line leaves every output byte unchanged.
- Source and Live histogram modes use the correct counts.
- The histogram uses the active crop and a linear vertical scale.
- The clipping arrows report the correct per-channel counts.
- Each slider previews during input and commits once at completion.
- A grading drag keeps hue and strength independent and ends on lost capture.
- A color edit does not replace or move either Edit sidebar.

### 5. `features/edit-geometry.js`

Move lines 565-649 here. Move the geometry-control part of line 147 here.
This module owns crop drafts, rotation, flips, crop overlays, guide lines, the
Apply action, and draft changes across image selection.

Use this interface:

```js
new EditGeometryFeature({
  elements,
  state,
  components: {RectangleTool, ScrubNumber},
  viewport,
  requestGeometry,
  requestLevel,
  notify,
})
```

Expose `bind()`, `open()`, `draftFor(key)`, `applyAll()`, `sync()`, `clear()`,
and `dispose()`.

Dependencies: the image viewport, geometry endpoints, and shared controls. It
must not render color or send shared state itself. It emits `draft`, `applied`,
and `thumbnail-invalidated`.

Regression tests:

- A crop drag or edge move turns Auto crop off.
- Manual crop movement can use the full image.
- Fine rotation stays safe for the selected crop.
- Crop work stays private until Apply or section close.
- Pending crop work follows each image and applies to all changed images.
- Enter applies only when an editable control does not own the key.
- Pointer release ends a gesture but does not commit the crop.
- Apply refreshes histograms and thumbnail versions once.
- Rotation, flips, guides, and reset preserve the required crop choices.

### 6. `features/shell.js`

Move lines 73-75, 115-125, 401-405, 415-420, and 811-821 here. Also move the
non-state startup handlers from line 822 here. This module owns tabs, the clean viewer,
follow-session control, the adjustable rail, software work display, debug log,
and page-level cleanup.

Use this interface:

```js
new ShellFeature({
  elements,
  workspaces: {scan, precalibration, edit, export},
  request,
  serializeEmpty,
  localStorage,
  notify,
})
```

Expose `bind()`, `activate(name)`, `renderWork(work)`, `renderDebugLog(data)`,
`setFollowing(value)`, and `dispose()`.

Dependencies: workspace `setActive()` methods and small injected callbacks.
It must not own shared edit, project, or scanner state.

Regression tests:

- Tab order stays Scan, Pre-calibration, Edit, Export.
- Each tab activates one workspace and preserves inactive workspace nodes.
- Rail drag keeps its node mounted and restores its saved width.
- Viewer-only mode exits when browser full screen exits.
- Follow-session state stays local to the browser.
- Debug copy, download, clear, and closed-panel polling work.
- Dispose closes the pop-out, worker pool, thumbnails, and object URLs once.

## Two shared services

### `thumbnail-pipeline.js`

Move lines 43-46, 77-88, and the keyed-list helpers near lines 718-721 here.
This service owns visibility,
bounded blob loads, object URLs, image controller lifetime, and keyed card
reconciliation. It is shared by Scan, Edit, and Pre-calibration.

Use `setMemoryLimit()`, `load(image, source)`, `release(image)`,
`reconcile(container, cards, scrollContainers)`, and `dispose()`.

Keep the existing `ImageThumbnail`, `ThumbnailBlobLoader`, `ObjectUrlStore`,
and `KeyedList` tests. Add a 38-image browser test. Verify the concurrency
limit, stale-result rejection, URL release, node identity, and scroll position.

### `edit-pixels.js`

Move the pure functions from lines 436-468 and 484-500 here. These functions
build output tables, apply grading and LCH controls, count histogram bins, and
measure clipping. The module must not read the document or global edit state.

Pass all edit values as arguments. Compare complete output byte arrays for the
identity case and for each control. Add an exact test for a new point on a
straight curve. Compare all 256 histogram bins and every clipping count.

## Work that moves into existing features

Do not create more files for these groups:

| Current lines | Destination | Reason |
| --- | --- | --- |
| 48-53, 89-114, 299-314, 422-524, 594-603, and 706-717 | `features/precalibration.js` | These are the shared density controls, current histogram source, analysis rectangle, presets, client toggle, and roll refresh. |
| 172-173, 315-414 | `features/edit-preview.js` | These are editor clearing, draft and base rendering, viewport adapters, zoom and background controls, and pixel inspection. Full preview and raw view are already in this feature. |
| 212-240, 650-667, 722-744, and 754-807 | `features/scan.js` and `features/scan-frames.js` | These are scanner status, settings, presets, requests, jobs, cards, and activity. Keep the locked coordinate helpers injected. |
| 251-252 and 287-293 | `features/preferences.js` | These are preference application and configurable quick actions. |
| 748-750 | `features/export.js` | These prepare the selected edits and start export. |
| The selection helpers near 687-689 and the wiring near 758-778 | `features/edit.js` | These select and move between images and connect the Edit color, geometry, and preview modules. |

The client pre-calibration worker stays inside `PrecalibrationFeature` as an
internal helper. It is only used by that feature. Give it a small private class
in the same file if the worker lifetime makes the main class hard to test.

Finish `EditPreviewFeature` instead of adding another render controller. Keep
its current request cancellation, raw view, and image-position behavior. Add
the remaining draft render, base image, viewport control, and pixel inspection
through injected services. Do not move browser pixel math into this feature.

## Locked scanner positioning boundary

The following current code is part of the protected browser-to-scanner path:

- Lines 150-169: frame normalization, adjustment limits, submitted rectangle,
  and shared-frame reconciliation.
- Lines 672-684: source offset checks and the absolute framing-strip crop.
- Lines 729 and 779-780: scan orientation and the exact frame request/table
  payload.
- Lines 755-756: detected rectangles, scanner default offsets, measured
  thumbnail frame data, and job result association.

Do not rewrite, simplify, rename, or relocate these functions during the
feature extraction. First integrate `ScanFrameListFeature` around them through
injected callbacks. This removes card event code without changing a coordinate.

The final move of these functions out of `app.js` needs explicit permission to
reopen the locked path. If that permission arrives, move them byte for byte to
`scanner-positioning-baseline.js`. Do not combine that move with any behavior
change. Run the LS-50 hardware-value test in `nkscan/src/scan/framing.rs`, the
captured values in `nkscan/docs/LS50_POSITIONING_BASELINE.md`, the scanner
command tests in `tests/test_scanner.py`, and a browser-to-request fixture that
checks every rectangle and offset. Until that separate approval, these small
functions are the only allowed non-assembly exception in `app.js`.

## Dependency direction

Use this one-way dependency order:

```text
shared controls and pure services
  -> Edit color / Edit geometry / thumbnail service
  -> Edit preview / frame library / Pre-calibration / Scan frames
  -> Edit / Scan / Project / Export / Preferences
  -> Session
  -> Shell
  -> app.js assembly
```

Feature modules communicate through injected callbacks or the section adapters
used by `SessionFeature`. A feature must not import another feature's page
elements. `app.js` may connect events, but it must not implement an event.

Avoid direct calls from Scan to Edit. Scan emits a changed library item.
`FrameLibraryFeature` updates the card. `EditFeature` decides whether the open
item changes. This preserves the rule that a completed scan does not open by
itself.

## Extraction order and gates

Each step must keep the full Web UI usable. Each step must add focused tests
before the move.

1. **Pin the current behavior.** Add browser tests for the shared-state guards,
   crop draft lifetime, frame source choice, list node identity, client
   pre-calibration fallback, and render replacement. Replace source-string
   assertions in `test_static_ui.py` only after an equivalent behavior test
   passes.
2. **Integrate `scan-frames.js`.** Load the existing module. Replace only the
   duplicate card and activity handlers. Inject every current coordinate helper
   without alteration. Run `test_scan_frames_feature.py`, scanner route tests,
   scanner command tests, and the locked nkscan baseline test.
3. **Extract the two shared services.** Move thumbnail lifetime first. Move pure
   pixel functions second. These have no feature-state dependency.
4. **Finish `PrecalibrationFeature`.** Move its controls, histogram selection,
   client worker, and analysis rectangle. Verify all roll cards refresh after
   one completed edit. Verify a late histogram cannot replace the selected one.
5. **Extract `EditColorFeature`.** Keep server rendering unchanged. Compare
   browser pixel bytes and histogram bins before and after the move.
6. **Extract `EditGeometryFeature`.** Preserve draft and Apply boundaries.
   Verify saved crop thumbnails and stable sidebars before the next step.
7. **Finish `EditPreviewFeature`.** Connect it to the two Edit modules through
   callbacks. Move the remaining draft render, viewport adapter, and pixel
   inspection. Test stale requests, image stability, and processing states.
8. **Extract `FrameLibraryFeature`.** Move Edit and Pre-calibration card views,
   selection, and menus. Keep the current keyed nodes. Verify rail scroll and
   card identity with actual browser events.
9. **Finish the existing Scan, Preferences, and Export features.** Move their
   remaining controls and request adapters. Keep scanner placement callbacks in
   `app.js` under the locked exception.
10. **Extract `ProjectFeature`.** Test immediate folder-open feedback and the
    provisional library.
11. **Extract `SessionFeature`.** Make the feature section adapters the only
    shared-state read and write path. Remove the unused duplicate `appStore`
    writes, or make that store the sole state source before this step ends.
12. **Extract `ShellFeature`.** Move page-only controls and cleanup. Reduce
    `app.js` to construction, event connection, and `start()`.

After every step, run the focused browser test, `tests/test_static_ui.py`, and
the feature tests that consume the changed interface. Run the complete Web UI
suite before the step is accepted. Redeploy the macOS Web UI after each code
change.

## Audit validation

The final audited `app.js` has SHA-256
`0bf678de90a5402d7cba68ef0177d2e07524bcb974e0153155990813f953c805`.
It has 822 physical lines and 159,401 bytes. `edit-preview.js` is loaded by the
page. `scan-frames.js` is present with tests but is not loaded by the page.

The focused browser suites for Edit preview, Scan frames, and Pre-calibration
pass together: 17 tests passed.

## Final acceptance checks

- `app.js` is at most 150 physical lines, apart from the temporary locked
  scanner-positioning exception.
- `app.js` contains no function that calculates pixels, geometry, histograms,
  frame placement, or a card view.
- Every feature has a constructor test, a normal-flow browser test, a stale or
  failed request test, and a `dispose()` test.
- Every pointer controller tests pointer-up, pointer-cancel, lost capture, and
  disposal.
- Card updates preserve DOM node identity and scroll position.
- The full Web UI test suite passes on macOS.
- The visual or DOM snapshots for shared cards and controls do not change
  unless the step intentionally changes the interface.
- The accepted LS-50 and LS-5000 positioning values remain exact.
