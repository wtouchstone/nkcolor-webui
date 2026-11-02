"""Scanner and scan-preset HTTP routes."""

from __future__ import annotations

from typing import Optional, Union

from nkcolor_webui.models import (
    BandingStatusResponse,
    EmptyRequest,
    FrameOrientationRequest,
    SharedStateEnvelope,
    SaveScanPresetRequest,
    ScanJobState,
    ScanPresetItem,
    ScanPresetListResponse,
    ScanNameSuggestionResponse,
    ScanSettings,
    ScannerCancelResponse,
    ScannerCapabilitiesRequest,
    ScannerCapabilitiesResponse,
    ScannerCalibrateResponse,
    ScannerEjectResponse,
    ScannerPreviewResponse,
    ScannerStatusQuery,
    ScannerStatusResponse,
    ScannerStripThumbnailQuery,
)
from nkcolor_webui.work_queue import WorkPriority

from .primitives import HttpRequest, HttpResponse, HttpStatusResponse, NOT_FOUND


RouteResponse = Optional[Union[HttpResponse, HttpStatusResponse]]


def get(request: HttpRequest, state) -> RouteResponse:
    """Handle one scanner-related GET request."""
    if request.method != "GET":
        return None
    if request.path == "/api/scan-presets":
        EmptyRequest.from_mapping(request.query)
        value = ScanPresetListResponse.from_mapping(
            {"presets": state.scan_presets.list()}
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/job":
        EmptyRequest.from_mapping(request.query)
        value = ScanJobState.from_mapping(
            state.scan_service.job_status()
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/status":
        device = ScannerStatusQuery.from_mapping(request.query).device
        value = ScannerStatusResponse.from_mapping(
            state.scanner_status(device)
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/name-suggestion":
        ScanSettings.from_mapping(request.query)
        value = ScanNameSuggestionResponse.from_mapping(
            state.scan_name_suggestion(dict(request.query))
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/strip-thumbnail.jpg":
        ScannerStripThumbnailQuery.from_mapping(request.query)
        thumbnail = state.work_queue.run(
            "Prepare framing strip",
            WorkPriority.VISIBLE,
            lambda _context: state.scanner_strip_thumbnail(),
            category="thumbnail",
            key="scanner-strip-thumbnail",
            group="background",
        )
        if thumbnail is None:
            return NOT_FOUND
        return HttpResponse.bytes(
            thumbnail,
            "image/jpeg",
            headers={"Cache-Control": "private, max-age=31536000, immutable"},
        )
    return None


def post(request: HttpRequest, state) -> RouteResponse:
    """Handle one scanner-related POST request."""
    if request.method != "POST":
        return None
    data = dict(request.json)
    if request.path == "/api/scan-presets":
        request_model = SaveScanPresetRequest.from_mapping(data)
        value = ScanPresetItem.from_mapping(
            state.scan_presets.save(request_model.to_mapping())
        ).to_mapping()
        return HttpResponse.json_response(value, status=201)
    if request.path == "/api/scanner/capabilities":
        request_model = ScannerCapabilitiesRequest.from_mapping(data)
        value = ScannerCapabilitiesResponse.from_mapping(
            state.scan_service.capabilities(request_model.device)
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/name-suggestion":
        ScanSettings.from_mapping(data)
        value = ScanNameSuggestionResponse.from_mapping(
            state.scan_name_suggestion(data)
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/discover":
        ScanSettings.from_mapping(data)
        state.remember_scanner_settings(data.get("ui_scanner"))
        value = ScanJobState.from_mapping(
            state.queue_scanner_thumbnails(data)
        ).to_mapping()
        return HttpResponse.json_response(value, status=202)
    if request.path == "/api/scanner/focus":
        ScanSettings.from_mapping(data)
        data = state.scanner_options(data)
        state.remember_scanner_settings(data.get("ui_scanner"))
        value = ScanJobState.from_mapping(
            state.queue_scanner_focus(data)
        ).to_mapping()
        return HttpResponse.json_response(value, status=202)
    if request.path == "/api/scanner/preview":
        ScanSettings.from_mapping(data)
        data = state.scanner_options(data)
        state.remember_scanner_settings(data.get("ui_scanner"))
        capture_id, shape = state.queue_scanner_preview(data)
        value = ScannerPreviewResponse.from_mapping(
            {
                "image": f"/api/library/thumb.jpg?id={capture_id}",
                "shape": shape,
                "capture_id": capture_id,
                "library": state.library_items(),
            }
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/scan":
        ScanSettings.from_mapping(data)
        data = state.scanner_options(data)
        state.remember_scanner_settings(data.get("ui_scanner"))
        checker = getattr(state, "scan_name_conflicts", None)
        if callable(checker):
            conflicts = tuple(checker(data))
            if conflicts and not bool(data.get("overwrite_existing", False)):
                return HttpResponse.json_response(
                    {
                        "error": "scan output already exists",
                        "conflicts": [str(path) for path in conflicts],
                        "filenames": [path.name for path in conflicts],
                    },
                    status=409,
                )
        state.scan_service.close_direct()
        value = ScanJobState.from_mapping(state.start_scan(data)).to_mapping()
        return HttpResponse.json_response(value, status=202)
    if request.path == "/api/scanner/cancel":
        state.scan_service.cancel()
        value = ScannerCancelResponse.from_mapping(
            {"state": "cancelling"}
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/eject":
        ScanSettings.from_mapping(data)
        state.remember_scanner_settings(data.get("ui_scanner"))
        message = state.scan_service.eject(str(data.get("device", "")))
        value = state.shared_ui_state()
        value["message"] = message
        return HttpResponse.json_response(
            ScannerEjectResponse.from_mapping(value).to_mapping()
        )
    if request.path == "/api/scanner/banding":
        # The status reads the saved file only. It must not open the scanner.
        ScanSettings.from_mapping(data)
        value = BandingStatusResponse.from_mapping(
            state.scan_service.banding_status(str(data.get("scanner_model", "")))
        ).to_mapping()
        return HttpResponse.json_response(value)
    if request.path == "/api/scanner/banding/calibrate":
        ScanSettings.from_mapping(data)
        data = state.scanner_options(data)
        state.remember_scanner_settings(data.get("ui_scanner"))
        value = ScanJobState.from_mapping(
            state.scan_service.queue_banding_calibration(data)
        ).to_mapping()
        return HttpResponse.json_response(value, status=202)
    if request.path == "/api/scanner/banding/diagnostics":
        ScanSettings.from_mapping(data)
        data = state.scanner_options(data)
        state.remember_scanner_settings(data.get("ui_scanner"))
        data["diagnostics_folder"] = str(state.banding_diagnostics_folder(data))
        value = ScanJobState.from_mapping(
            state.scan_service.queue_banding_diagnostics(data)
        ).to_mapping()
        return HttpResponse.json_response(value, status=202)
    if request.path == "/api/scanner/frames/orientation":
        request_model = FrameOrientationRequest.from_mapping(data)
        state.set_frame_orientation(request_model.frame, request_model.quarter_turns)
        return HttpResponse.json_response(
            SharedStateEnvelope.from_mapping(state.shared_ui_state()).to_mapping()
        )
    if request.path == "/api/scanner/calibrate":
        ScanSettings.from_mapping(data)
        state.remember_scanner_settings(data.get("ui_scanner"))
        message = state.scan_service.calibrate(str(data.get("device", "")))
        value = state.shared_ui_state()
        value["message"] = message
        return HttpResponse.json_response(
            ScannerCalibrateResponse.from_mapping(value).to_mapping()
        )
    return None


__all__ = ("get", "post")
