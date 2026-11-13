# nkcolor-webui

This is the scanner control and edit application for `nkscan` and `nkcolor`.
It runs on the computer connected to the scanner. A browser on another computer
can use it over the local network.

Use **File > Open Folder** to open a roll. The Web UI accepts only nkcolor
packed TIFF files. Each TIFF contains the raw RGB scan, infrared data, meter
images, and scanner records. New scans produce this format directly. The roll
folder has no matching metadata folders. The application data folder holds
edits and files that speed up the editor.

Set **Scan folder** in the Scan tab to choose the project for new scans. Clear
the field to use a temporary folder supplied by the operating system.

The first release has two preview sizes. It sends a small result while a curve
or matrix control moves. It sends a larger result after the control stops. The
full Nikon calculation still runs for both previews. Only the pixel count
changes.

The edit panel groups density curves, crosstalk, and stock plus development
presets under `Pre-calibration`. Presets are explicit edits. The base Nikon
reconstruction remains independent of the preset name.

The pre-calibration axis uses one measured density range for the open folder.
Each image contributes its 0.1% to 99.9% pixel range. This removes isolated
dust and defective pixels from the two ends while each histogram keeps its
true position on the shared axis.

On a multi-line scanner such as the LS-8000, `Calibrate banding` in the Scan
panel scans the first selected frame two times: one time in normal mode and
one time in Super Fine mode. The pair gives a banding correction for that
scanner model and resolution. When `Banding correction` is checked, each scan
is corrected when it is written to disk, and the capture records the
correction.

The geometry panel edits the crop on the image. Its green box has corner and
edge handles. A round handle above the box controls fine rotation.

One level tool accepts horizontal and vertical guides. It detects each guide's
direction from its angle. Each guide has movable ends and its own delete
button. Multiple horizontal guides use a length-weighted average. Multiple
vertical guides use their positions to estimate the angle at the image center.
The tool combines both groups when they agree. It reports an error when they
disagree by more than 1.5 degrees.

The Web UI detects the exposed frame with the NegPy autocrop method. It saves
one boundary record in the application data folder. Fine rotation always uses
a crop that stays inside that boundary. Open `Crop and rotate` to see the saved
boundary and the current real crop. The autocrop buffer moves each saved edge
inward by the selected number of full-scan pixels.

The crop editor receives one full-resolution 8-bit display image. The Nikon
color calculation keeps its original precision before that conversion. Crop,
rotation, flip, zoom, and pan then run in the browser without another image
render. Trackpad pinch changes zoom. Two-finger movement pans the image.
The pan area adds half of the preview-window size around every image edge, so
any edge can move to the center without letting the image disappear. Drag the
rotation number for small changes. Its arrow buttons move by 0.5 degrees.
The crop tool keeps a separate draft for each image while the section is open.
You can move between images without losing those drafts. It applies and saves
all pending crop work when you select Apply or close the section.
Use Raw negative beside the background controls to see the unedited scanner
pixels. This view does not change the saved edit.

## Run the current captured frame

```bash
python -m pip install -e ../nkcolor -e .
nkcolor-webui --capture ../images/verification/ls50/complete-20260902
```

The server listens on all local interfaces by default. Open its local IP
address on the MacBook. An optional token remains available through `--token`.

Live scanner thumbnails need the `nkscan` Python package. That package requires
Python 3.13. Full scans use the `nkscan` executable because it writes the full
meter and scanner command evidence. Each detected frame has left and right
quarter-turn controls. The framing thumbnail, preview, scan, edit, and export
use the selected orientation.

Dust removal runs inside nkscan. The server requests and keeps the infrared
scan when dust removal is active. nkscan measures its calibration from the
frame pixels and applies its verified scanner profile.

## Build the standalone server

Build on the same operating system and processor type as the server machine.
The build includes `nkcolor`, the `nkscan` command-line program, and the direct
`nkscan` scanner component.

On macOS or Linux:

```bash
./build-standalone.sh
```

On Windows PowerShell:

```powershell
.\build-standalone.ps1
```

For an early Windows test package from macOS or Linux, install `cargo-xwin`
and run `./build-windows-test.sh`. This produces a Windows x86-64 executable
with an embedded Python runtime. Validate the final release with the native
PowerShell build on Windows.

After changing `browser-native/src`, install Rust's `wasm32-unknown-unknown`
target and run `./build-browser-native.sh` before packaging. It writes
`static/nkcolor-native.wasm`: the browser pixel math (CML4, the Edit tab and
the pre-calibration steps). The page and the worker use it only after it
matches the JavaScript on test inputs.

The same test build also produces one large EXE. It extracts its runtime once
to `%LOCALAPPDATA%\nkcolor` and reuses that cache on later starts. This avoids
manual extraction of the many small Python files.

The self-contained result is in `dist/<system>-<processor>/`. The ZIP file in
`dist/` contains the same result. It needs no Python install. Windows opens a
command window for `nkcolor-server/nkcolor-server.exe`. On macOS, double-click
`Start nkcolor.command`, or run `./start-nkcolor.sh` from Terminal.

The server prints the URL for this machine and each local-network IP address.
On the first launch, it asks if it opens the default browser at each start.
It saves the answer in `browser-choice.json` in the data folder. Delete that
file to see the question again. `--browser` and `--no-browser` decide one
start and skip the question. It does not ask without a desktop session or a
console for input. Scans are stored outside the executable
in the selected roll folder.

Use `--data-folder PATH` to select the folder for settings and presets that
apply to all rolls. The default is `Pictures/nkcolor/app-data` on Windows and
macOS. Use `--project PATH` to open a roll when the server starts.

The header has separate scanner and software status controls. Expand the
software status to see active work, progress, and the next queued tasks. The
server keeps one worker available for the open image. Edited thumbnails and
full scan processing use the lower-priority background slot. The browser loads
only nearby thumbnails and limits concurrent thumbnail requests.

On Windows, the launcher keeps server output and crash details in
`%USERPROFILE%\Pictures\nkcolor\logs\nkcolor-server.log`. The console prints
this path. Development builds use the `DEBUG` log level by default. Set
`NKCOLOR_LOG_LEVEL=INFO` for a smaller log.
