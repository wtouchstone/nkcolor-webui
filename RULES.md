# nkcolor-webui rules

1. This application controls `nkscan` directly. It calls `nkcolor` only for
   color processing after pixels and capture evidence exist.
2. Keep scanner access on the host that runs this server.
3. The current development server uses a plain local IP address without an
   access token.
4. Preserve all `nkscan` evidence required by the `nkcolor` capture format.
5. Keep the last completed image visible while a density edit rebuilds Nikon
   tables. Show a small bottom-right spinner. Do not show an approximate
   inversion.
6. Do not put the archived fitted training views in this application.
7. Group the density curve, crosstalk, and stock plus development presets under
   `Pre-calibration`. A preset is an explicit edit. It does not change the base
   Nikon reconstruction.
8. Edit crop and level guides directly on the image. Do not use crop number
   fields. Each level guide has movable ends and a center delete button.
9. Keep edit controls compact. Keep `Pre-calibration` closed by default. Zoom
   and pan only inside the image window. Use icon buttons for orientation.
10. Use a full-resolution crop image. Do not rerun color processing during crop
    edits. Keep the full rotated image in view. Support trackpad pinch and pan.
11. Keep color calculations at source precision. Convert the live preview to
    8-bit only after color processing. Prefer browser-side display edits.
12. Preserve the image shape. Allow half-window pan margins. Use a draggable
    rotation number with 0.5-degree arrow buttons instead of a slider.
13. Use the full-resolution display image outside the crop tool. Define 100%
    as one image pixel per display pixel. Provide Fit, 100%, 200%, and 400%
    controls. Allow zoom below Fit. Drag the crop interior to move it. Drag
    near crop corners to rotate it. Reset must preserve detected-crop settings.
14. Keep crop controls outside the image bounds when needed. Enter crop mode
    at 80% of Fit. Provide white, middle grey, dark grey, and black backgrounds.
15. Compute color-editing histograms from the current crop. Show RGB
    histograms at the top of the Edit tab and the selected histogram under the
    curve. Provide RGB and per-color curves with movable end points. Use
    verified Nikon Scan math for brightness, contrast, and RGB balance. Apply
    edits in the browser, then request a full-precision server result when the
    pointer is released.
16. Order the Edit sidebar as the combined histogram, Pre-calibration, Crop and
    rotate, then Color. Use full-width top-level and nested sections. Overlay
    red, green, blue, and white crop-only histograms in one square plot. Start
    output curves with black and white points only. Add a point with one click.
    Give the two end points separate input-axis and output-axis controls. Add an
    outer hue control to each grading wheel. Put Nikon CMS first in Color.
    Disable it and show explanatory hover text when the capture lacks the
    required information. Show only the white combined RGB histogram behind
    the RGB curve.
17. Use a two-to-one top histogram with Live and As scanned modes. Give the
    sidebar and curves more space. Prefer direct controls over repeated labels.
    Add curve points on pointer-down. Provide selected-curve and all-curve
    resets. Make grading strength drags resist hue changes. End every grading
    drag on pointer release or lost capture. Use stacked manual RGB exposure
    sliders with editable, horizontally draggable values.
18. Put the histogram mode toggle inside Curves and show one mode label at a
    time. Thin the curve controls and give the end controls more room. Hide the
    Nikon builder graphs. Refresh the scanner list when its selector is used.
    Auto-select the first scanner or show that none are connected. Use a Focus
    mode selector and show only its relevant controls. Make the Scan workspace
    a per-frame thumbnail list with offsets and queue state. Show the same list
    left of Edit. Prefer scan pixels, then preview pixels, then the framing
    thumbnail.
19. Keep the displayed image size fixed while a density edit rebuilds Nikon's
    inversion tables. Show whether the rebuild or final render is still active.
20. Ship a repeatable standalone server build. Bundle both the `nkscan`
    executable and Python scanner component, plus `nkcolor`. Show the local
    network addresses in a console. Open a browser only when a desktop session
    exists. Keep headless startup working. Include a plain shell launcher for
    macOS and Linux packages.
21. Never fill the editable curve path. Keep histogram outlines visible in the
    Curves tool. Use display buckets for the top histogram. Keep all 256 values
    and use light smoothing in the Curves histogram.
22. Delete an added Curves point when the user drags it outside the inner plot.
    Never delete the black or white end point this way.
23. Put shadow and highlight clipping arrows in the top histogram corners.
    Color each arrow from the channels that clip. Show total and per-channel
    crop percentages when the user hovers over it.
24. Treat a server-side folder as the current project. Add File > Open Folder
    and a scan-folder choice. Use an operating-system temporary folder when no
    scan folder is selected. Discover existing TIFF files. Detect negative film
    from pixels. Use Nikon reconstruction when the image's `nikon-metadata`
    evidence is complete. Otherwise use pixels-only emulation and show a yellow
    warning on the thumbnail.
25. Keep cross-platform build scripts. Build final packages on their target
    operating systems. Rebase the `nkscan` fork before release builds.
26. Provide one Windows x86-64 test EXE that contains the full runtime. Extract
    it once under the user's local application-data folder and reuse the cache.
    Keep the native Windows build as the release artifact.
27. Use nkscan's detected frame boundaries. Expose one left-to-right frame
    offset. Make previews editable and replace them with completed scans.
28. Make the Edit thumbnail rail resizable. Use square thumbnail areas and fit
    each image without stretching it.
29. Enable infrared dust removal by default. Use one glowing Live histogram
    toggle, off by default. Call manual exposure Analog gain. Use an unchecked
    Eject after scan option.
30. Export TIFF, PNG, and JPEG XL at 8-bit or 16-bit depth from a separate
    Export tab. Use each image's saved full-resolution edit and crop.
31. Keep batch selection separate from the open image. Use a circular control
    on each available image. Apply completed edits to checked images only when
    Batch edits is enabled.
32. Use a strong midpoint adjustment for temporary framing thumbnails. Do not
    change scanner pixels, previews, or scans.
33. Use the in-page server folder browser for project, scan, and export paths.
    Do not open a native folder picker on the scanner host.
34. Migrate old scan settings to the required Nikon defaults once. Keep dust,
    preview dust, infrared, meter passes, Nikon metering, center autofocus, and
    full Nikon capture enabled. Keep automatic ejection disabled.
35. Show each frame offset as a scrub number that starts at zero. Add the
    automatic centering position behind that visible adjustment.
36. Reuse saved frame rectangles for previews and scans. Do not run a second
    full-strip thumbnail pass after the first frame detection pass.
37. Use one measured density range across all images in the open folder for the
    pre-calibration curve. Reject sparse extreme pixels such as dust. Do not
    normalize this curve per image.
38. Keep a frame card mounted for the full checkbox or offset interaction. Let
    the browser toggle a checkbox once and preserve offset edits during polls.
39. Migrate saved scan settings once to Color negative and Film default white
    balance. Preserve later user changes.
40. Build and update Windows only. Keep the Mac server stopped unless the user
    asks for it.
41. Record browser control events and state refreshes in a server-side debug
    log. Let the user view, copy, download, and clear it in the Web UI.
42. Do not open a preview or completed scan automatically. Update its frame
    thumbnail and keep the current editor image and tab unchanged.
43. Render every preview and scan thumbnail from that frame's saved rotation,
    crop, pre-calibration, and color edits. Keep it current when another frame
    is open and after a page refresh.
44. Implement all horizontally draggable numbers with one reusable control.
    Use pointer lock during each drag so the screen edge does not stop it. Keep
    click-to-type behavior.
45. Update the framing thumbnail live during a frame-offset drag without a new
    scanner operation.
46. Keep detected frame positions inside the scanner's physical feed range.
    Compare Nikon Scan's binary behavior before changing frame detection.
47. Write server output and unhandled failures to a stable host-side log file.
    Show its path in the console. Give each server process an identity so a
    browser resets its state revision after a server restart.
48. Record compact browser and server timing summaries in the Web UI debug log.
    Include request time, image decode time, render time, response size, and
    active server thread count where applicable. Keep logging overhead small.
49. Start the server without opening a browser. Print its addresses in the
    console. Open a browser only when the user supplies `--browser`.
50. Keep the density axis and pre-calibration controls shared. Show only the
    current frame's density histogram. Clear an old histogram while the new
    frame loads and reject late results from an older frame.
51. Make a selected scan folder the current project folder immediately. Keep
    its path and load its scans in the Web UI.
52. Make the frame position shown in the thumbnail match preview and full-scan
    placement. Log every coordinate change from detection through acquisition.
53. Rotate scanner previews and completed scans 90 degrees clockwise by
    default so they match the framing thumbnail.
54. Keep server logic in small reusable modules with focused tests. Remove dead
    code only after supported call paths are checked.
55. Optimize for low-power scanner computers. Measure each hot path and
    preserve exact output during optimization.
56. Use a prioritized worker queue. Give the current image first priority,
    thumbnail work second priority, and full-size background work last priority.
57. Show the current task, progress, and queued tasks beside scanner status.
58. Put verbose startup and runtime logs under the user's Pictures/nkcolor
    folder. Use standard log levels and compact structured records.
59. Keep a current document that explains every nkscan fork change and its
    test coverage.
60. Keep crop and rotation edits private to the open crop tool. Apply them to
    saved state, batch edits, histograms, thumbnails, and server geometry only
    when the user selects Apply.
61. Put a raw-negative view button beside the image background controls. Show
    the unedited scanner pixels without changing saved edits.
62. Provide a separate Undo history for each density curve channel. Record one
    step for each completed curve action, not each pointer movement.
63. Show the hovered image pixel on both the pre-calibration density histogram
    and the regular Curves histogram. Clear the markers outside the image.
64. Show pre-calibration histogram height from measured bin counts. Keep the
    project-wide density endpoints and do not stretch one frame to fill them.
65. Exclude the film border and holder from each frame's density analysis. Use
    a linear vertical scale with the tallest bucket at 90 percent height.
66. Show the regular Curves histogram with a linear vertical scale. Preserve
    its light smoothing and scale its peak to the available display height.
67. Apply clipped-highlight recovery to the full-detail preview and export.
    Keep the result consistent with the responsive preview.
68. Add Immich as an export upload destination. Let the user upload only the
    rendered export or include the original raw scan. Let the user optionally
    create a named album. Replace filename suffixes with a full name template
    that supports `{{original name}}`.
69. Keep routine browser events, request timing summaries, and worker lifecycle
    events out of the logs. Keep scanner frame placement and failures in the
    stable server log.
70. Give each detected frame quarter-turn controls in the Scan workspace. Show
    the chosen orientation there and use it for its preview, scan, edit, and
    export.
71. Use the left and right bracket keys for counterclockwise and clockwise
    quarter-turns. Put both controls in the Crop and rotate header.
72. Keep the displayed image size and center when Fast preview and Full detail
    replace each other, and when a completed scan replaces its preview.
73. Restore all detected scanner frames before a preview or scan process uses a
    saved frame rectangle. Do not publish an incomplete frame scan.
74. Do not match project images to a newly detected strip by frame number. Only
    replace a preview or scan that the current strip explicitly owns. Allow
    duplicate frames from different strips in one folder.
75. Map each framing thumbnail from its absolute position in the strip pass.
    Use the film-feed bounds and thumbnail columns for fallback conversion.
    Do not let placement error accumulate across a long strip.
76. Test highlight recovery through the responsive preview, full-detail
    preview, edited thumbnail, batch state, and export. Verify the enabled
    output differs at both display and export precision.
77. Keep full-size scans at the top of the roll folder. Use simple frame names
    without timestamps. Store each image's app files under
    `metadata/<name>/nkcolor` and its scanner evidence under
    `metadata/<name>/nikon-metadata`. Do not retain successful scan staging
    files.
78. Keep settings and presets that apply to all rolls in a separate,
    user-configurable data folder. Store every image edit in that image's
    `nkcolor` folder.
79. Accept only nkcolor packed TIFF files as project images. Produce one packed
    TIFF for each completed scan. Keep temporary capture folders and editor
    cache files outside the roll. This rule replaces the sidecar layout in
    Rule 77.
80. Order the main tabs as Scan, Pre-calibration, Edit, then Export. Put the
    shared pre-calibration tools in their own tab. Show all available roll
    images there and refresh them after each completed pre-calibration edit.
    Allow off-diagonal crosstalk values from -0.5 through 0.5.
81. Delete the old stable server log at startup. Use a fresh log for each run.
    Log each packed-image rejection and background image failure. Show the same
    error in the Web UI.
82. Do not move or rebuild either Edit sidebar when an image or thumbnail
    updates. Preserve each sidebar's scroll position. Keep the Pre-calibration
    histogram visible for the selected frame. Use available CPU cores for
    independent roll-preview renders only when their pixels stay exact.
83. Put the client-processing toggle in Preferences with the other performance
    settings (user direction, 2026-10-09). When it is
    on, cache reduced 16-bit scan pixels in the browser and perform roll-preview
    pixel work there. Keep the server path available. Keep full-resolution
    rendering and export on the verified server path.
84. The user reopened Windows packaging on 2026-09-12. Build the Windows
    x86-64 test package when requested. Keep normal development and local
    runtime work on macOS. Validate a final Windows release on Windows.
85. Cancel scanner work through nkscan's safe cancellation path. Wait for
    nkscan to stop the scan and release the scanner. Never terminate an active
    nkscan process directly. Keep cancellation active until cleanup finishes.
