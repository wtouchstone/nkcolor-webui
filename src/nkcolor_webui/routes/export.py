"""Export HTTP routes."""

from __future__ import annotations

from typing import Optional, Union

from nkcolor_webui.models import ExportRequest, ExportResponse
from nkcolor_webui.work_queue import WorkPriority

from .primitives import HttpRequest, HttpResponse, HttpStatusResponse


RouteResponse = Optional[Union[HttpResponse, HttpStatusResponse]]


def post(request: HttpRequest, state) -> RouteResponse:
    """Handle the export POST route."""
    if request.method != "POST" or request.path != "/api/export":
        return None

    request_model = ExportRequest.from_mapping(request.json)
    try:
        response = state.work_queue.run(
            "Export full-resolution images",
            WorkPriority.INTERACTIVE,
            lambda context: state.export_images(request_model.to_mapping(), context),
            category="export",
            group="background",
        )
        validated = ExportResponse.from_mapping(response).to_mapping()
        return HttpResponse.json_response(validated)
    except Exception:
        state.update_render_activity("failed", None)
        raise
