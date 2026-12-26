"""Export HTTP routes."""

from __future__ import annotations

from http import HTTPStatus
from typing import Optional, Union

from nkcolor_webui.models import (
    EmptyJsonRequest,
    ExportCancelResponse,
    ExportRequest,
    ExportResponse,
)
from nkcolor_webui.services.export_service import ExportCancelledError
from nkcolor_webui.work_queue import WorkPriority

from .primitives import HttpRequest, HttpResponse, HttpStatusResponse


RouteResponse = Optional[Union[HttpResponse, HttpStatusResponse]]

_CANCELLED = object()


def post(request: HttpRequest, state) -> RouteResponse:
    """Handle the export POST routes."""
    if request.method != "POST":
        return None
    if request.path == "/api/export/cancel":
        EmptyJsonRequest.from_mapping(request.json)
        response = state.cancel_export()
        validated = ExportCancelResponse.from_mapping(response).to_mapping()
        return HttpResponse.json_response(validated)
    if request.path != "/api/export":
        return None

    request_model = ExportRequest.from_mapping(request.json)
    payload = request_model.to_mapping()
    snapshot = (
        state.snapshot_export_context(payload)
        if hasattr(state, "snapshot_export_context")
        else None
    )

    def _run_export(context):
        try:
            return (
                state.export_images(payload, context, snapshot=snapshot)
                if snapshot is not None
                else state.export_images(payload, context)
            )
        except ExportCancelledError:
            return _CANCELLED

    try:
        response = state.work_queue.run(
            "Export full-resolution images",
            WorkPriority.INTERACTIVE,
            _run_export,
            category="export",
            group="background",
        )
        if response is _CANCELLED:
            state.update_render_activity("cancelled", None)
            return HttpResponse.json_response(
                {"error": "Export cancelled.", "cancelled": True},
                status=HTTPStatus.CONFLICT,
            )
        validated = ExportResponse.from_mapping(response).to_mapping()
        return HttpResponse.json_response(validated)
    except Exception:
        state.update_render_activity("failed", None)
        raise
