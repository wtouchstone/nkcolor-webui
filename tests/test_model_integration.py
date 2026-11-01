import pytest
from pathlib import Path

from nkcolor_webui import app


STATIC = Path(app.__file__).parent / "static"


def test_browser_loads_the_model_adapter_before_the_application():
    html = (STATIC / "index.html").read_text()
    assert html.index("/static/api-models.js") < html.index("/static/app.js")
    for module in (
        "/static/api-client.js",
        "/static/latest-request.js",
        "/static/browser-resources.js",
        "/static/browser-state.js",
    ):
        assert html.index(module) < html.index("/static/app.js")
    javascript = (STATIC / "app.js").read_text()
    assert "apiModels.serializeSharedStateUpdate" in javascript
    assert "apiModels.serializeGeometry" in javascript
    assert "apiModels.serializeSavePrecalPresetRequest" in javascript
    assert "apiModels.serializeSaveScanPresetRequest" in javascript
    assert "apiModels.serializeClientPrecalSourceRequest" in javascript
    assert "apiModels.serializeClientPrecalModelRequest" in javascript
    assert "apiModels.serializeExportRequest" in javascript


def test_browser_foundation_owns_requests_resources_lists_and_state():
    javascript = (STATIC / "app.js").read_text()
    precalibration = (STATIC / "features" / "precalibration.js").read_text()
    precalibration_client = (STATIC / "features" / "precalibration-client.js").read_text()
    scan_frames = (STATIC / "features" / "scan-frames.js").read_text()

    assert "fetch(" not in javascript
    assert "URL.createObjectURL" not in javascript
    assert "URL.revokeObjectURL" not in javascript
    assert "new ApiClient(" in javascript
    assert "new root.AbortController()" in precalibration
    assert "new ObjectUrlStore(" in javascript
    assert "new this._WorkerPool({" in precalibration_client
    assert "new this._KeyedList(" in scan_frames
    assert "reconcileCardList" not in javascript
    assert "new WorkspaceStateController(" in javascript


def test_application_routes_use_named_request_and_response_models():
    package = Path(app.__file__).parent
    source = Path(app.__file__).read_text() + "\n" + "\n".join(
        path.read_text() for path in sorted((package / "routes").glob("*.py"))
    )
    for name in (
        "StatusResponse",
        "FolderBrowseResponse",
        "DebugLogResponse",
        "HistogramResponse",
        "HistogramPendingResponse",
        "ScannerStatusResponse",
        "ProjectOpenResponse",
        "LibrarySelectionResponse",
        "LibraryDeleteResponse",
        "SavePrecalPresetRequest",
        "SaveScanPresetRequest",
        "ClientPrecalSourceRequest",
        "ClientPrecalModelRequest",
        "ExportRequest",
        "GeometryResult",
        "PixelProbeResponse",
        "BuilderViewResponse",
        "LevelResponse",
        "PrecalPresetListResponse",
        "ScanPresetListResponse",
        "ScannerCapabilitiesResponse",
        "ScannerPreviewResponse",
        "ExportResponse",
        "ScannerEjectResponse",
        "RootQuery",
        "StaticAssetQuery",
        "FolderBrowseQuery",
        "ScannerStatusQuery",
        "AnalysisImageQuery",
        "ScannerStripThumbnailQuery",
        "LibraryThumbnailQuery",
        "EditedThumbnailQuery",
        "PngResponseMetadata",
        "JpegResponseMetadata",
    ):
        assert f"{name}.from_mapping" in source
    assert "ClientPrecalSourceBinaryMetadata" in source
    assert "ClientPrecalModelBinaryMetadata" in source
    assert "def _validated_headers(" in source
    assert "model.from_mapping(result)" in source


def test_saved_records_use_named_persistence_models():
    source = Path(app.__file__).read_text()
    assert "FramePlacementRecord.from_mapping" in source
    assert "ImageEditRecord.from_mapping" in source


def test_geometry_boundary_uses_the_named_model():
    with pytest.raises(ValueError, match="rotation must be from -45 through 45"):
        app.geometry_metadata(
            {"rotation": 46},
            (0.1, 0.1, 0.9, 0.9),
            (800, 1200, 3),
        )


def test_shared_state_boundary_rejects_an_invalid_update_envelope(tmp_path):
    state = app.State(None, "missing-nkscan", tmp_path, open_library_project=False)
    try:
        with pytest.raises(ValueError, match="base revision must be at least -1"):
            state.update_shared_ui_state({
                "base_revision": -2,
                "base_state": {},
                "state": {},
            })
    finally:
        state.close()


def test_scan_queue_rejects_an_invalid_frame_model(tmp_path):
    job = app.ScanJob(object(), tmp_path)
    try:
        with pytest.raises(TypeError, match="frame number must be an integer"):
            job.enqueue_scan({"frame_items": [{"frame": 1.5}]})
    finally:
        job.close()
