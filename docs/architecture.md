# Architecture

The browser talks only to `nkcolor-webui` on the scanner computer.

1. The Web UI opens the scanner through the `nkscan` Python binding. It gets
   device details, frame bounds, the framing strip, and previews.
2. The Web UI runs `nkscan` for a final scan. This keeps the meter images and
   scanner command records.
3. `ScanJob` writes one nkcolor packed TIFF for each completed frame.
4. `nkcolor.nikon.NikonEditSession` builds and applies the Nikon inversion.

## Server services

Phase 6 split application state into six services:

- `ProjectService` owns the project path, library, selection, and project
  generation.
- `EditorService` owns editor contexts, Nikon frame contexts, density data,
  and active render state.
- `ThumbnailService` owns edited-thumbnail caching and render slots.
- `SharedStateService` owns saved browser state, revisions, and merge rules.
- `ExportService` owns export rendering and optional Immich upload work.
- `ScanService` owns scanner jobs and temporary scanner records.

`State` in `app.py` is the application facade. It coordinates these services.
Each service owns its locks. A service does not read another service's private
state.

## HTTP routes

Phase 7 moved HTTP work into `routes/`. `primitives.py` owns request decoding,
authorization, response writing, and common error handling. `dispatcher.py`
maps each URL to one of five route modules:

- `status.py` serves the application, static files, status, shared state, and
  logs.
- `project.py` serves folders, project opening, library selection, deletion,
  and thumbnails.
- `editor.py` serves renders, histograms, geometry, pixel probes,
  Pre-calibration data, and Pre-calibration presets.
- `scanner.py` serves scanner status, discovery, previews, scans, cancellation,
  ejection, and scan presets.
- `export.py` serves exports.

Validated request and response records sit in `models/`. Route modules handle
transport only. Image, project, scanner, and persistence work stays behind the
application facade and services.

## Browser foundation

Phase 8 added shared browser foundations:

- `ApiClient` owns HTTP requests and common errors.
- `LatestRequest` aborts replaced requests and rejects stale results.
- `ObjectUrlStore` owns browser image URLs.
- `WorkerPool` bounds browser worker jobs.
- `KeyedList` preserves item identity, focus, and scroll position.
- `AppStore` provides named state sections and section-only updates.

`WorkspaceStateController` owns the project path and library as one value. It
also owns the scanner job, export formats, and preferences. It copies values at
each public boundary. Scanner frames remain outside it because their position
path is locked.

## Shared browser components

Phase 9 replaced repeated controls with shared classes:

- `FrameCard` and its Scan, Edit, and Pre-calibration adapters render frame
  items.
- `ImageThumbnail` loads and replaces thumbnail images.
- `CurveEditor` owns all curve gestures and curve point changes.
- `HistogramView` draws histogram data and pixel probes.
- `RangeControl` and `ScrubNumber` own repeated numeric controls.
- `RectangleTool` owns crop and analysis rectangle gestures.
- `ImageViewport` owns image layout, zoom, pan, and background display.

The Scan, Edit, and Pre-calibration lists use `KeyedList`. A refresh updates an
existing `FrameCard` when its key stays the same. This keeps focus, scroll, and
the current thumbnail node stable.

## Browser features

Phase 10 moved workspace behavior into `static/features/`.

- `ApplicationStartupController`, `SessionFeature`, `SessionDocumentSection`,
  `ProjectFeature`, `WorkspaceStateController`, and `ShellFeature` own startup,
  session restore, project actions, shared state, and tab state.
- `ScanFeature`, `ScanFrameListFeature`, `ScanWorkspaceCoordinator`, and
  `ScannerActivityView` own scanner polling, scan controls, frame cards, and
  scanner progress.
- `PrecalibrationFeature` and `PrecalibrationClientRenderer` own roll cards,
  density controls, the analysis rectangle, and optional browser rendering.
- `EditFeature`, `EditWorkspaceCoordinator`, `EditPreviewFeature`,
  `EditRenderFeature`, `EditGeometryFeature`, `EditPixelsFeature`,
  `EditViewportFeature`, `EditColorFeature`, and `SavedEditState` own the Edit
  workspace.
- `FrameLibraryFeature` owns the Edit frame rail and its thumbnail pipeline.
- `ExportFeature` and `PreferencesFeature` own their dialogs and controls.
- `FrameListCoordinator` sends one live model to the Scan, Edit, and
  Pre-calibration lists. It redraws only a section whose input changed.

`app.js` assembles these controllers. It also keeps the locked scanner adapter
functions described below.

## Styles

Phase 10 removed the old `style.css`. `styles/index.css` loads the style files
in a fixed order. The files separate variables, layout, shared components,
Scan, Pre-calibration, Edit, Export, Preferences, responsive rules, and their
temporary override layers. Boundary tests reject selectors that cross feature
files. Desktop and narrow display tests keep saved computed-style results.

## Work and browser processing

Phase 11 measured the final limits on the Mac.

The server uses at most eight priority workers. Background image work uses at
most four workers. It also uses at most one fewer worker than the total. This
keeps one worker available for the active image.

At browser startup, the client compares one CPU worker, several CPU workers,
and a compute shader when the browser supports it. It rejects a result that
does not match the fixed CPU reference. It stores the selection for that
browser build and server address.

The CPU throughput test measures every worker count from one through the
browser limit. It assigns the same total work to each candidate and selects
the fastest count. Edit still gives one image to one worker. Pre-calibration
uses the selected pool to process separate frames concurrently.

The Edit and Pre-calibration tabs make separate client-or-server decisions.
Each first use includes the required 16-bit transfer in the client time. The
server time includes its returned image. The browser also compares every Nikon
table word before it selects client processing.

Preferences has a browser-local override for testing the client experience.
It can override a slower result after the output matches. It cannot override
a failed output comparison. Automatic selection remains the default.

The Edit tab moves one reduced 16-bit scan into its selected worker. The
Pre-calibration tab moves each roll scan and exact meter image into a stable
worker. A worker keeps those buffers and reuses them. The main browser thread
does not retain another pixel copy. Completed roll previews remain compressed.
When CMS is on, the browser loads the matching immutable CML4 tables once and
runs CML4 after Nikon inversion. Each worker compares JavaScript with the
small exact WebAssembly implementation and keeps the faster matching result.
CMS-on and CMS-off timings stay separate. The compute shader remains a
CMS-off path until its CML4 result is exact.

There is no user memory limit. The server keeps prepared contexts until the
project changes. The browser keeps the source and meter buffers that the open
project needs. Full-detail work and export stay on the server.

Project opening prepares source pixels, automatic crop data, and density data.
It does not render every edited thumbnail. A visible thumbnail or the active
image starts that work when needed.

`BandingService` stores one calibration under the current project cache. The
pixels-only correction lives in `nkcolor.banding`. Editor sessions apply it to
raw RGB pixels before they build previews or run Pre-calibration. Prepared
cache keys include the calibration fingerprint. The raw-negative view reads
the packed TIFF directly and remains uncorrected.

## Cancellation and exact output

`EditRenderFeature` owns one abort controller for the active render. A newer
accepted edit aborts the obsolete request. Clear and dispose also abort it.
Generation and capture checks still reject any response that finishes late.
The browser applies the same stale-result checks to previews, thumbnails,
histograms, pixel probes, and Pre-calibration work.

Performance work must keep generated tables and image bytes exact. The Phase
11 comparison kept the five saved Phase 0 output identifiers. See the root
`docs/PERFORMANCE-HISTORY.md` for the retained result.

## Project and state files

`project.py` owns folder discovery. It accepts only nkcolor packed TIFF files.
It verifies the raw image and the enclosed Nikon data. It does not create a
metadata folder in the roll.

`state_store.py` owns JSON replacement. It uses unique temporary files,
serialized writes, and bounded retry delays. This prevents simultaneous
browser saves from sharing one temporary file.

`prepared_image.py` stores exact reduced source pixels, crop data, density
data, and rendered editor results in the application data folder. Source file
identity invalidates old prepared data.

## Locked scanner paths

The browser application keeps scanner frame merging, frame-to-capture lookup,
frame position checks, and framing-thumbnail drawing in its scanner adapter in
`app.js`. Feature controllers receive these functions. They do not copy or
change the position math.

The LS-50 and LS-5000 frame-position implementation in `nkscan/src/scan/` is
locked. The completed-scan publication step in `ScanJob._finish_frame` is also
locked. Their saved tests must pass before an explicit change to either path.

## Logs and access

`runtime_logging.py` configures the standard log levels. The stable process log
starts empty for each server run. It records scanner placement and failures.
Routine browser events and worker lifecycle events stay out of this log.

The development server accepts local-network connections without an access
token by default. The optional `--token` setting protects scanner movement and
local files.
