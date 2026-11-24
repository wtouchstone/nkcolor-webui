"""Editor and Pre-calibration HTTP routes."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Callable, Optional, Union

from nkcolor.nikon import NikonEditSession

from nkcolor_webui.level import (
    guided_correction,
    horizontal_correction,
    vertical_correction,
)
from nkcolor_webui.models import (
    AnalysisImageQuery,
    RollAnalysisStatusResponse,
    TestChartImageQuery,
    TestChartMarksRequest,
    RollFilmRequest,
    RollFrameLightRequest,
    GreyPickRequest,
    BandingCorrectionRequest,
    BandingCorrectionResponse,
    NeutralizeRequest,
    RollNegativeStatusResponse,
    BuilderViewRequest,
    BuilderViewResponse,
    CaptureIdRequest,
    ClientPrecalModelRequest,
    ClientPrecalReferenceRequest,
    ClientPrecalSourceRequest,
    EmptyJsonRequest,
    EmptyRequest,
    GeometryResult,
    GeometryState,
    HistogramPendingResponse,
    HistogramResponse,
    LevelRequest,
    LevelResponse,
    PixelProbeRequest,
    PixelProbeResponse,
    PrecalPointRequest,
    PrecalPointResponse,
    PrecalPresetItem,
    PrecalPresetListResponse,
    RenderRequest,
    SavePrecalPresetRequest,
)
from nkcolor_webui.routes.primitives import HttpRequest, HttpResponse, HttpStatusResponse
from nkcolor_webui.work_queue import WorkPriority
from nkcolor_webui.status_logging import log_status


def _browser_model_headers(metadata) -> dict:
    """The headers of the browser's pixel steps in a client model answer:
    the span and exposure precision of the frame's converted state, the
    shadow roll-off, the film process tables' name, and highlight recovery
    (extended tables after the rendered tables, and the white point)."""
    headers = {"X-Nkcolor-Table-Bytes": metadata.get("table_bytes", 0)}
    if "span" in metadata:
        headers["X-Nkcolor-Span"] = ",".join(map(repr, metadata["span"]))
        headers["X-Nkcolor-Exposure-Bits"] = metadata["exposure_bits"]
    if "rolloff" in metadata:
        headers["X-Nkcolor-Rolloff"] = ",".join(map(repr, metadata["rolloff"]))
    if "light_key" in metadata:
        headers["X-Nkcolor-Light-Key"] = metadata["light_key"]
    if "headroom" in metadata:
        headers["X-Nkcolor-Highlight-Headroom"] = repr(metadata["headroom"])
    return headers

def _timed(work: Callable):
    """Run work and keep its compute time for a Server-Timing header."""
    def run(context):
        started = time.perf_counter()
        result = work(context)
        return result, (time.perf_counter() - started) * 1000.0
    return run


def _settled_revision(state, before: str) -> str:
    """The roll state a response comes from, or "changing" when it changed
    while the response was built (the browser test then does not count)."""
    after = state.client_render_revision()
    return before if after == before else "changing"


def _compute_timing(milliseconds: float) -> str:
    return f"compute;dur={milliseconds:.1f}"


RouteResult = Optional[Union[HttpResponse, HttpStatusResponse]]
LOGGER = logging.getLogger("nkcolor.webui")


def get(request: HttpRequest, state) -> RouteResult:
    if request.method != "GET":
        return None
    if request.path == "/api/histograms":
        EmptyRequest.from_mapping(request.query)
        if state.editor is None:
            return HttpResponse.error(RuntimeError("no capture is open"), status=404)
        capture_id = state.active_capture_id
        response = state.work_queue.run(
            "Measure current histogram",
            WorkPriority.IMMEDIATE,
            lambda _context: state.current_histograms(wait_for_project=False),
            category="image",
            key=f"histogram:{capture_id}",
        )
        model = (
            HistogramPendingResponse.from_mapping(response)
            if response.get("pending")
            else HistogramResponse.from_mapping(response)
        )
        return HttpResponse.json_response(model.to_mapping())

    if request.path == "/api/analysis-image.jpg":
        AnalysisImageQuery.from_mapping(request.query)
        if not isinstance(state.editor, NikonEditSession):
            return HttpResponse.error(
                RuntimeError("the open image has no Nikon analysis capture"),
                status=404,
            )
        image, metadata = state.current_analysis_image()
        return HttpResponse.bytes(
            image,
            "image/jpeg",
            headers={
                "X-Nkcolor-Capture-Id": metadata["capture_id"],
                "X-Nkcolor-Analysis-Shape": json.dumps(metadata["shape"]),
                "X-Nkcolor-Analysis-Rect": json.dumps(metadata["default_rect"]),
            },
        )

    if request.path == "/api/presets":
        EmptyRequest.from_mapping(request.query)
        value = PrecalPresetListResponse.from_mapping(
            {"presets": state.presets.list()}
        ).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/precalibration/roll-negative":
        EmptyRequest.from_mapping(request.query)
        value = RollNegativeStatusResponse.from_mapping(
            state.roll_negative_status()
        ).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/precalibration/test-chart/image.jpg":
        query = TestChartImageQuery.from_mapping(request.query)
        return HttpResponse.bytes(state.test_chart_image(query.id, query.view), "image/jpeg")

    if request.path == "/api/precalibration/roll-analysis":
        EmptyRequest.from_mapping(request.query)
        value = RollAnalysisStatusResponse.from_mapping(state.roll_analysis_status()).to_mapping()
        return HttpResponse.json_response(value)

    return None


def post(
    request: HttpRequest,
    state,
    *,
    geometry_handler: Callable,
    timing_header: Callable,
) -> RouteResult:
    if request.method != "POST":
        return None
    # With pre-calibration off, no request carries its settings into a render
    data = state.render_payload(dict(request.json))
    if request.path in ("/api/render", "/api/crop-source.jpg", "/api/edit-base.jpg") and (
        "fringe_correction" in data or "_fringe" in data
    ):
        # The open image renders with its colour fringe measurement when the
        # correction is on; a missing measurement starts in the background.
        # Only the server sets the measurement token.
        data = state.resolve_fringe(data, state.active_capture_id)
    if request.path == "/api/render":
        RenderRequest.from_mapping(data)
        if state.render_cache is None:
            raise RuntimeError("no capture is open")
        work_key = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        png, metadata = state.work_queue.run(
            "Render current image",
            WorkPriority.IMMEDIATE,
            lambda _context: state.render_cache.get(data),
            category="image",
            key=f"render:{state.active_capture_id}:{work_key}",
        )
        return HttpResponse.bytes(
            png,
            "image/png",
            headers={
                "X-Nkcolor-Render-Ms": f"{metadata['render_ms']:.1f}",
                "X-Nkcolor-Quality": metadata["quality"],
                "X-Nkcolor-Exposures": ",".join(map(str, metadata["final_exposures"])),
                "X-Nkcolor-Crop": json.dumps(
                    {
                        key: metadata[key]
                        for key in (
                            "detected_crop",
                            "detected_polygon",
                            "real_crop",
                            "safe_crop",
                            "movement_crop",
                            "buffered_crop",
                            "debug_crop",
                        )
                    },
                    separators=(",", ":"),
                ),
            },
        )

    if request.path == "/api/precalibration/roll-analysis/collect":
        EmptyJsonRequest.from_mapping(data)
        value = RollAnalysisStatusResponse.from_mapping(state.queue_roll_analysis()).to_mapping()
        return HttpResponse.json_response(value, status=202)

    if request.path == "/api/precalibration/roll-analysis/neutralize":
        model = NeutralizeRequest.from_mapping(data)
        value = RollAnalysisStatusResponse.from_mapping(
            state.queue_roll_neutralize(
                model.daylight, model.tungsten, model.charts, model.flash, model.overcast, model.greys
            )
        ).to_mapping()
        return HttpResponse.json_response(value, status=202)

    if request.path == "/api/precalibration/roll-film":
        model = RollFilmRequest.from_mapping(data)
        value = RollNegativeStatusResponse.from_mapping(state.set_roll_film(model.to_mapping())).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/precalibration/grey-picks":
        model = GreyPickRequest.from_mapping(data)
        value = RollAnalysisStatusResponse.from_mapping(
            state.work_queue.run(
                "Pick a grey",
                WorkPriority.INTERACTIVE,
                lambda _context: state.add_grey_pick(model.capture_id, model.point),
                category="probe",
            )
        ).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/precalibration/grey-picks/clear":
        EmptyJsonRequest.from_mapping(data)
        value = RollAnalysisStatusResponse.from_mapping(state.clear_grey_picks()).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/precalibration/roll-analysis/light":
        model = RollFrameLightRequest.from_mapping(data)
        value = RollAnalysisStatusResponse.from_mapping(
            state.set_roll_frame_light(model.capture_id, model.light)
        ).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/edit/banding":
        model = BandingCorrectionRequest.from_mapping(data)
        value = state.work_queue.run(
            f"Banding correction {state.capture_label(model.capture_id)}",
            WorkPriority.IMMEDIATE,
            lambda _context: state.set_banding_correction(model.capture_id, model.enabled),
            category="image",
        )
        return HttpResponse.json_response(BandingCorrectionResponse.from_mapping(value).to_mapping())

    if request.path == "/api/precalibration/test-chart":
        model = TestChartMarksRequest.from_mapping(data)
        value = RollAnalysisStatusResponse.from_mapping(
            state.set_test_chart(model.capture_id, model.corners, model.patches, model.rect_transform)
        ).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/raw-negative.jpg":
        EmptyJsonRequest.from_mapping(data)
        with state.capture_lock:
            capture_id = state.active_capture_id
            raw_cache = state.raw_preview_cache
        if capture_id is None or raw_cache is None:
            raise RuntimeError("no capture is open")
        # In the request's own thread: it is 0.4 s of work on a 60 MP scan,
        # and in the work queue it waited 55.8 s for a free worker behind
        # frame opens (Windows, 2026-11-21). The cache runs one build at a
        # time and saves the JPEG.
        jpeg = raw_cache.get()
        return HttpResponse.bytes(
            jpeg,
            "image/jpeg",
            headers={
                "Cache-Control": "private, max-age=31536000, immutable",
                "X-Nkcolor-Capture-Id": capture_id,
            },
        )

    if request.path in ("/api/crop-source.jpg", "/api/edit-base.jpg"):
        RenderRequest.from_mapping(data)
        if state.editor_preview_cache is None:
            raise RuntimeError("no capture is open")
        full = str(data.get("preview_resolution", "fast")) == "full"
        operation_id = str(data.get("operation_id", ""))[:80]
        capture_id = state.active_capture_id
        started = time.perf_counter()
        log_status(
            LOGGER, "NKCOLOR_IMAGE_PREVIEW", "request",
            operation_id=operation_id, capture_id=capture_id,
            route=request.path, resolution="full" if full else "fast",
        )
        try:
            if request.path == "/api/crop-source.jpg":
                if full and state.crop_preview_cache is None:
                    raise RuntimeError("no capture is open")
                if full:
                    jpeg, metadata = state.work_queue.run(
                        "Render current full preview",
                        WorkPriority.IMMEDIATE,
                        lambda _context: state.crop_preview_cache.get(data),
                        category="image",
                    )
                else:
                    jpeg, metadata = state.work_queue.run(
                        "Render current editor preview",
                        WorkPriority.IMMEDIATE,
                        lambda _context: state.editor_preview_cache.get(data, apply_output=True),
                        category="image",
                    )
            else:
                if full and state.full_base_cache is None:
                    raise RuntimeError("no capture is open")
                if full:
                    _image, jpeg, metadata = state.work_queue.run(
                        "Build current full image",
                        WorkPriority.IMMEDIATE,
                        lambda _context: state.full_base_cache.get(data),
                        category="image",
                    )
                else:
                    jpeg, metadata = state.work_queue.run(
                        "Build current editor image",
                        WorkPriority.IMMEDIATE,
                        lambda _context: state.editor_preview_cache.get(data, apply_output=False),
                        category="image",
                    )
        except Exception as error:
            log_status(
                LOGGER, "NKCOLOR_IMAGE_PREVIEW", "failed", level=logging.ERROR,
                operation_id=operation_id, capture_id=capture_id,
                route=request.path,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
                error=str(error),
            )
            raise
        log_status(
            LOGGER, "NKCOLOR_IMAGE_PREVIEW", "response",
            operation_id=operation_id, capture_id=capture_id,
            route=request.path, bytes=len(jpeg), quality=metadata.get("quality"),
            elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )
        return HttpResponse.bytes(
            jpeg,
            "image/jpeg",
            headers={
                "X-Nkcolor-Render-Ms": f"{metadata['render_ms']:.1f}",
                "X-Nkcolor-Quality": metadata["quality"],
                "X-Nkcolor-Shape": ",".join(map(str, metadata["shape"])),
                "Server-Timing": timing_header(metadata),
            },
        )

    if request.path == "/api/library/precal-source.bin":
        model = ClientPrecalSourceRequest.from_mapping(data)
        capture_id = model.id
        geometry = model.geometry.to_mapping()
        work_options = (
            {"category": "thumbnail", "group": "background"}
            if model.apply_geometry
            else {"category": "image"}
        )
        (source, metadata), compute_ms = state.work_queue.run(
            f"Cache client preview {state.capture_label(capture_id)}",
            WorkPriority.THUMBNAIL if model.apply_geometry else WorkPriority.IMMEDIATE,
            _timed(lambda _context: state.client_precalibration_source(
                capture_id,
                geometry,
                quality=model.quality,
                apply_source_geometry=model.apply_geometry,
            )),
            key=f"client-precal-source:{capture_id}:{model.quality}:{int(model.apply_geometry)}:"
            + hashlib.sha256(json.dumps(geometry, sort_keys=True).encode()).hexdigest(),
            **work_options,
        )
        return HttpResponse.bytes(
            source,
            "application/octet-stream",
            headers={
                "X-Nkcolor-Shape": ",".join(map(str, metadata["shape"])),
                "X-Nkcolor-Native-Bits": metadata["native_bits"],
                "X-Nkcolor-Captured-Exposures": ",".join(
                    map(str, metadata["captured_exposures"])
                ),
                "X-Nkcolor-Profile": metadata["profile"],
                "Server-Timing": _compute_timing(compute_ms),
            },
        )

    if request.path == "/api/library/precal-context.bin":
        model = CaptureIdRequest.from_mapping(data)
        body, metadata = state.work_queue.run(
            f"Cache client meter {state.capture_label(model.id)}",
            WorkPriority.THUMBNAIL,
            lambda _context: state.client_precalibration_context(model.id),
            category="thumbnail",
            key=f"client-precal-context:{model.id}",
            group="background",
        )
        return HttpResponse.bytes(
            body,
            "application/octet-stream",
            headers={
                "X-Nkcolor-Shape": ",".join(map(str, metadata["shape"])),
                "X-Nkcolor-Profile": metadata["profile"],
                "X-Nkcolor-Variant": metadata["variant"],
                "X-Nkcolor-Native-Bits": metadata["native_bits"],
                "X-Nkcolor-Analysis-Rect": ",".join(map(str, metadata["analysis_rect"])),
                "X-Nkcolor-Startup-Exposures": ",".join(map(str, metadata["startup_exposures"])),
                "X-Nkcolor-Meter-Exposures": ",".join(map(str, metadata["meter_exposures"])),
                "X-Nkcolor-Exposure-Bits": metadata["exposure_bits"],
                "X-Nkcolor-Reference": ",".join(map(str, metadata["reference"])),
                "X-Nkcolor-Span": ",".join(map(str, metadata["span"])),
                "X-Nkcolor-Monochrome": "1" if metadata["monochrome"] else "0",
                "X-Nkcolor-Cms-Supported": "1" if metadata["cms_supported"] else "0",
            },
        )

    if request.path == "/api/library/precal-assets.bin":
        model = CaptureIdRequest.from_mapping(data)
        body, metadata = state.client_precalibration_assets(model.id)
        return HttpResponse.bytes(
            body,
            "application/octet-stream",
            headers={
                "Cache-Control": "private, max-age=31536000, immutable",
                "X-Nkcolor-Profile": metadata["profile"],
                "X-Nkcolor-Part-Lengths": ",".join(map(str, metadata["lengths"])),
            },
        )

    if request.path == "/api/library/cml4-assets.bin":
        model = CaptureIdRequest.from_mapping(data)
        body, metadata = state.client_cml4_assets(model.id)
        return HttpResponse.bytes(
            body,
            "application/octet-stream",
            headers={
                "Cache-Control": "private, max-age=31536000, immutable",
                "X-Nkcolor-CML4": "1",
                "X-Nkcolor-Profile": metadata["profile"],
                "X-Nkcolor-Part-Lengths": ",".join(map(str, metadata["lengths"])),
            },
        )

    if request.path == "/api/library/precal-reference.bin":
        model = ClientPrecalReferenceRequest.from_mapping(data)
        payload = model.edit.to_mapping()
        revision = state.client_render_revision()
        (body, metadata), compute_ms = state.work_queue.run(
            f"Test client processing {state.capture_label(model.id)}",
            WorkPriority.IMMEDIATE if not model.apply_geometry else WorkPriority.THUMBNAIL,
            _timed(lambda _context: state.client_precalibration_reference(
                model.id,
                payload,
                quality=model.quality,
                apply_source_geometry=model.apply_geometry,
            )),
            category="image" if not model.apply_geometry else "thumbnail",
        )
        return HttpResponse.bytes(
            body,
            "application/octet-stream",
            headers={
                "X-Nkcolor-Shape": ",".join(map(str, metadata["shape"])),
                "X-Nkcolor-Table-Bytes": metadata["table_bytes"],
                "X-Nkcolor-Render-Revision": _settled_revision(state, revision),
                "Server-Timing": _compute_timing(compute_ms),
            },
        )

    if request.path == "/api/library/precal-model.bin":
        model = ClientPrecalModelRequest.from_mapping(data)
        capture_id = model.id
        payload = model.edit.to_mapping()
        model_key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        revision = state.client_render_revision()
        body, metadata = state.work_queue.run(
            f"Build client preview {state.capture_label(capture_id)}",
            WorkPriority.THUMBNAIL,
            lambda _context: state.client_precalibration_model(capture_id, payload),
            category="thumbnail",
            key=f"client-precal-model:{capture_id}:{model_key}",
            group="background",
        )
        return HttpResponse.bytes(
            body,
            "application/octet-stream",
            headers={
                "X-Nkcolor-Native-Bits": metadata["native_bits"],
                "X-Nkcolor-Selected-Exposures": ",".join(
                    map(str, metadata["selected_exposures"])
                ),
                "X-Nkcolor-Final-Reference": ",".join(
                    map(str, metadata["final_reference"])
                ),
                "X-Nkcolor-Density-Bounds": json.dumps(
                    metadata["density_bounds"], separators=(",", ":")
                ),
                "X-Nkcolor-Table-Length": metadata["table_length"],
                "X-Nkcolor-Render-Revision": _settled_revision(state, revision),
                **_browser_model_headers(metadata),
            },
        )

    if request.path == "/api/library/precal-light.bin":
        model = CaptureIdRequest.from_mapping(data)
        body, metadata = state.client_precalibration_light(model.id)
        return HttpResponse.bytes(
            body,
            "application/octet-stream",
            headers={"X-Nkcolor-Light-Key": metadata["light_key"]},
        )

    if request.path == "/api/geometry":
        payload = GeometryState.from_mapping(data).to_mapping()
        if state.editor is None or state.autocrop is None:
            raise RuntimeError("no capture is open")
        value = GeometryResult.from_mapping(
            geometry_handler(
                payload,
                state.autocrop.bounds,
                state.editor.full_source_shape,
            )
        ).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/pixel-probe":
        model = PixelProbeRequest.from_mapping(data)
        value = PixelProbeResponse.from_mapping(
            state.current_pixel_probe(model.to_mapping())
        ).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/precalibration/point":
        model = PrecalPointRequest.from_mapping(data)
        value = PrecalPointResponse.from_mapping(
            state.work_queue.run(
                "Read a pre-calibration point",
                WorkPriority.INTERACTIVE,
                lambda _context: state.precalibration_point(model.to_mapping()),
                category="probe",
            )
        ).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/builder":
        if state.editor is None:
            raise RuntimeError("no capture is open")
        model = BuilderViewRequest.from_mapping(data)
        response = state.work_queue.run(
            "Build current Nikon tables",
            WorkPriority.INTERACTIVE,
            lambda _context: state.editor.builder_view(
                model.edit.settings, model.channel
            ),
            category="image",
        )
        value = BuilderViewResponse.from_mapping(response).to_mapping()
        return HttpResponse.json_response(value)

    if request.path == "/api/level":
        model = LevelRequest.from_mapping(data)
        mode = model.mode
        if mode == "horizontal":
            correction = horizontal_correction(model.line)
            value = {"correction": correction}
        elif mode == "vertical":
            correction = vertical_correction(model.lines, model.center_x)
            value = {"correction": correction}
        elif mode == "guided":
            correction, counts = guided_correction(model.lines, model.center_x)
            value = {"correction": correction, "counts": counts}
        else:
            raise ValueError("level mode must be horizontal or vertical")
        return HttpResponse.json_response(LevelResponse.from_mapping(value).to_mapping())

    if request.path == "/api/presets":
        model = SavePrecalPresetRequest.from_mapping(data)
        value = PrecalPresetItem.from_mapping(
            state.presets.save(model.to_mapping())
        ).to_mapping()
        return HttpResponse.json_response(value, status=201)

    return None
