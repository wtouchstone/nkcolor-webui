"""Declarative inventory of the HTTP routes still implemented in app.py."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Tuple


@dataclass(frozen=True)
class RouteBoundary:
    method: str
    path: str
    request_model: str
    response_model: str
    kind: str

    @property
    def key(self) -> Tuple[str, str]:
        return self.method, self.path


ROUTES = (
    RouteBoundary("GET", "/", "RootQuery", "HtmlResponseMetadata", "html"),
    RouteBoundary(
        "GET", "/static/{name}", "StaticAssetQuery", "StaticResponseMetadata", "static"
    ),
    RouteBoundary("GET", "/api/status", "EmptyRequest", "StatusResponse", "json"),
    RouteBoundary(
        "GET", "/api/folders", "FolderBrowseQuery", "FolderBrowseResponse", "json"
    ),
    RouteBoundary(
        "GET", "/api/ui-state", "EmptyRequest", "SharedStateEnvelope", "json"
    ),
    RouteBoundary(
        "GET", "/api/debug-log", "EmptyRequest", "DebugLogResponse", "json"
    ),
    RouteBoundary(
        "GET", "/api/debug-log.txt", "EmptyRequest", "TextResponseMetadata", "text"
    ),
    RouteBoundary("GET", "/api/trace", "EmptyRequest", "TraceStatusResponse", "json"),
    RouteBoundary("GET", "/api/trace.txt", "LogTailQuery", "TextResponseMetadata", "text"),
    RouteBoundary("GET", "/api/server-log.txt", "LogTailQuery", "TextResponseMetadata", "text"),
    RouteBoundary(
        "GET",
        "/api/histograms",
        "EmptyRequest",
        "HistogramResponse | HistogramPendingResponse",
        "json",
    ),
    RouteBoundary(
        "GET",
        "/api/analysis-image.jpg",
        "AnalysisImageQuery",
        "JpegResponseMetadata",
        "image",
    ),
    RouteBoundary(
        "GET", "/api/presets", "EmptyRequest", "PrecalPresetListResponse", "json"
    ),
    RouteBoundary(
        "GET",
        "/api/precalibration/roll-negative",
        "EmptyRequest",
        "RollNegativeStatusResponse",
        "json",
    ),
    RouteBoundary(
        "GET",
        "/api/precalibration/roll-analysis",
        "EmptyRequest",
        "RollAnalysisStatusResponse",
        "json",
    ),
    RouteBoundary(
        "GET",
        "/api/precalibration/test-chart/image.jpg",
        "TestChartImageQuery",
        "JpegResponseMetadata",
        "image",
    ),
    RouteBoundary(
        "POST",
        "/api/precalibration/test-chart",
        "TestChartMarksRequest",
        "RollAnalysisStatusResponse",
        "json",
    ),
    RouteBoundary(
        "GET", "/api/scan-presets", "EmptyRequest", "ScanPresetListResponse", "json"
    ),
    RouteBoundary(
        "GET", "/api/scanner/job", "EmptyRequest", "ScanJobState", "json"
    ),
    RouteBoundary(
        "GET",
        "/api/scanner/status",
        "ScannerStatusQuery",
        "ScannerStatusResponse",
        "json",
    ),
    RouteBoundary(
        "GET",
        "/api/scanner/name-suggestion",
        "ScanSettings",
        "ScanNameSuggestionResponse",
        "json",
    ),
    RouteBoundary(
        "GET",
        "/api/scanner/strip-thumbnail.jpg",
        "ScannerStripThumbnailQuery",
        "JpegResponseMetadata",
        "image",
    ),
    RouteBoundary(
        "GET",
        "/api/library/thumb.jpg",
        "LibraryThumbnailQuery",
        "JpegResponseMetadata",
        "image",
    ),
    RouteBoundary(
        "GET",
        "/api/library/edited-thumb.jpg",
        "EditedThumbnailQuery",
        "JpegResponseMetadata",
        "image",
    ),
    RouteBoundary(
        "GET",
        "/api/library/negative.tiff",
        "NegativeDownloadQuery",
        "TiffResponseMetadata",
        "binary",
    ),
    RouteBoundary(
        "GET",
        "/api/library/dust-mask.jpg",
        "LibraryThumbnailQuery",
        "PngResponseMetadata",
        "image",
    ),
    RouteBoundary(
        "POST",
        "/api/library/dust-tiles/plan",
        "CaptureIdRequest",
        "JsonResponseMetadata",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/library/dust-tiles/tile",
        "CaptureIdRequest",
        "ClientPrecalSourceBinaryMetadata",
        "binary",
    ),
    RouteBoundary(
        "POST",
        "/api/library/dust-feedback",
        "CaptureIdRequest",
        "JsonResponseMetadata",
        "json",
    ),
    RouteBoundary("POST", "/api/render", "RenderRequest", "PngResponseMetadata", "image"),
    RouteBoundary(
        "POST",
        "/api/precalibration/roll-analysis/collect",
        "EmptyJsonRequest",
        "RollAnalysisStatusResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/precalibration/roll-analysis/neutralize",
        "NeutralizeRequest",
        "RollAnalysisStatusResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/precalibration/roll-film",
        "RollFilmRequest",
        "RollNegativeStatusResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/precalibration/roll-negative/remeasure",
        "EmptyJsonRequest",
        "RollNegativeStatusResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/precalibration/roll-negative/clear",
        "EmptyJsonRequest",
        "RollNegativeStatusResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/precalibration/roll-analysis/light",
        "RollFrameLightRequest",
        "RollAnalysisStatusResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/precalibration/grey-picks",
        "GreyPickRequest",
        "RollAnalysisStatusResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/precalibration/grey-picks/clear",
        "EmptyJsonRequest",
        "RollAnalysisStatusResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/edit/banding",
        "BandingCorrectionRequest",
        "BandingCorrectionResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/raw-negative.jpg",
        "EmptyJsonRequest",
        "JpegResponseMetadata",
        "image",
    ),
    RouteBoundary(
        "POST", "/api/crop-source.jpg", "RenderRequest", "JpegResponseMetadata", "image"
    ),
    RouteBoundary(
        "POST", "/api/edit-base.jpg", "RenderRequest", "JpegResponseMetadata", "image"
    ),
    RouteBoundary(
        "POST",
        "/api/library/precal-source.bin",
        "ClientPrecalSourceRequest",
        "ClientPrecalSourceBinaryMetadata",
        "binary",
    ),
    RouteBoundary(
        "POST",
        "/api/library/precal-context.bin",
        "CaptureIdRequest",
        "ClientPrecalContextBinaryMetadata",
        "binary",
    ),
    RouteBoundary(
        "POST",
        "/api/library/precal-assets.bin",
        "CaptureIdRequest",
        "ClientPrecalAssetsBinaryMetadata",
        "binary",
    ),
    RouteBoundary(
        "POST",
        "/api/library/cml4-assets.bin",
        "CaptureIdRequest",
        "ClientCml4AssetsBinaryMetadata",
        "binary",
    ),
    RouteBoundary(
        "POST",
        "/api/library/precal-reference.bin",
        "ClientPrecalReferenceRequest",
        "ClientPrecalReferenceBinaryMetadata",
        "binary",
    ),
    RouteBoundary(
        "POST",
        "/api/library/precal-model.bin",
        "ClientPrecalModelRequest",
        "ClientPrecalModelBinaryMetadata",
        "binary",
    ),
    RouteBoundary(
        "POST",
        "/api/library/precal-light.bin",
        "CaptureIdRequest",
        "ClientPrecalLightBinaryMetadata",
        "binary",
    ),
    RouteBoundary("POST", "/api/geometry", "GeometryState", "GeometryResult", "json"),
    RouteBoundary(
        "POST", "/api/pixel-probe", "PixelProbeRequest", "PixelProbeResponse", "json"
    ),
    RouteBoundary(
        "POST", "/api/precalibration/point", "PrecalPointRequest", "PrecalPointResponse", "json"
    ),
    RouteBoundary(
        "POST", "/api/builder", "BuilderViewRequest", "BuilderViewResponse", "json"
    ),
    RouteBoundary("POST", "/api/level", "LevelRequest", "LevelResponse", "json"),
    RouteBoundary(
        "POST", "/api/presets", "SavePrecalPresetRequest", "PrecalPresetItem", "json"
    ),
    RouteBoundary(
        "POST",
        "/api/presets/delete",
        "DeletePrecalPresetRequest",
        "PrecalPresetListResponse",
        "json",
    ),
    RouteBoundary(
        "POST", "/api/scan-presets", "SaveScanPresetRequest", "ScanPresetItem", "json"
    ),
    RouteBoundary(
        "POST",
        "/api/ui-state",
        "SharedStateUpdateEnvelope",
        "SharedStateEnvelope",
        "json",
    ),
    RouteBoundary("POST", "/api/debug-log", "DebugEventRequest", "OkResponse", "json"),
    RouteBoundary("POST", "/api/trace", "TraceEventsRequest", "OkResponse", "json"),
    RouteBoundary("POST", "/api/trace/switch", "TraceSwitchRequest", "TraceStatusResponse", "json"),
    RouteBoundary("POST", "/api/server/restart", "ServerRestartRequest", "OkResponse", "json"),
    RouteBoundary(
        "POST", "/api/debug-log/clear", "EmptyJsonRequest", "DebugLogResponse", "json"
    ),
    RouteBoundary(
        "POST",
        "/api/folders/create",
        "FolderCreateRequest",
        "FolderBrowseResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/scanner/capabilities",
        "ScannerCapabilitiesRequest",
        "ScannerCapabilitiesResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/scanner/name-suggestion",
        "ScanSettings",
        "ScanNameSuggestionResponse",
        "json",
    ),
    RouteBoundary(
        "POST", "/api/scanner/discover", "ScanSettings", "ScanJobState", "json"
    ),
    RouteBoundary(
        "POST", "/api/scanner/focus", "ScanSettings", "ScanJobState", "json"
    ),
    RouteBoundary(
        "POST",
        "/api/scanner/preview",
        "ScanSettings",
        "ScannerPreviewResponse",
        "json",
    ),
    RouteBoundary(
        "POST", "/api/scanner/scan", "ScanSettings", "ScanJobState", "json"
    ),
    RouteBoundary(
        "POST", "/api/project/open", "FolderOpenRequest", "ProjectOpenResponse", "json"
    ),
    RouteBoundary(
        "POST",
        "/api/library/thumbnail-edit",
        "CaptureIdRequest",
        "ThumbnailEditResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/library/select",
        "CaptureIdRequest",
        "LibrarySelectionResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/library/delete",
        "CaptureIdRequest",
        "LibraryDeleteResponse",
        "json",
    ),
    RouteBoundary("POST", "/api/export", "ExportRequest", "ExportResponse", "json"),
    RouteBoundary(
        "POST",
        "/api/export/cancel",
        "EmptyJsonRequest",
        "ExportCancelResponse",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/scanner/cancel",
        "EmptyJsonRequest",
        "ScannerCancelResponse",
        "json",
    ),
    RouteBoundary(
        "POST", "/api/scanner/eject", "ScanSettings", "ScannerEjectResponse", "json"
    ),
    RouteBoundary(
        "POST", "/api/scanner/calibrate", "ScanSettings", "ScannerCalibrateResponse", "json"
    ),
    RouteBoundary(
        "POST",
        "/api/scanner/scan-folder",
        "FolderOpenRequest",
        "SharedStateEnvelope",
        "json",
    ),
    RouteBoundary(
        "POST",
        "/api/scanner/frames/orientation",
        "FrameOrientationRequest",
        "SharedStateEnvelope",
        "json",
    ),
    RouteBoundary(
        "POST", "/api/scanner/banding/diagnostics", "ScanSettings", "ScanJobState", "json"
    ),
)


ROUTES_BY_KEY = MappingProxyType({route.key: route for route in ROUTES})
