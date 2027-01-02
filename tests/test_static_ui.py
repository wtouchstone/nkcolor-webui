from pathlib import Path


STATIC = Path(__file__).resolve().parents[1] / "src" / "nkcolor_webui" / "static"


def _css():
    imports = (STATIC / "styles" / "index.css").read_text().splitlines()
    names = [line.split('"', 2)[1] for line in imports if line.startswith('@import url("')]
    return "\n".join((STATIC / "styles" / name).read_text() for name in names)


def test_curve_path_never_uses_svg_default_fill():
    css = _css()
    assert ".curve-line{fill:none;" in css
    assert ".curve-plot .grid{fill:none;" in css


def test_curve_histogram_has_fill_and_outline():
    javascript = (STATIC / "histogram-view.js").read_text()
    assert "function linePath" in javascript
    assert "class: 'tone-histogram-path'" in javascript


def test_top_histogram_uses_display_smoothing():
    color = (STATIC / "features" / "edit-color.js").read_text()
    shared = (STATIC / "histogram-view.js").read_text()
    assert "function smoothHistogram" in shared
    assert "values: displayHistogram(histograms[name] || [], 96, input?.scale)" in shared
    # 2026-10-09: the overview also draws the hovered pixel (probe lines).
    assert "this._overviewView.draw({histograms: this._liveHistograms, probe, scale: this._histogramScale})" in color


def test_curve_histogram_uses_display_smoothing():
    javascript = (STATIC / "histogram-view.js").read_text()
    assert "function bucketCounts" in javascript
    assert "const smoothed = smoothHistogram(values)" in javascript


def test_added_curve_point_can_be_removed_with_outward_drag():
    color = (STATIC / "features" / "edit-color.js").read_text()
    precalibration = (STATIC / "features" / "precalibration.js").read_text()
    shared = (STATIC / "curve-editor.js").read_text()
    assert "class CurveEditor" in shared
    assert "interior && drag.axis === 'both' && outside" in shared
    assert "points.splice(index, 1)" in shared
    assert (
        precalibration.count("new components.CurveEditor({")
        + color.count("new this._CurveEditor({")
        == 3
    )


def test_top_histogram_has_clipping_indicators_and_percentages():
    html = (STATIC / "index.html").read_text()
    pixels = (STATIC / "features" / "edit-pixels.js").read_text()
    color = (STATIC / "features" / "edit-color.js").read_text()
    assert 'id="shadowClipping"' in html
    assert 'id="highlightClipping"' in html
    assert "function measureClipping" in pixels
    assert "function clippingPercent" in color
    assert "_drawClipping()" in color


def test_folder_project_controls_and_warning_are_present():
    html = (STATIC / "index.html").read_text()
    frame_card = (STATIC / "frame-card.js").read_text()
    assert 'id="openFolderButton"' in html
    assert 'id="scanFolder"' in html
    assert 'id="folderDialog"' in html
    assert "nikon-warning" in frame_card


def test_scan_and_histogram_defaults_match_the_ui_contract():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    color = (STATIC / "features" / "edit-color.js").read_text()
    session_document = (STATIC / "features" / "session-document.js").read_text()
    assert 'id="irDustRemoval"' in html
    assert '<option value="during_scan">During scan (nkscan)</option>' in html
    assert '<option value="after_scan">After scan (capture separate IR layer)</option>' in html
    assert '<option value="none">None</option>' in html
    assert '<option value="openice">openICE</option>' not in html
    assert 'id="previewDust"' not in html
    assert 'id="infrared"' not in html
    assert 'id="lockPipeline" type="checkbox" checked' in html
    assert 'id="ejectAfterScan" type="checkbox"' in html
    assert "no_eject: !this._control('ejectAfterScan').checked" in scan
    assert "this._histogramMode = 'source'" in color
    assert 'id="histogramModeToggle" data-mode="source"' in html
    assert "const scannerDefaults=" in javascript
    assert "this._pendingScanner = this._scanner.normalize" in session_document
    assert "irDustRemoval:'during_scan'" in javascript
    assert "focusMode:'default'" in javascript
    assert "film:'negative'" in javascript
    assert "whiteBalance:'default'" in javascript
    assert '<option value="negative" selected>' in html
    assert '<option value="default" selected>Film default</option>' in html


def test_density_edits_wait_for_pointer_release_before_rebuild():
    feature = (STATIC / "features" / "precalibration.js").read_text()
    shared = (STATIC / "curve-editor.js").read_text()
    curve_move = shared.split("    move(event) {", 1)[1].split("    finish(event) {", 1)[0]
    assert "rebuildNikon" not in curve_move
    assert "if (!this._densityCurvesEqual(before, points)) this._rebuild()" in feature
    assert "this.services.rebuild(this.model);\n      this.refresh();" in feature


def test_density_curve_has_per_channel_undo_for_completed_actions():
    html = (STATIC / "index.html").read_text()
    feature = (STATIC / "features" / "precalibration.js").read_text()
    shared = (STATIC / "curve-editor.js").read_text()

    assert 'id="densityUndo" type="button" disabled>Undo</button>' in html
    assert "this._densityHistory = Object.fromEntries" in feature
    assert "const before = clonePoints(points)" in shared
    assert "this._rememberDensity(selection.key, before)" in feature
    assert "this.services.writeDensityCurve(channel, cloneCurve(previous), this.model)" in feature
    curve_move = shared.split("    move(event) {", 1)[1].split("    finish(event) {", 1)[0]
    assert "rememberDensityCurve" not in curve_move
    assert "markCustom" not in curve_move


def test_image_hover_marks_both_curve_histograms():
    html = (STATIC / "index.html").read_text()
    css = _css()
    javascript = (STATIC / "app.js").read_text()
    pixels = (STATIC / "features" / "edit-pixels.js").read_text()
    color = (STATIC / "features" / "edit-color.js").read_text()
    precalibration = (STATIC / "features" / "precalibration.js").read_text()
    application = (STATIC.parent / "routes" / "editor.py").read_text()

    assert 'id="densityPixelProbe"' in html
    assert 'id="tonePixelProbe"' in html
    assert ".pixel-probe-dot{" in css
    assert "editPixelsFeature.bindViewer($('viewer'),event=>editViewportFeature.hoveredPoint(event))" in javascript
    assert "sampleTone(point)" in pixels
    assert "_densityProbe(histograms, channel, points)" in precalibration
    assert "function drawTonePixelProbe(" in color
    assert "'/api/pixel-probe'" in javascript
    assert "async _runProbe()" in pixels
    assert 'request.path == "/api/pixel-probe"' in application
    assert "current_pixel_probe" in application


def test_density_histogram_uses_linear_ninety_percent_height():
    javascript = (STATIC / "histogram-view.js").read_text()
    core_editor = (STATIC.parents[3] / "nkcolor" / "src" / "nkcolor" / "nikon" / "edit.py").read_text()
    file_editor = (STATIC.parent / "file_editor.py").read_text()

    assert "heightScale: 0.9" in javascript
    assert "yPosition(value * heightScale)" in javascript
    assert "visible = counts.astype(np.float64)" in core_editor
    assert "shown = counts.astype(np.float64)" in file_editor
    assert "np.log1p(counts" not in core_editor
    assert "np.log1p(counts" not in file_editor


def test_frame_ui_has_one_offset_and_resizable_square_thumbnails():
    javascript = (STATIC / "app.js").read_text()
    frame_card = (STATIC / "frame-card.js").read_text()
    css = _css()
    assert "this._offset.className = 'frame-offset-scrub'" in frame_card
    assert "this._offset.value = text(item.offset === undefined ? 0 : item.offset)" in frame_card
    assert "adjustedFrameRect" in javascript
    assert "(boundBottom-boundTop)/Math.max(1,framingStripImage.naturalWidth)" in javascript
    assert "(right-left)/Math.max(1,height)" not in javascript
    assert "Vertical offset" not in javascript
    assert "editRailResize" in javascript
    assert "aspect-ratio:1/1" in css


def test_exact_mode_and_highlight_recovery_are_visible_and_opt_in():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    assert 'id="exactModeStatus"' in html
    assert 'id="highlightRecovery" type="checkbox"' in html
    assert "highlight_recovery:preferences?.defaults?.highlightRecovery===true" in javascript
    assert "recovery_bounds=recovery_raw_bounds(" in application
    assert "EditorPreviewCache(" in application and "autocrop.bounds" in application


def test_frame_sources_share_one_card_and_offer_context_actions():
    html = STATIC.joinpath("index.html").read_text()
    javascript = STATIC.joinpath("app.js").read_text()
    frame_library = STATIC.joinpath("features", "frame-library.js").read_text()
    saved_edits = STATIC.joinpath("features", "saved-edit-state.js").read_text()

    assert 'id="frameContextMenu"' in html
    assert 'data-frame-action="preview"' in html
    assert 'data-frame-action="scan"' in html
    assert 'data-frame-action="delete"' in html
    assert "mergeFrameSources" in javascript
    assert "preview_capture_id" in javascript
    assert "scan_capture_id" in javascript
    assert "button.disabled = action === 'delete' ? !actual : !physical" in frame_library
    merge = javascript.split("function mergeFrameSources()", 1)[1].split(
        "function updateActiveThumbnail", 1
    )[0]
    assert "for(const source of libraryItems)" not in merge
    assert "if (item?.id) return `capture:${item.id}`" in saved_edits
    assert "pending-frame:" in saved_edits


def test_scan_controls_use_one_ir_dust_mode_and_refocus():
    html = STATIC.joinpath("index.html").read_text()
    scan = STATIC.joinpath("features", "scan.js").read_text()

    assert 'id="irDustRemoval"' in html
    assert 'id="dustSettings"' in html
    assert 'id="dustQuality"' in html
    assert 'id="openiceKind"' not in html
    assert 'id="openiceCalibration"' not in html
    assert 'id="forceAutofocus"' in html
    assert "ir_dust_removal: this._control('irDustRemoval').value" in scan
    assert "force_autofocus: this._control('forceAutofocus').checked" in scan


def test_edit_tab_places_ir_dust_removal_beside_nikon_enhancements():
    html = STATIC.joinpath("index.html").read_text()

    assert 'id="dustRemovalSection"' in html
    assert 'id="nikonEnhancementsSection"' in html
    assert 'id="editorDustRemoval"' in html
    assert "IR Normal" in html
    assert "IR Fine" in html
    assert "Optical (ML)" in html
    assert 'id="enhancementRoc"' in html
    assert 'id="enhancementGem"' in html
    assert 'id="enhancementDeeEnabled"' in html


def test_viewport_hides_scrollbars_and_wheel_can_zoom():
    css = _css()
    javascript = STATIC.joinpath("app.js").read_text()
    viewport = STATIC.joinpath("image-viewport.js").read_text()
    edit_viewport = STATIC.joinpath("features", "edit-viewport.js").read_text()
    color = STATIC.joinpath("features", "edit-color.js").read_text()

    assert ".viewer{overflow:hidden}" in css
    assert "const zoom = event.ctrlKey" in viewport
    assert "button.disabled = false" in edit_viewport
    assert "Modified from exact Nikon" in color


def test_raw_negative_button_uses_a_separate_unedited_preview():
    html = STATIC.joinpath("index.html").read_text()
    javascript = STATIC.joinpath("app.js").read_text()
    edit_preview = STATIC.joinpath("features", "edit-preview.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    editor_routes = (STATIC.parent / "routes" / "editor.py").read_text()

    assert 'id="rawNegative"' in html
    assert html.index('id="fullDetail"') < html.index('id="rawNegative"') < html.index('class="zoom-controls"') < html.index('class="background-controls"') < html.index('id="followSession"') < html.index('id="fullscreenViewer"')
    assert "'/api/raw-negative.jpg'" in javascript
    assert "Raw negative scan" in edit_preview
    assert 'request.path == "/api/raw-negative.jpg"' in editor_routes
    assert "RawPreviewCache" in application


def test_crop_moves_with_orientation_buttons_and_uses_full_image_limits():
    geometry = (STATIC / "features" / "edit-geometry.js").read_text()
    assert "_transformCrop(kind)" in geometry
    assert "this.cropGeometry?.movement_crop || [0, 0, 1, 1]" in geometry
    assert "quarterTurn(kind)" in geometry
    assert "this._transformCrop(kind)" in geometry
    assert "this._transformCrop(kind)" in geometry


def test_manual_crop_movement_turns_off_auto_crop_but_rotation_does_not():
    geometry = (STATIC / "features" / "edit-geometry.js").read_text()
    rectangle = STATIC.joinpath("rectangle-tool.js").read_text()
    crop_write = geometry.split("    _writeCrop(value, details) {", 1)[1].split("_identity()", 1)[0]

    assert "state.autocrop=false" in rectangle
    assert "if(kind === 'rotate')" in rectangle
    assert "geometry.autocrop = value.autocrop" in crop_write
    assert "if (details.kind === 'rotate')" in crop_write


def test_crop_tool_keeps_per_image_drafts_until_the_section_closes():
    javascript = (STATIC / "app.js").read_text()
    edit = (STATIC / "features" / "edit.js").read_text()
    geometry = (STATIC / "features" / "edit-geometry.js").read_text()
    interaction = geometry.split("    _writeCrop(value, details) {", 1)[1].split("_identity()", 1)[0]
    apply = geometry.split("async _finish(reason)", 1)[1].split("queueGeometry()", 1)[0]

    assert "this.beginDraft()" in interaction
    assert "commitBatchEdit" not in interaction
    assert "scheduleSharedState" not in interaction
    assert "queueHistogramUpdate" not in interaction
    assert "Object.entries(this.drafts)" in apply
    assert "this.drafts = {}" in apply
    assert "this.services.commit" in apply
    assert "geometry.saveCurrentDraft()" in edit
    assert "if (!this.elements.section.open) this.finish('shortcut')" in geometry
    assert "lostpointercapture" in geometry


def test_crop_header_rotation_stays_closed_and_arrow_keys_move_between_images():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    assert 'id="rotateHeaderCcw"' not in html
    assert 'id="rotateHeaderCw"' not in html
    assert "{id:'rotate-ccw',glyph:'rotateLeft'" in javascript
    assert "{id:'rotate-cw',glyph:'rotateRight'" in javascript
    edit_workspace = (STATIC / "features" / "edit-workspace.js").read_text()
    assert "moveSelection(delta, showEditor = true)" in edit_workspace
    assert "event.key === 'ArrowLeft'" in edit_workspace
    assert "event.key === 'ArrowRight'" in edit_workspace
    assert "this.elements.editPanel.contains(target) && event.key === 'ArrowUp'" in edit_workspace
    assert "this.elements.editPanel.contains(target) && event.key === 'ArrowDown'" in edit_workspace


def test_clients_share_editor_and_scanner_state_through_the_server():
    javascript = (STATIC / "app.js").read_text()
    session = (STATIC / "features" / "session.js").read_text()
    session_document = (STATIC / "features" / "session-document.js").read_text()
    startup = (STATIC / "features" / "application-startup.js").read_text()
    assert "new SessionDocumentSection" in javascript
    assert "function pushSharedState()" in javascript
    assert "this.features.session.startPolling()" in startup
    assert "'/api/ui-state'" in session
    snapshot = session_document.split("    snapshot()", 1)[1].split("    async apply", 1)[0]
    assert "ui:" not in snapshot
    assert "NkcolorFrameStatus.shared(item)" in snapshot
    assert "selectLibraryItem(item,false,{follow:true})" in javascript
    assert "this.hydrated = true" in session
    assert "this.sendBeacon('/api/ui-state'" in session
    assert "this.serverId" in session
    assert "server_id: this.serverId" in session
    assert "incomingServerId !== this.serverId" in session


def test_crop_enter_shortcut_and_grading_state_machine_are_present():
    html = STATIC.joinpath("index.html").read_text()
    geometry = STATIC.joinpath("features", "edit-geometry.js").read_text()
    color = STATIC.joinpath("features", "edit-color.js").read_text()

    assert "event.key === 'Enter' && this.elements.section.open" in geometry
    assert "this.elements.acceptCrop.click()" in geometry
    assert 'data-grade-value="strength"' in html
    assert 'data-grade-value="hue"' in html
    assert "if (this.state.grading_set[name])" in color
    assert "interaction.mode === 'both'" in color
    assert "const reach = 9 * point.scale;" in color
    assert "innerDistance > reach && outerDistance > reach" in color
    assert "mode = outerDistance < innerDistance ? 'hue' : 'strength'" in color
    assert 'aria-label="Shadow strength"' in html
    assert '<span>%</span>' in html
    assert '<span>°</span>' in html


def test_crop_edges_resize_with_axis_cursors_and_grid_stays_inside_crop():
    geometry = (STATIC / "features" / "edit-geometry.js").read_text()
    css = _css()

    controls = geometry.split("_cropControls(overlay, bounds)", 1)[1].split(
        "_cropGrid(overlay, rect, bounds)", 1
    )[0]
    assert "crop-edge-zone" in controls
    assert "zone.dataset.cropHandle = name" in controls
    assert "_cropGrid" in geometry
    assert "step = 1; step < 12; step += 1" in geometry
    assert "step === 4 || step === 8 ? 'third' : 'minor'" in geometry
    assert ".crop-edge-n,.crop-edge-s{cursor:ns-resize}" in css
    assert ".crop-edge-e,.crop-edge-w{cursor:ew-resize}" in css
    assert ".crop-grid-line.half" in css


def test_crop_rotation_refreshes_server_geometry_and_enter_applies_after_a_button_click():
    geometry = (STATIC / "features" / "edit-geometry.js").read_text()
    preview = geometry.split("previewDraft(reason", 1)[1].split("setRotation(value)", 1)[0]
    request = geometry.split("async _runGeometryRequest()", 1)[1].split("setLevelMode(mode)", 1)[0]
    enter = geometry.split("_keyDown(event)", 1)[1].split("dispose()", 1)[0]

    assert "this.queueGeometry()" in preview
    assert "this.displayedGeometry()" in request
    assert "input,select,textarea,[contenteditable" in enter
    assert "querySelectorAll('button')" in geometry
    assert "button.blur()" in geometry


def test_scan_settings_presets_and_collapsible_log_are_present():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()

    assert 'id="scanPreset"' in html
    assert 'id="saveScanPreset"' in html
    assert 'id="scanLogSection"' in html
    assert '<summary>nkscan log</summary>' in html
    assert "'/api/scan-presets'" in scan
    assert "if (Array.isArray(job.log))" in scan
    assert "this._control('scanLog').textContent = this._lastJobLog.join" in scan


def test_thumbnail_request_queues_nkscan_and_polls_live_progress():
    javascript = (STATIC / "app.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    application = (STATIC.parent / "routes" / "scanner.py").read_text()

    handler = scan.split("async discover()", 1)[1].split("async scan(", 1)[0]
    endpoint = application.split('request.path == "/api/scanner/discover"', 1)[1].split(
        'request.path == "/api/scanner/preview"', 1
    )[0]

    assert "queue_scanner_thumbnails" in endpoint
    assert "status=202" in endpoint
    assert "this._scheduleJobPoll(0)" in handler
    assert "data.frames.map" not in handler
    assert "job.kind === 'scan'" in scan
    assert "this._control('ejectAfterScan').checked" in scan


def test_scan_controls_do_not_reset_or_share_queue_clicks():
    javascript = (STATIC / "app.js").read_text()
    frame_card = (STATIC / "frame-card.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    scan_frames = (STATIC / "features" / "scan-frames.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    scan_workspace = (STATIC / "features" / "scan-workspace.js").read_text()

    assert "ui_scanner: this.snapshot()" in scan
    assert "await this._notify('shared-state', result)" in scan
    capabilities = scan.split("applyCapabilities(capabilities)", 1)[1].split("async loadCapabilities", 1)[0]
    assert "if (!Number.isFinite(dpiValue)" in capabilities
    assert "dpi.value = String(opticalDpi)" in capabilities
    queue = scan_frames.split("} else if (name === 'queue')", 1)[1].split("} else if (name === 'queue-end')", 1)[0]
    assert "scheduleSharedState" not in queue
    assert "renderFrameLists(true)" not in queue
    assert "this._queue.onpointerdown" in frame_card
    assert "this._queue.onchange" in frame_card
    assert "event.preventDefault();setQueued(!item.queued)" not in javascript
    assert "if (this.active)" in scan_frames
    assert "this._renderPending = true" in scan_frames
    merge = javascript.split("function mergeSharedFrames(saved)", 1)[1].split(
        "function clearEditorState", 1
    )[0]
    assert "localFrames=new Map(scanFrames.map(item=>[item.frame,item]))" in merge
    assert "Object.assign(existing,NkcolorFrameStatus.shared(incoming),kept)" in merge
    assert "return existing" in merge
    submit = javascript.split("async function submitScan", 1)[1].split(
        "async function scanOneFrame", 1
    )[0]
    assert "scanFeature.scan(selectedFrames)" in submit
    assert "frames: settings.frame_items.map(item => item.frame)" in scan
    assert "if (submitted.has(item.frame)) item.queued = false" in scan_workspace
    card = javascript.split("function scanFrameModel(item)", 1)[1].split(
        "function renderScanFrames", 1
    )[0]
    assert "scanFrames.find(candidate=>candidate.frame===item.frame)" in card
    assert "const before = model.queued" in scan_frames
    assert "const before = model.offset" in scan_frames


def test_debug_log_is_visible_and_records_frame_control_events():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    application = (STATIC.parent / "routes" / "status.py").read_text()

    assert 'id="debugLog"' in html
    assert 'id="copyDebugLog"' in html
    assert 'id="downloadDebugLog"' in html
    assert "frame.queue.pointerdown" in javascript
    assert "frame.queue.change" in javascript
    assert "frame.offset.input" in javascript
    assert "frame-list.defer" in javascript
    assert 'request.path == "/api/debug-log"' in application


def test_scanner_results_do_not_auto_open_and_thumbnails_use_saved_edits():
    javascript = (STATIC / "app.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    edit = (STATIC / "features" / "edit.js").read_text()
    edit_workspace = (STATIC / "features" / "edit-workspace.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    project_routes = (STATIC.parent / "routes" / "project.py").read_text()
    status_routes = (STATIC.parent / "routes" / "status.py").read_text()
    frame_library = (STATIC / "features" / "frame-library.js").read_text()

    preview = javascript.split("async function previewFrame(item)", 1)[1].split(
        "async function scanOneFrame", 1
    )[0]
    poll = scan.split("    pollJob()", 1)[1].split("    stopPolling()", 1)[0]
    register = application.split("def register_capture(", 1)[1].split(
        "def _scan_destination", 1
    )[0]
    assert "selectLibraryItem" not in preview
    assert "selectLibraryItem" not in poll
    # A scan result opens nothing by itself. The one exception (2026-12-02):
    # the frame that was open when its rescan began opens again
    assert register.count("self.open_capture") == 1
    assert "open-after-scan:" in register and "_reopen_after_scan" in register
    assert "syncControls:syncEditorControls" in javascript
    assert "syncSharedControls()" not in edit
    assert "beginSelection: context =>" in edit_workspace
    assert "this.clearDisplay(context.message)" in edit
    assert "function editedThumbnailUrl(item)" in javascript
    assert "edited-thumb.jpg" in frame_library
    assert 'request.path == "/api/library/edited-thumb.jpg"' in project_routes
    assert "state.capture_edited_thumbnail(" in project_routes
    edited_endpoint = project_routes.split('request.path == "/api/library/edited-thumb.jpg"', 1)[1].split(
        "else:", 1
    )[0]
    assert "allow_unprepared=True" in edited_endpoint
    assert "allow_unprepared=False" not in edited_endpoint
    assert 'request.path == "/api/debug-log.txt"' in status_routes


def test_crop_apply_discards_draft_thumbnail_urls_before_rerendering():
    javascript = (STATIC / "app.js").read_text()
    edit_workspace = (STATIC / "features" / "edit-workspace.js").read_text()
    apply = edit_workspace.split("    async commitGeometryChanges", 1)[1].split(
        "    openCropEditor", 1
    )[0]
    thumbnail = javascript.split("function updateActiveThumbnail", 1)[1].split(
        "function openFrameMenu", 1
    )[0]

    assert "this.features.frameLibrary.invalidateCapture(id)" in apply
    assert apply.index("this.features.frameLibrary.invalidateCapture(id)") < apply.index("await this.services.pushState()")
    assert "geometry=displayedGeometry()" in thumbnail
    assert "if(!editGeometrySnapshot().hasCurrentDraft)frameLibraryFeature?.setCaptureThumbnail" in thumbnail


def test_scanner_preview_keeps_the_nkscan_image_as_its_editor_source():
    scanner_service = (STATIC.parent / "services" / "scan_service.py").read_text()
    preview = scanner_service.split("def capture_preview", 1)[1].split("def queue_preview", 1)[0]

    assert "package_nkscan_frame(" in preview
    assert 'image=bundle.path(bundle.manifest["scan"]["file"])' in preview
    assert "frame_columns" not in preview
    assert 'preview_options.pop("frame_offsets", None)' in preview
    assert '"frame_offsets": [{"frame": source_frame, "offset": adjustment}]' in preview
    assert 'frame_table_items = list(options.get("frame_table_items", []))' in preview
    assert '"frame_rects": frame_rects' in preview


def test_frame_offset_is_a_zero_based_scrub_and_frame_rectangles_are_reused():
    javascript = (STATIC / "app.js").read_text()
    frame_card = (STATIC / "frame-card.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    scan_frames = (STATIC / "features" / "scan-frames.js").read_text()

    assert "function adjustedFrameRect(item)" in javascript
    assert "offset:0,quarterTurns:defaultScanQuarterTurns,queued:true" in javascript
    assert "this._offset.className = 'frame-offset-scrub'" in frame_card
    scan_settings = scan.split("settings(selectedFrames", 1)[1].split(
        "_sliderFromExposure", 1
    )[0]
    assert "frame_items: selected.map" in scan_settings
    assert "frames: selected.map" not in scan_settings
    assert "frame_offsets: selected.map" not in scan_settings
    assert "const frameTableItems = formatMatchesDiscovery" in scan_settings
    assert "? allFrames" in scan_settings
    assert ".filter(item => item && item.rect !== undefined && item.rect !== null)" in scan_settings
    assert "frame_table_items: frameTableItems" in scan_settings
    assert "rect:item.rect,adjustment:clampFrameAdjustment" in javascript
    # The thumbnail's film base rides with each frame to the scan (2026-10-29)
    assert "baseDensity:Array.isArray(result.base_density)?result.base_density:null" in javascript
    assert "if(Array.isArray(item.baseDensity))value.base_density=item.baseDensity" in javascript
    assert "frameRect=item.rect" in javascript
    assert "submittedRect=adjustedFrameRect(item)" in javascript
    assert "frame_rect:frameRect" in javascript
    assert "frame_number:item.frame" in javascript
    assert "name === 'offset-input'" in scan_frames
    assert "this._readOffset(controller, model, value, 'input')" in scan_frames
    assert "if (this.active)" in scan_frames


def test_rotation_controls_and_source_replacement_keep_the_view_stable():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    geometry = (STATIC / "features" / "edit-geometry.js").read_text()
    scan_workspace = (STATIC / "features" / "scan-workspace.js").read_text()

    assert 'id="rotateHeaderCcw"' not in html
    assert 'id="rotateHeaderCw"' not in html
    assert "['[', ']'].includes(event.key)" in geometry
    assert "loadFullPreview(false,true)" in javascript
    viewport = STATIC.joinpath("image-viewport.js").read_text()
    # A replacement picture keeps the on-screen size (2026-11-03: one size
    # lock in layout, behaviour tested in test_edit_viewport_feature.py).
    assert "this.zoomScale = clampZoom(this._sizeLock.frameWidth / framePixelsWidth)" in viewport
    assert "previewWasOpen = item.preview_capture_id === current.activeCaptureId" in scan_workspace
    assert "selectReplacement:selectLibraryItem" in javascript
    assert "this.services.selectReplacement(replacement, false)" in scan_workspace


def test_scanner_previews_and_scans_use_the_operation_queue():
    javascript = (STATIC / "app.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    scanner_service = (STATIC.parent / "services" / "scan_service.py").read_text()

    assert "preview-queued" in javascript
    assert "['queued', 'starting', 'scanning', 'processing', 'cancelling']" in scan
    assert "def enqueue_operation" in scanner_service
    assert "def enqueue_scan" in scanner_service
    assert "def queue_scanner_preview" in application
    assert "return self.scan_service.queue_scan(options)" in application


def test_all_scrub_numbers_share_pointer_lock_and_offsets_update_thumbnails_live():
    javascript = (STATIC / "app.js").read_text()
    shared = (STATIC / "scrub-number.js").read_text()
    scan_frames = (STATIC / "features" / "scan-frames.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    color = (STATIC / "features" / "edit-color.js").read_text()
    geometry = (STATIC / "features" / "edit-geometry.js").read_text()

    assert "class ScrubNumber" in shared
    assert "requestPointerLock" in shared
    assert "document.exitPointerLock()" in shared
    assert javascript.count("new ScrubNumber(") + scan.count("new this._ScrubNumber(") + scan_frames.count("new this._ScrubNumber(") + color.count("new this._ScrubNumber(") + geometry.count("new this._ScrubNumber(") >= 4
    assert "function updateFrameOffsetThumbnails(item)" in javascript
    assert "updateFrameOffsetThumbnails(model)" in javascript
    assert "function drawFramingThumbnail(canvas,item)" in javascript
    assert "/api/scanner/strip-thumbnail.jpg" in javascript
    assert "canvas[data-framing-frame=" in javascript
    assert "frameThumbnailRequestActive" not in javascript


def test_routine_web_logging_is_disabled_and_thumbnail_keys_ignore_state_revision():
    javascript = (STATIC / "app.js").read_text()
    thumbnail = (STATIC / "image-thumbnail.js").read_text()
    frame_library = (STATIC / "features" / "frame-library.js").read_text()

    assert "client.performance.summary" not in javascript
    assert "server.performance.summary" not in (STATIC.parent / "app.py").read_text()
    assert "PerformanceObserver" not in javascript
    assert "function debugEvent(_event,_details={}){}" in javascript
    assert "function statusEvent(event,details={})" in javascript
    assert "function recordPerformance(_name,_elapsedMs,_bytes=0){}" in javascript
    thumbnail_key = frame_library.split("thumbnailVersion(item)", 1)[1].split(
        "thumbnailSource(item)", 1
    )[0]
    assert "sharedRevision" not in thumbnail_key
    assert "class ThumbnailBlobLoader" in thumbnail


def test_precalibration_curves_use_shared_density_bounds_and_are_not_per_frame():
    javascript = (STATIC / "app.js").read_text()
    edit = (STATIC / "features" / "edit.js").read_text()
    precalibration = (STATIC / "features" / "precalibration.js").read_text()
    saved_edits = (STATIC / "features" / "saved-edit-state.js").read_text()

    assert "density_bounds:precalibrationFeature?.densityBounds||null" in javascript
    assert "delete result.curves" in saved_edits
    assert "delete result.matrix" in saved_edits
    assert "this._densityBounds = result.bounds;" in precalibration
    # New bounds keep the saved curves at their densities (2026-11-18)
    assert "this.services.onDensityBoundsChanged(result.bounds, this.model)" in precalibration
    assert "result.capture_id !== this.services.currentCaptureId()" in precalibration
    assert "clearHistogram(options = {})" in precalibration
    assert "selectionVersion === this.services.currentSelectionVersion()" in precalibration
    assert "this.selectionPending" in edit


def test_curves_histogram_uses_linear_vertical_scale():
    javascript = (STATIC / "histogram-view.js").read_text()
    histogram_values = javascript.split("function normalizedCurveHistogram", 1)[1].split(
        "function histogramValueAt", 1
    )[0]

    assert "smoothHistogram(values)" in histogram_values
    assert "log1p" not in histogram_values


def test_auto_endpoints_are_global_and_do_not_depend_on_histogram_mode():
    html = (STATIC / "index.html").read_text()
    color = (STATIC / "features" / "edit-color.js").read_text()
    auto = color.split("function autoToneEndpoints", 1)[1].split(
        "function wheelColor", 1
    )[0]

    assert html.index('id="autoBlack"') < html.index('id="toneCurveChannel"')
    assert "for (const channel of RGB_CHANNELS)" in auto
    assert "histogramMode" not in auto
    assert "selectedChannel" not in auto


def test_tone_drag_cannot_scroll_the_sidebar():
    javascript = (STATIC / "curve-editor.js").read_text()
    drag = javascript.split("    move(event) {", 1)[1].split("    finish(event) {", 1)[0]

    assert "event.preventDefault()" in drag
    assert "event.stopPropagation()" in drag
    assert "lostpointercapture: event => this.finish(event)" in javascript


def test_crop_grid_uses_white_major_and_minor_lines():
    css = _css()
    assert "#levelOverlay .crop-grid-line{stroke:#fff" in css
    assert "#levelOverlay .crop-grid-line.third{stroke:#fff" in css
    assert "#levelOverlay .crop-grid-line.half{stroke:#fff" in css


def test_density_curve_can_move_into_a_separate_window():
    html = (STATIC / "index.html").read_text()
    feature = (STATIC / "features" / "precalibration.js").read_text()
    css = _css()

    assert 'id="densityPopout"' in html
    assert 'id="densityCurveDialog"' not in html
    assert "'nkcolor-density-curve'" in feature
    assert "'popup=yes,width=960,height=760,resizable=yes,scrollbars=no'" in feature
    assert "host.append(this._densityElements.editor)" in feature
    assert "home.append(editor)" in feature
    assert "popup.addEventListener('beforeunload'" in feature
    assert "body.density-popup-body" in css
    assert ".density-popup-body .density-curve-popup-body{display:block;width:100%" in css
    assert ".density-popup-body .density-curve-editor{display:flex;width:100%" in css
    assert ".density-popup-body .density-curve-plot{display:block;flex:1 1 auto;width:100%" in css
    assert ".density-popup-body::backdrop" not in css


def test_density_curve_points_stay_small_at_both_editor_sizes():
    feature = (STATIC / "features" / "precalibration.js").read_text()
    css = _css()

    assert "function curvePointRadius(plot, pixels)" in feature
    assert "curvePointRadius(this._densityElements.plot, 3)" in feature
    assert "curvePointRadius(this._densityElements.plot, 9)" in feature
    assert "new ResizeObserverClass(() => this.drawDensity())" in feature
    assert ".curve-handle-hit{fill:transparent;stroke:transparent" in css
    # 2026-10-09: neutral grey styling.
    assert ".curve-handle-dot{stroke:#0d0d0d;stroke-width:1;vector-effect:non-scaling-stroke;pointer-events:none}" in css


def test_edit_sidebar_uses_compact_single_row_adjustments():
    css = _css()

    # 2026-10-09: every slider uses the shared single-line row.
    assert ".slider-row{display:grid;grid-template-columns:var(--slider-label-width,82px) minmax(0,1fr) var(--slider-value-width,46px)" in css
    assert ".slider-row input[type=range]{grid-column:auto;width:100%" in css
    assert "input.slider-value{width:100%;min-width:0;padding:1px 3px;border:1px solid transparent" in css
    assert "#editPanel .color-balance-controls label" not in css
    assert "#editPanel>.tool-group,#editPanel>section{padding:10px 12px}" in css


def test_slider_readouts_are_numeric_inputs_and_reset_is_shared():
    html = (STATIC / "index.html").read_text()
    range_control = (STATIC / "range-control.js").read_text()
    edit_color = (STATIC / "features" / "edit-color.js").read_text()
    precalibration = (STATIC / "features" / "precalibration.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    for name in [
        "enhancementRoc", "enhancementGem", "enhancementDeeShadow",
        "enhancementDeeHighlight", "enhancementDeeThreshold", "brightness",
        "contrast", "balanceRed", "balanceGreen", "balanceBlue", "temperature",
        "luminance", "saturation", "vibrance", "hue",
    ]:
        assert f'id="{name}Value" class="slider-value" type="number"' in html
    assert "this.input.addEventListener('dblclick', this._doubleClick)" in range_control
    assert "reset: slider.reset ?? 0" in edit_color
    assert "reset: 0" in edit_color
    assert "reset: row === column ? 1 : 0" in precalibration
    assert "this._listen(slider, 'dblclick'" in scan


def test_sliders_are_thin_neutral_and_use_control_specific_gradients():
    css = _css()

    assert "input[type=range]::-webkit-slider-runnable-track{height:3px" in css
    assert "input[type=range]::-moz-range-track{height:3px" in css
    # 2026-10-09: the thumb size is a variable the step-click code reads; neutral grey.
    assert "--range-thumb:10px" in css
    assert "input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:var(--range-thumb);height:var(--range-thumb)" in css
    assert "background:#d8d8d8" in css
    assert "#saturation,#vibrance{--range-gradient:linear-gradient(90deg,#777,#ff0000)}" in css
    assert "#temperature{--range-gradient:linear-gradient(90deg,#315dff,#777 50%,#ffd12b)}" in css
    assert "#hue{--range-gradient:linear-gradient(90deg,#ff0000,#ffff00 17%,#00ff00 33%,#00ffff 50%,#0000ff 67%,#ff00ff 83%,#ff0000)}" in css


def test_curve_pointer_drags_keep_the_initial_grab_offset_and_precal_adds_on_click():
    feature = (STATIC / "features" / "precalibration.js").read_text()

    shared = (STATIC / "curve-editor.js").read_text()
    assert "offset: added" in shared
    assert "points.splice(index, 0" in shared
    assert "pointer[0] + drag.offset[0]" in shared
    assert "snappedY" not in shared
    assert "tolerance()" not in shared
    assert "densityElements.add.onclick = () => this._densityCurveTool.addAtLargestGap()" in feature


def test_tone_curve_has_midpoint_and_crop_based_auto_endpoints():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    color = (STATIC / "features" / "edit-color.js").read_text()
    pixels = (STATIC / "features" / "edit-pixels.js").read_text()
    css = _css()

    assert 'id="toneMidpointHandle"' in html
    assert 'id="autoBlack"' in html
    assert 'id="autoWhite"' in html
    assert 'id="autoBlackWhite"' in html
    assert "marker.dataset.curveMidpoint = '1'" in color
    assert "function toneExtreme" in color
    assert "toneExtreme(channel, white)" in pixels
    assert "const pixels = this.cropPixels()" in pixels
    assert ".curve-line{vector-effect:non-scaling-stroke}" in css


def test_preferences_configure_preview_modules_and_quick_actions_without_a_memory_limit():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    preferences_feature = (STATIC / "features" / "preferences.js").read_text()
    startup = (STATIC / "features" / "application-startup.js").read_text()
    edit_workspace = (STATIC / "features" / "edit-workspace.js").read_text()
    session_document = (STATIC / "features" / "session-document.js").read_text()
    application = (STATIC.parent / "app.py").read_text()

    assert 'id="preferencesDialog"' in html
    assert 'id="preferencePreviewPixels"' in html
    assert 'id="forceClientProcessing"' in html
    assert "nkcolor-force-client-processing" in javascript
    assert "setForceClient(forceClientProcessing)" in javascript
    assert 'id="preferenceMemoryMb"' not in html
    assert 'data-control-module="curves"' in html
    assert 'data-control-module="lch"' in html
    assert 'data-control-module="basic-adjustments"' in html
    assert "this.features.preferences.apply(this.state.readPreferences())" in startup
    assert "apply(value = this._preferences, context = {})" in preferences_feature
    assert "preferences: this._preferences.read()" in session_document
    assert "edit_preview_pixels: preferences.editPreviewPixels" in edit_workspace
    assert "memoryLimitMb" not in javascript
    assert "data.quickActions" not in javascript
    assert '"preferences": saved.get("preferences", DEFAULT_PREFERENCES)' in application


def test_clean_viewer_can_follow_the_shared_active_image():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    shell = (STATIC / "features" / "shell.js").read_text()
    css = _css()

    assert 'id="fullscreenViewer"' in html
    assert 'id="followSession"' in html
    assert "requestFullscreen()" in shell
    assert "followSession&&newerSelection&&!selection.active&&envelope.active_capture_id" in javascript
    assert "body.viewer-only #viewer" in css


def test_basic_and_lch_controls_are_part_of_the_saved_output_pipeline():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    color = (STATIC / "features" / "edit-color.js").read_text()
    pixels = (STATIC / "features" / "edit-pixels.js").read_text()
    startup = (STATIC / "features" / "application-startup.js").read_text()

    for identifier in ("luminance", "saturation", "vibrance", "hue", "lchCurveChannel", "lchCurvePlot"):
        assert f'id="{identifier}"' in html
    assert "function applyColorControls" in pixels
    assert "function drawLchCurve()" not in javascript
    assert "this.features.color.sync()" in startup
    assert "mode: 'lch'" in color
    assert "function hueCurveShift" in pixels
    assert "this._hueCurvePath(points)" in color
    assert 'id="lchHistogram"' in html
    assert "this.state.output.lch[channel]" in color


def test_edit_color_feature_owns_output_control_lifecycle():
    javascript = (STATIC / "app.js").read_text()
    color = (STATIC / "features" / "edit-color.js").read_text()

    assert "cms:$('cms')" in javascript
    assert "highlightRecovery:$('highlightRecovery')" in javascript
    assert "resetAll:$('resetAll')" in javascript
    assert "lifecycle:{commitBatch:()=>savedEditState.commitBatch()" in javascript
    assert "editColorFeature.setCmsAvailability" in javascript
    assert "$('cms').onchange" not in javascript
    assert "$('highlightRecovery').onchange" not in javascript
    assert "$('resetAll').onclick" not in javascript
    assert "setCmsAvailability(available)" in color


def test_saved_edit_state_owns_frame_edit_persistence():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    saved_edits = (STATIC / "features" / "saved-edit-state.js").read_text()

    assert '<script src="/static/features/saved-edit-state.js"></script>' in html
    assert "const {SavedEditState" in javascript
    assert "new SavedEditState" in javascript
    assert "function editStateSnapshot()" not in javascript
    assert "function frameEditSnapshot()" not in javascript
    assert "function restoreFrameEdit(" not in javascript
    assert "function commitBatchEdit()" not in javascript
    assert "class SavedEditState" in saved_edits


def test_session_document_section_owns_saved_document_application():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    section = (STATIC / "features" / "session-document.js").read_text()

    assert '<script src="/static/features/session-document.js"></script>' in html
    assert "const {SessionDocumentSection}" in javascript
    assert "new SessionDocumentSection" in javascript
    assert "function sharedSnapshot()" not in javascript
    assert "async function applySessionDocument" not in javascript
    assert "class SessionDocumentSection" in section


def test_workspace_state_controller_owns_safe_shared_sections():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    workspace_state = (STATIC / "features" / "workspace-state.js").read_text()

    assert '<script src="/static/features/workspace-state.js"></script>' in html
    assert "const {WorkspaceStateController}" in javascript
    assert "new WorkspaceStateController" in javascript
    assert "class WorkspaceStateController" in workspace_state
    assert "scannerFrames" not in workspace_state


def test_edit_lifecycle_owns_selection_and_clear_coordination():
    javascript = (STATIC / "app.js").read_text()
    edit = (STATIC / "features" / "edit.js").read_text()
    edit_workspace = (STATIC / "features" / "edit-workspace.js").read_text()

    assert "const {EditFeature,EditLifecycle}" in javascript
    assert "new EditLifecycle" in edit_workspace
    assert "beginSelection: context => this.lifecycle.beginSelection(context)" in edit_workspace
    assert "acceptSelection: context => this.lifecycle.acceptSelection(context)" in edit_workspace
    assert "class EditLifecycle" in edit
    assert "function clearDisplayedImage" not in javascript


def test_system_and_ui_settings_are_visible_without_a_memory_limit():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    preferences_feature = (STATIC / "features" / "preferences.js").read_text()

    assert 'id="settingsButton"' not in html
    assert "<h2>Performance Settings</h2>" in html
    assert "Edit preview resolution" in html
    assert "Memory limit for this device" not in html
    assert "<h2>UI settings</h2>" in html
    assert "openButtons:[$('preferencesButton')]" in javascript
    assert "new PreferencesFeature" in javascript
    assert "delete merged.memoryLimitMb" in preferences_feature
    assert "memoryAllocation" not in preferences_feature


def test_browser_feature_modules_are_included_in_the_package():
    package = (STATIC.parents[2] / "pyproject.toml").read_text()

    assert '"static/features/*"' in package


def test_local_crop_thumbnail_cannot_be_replaced_by_an_older_request():
    javascript = (STATIC / "app.js").read_text()
    thumbnail = (STATIC / "image-thumbnail.js").read_text()
    frame_library = (STATIC / "features" / "frame-library.js").read_text()
    updater = javascript.split("function updateActiveThumbnail", 1)[1].split(
        "function openFrameMenu", 1
    )[0]

    assert "generation === this._generation" in thumbnail
    assert "this._controller(image).setSources(sources)" in frame_library
    assert "loadThumbnail(thumbnail,thumbnailUrl)" in updater


def test_only_visible_thumbnails_enter_the_background_queue():
    frame_library = (STATIC / "features" / "frame-library.js").read_text()
    thumbnail = (STATIC / "image-thumbnail.js").read_text()

    assert "IntersectionObserver" in frame_library
    assert "this.visibility.observe(this.element" in thumbnail
    assert "return this._visibility.observe(element, action)" in frame_library


def test_folder_open_returns_before_analysis_and_thumbnails_wait_for_ready_state():
    frame_library = (STATIC / "features" / "frame-library.js").read_text()
    precalibration = (STATIC / "features" / "precalibration.js").read_text()
    project_feature = (STATIC / "features" / "project.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    project_routes = (STATIC.parent / "routes" / "project.py").read_text()
    project = (STATIC.parent / "project.py").read_text()

    assert "background=True" in project_routes.split('request.path == "/api/project/open"', 1)[1]
    assert "def provisional_items(self)" in project
    assert "project.discover(on_item=publish, verify=False)" in application
    assert "location.reload()" not in project_feature
    assert "!item.cache_ready" in frame_library
    assert "!item.cache_ready" in precalibration
    assert "this.services.thumbnailSource(item" in precalibration


def test_pending_crop_edit_is_not_replaced_by_a_state_poll():
    javascript = (STATIC / "app.js").read_text()
    session = (STATIC / "features" / "session.js").read_text()
    session_document = (STATIC / "features" / "session-document.js").read_text()
    apply_body = session.split("async apply(envelope)", 1)[1].split("startPolling()", 1)[0]
    guarded, after_guard = apply_body.split("return 'guarded';", 1)

    assert "this.dirty" in guarded
    assert "context.geometryDraft" in guarded
    assert "context.precalibrationDrag" in guarded
    assert "context.colorInteraction" in guarded
    assert "section.apply" not in guarded
    assert "section.apply" in after_guard
    assert "this._savedEdits.replaceAll" in session_document


def test_crosstalk_slider_updates_only_after_the_drag_ends():
    feature = (STATIC / "features" / "precalibration.js").read_text()
    live = feature.split("    _writeMatrixValue(entry, value) {", 1)[1].split(
        "    _beginMatrix(entry)", 1
    )[0]
    finish = feature.split("    _finishMatrix(entry) {", 1)[1].split(
        "    _createMatrixControls", 1
    )[0]

    assert "markDensityCustom" not in live
    assert "rebuild" not in live
    assert "markDensityCustom" in finish
    assert "this._rebuild()" in finish
    assert "this._setMatrixDrag(true)" in feature


def test_precalibration_has_a_roll_workspace_and_wider_crosstalk_controls():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    feature = (STATIC / "features" / "precalibration.js").read_text()
    edit_workspace = (STATIC / "features" / "edit-workspace.js").read_text()
    css = _css()

    tabs = [html.index(f'data-tab="{name}"') for name in ("scan", "precalibration", "edit", "export")]
    assert tabs == sorted(tabs)
    assert 'id="preCalibrationPanel"' in html
    assert 'id="preCalibrationWorkspace"' in html
    assert 'id="preCalibrationGrid"' in html
    assert "if (this.controls.parentNode !== this.panel) this.panel.append(this.controls)" in feature
    assert "function renderPreCalibrationFrames()" in javascript
    assert "this._loadThumbnail(image, item.serverSource)" in feature
    assert "this.services.selectItem(item.sourceItem, false)" in feature
    assert "for (const item of this.model.libraryItems)" in feature
    assert "className: `precalibration-placeholder" in feature
    assert "await this.services.pushState()" in edit_workspace
    assert "this.features.precalibration.invalidate()" in edit_workspace
    assert "['Green into red', 0, 1, -0.5, 0.5]" in feature
    assert "['Green into blue', 2, 1, -0.5, 0.5]" in feature
    assert ".precalibration-mode #preCalibrationWorkspace{display:block}" in css


def test_failed_image_preparation_is_visible_in_the_grid_and_work_status():
    frame_library = (STATIC / "features" / "frame-library.js").read_text()
    precalibration = (STATIC / "features" / "precalibration.js").read_text()
    shell = (STATIC / "features" / "shell.js").read_text()

    assert "item.process === 'unreadable'" in frame_library
    assert "item.process === 'unreadable'" in precalibration
    assert "item.warning || 'Could not open'" in precalibration
    assert "`${name} · Preview fallback`" in precalibration
    assert "const failed = work.failed || []" in shell
    assert "`Failed · ${lastFailure.name}`" in shell


def test_analysis_rectangle_is_visible_in_precalibration_and_rebuilds_on_release():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    feature = (STATIC / "features" / "precalibration.js").read_text()
    pre_calibration = html.split('id="preCalibration"', 1)[1].split(
        'id="geometrySection"', 1
    )[0]

    assert 'id="analysisRectangleSection"' in pre_calibration
    assert 'id="analysisImage"' in pre_calibration
    assert 'id="analysisRectangle"' in pre_calibration
    assert "this._analysisTool = new components.RectangleTool" in feature
    assert "components.createAnalysisRectangleAdapter" in feature
    assert "this.services.rebuild(this.model)" in feature
    assert "analysisRectangle:$('analysisRectangle')" in javascript
    assert "writeAnalysisRect:rect=>{state.analysis_rect=rect}" in javascript
    assert "const analysisRectangleTool=" not in javascript


def test_analysis_rectangle_is_saved_per_image_and_sent_to_the_renderer():
    javascript = (STATIC / "app.js").read_text()
    saved_edits = (STATIC / "features" / "saved-edit-state.js").read_text()
    edit = (STATIC / "features" / "edit.js").read_text()
    edit_workspace = (STATIC / "features" / "edit-workspace.js").read_text()

    assert "analysis_rect: this.state.analysis_rect" in saved_edits
    assert "'analysis_rect'," in saved_edits
    assert "analysis_rect: original ? null : this.state.analysis_rect" in edit_workspace
    assert "this.savedEdits.saveCurrent()" in edit
    assert "this.features.precalibration.clearAnalysis()" in edit
    assert "selectImage:async(item,context)=>{const result=await api('/api/library/select'" in javascript


def test_applied_crop_reloads_density_bounds_and_histograms():
    edit_workspace = (STATIC / "features" / "edit-workspace.js").read_text()
    finish = edit_workspace.split("    async commitGeometryChanges", 1)[1].split(
        "    openCropEditor", 1
    )[0]

    assert "await this.services.pushState()" in finish
    assert "await this.features.precalibration.loadHistogram(this.activeId, this.selectionVersion)" in finish
    assert "this.markNikonRebuild()" in finish


def test_server_startup_reopens_the_saved_working_folder():
    application = (STATIC.parent / "app.py").read_text()
    serve = application.split("def serve(", 1)[1].split("class Handler", 1)[0]

    assert "elif capture is None:" in serve
    assert "state.reopen_saved_project(background=True)" in serve


def test_empty_editor_clears_image_overlay_and_histograms():
    javascript = (STATIC / "app.js").read_text()
    edit = (STATIC / "features" / "edit.js").read_text()
    edit_preview = (STATIC / "features" / "edit-preview.js").read_text()
    edit_color = (STATIC / "features" / "edit-color.js").read_text()
    edit_pixels = (STATIC / "features" / "edit-pixels.js").read_text()

    clear = edit.split("    reset()", 1)[1].split("    beginSelection", 1)[0]
    assert "preview.clear()" in clear
    assert "this.image.removeAttribute('src')" in edit_preview
    assert "this.elements.levelOverlay.replaceChildren()" in clear
    assert "pixels.clear()" in clear
    assert "this.services.clearHistograms()" in edit_pixels
    assert "this._overviewView.clear()" in edit_color
    assert "this.elements.emptyPreview.style.display = 'flex'" in clear


def test_scanner_thumbnail_stage_controls_the_saved_orientation():
    javascript = (STATIC / "app.js").read_text()
    frame_card = (STATIC / "frame-card.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    scanner_service = (STATIC.parent / "services" / "scan_service.py").read_text()

    assert "const defaultScanQuarterTurns=apiModels.DEFAULT_SCAN_QUARTER_TURNS" in javascript
    assert "geometry:{quarter_turns:0" in javascript
    assert "function rotateScanFrame(item,delta)" in javascript
    assert "Rotate frame ${text(item.frame)} left" in frame_card
    assert "Rotate frame ${text(item.frame)} right" in frame_card
    assert "quarter_turns:frameQuarterTurns(item)" in javascript
    assert "rotate_scanner_image(image, quarter_turns)" in scanner_service
    assert "rotate_scanner_image(shown, quarter_turns)" in scanner_service
    assert "cv2.ROTATE_90_CLOCKWISE" not in application
    assert "DEFAULT_SCAN_QUARTER_TURNS if rotation is None else rotation" in application


def test_scan_frame_offset_uses_millimetres_and_medium_drag_speed():
    javascript = (STATIC / "app.js").read_text()
    frame_card = (STATIC / "frame-card.js").read_text()
    assert "function formatFrameOffset(value)" in javascript
    assert "function parseFrameOffset(value)" in javascript
    assert "offsetDragStep:.05,offsetUnit:'mm'" in javascript
    assert "Frame offset adjustment in millimetres" in frame_card


def test_project_thumbnails_refresh_as_each_background_render_finishes():
    frame_library = (STATIC / "features" / "frame-library.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    project_service = (STATIC.parent / "services" / "project_service.py").read_text()

    assert "thumbnailVersion: Number(item?.thumbnail_version) || 0" in frame_library
    assert 'source["thumbnail_version"] = int(item.get("thumbnail_version", 0))' in project_service
    assert 'item["thumbnail_version"] = int(item.get("thumbnail_version", 0)) + 1' in application


def test_status_route_reads_render_activity_from_the_editor_service():
    application = (STATIC.parent / "routes" / "status.py").read_text()

    assert '"render": state.editor_service.render_activity_snapshot()' in application
    assert "dict(state.render_activity)" not in application


def test_scanner_presence_is_polled_and_clears_temporary_frames():
    javascript = (STATIC / "app.js").read_text()
    scan = (STATIC / "features" / "scan.js").read_text()
    startup = (STATIC / "features" / "application-startup.js").read_text()

    assert "function pollScannerStatus()" not in javascript
    assert "this.features.scan.startMediaPolling()" in startup
    assert "`/api/scanner/status?device=${device}`" in scan
    assert "_scheduleMediaPoll(generation)" in scan
    assert "type==='media-status'" in javascript
    assert "this.runtime.write({scanFrames: []})" in scan


def test_discovery_leaves_gate_centering_to_nkscan():
    javascript = (STATIC / "app.js").read_text()
    scanner_service = (STATIC.parent / "services" / "scan_service.py").read_text()

    assert "result.default_offsets?.[index]" in javascript
    assert '"default_offsets": offsets' in scanner_service
    assert "offsets = [0 for _frame in self.frames]" in (STATIC.parent / "scanner.py").read_text()
    assert "thumbnailBounds:result.thumbnail_bounds" in javascript
    assert "thumbnailFrame:result.thumbnail_frames?.[index]||null" in javascript
    assert '"thumbnail_bounds": thumbnail_bounds' in scanner_service
    assert '"thumbnail_frames": thumbnail_frames' in scanner_service


def test_folder_buttons_use_the_server_side_web_browser():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    project_feature = (STATIC / "features" / "project.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    assert "class ProjectFeature" in project_feature
    assert "'/api/folder-picker'" not in project_feature
    assert "this.open('scan')" in project_feature
    assert "'/api/folders/create'" in project_feature
    project_choice = project_feature.split("async _chooseFolder()", 1)[1].split(
        "_browseFromEvent", 1
    )[0]
    assert "mode === 'scan'" in project_choice
    assert project_choice.index("this._elements.dialog.close()") < project_choice.index("await this._request('/api/project/open'")
    assert "editWorkspace?.clear('Opening folder…')" in javascript
    assert "await this._request('/api/project/open'" in project_choice
    assert "pushSharedState" not in project_choice
    assert "as_scan_folder=True" in application
    assert "currentProjectPath=''" in javascript
    assert "projectFeature?.setProject(currentProjectPath,libraryItems)" in javascript
    assert "field?.value || supplied || this._projectPath || this._browserPath || ''" in project_feature
    assert 'id="folderPlaces"' in html
    assert 'id="folderBreadcrumbs"' in html
    assert 'id="createFolder"' in html


def test_full_scan_processing_reports_stages_without_writing_a_full_positive():
    scanner_service = (STATIC.parent / "services" / "scan_service.py").read_text()
    finish_frame = scanner_service.split("def _finish_frame(", 1)[1].split("def _run(", 1)[0]
    assert "NKCOLOR_PROCESS" in finish_frame
    assert 'quality="thumbnail"' in finish_frame
    assert "render_capture(" not in finish_frame
    assert "progress=packing_progress" in finish_frame
    assert "CaptureBundle.load(target" not in finish_frame


def test_scan_progress_shows_an_eta_from_nkscan_bytes():
    javascript = (STATIC / "features" / "scan.js").read_text()
    scanner_service = (STATIC.parent / "services" / "scan_service.py").read_text()

    assert "function formatEta(value)" in javascript
    assert "` · ${formatEta(item.eta_seconds)}`" in javascript
    assert "eta_seconds=eta" in scanner_service
    assert 'r"NKSCAN_PROGRESS frame=(\\d+) phase=(\\w+) bytes=(\\d+) total=(\\d+)"' in scanner_service


def test_scanner_capabilities_keep_nikon_features_separate():
    javascript = (STATIC / "features" / "scan.js").read_text()

    capabilities = javascript.split("applyCapabilities(capabilities)", 1)[1].split(
        "async loadCapabilities", 1
    )[0]
    assert "caps.exact_nikon" in capabilities
    assert "caps.nkscan_dust" in capabilities
    assert "pipeline.disabled = !exactNikon" in capabilities
    assert "meter.disabled = !nikonMeter" in capabilities
    assert "this._notify('cms-availability', nikonCms)" in capabilities
    assert "dustOption.disabled = !this._nkscanDustAvailable" in capabilities


def test_full_resolution_render_is_explicit_and_not_warmed_automatically():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    edit_preview = (STATIC / "features" / "edit-preview.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    assert 'id="fullDetail"' in html
    assert "this.resolution = options.resolution === 'full' ? 'full' : 'fast'" in edit_preview
    assert "target=self._warm_crop_preview" not in application


def test_export_tab_supports_full_depth_batch_output():
    html = STATIC.joinpath("index.html").read_text()
    javascript = STATIC.joinpath("app.js").read_text()
    export_feature = STATIC.joinpath("features", "export.js").read_text()
    application = (STATIC.parent / "routes" / "export.py").read_text()

    assert 'data-tab="export"' in html
    assert 'id="exportFormat"' in html
    assert '<option value="jxl">JPEG XL</option>' in html
    assert 'id="exportBitDepth"' in html
    # Nikon Scan's Grayscale (2026-11-13)
    assert '<option value="gray">Grayscale</option>' in html
    assert "targetState:{saveCurrent:()=>savedEditState.saveCurrent()},flushState:()=>sessionFeature.flush()" in javascript
    assert "prepareTargets(items)" in export_feature
    assert "'/api/export'" in export_feature
    assert 'request.path != "/api/export"' in application


def test_export_tab_supports_name_templates_and_immich_uploads():
    html = (STATIC / "index.html").read_text()
    javascript = (STATIC / "app.js").read_text()
    application = (STATIC.parent / "app.py").read_text()
    export_service = (STATIC.parent / "services" / "export_service.py").read_text()
    export_feature = STATIC.joinpath("features", "export.js").read_text()

    assert 'id="exportNameTemplate"' in html
    assert "{{original name}}_edited" in html
    assert 'id="uploadDestination"' in html
    assert '<option value="immich">Immich</option>' in html
    assert 'id="immichUploadRaw"' in html
    assert 'id="immichCreateAlbum"' in html
    assert 'id="immichAlbumName"' in html
    assert "name_template: this._elements.exportNameTemplate.value" in export_feature
    assert "raw_scans: this._elements.immichUploadRaw.checked" in export_feature
    assert "ImmichClient" in export_service
    assert "render_full_base(" in application


def test_edit_selection_is_independent_and_batch_edits_are_explicit():
    html = STATIC.joinpath("index.html").read_text()
    javascript = STATIC.joinpath("app.js").read_text()
    frame_library = STATIC.joinpath("features", "frame-library.js").read_text()
    saved_edits = STATIC.joinpath("features", "saved-edit-state.js").read_text()

    assert 'id="selectAllEdits"' in html
    assert 'id="batchEdits"' in html
    assert "this._selection = new Set()" in saved_edits
    assert "commitBatch()" in saved_edits
    assert "selected: this._selection.has(this._editKey(item))" in frame_library
    session_document = STATIC.joinpath("features", "session-document.js").read_text()
    snapshot = session_document.split("    snapshot()", 1)[1].split("    async apply", 1)[0]
    assert "savedEditState.selection" not in snapshot


def test_work_status_and_bounded_background_thumbnail_loading_are_present():
    html = STATIC.joinpath("index.html").read_text()
    javascript = STATIC.joinpath("app.js").read_text()
    frame_library = STATIC.joinpath("features", "frame-library.js").read_text()
    application = (STATIC.parent / "app.py").read_text()

    assert 'id="workActivity"' in html
    assert "function renderWorkActivity" in javascript
    assert "IntersectionObserver" in frame_library
    assert "new ThumbnailBlobLoader" in frame_library
    assert "this._active < this._concurrency" in (STATIC / "image-thumbnail.js").read_text()
    assert "Math.min(4,Number(navigator.hardwareConcurrency)||4)" in javascript
    assert "/api/scanner/frame-thumbnail.jpg" not in javascript
    assert "/api/scanner/frame-thumbnail.jpg" not in application


def test_client_precalibration_toggle_caches_16_bit_sources_and_keeps_server_fallback():
    html = STATIC.joinpath("index.html").read_text()
    javascript = STATIC.joinpath("app.js").read_text()
    worker = STATIC.joinpath("precal-worker.js").read_text()
    application = (STATIC.parent / "routes" / "editor.py").read_text()
    status_routes = (STATIC.parent / "routes" / "status.py").read_text()
    feature = STATIC.joinpath("features", "precalibration.js").read_text()
    client = STATIC.joinpath("features", "precalibration-client.js").read_text()

    assert 'id="clientPrecalibration"' in html
    assert "localStorage.getItem('nkcolor-client-precalibration')" in javascript
    assert "this._sourceCache = new Map()" in client
    assert "new Worker('/static/precal-worker.js')" in javascript
    assert "/api/library/precal-source.bin" in client
    assert "/api/library/precal-model.bin" in client
    assert "this._loadThumbnail(image, item.serverSource)" in feature
    assert "new Uint16Array(data.sourceBuffer)" in worker
    assert "request.path == \"/api/library/precal-source.bin\"" in application
    assert "request.path == \"/api/library/precal-context.bin\"" in application
    assert "request.path == \"/api/library/precal-assets.bin\"" in application
    assert "request.path == \"/api/library/precal-model.bin\"" in application
    assert '"precal-worker.js": "text/javascript; charset=utf-8"' in status_routes


def test_edit_frame_updates_keep_the_rail_and_unchanged_cards_mounted():
    frame_library = STATIC.joinpath("features", "frame-library.js").read_text()
    renderer = frame_library.split("    renderEdit()", 1)[1].split(
        "    dispose()", 1
    )[0]

    assert "list.replaceChildren" not in renderer
    assert "this._list.set(this._views())" in renderer
    assert "new this._KeyedList" in frame_library


def test_precalibration_selects_a_histogram_source_and_draws_its_outline():
    javascript = STATIC.joinpath("app.js").read_text()
    histogram = STATIC.joinpath("histogram-view.js").read_text()
    feature = STATIC.joinpath("features", "precalibration.js").read_text()

    assert "ensureSource()" in feature
    assert "this.services.selectItem(item, false)" in feature
    assert "this.services.loadHistogram(captureId)" in feature
    assert "this.target.style.stroke = data.color" in histogram


def test_every_performance_setting_lives_in_preferences():
    html = (STATIC / "index.html").read_text()
    start = html.index('<dialog id="preferencesDialog"')
    dialog = html[start:html.index("</dialog>", start)]
    sidebar_start = html.index('<section id="preCalibration"')
    sidebar = html[sidebar_start:html.index("</section>", sidebar_start)]
    for control in ("preferencePreviewPixels", "forceClientProcessing", "clientPrecalibration"):
        assert f'id="{control}"' in dialog
        assert html.count(f'id="{control}"') == 1
    assert 'id="clientPrecalibration"' not in sidebar
    # Full-sentence explanations live in tooltips, not floating paragraphs (2026-12-10).
    assert 'id="clientPrecalibrationHelp"' not in dialog


def test_preview_settings_have_honest_names_and_a_speed_readout():
    html = (STATIC / "index.html").read_text()
    start = html.index('<dialog id="preferencesDialog"')
    dialog = html[start:html.index("</dialog>", start)]
    idx = dialog.index('id="clientPrecalibration"')
    roll = dialog[max(0, idx - 300):idx + 300]

    assert "Force exact browser previews" not in html
    assert "Force browser rendering for previews" in dialog
    assert "significant work off the server" in dialog
    assert "speed" not in roll.lower()
    assert 'title="' in dialog[dialog.index('id="forceClientProcessing"') - 400:dialog.index('id="forceClientProcessing"')]
    assert 'id="clientProcessingReadout"' in dialog
    preferences = (STATIC / "features" / "preferences.js").read_text()
    assert "function renderPerformanceReadout(table, rows)" in preferences
    assert "renderPerformanceReadout($('clientProcessingReadout'),rows)" in (STATIC / "app.js").read_text()


def test_preferences_sections_order_and_trace_logging():
    html = (STATIC / "index.html").read_text()
    start = html.index('<dialog id="preferencesDialog"')
    dialog = html[start:html.index("</dialog>", start)]

    headings = [
        "Default Edit Settings</h2>",
        "<h2>UI settings</h2>",
        "Keyboard shortcuts</h2>",
        "<h2>Performance Settings</h2>",
        "<h2>Experimental</h2>",
    ]
    positions = [dialog.index(heading) for heading in headings]
    assert positions == sorted(positions)
    assert "<h2>Defaults</h2>" not in dialog
    assert "<h2>Diagnostics</h2>" not in dialog
    assert "<h2>System settings</h2>" not in dialog
    assert "<h2>Image window</h2>" not in dialog
    assert "preferencePrecalPresetsSection" not in dialog

    ui_start = dialog.index("<h2>UI settings</h2>")
    ui_section = dialog[ui_start:dialog.index("</section>", ui_start)]
    assert 'id="preferenceShowHistogram"' in ui_section
    assert "<h3>Image view settings</h3>" in ui_section
    assert 'id="preferencePreviewPixels"' in ui_section
    assert "Default image zoom" in ui_section
    assert "Open an image at" not in dialog

    perf_start = dialog.index("<h2>Performance Settings</h2>")
    perf_section = dialog[perf_start:dialog.index("</section>", perf_start)]
    assert 'id="clientPrecalibration"' in perf_section
    assert 'id="forceClientProcessing"' in perf_section
    assert 'id="hardwareAcceleration"' in perf_section
    assert '<details class="preferences-perf-details">' in perf_section
    assert '<details class="preferences-perf-details" open' not in perf_section
    assert 'id="clientProcessingReadout"' in perf_section

    exp_start = dialog.index("<h2>Experimental</h2>")
    exp_section = dialog[exp_start:dialog.index("</section>", exp_start)]
    assert 'id="preferenceExperimentalPrecalibration"' in exp_section
    assert "<span>Pre-calibration tab</span>" in exp_section
    assert 'id="traceSwitch"' in exp_section
    assert "<span>Enable trace logging.</span>" in exp_section
    assert "except for diagnostics" in exp_section

    css = (STATIC / "styles" / "feature-preferences.css").read_text()
    assert ".preferences-dialog .preferences-actions{" in css
    assert "position:sticky;bottom:0;" in css
    assert "folder-actions" not in dialog
    assert 'class="preferences-actions"' in dialog

    assert "roll preview" not in html.lower()
    preferences = (STATIC / "features" / "preferences.js").read_text()
    assert "roll preview" not in preferences.lower()
    assert "Frame thumbnails" in preferences
    assert "Frame thumbnails, Nikon CMS" in preferences
    assert "<h2>Frame thumbnails</h2>" in html
    assert "Render frame thumbnails on this device" in dialog


def test_disabled_selects_have_distinct_global_styling():
    css = (STATIC / "styles" / "components-overrides.css").read_text()
    assert "select:disabled{" in css
    assert "opacity:" in css.split("select:disabled{", 1)[1].split("}", 1)[0]
    assert "label:has(>select:disabled){" in css
