# Architecture

The browser talks only to `nkcolor-webui` on the scanner computer.

1. The Web UI opens the scanner through the `nkscan` Python binding. It gets
   device details, frame bounds, the framing strip, and previews.
2. The Web UI runs the `nkscan` command line for a final scan. This keeps the
   meter images and scanner command records.
3. `ScanJob` (`services/scan_service.py`) writes one nkcolor packed TIFF for
   each completed frame.
4. `nkcolor.nikon.NikonEditSession` builds and applies the Nikon inversion. A
   frame without complete Nikon evidence opens in `FileEditSession`
   (`file_editor.py`), which uses the pixels-only emulation or Nikon's slide
   tables.

The server needs the nkcolor native library. When it does not load, the
server starts, logs the reason, and each image step returns HTTP 503 with
that reason.

## Render path

Stage order: scanner RGB, infrared dust removal, pre-calibration, Nikon's
frame setup and inversion, Digital ROC/GEM (off), Digital DEE, Nikon CMS,
colour fringe correction, output edits, geometry, encode.

Each stage has its own immutable cache key, so a later change reuses the
earlier results (`render/dependencies.py`):

```text
SourceKey -> PrecalibrationKey -> InversionKey -> DragKey -> DeeKey -> CmsKey
  -> FringeKey -> OutputKey -> GeometryKey -> EncodeKey
```

There is no user memory limit. A render holds one full-resolution source
mapping and at most one full-resolution output buffer.

## Server services

`State` in `app.py` is the application facade. Each service owns its locks
and does not read another service's private state.

- `ProjectService`: project path, library, selection, project generation.
- `EditorService`: editor contexts, Nikon frame contexts, density data,
  active render state.
- `ThumbnailService`: edited-thumbnail caching and render slots.
- `SharedStateService`: saved browser state, revisions, merge rules.
- `ExportService`: export rendering, Grayscale, ICC profiles, optional Immich
  upload.
- `ScanService`: scanner jobs, thumbnails, frame placement, temporary
  scanner records.
- `RollNegativeService`: roll film base and film settings.
- `RollAnalysisService`: Analyze roll and the automatic steps that use it
  (Neutralize, measured slopes, frame lights).
- `ChartMarkService`: test chart corners and patches.
- `GreyPickService`: picked greys.
- `BandingService`, `BandingRecordService`, `BandingDiagnosticsService`:
  per-frame banding correction from each scan's own pixels
  (`nkcolor.banding_frame`), a record of how much each scan needed, and a
  diagnostics folder from one matched pair scan. The raw-negative view reads
  the packed TIFF directly and stays uncorrected.

## HTTP routes

`routes/primitives.py` owns request decoding, authorization, response
writing and error handling. `dispatcher.py` maps each URL to one of five
modules: `status.py` (application, static files, status, shared state,
logs), `project.py` (folders, project opening, selection, deletion,
thumbnails), `editor.py` (renders, histograms, geometry, pixel probes,
Pre-calibration), `scanner.py` (status, discovery, previews, scans,
calibration, focus, cancellation, ejection, presets), `export.py`.

The route list, with method, path, request and response model, is in
`models/route_registry.py` (`ROUTES`), checked by
`tests/test_route_registry.py`. Read it there.

- With an access token set (`--token`), every route needs it. The root GET
  takes it in the query and stores it in the `nkcolor_token` cookie. A bad
  token returns 403. The default is no token.
- A POST body over 2,000,000 bytes is rejected, and the body must be a JSON
  object, before route work starts (`MAX_JSON_BODY_BYTES`).
- Bad input returns 400, a missing native library 503, any other failure
  500, each as `{"error": ...}`. JSON responses use
  `Cache-Control: no-store`. Unknown routes return 404.

## Browser

- Foundations: `ApiClient`, `LatestRequest` (aborts replaced requests),
  `ObjectUrlStore`, `WorkerPool`, `KeyedList` (keeps item identity, focus and
  scroll), `AppStore`.
- Shared components: `FrameCard` with Scan, Edit and Pre-calibration
  adapters, `ImageThumbnail`, `CurveEditor`, `HistogramView`,
  `RangeControl`, `ScrubNumber`, `RectangleTool`, `ImageViewport`.
- Feature controllers live in `static/features/` (session, project, shell,
  scan, scan frames, Pre-calibration, Edit preview, render, geometry,
  pixels, colour, frame library, export, preferences).
  `FrameListCoordinator` sends one model to the three frame lists. `app.js`
  assembles the controllers and keeps the scanner adapter functions (frame
  merging, frame-to-capture lookup, position checks, framing thumbnail).
- `styles/index.css` loads the style files in a fixed order. Boundary tests
  reject selectors that cross feature files.

## Work limits and browser processing

- The server uses at most eight priority workers. Background image work uses
  at most four, and at most one fewer than the total (`work_queue.py`,
  `worker_limits`).
- At startup the browser compares one CPU worker, several CPU workers, and a
  compute shader when supported. It rejects a result that does not match the
  fixed CPU reference, and keeps the fastest match for that browser build
  and server address. The browser also compares every Nikon table word
  before it selects client processing.
- The Edit and Pre-calibration tabs decide client or server processing
  separately. Preferences can override a slower result, never a failed
  comparison.
- With CMS on, the browser loads the CML4 tables once and runs CML4 after
  Nikon inversion, in JavaScript or WebAssembly, whichever is faster and
  matches. The compute shader stays a CMS-off path.
- Full-detail work and export stay on the server. Project opening prepares
  source pixels, automatic crop data and density data. It renders an edited
  thumbnail only when it is visible.

## Cancellation

`EditRenderFeature` owns one abort controller for the active render. A newer
edit aborts the old request. Generation and capture checks reject any late
response. Previews, thumbnails, histograms, pixel probes and Pre-calibration
work use the same checks.

## Project and state files

- `project.py` accepts only nkcolor packed TIFF files. It verifies the raw
  image and the enclosed Nikon data. It does not create a metadata folder in
  the roll.
- Saved edits and settings live in SQLite in the application data folder,
  with an append-only history (`edit_repository.py`).
- `state_store.py` replaces JSON files with unique temporary files,
  serialized writes and bounded retries.
- `prepared_image.py` stores reduced source pixels, crop data, density data
  and rendered results in the application data folder. The source file
  identity invalidates old data.
- The application data folder is `~/Pictures/nkcolor/app-data` on macOS and
  Windows, or under `XDG_DATA_HOME` on Linux. `NKCOLOR_DATA_DIR` changes it
  (`launcher.default_library`).

## Automatic crop

The detection is adapted from NegPy commit `ed7cc6fc` (GPL-3.0): several
adaptive threshold trials, agreement between trials, a surround check, and a
per-side walk from the film edge. The detected crop is then trimmed, about
its centre, to the nearest film aspect ratio (`_FILM_RATIOS`). Code:
`autocrop.py` (reference), Rust `nkcolor/native/src/autocrop`.

## Logs

`runtime_logging.py` configures the log levels. The process log starts empty
for each server run and records scanner placement and failures. Routine
browser events and worker events stay out of it. The console prints the log
path.

## Tests

From `nkcolor-webui`:

```sh
env PYTHONPATH=. ../.venv/bin/pytest -q
```

Package smoke test, after `./build-standalone.sh`:

```sh
../.venv/bin/python tools/smoke_macos_package.py
```

`tools/benchmark_workloads.py` measures the workloads. The output hashes it
checks are in `tests/test_benchmark_workloads.py`. Paths, interfaces,
required tests and lock state of each component are in the workspace
`COMPONENTS.toml`.
