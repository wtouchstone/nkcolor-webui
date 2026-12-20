"""Project and library HTTP routes."""

from __future__ import annotations

import logging
from pathlib import Path
import time
from typing import Mapping, Optional, Union

from nkcolor_webui.models import (
    CaptureIdRequest,
    ThumbnailEditResponse,
    EditedThumbnailQuery,
    FolderBrowseQuery,
    FolderBrowseResponse,
    FolderCreateRequest,
    FolderOpenRequest,
    LibraryDeleteResponse,
    LibrarySelectionResponse,
    LibraryThumbnailQuery,
    NegativeDownloadQuery,
    ProjectOpenResponse,
)
from nkcolor_webui.work_queue import WorkPriority
from nkcolor_webui.status_logging import log_status

from .primitives import HttpRequest, HttpResponse, HttpStatusResponse


RouteResponse = Optional[Union[HttpResponse, HttpStatusResponse]]
IMMUTABLE_CACHE = "private, max-age=31536000, immutable"
LOGGER = logging.getLogger("nkcolor.webui")


def get(request: HttpRequest, state) -> RouteResponse:
    """Handle one project GET route."""
    if request.method != "GET":
        return None
    if request.path == "/api/folders":
        requested = FolderBrowseQuery.from_mapping(request.query).path
        response = FolderBrowseResponse.from_mapping(
            state.browse_folders(requested)
        ).to_mapping()
        return HttpResponse.json_response(response)

    if request.path == "/api/library/thumb.jpg":
        capture_id = LibraryThumbnailQuery.from_mapping(request.query).id
        return HttpResponse.bytes(
            state.capture_thumbnail(capture_id),
            "image/jpeg",
            headers={"Cache-Control": IMMUTABLE_CACHE},
        )

    if request.path == "/api/library/edited-thumb.jpg":
        thumbnail_query = EditedThumbnailQuery.from_mapping(request.query)
        capture_id = thumbnail_query.id
        version = thumbnail_query.version
        # A page can still ask for a capture that went away, such as a scanner
        # preview cleared at eject. Answer at once: it is not work that failed
        # (user report, 2026-12-04: failed "Update thumbnail" items).
        if not state.capture_known(capture_id):
            raise ValueError("unknown scan")
        thumbnail = state.work_queue.run(
            f"Update thumbnail {state.capture_label(capture_id)}",
            WorkPriority.THUMBNAIL,
            lambda _context: state.capture_edited_thumbnail(
                capture_id, allow_unprepared=True,
                nikon_balance=thumbnail_query.nikon_balance,
            ),
            category="thumbnail",
            key=f"edited-thumbnail:{capture_id}:{version}:{thumbnail_query.nikon_balance}",
            group="background",
        )
        return HttpResponse.bytes(
            thumbnail,
            "image/jpeg",
            headers={"Cache-Control": IMMUTABLE_CACHE},
        )

    if request.path == "/api/library/negative.tiff":
        query = NegativeDownloadQuery.from_mapping(request.query)
        if not state.capture_known(query.id):
            raise ValueError("unknown scan")
        body, filename = state.work_queue.run(
            f"Download negative {state.capture_label(query.id)}",
            WorkPriority.THUMBNAIL,
            lambda _context: state.capture_negative(query.id, query.max_side),
            category="thumbnail",
            key=f"negative-download:{query.id}:{query.max_side}",
            group="background",
        )
        return HttpResponse.bytes(
            body,
            "image/tiff",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    if request.path == "/api/library/dust-mask.jpg":
        query = LibraryThumbnailQuery.from_mapping(request.query)
        capture_id = query.id
        if not state.capture_known(capture_id):
            raise ValueError("unknown scan")
        started = time.perf_counter()
        body = state.work_queue.run(
            f"Dust mask {state.capture_label(capture_id)}",
            WorkPriority.THUMBNAIL,
            lambda _context: state.capture_dust_mask(capture_id),
            category="thumbnail",
            key=f"dust-mask:{capture_id}:{query.version}",
            group="background",
        )
        return HttpResponse.bytes(
            body,
            "image/png",
            headers={"Cache-Control": "no-store"},
        )

    return None


def post(request: HttpRequest, state) -> RouteResponse:
    """Handle one project POST route."""
    if request.method != "POST":
        return None
    if request.path == "/api/folders/create":
        request_model = FolderCreateRequest.from_mapping(request.json)
        response = FolderBrowseResponse.from_mapping(
            state.create_folder(request_model.parent, request_model.name)
        ).to_mapping()
        return HttpResponse.json_response(response, status=201)

    if request.path == "/api/project/open":
        request_model = FolderOpenRequest.from_mapping(request.json)
        started = time.perf_counter()
        log_status(
            LOGGER, "NKCOLOR_PROJECT_OPEN", "request",
            folder=Path(request_model.path).name,
        )
        state.clear_scanner_ephemera()
        selected_path = Path(request_model.path)
        state.work_queue.run(
            f"Open folder {selected_path.name}",
            WorkPriority.IMMEDIATE,
            lambda _context: state.open_project(
                selected_path,
                select_first=False,
                as_scan_folder=True,
                background=True,
            ),
            category="project",
        )
        response = ProjectOpenResponse.from_mapping(
            {
                "project_path": str(state.project.root),
                "project_generation": int(state.project_generation),
                "active_capture_id": state.active_capture_id,
                "library": state.library_items(),
            }
        ).to_mapping()
        log_status(
            LOGGER, "NKCOLOR_PROJECT_OPEN", "published",
            folder=selected_path.name,
            images=len(response["library"]),
            elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )
        return HttpResponse.json_response(response)

    if request.path == "/api/library/thumbnail-edit":
        # The edit only: the browser renders the frame list thumbnail.
        capture_id = CaptureIdRequest.from_mapping(request.json).id
        response = ThumbnailEditResponse(state.edited_thumbnail_edit(capture_id))
        return HttpResponse.json_response(response.to_mapping())

    if request.path == "/api/library/select":
        capture_id = CaptureIdRequest.from_mapping(request.json).id
        operation_id = str(request.json.get("operation_id", ""))[:80]
        follow = bool(request.json.get("follow", False))
        started = time.perf_counter()
        log_status(
            LOGGER, "NKCOLOR_IMAGE_OPEN", "select-request",
            operation_id=operation_id, capture_id=capture_id,
        )
        def _run_open(_context):
            if follow:
                try:
                    return state.open_capture(capture_id, operation_id, follow=True)
                except TypeError:
                    pass
            return (
                state.open_capture(capture_id, operation_id)
                if operation_id
                else state.open_capture(capture_id)
            )
        try:
            state.work_queue.run(
                "Open selected image",
                WorkPriority.IMMEDIATE,
                _run_open,
                category="image",
                key=f"open-capture:{capture_id}",
            )
        except Exception as error:
            log_status(
                LOGGER, "NKCOLOR_IMAGE_OPEN", "select-failed", level=logging.ERROR,
                operation_id=operation_id, capture_id=capture_id,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
                error=str(error),
            )
            raise
        # Read the requested capture's own item and editor rather than global
        # active_selection so concurrent tabs cannot swap each other's open
        # frame (multi-session bug, 2026-12-10).
        resolver = getattr(state, "resolve_capture_context", None)
        resolved_context = None
        if callable(resolver):
            try:
                _resolved_id, resolved_context = resolver(capture_id)
            except Exception:
                resolved_context = None
        lock = getattr(state, "capture_lock", None)
        if lock is not None:
            with lock:
                _active_id, active_serial = state.active_selection
                selected_item = state.captures.get(capture_id)
                editor = (
                    resolved_context.get("editor")
                    if isinstance(resolved_context, dict) and resolved_context.get("editor") is not None
                    else state.editor
                )
        else:
            _active_id, active_serial = state.active_selection
            selected_item = state.captures.get(capture_id)
            editor = (
                resolved_context.get("editor")
                if isinstance(resolved_context, dict) and resolved_context.get("editor") is not None
                else state.editor
            )
        response = LibrarySelectionResponse.from_mapping(
            {
                "active_capture_id": capture_id,
                "active_serial": active_serial,
                "cms_supported": bool(editor and editor.cms_supported),
                # Whether the LS-5000 black setting changes this image (LS-8000 only)
                "ls5000_black_available": bool(
                    getattr(editor, "ls5000_black_applies", False)
                ),
                "nikon_available": bool(
                    selected_item and selected_item.get("nikon_available")
                ),
                "library": state.library_items(),
            }
        ).to_mapping()
        log_status(
            LOGGER, "NKCOLOR_IMAGE_OPEN", "select-response",
            operation_id=operation_id, capture_id=capture_id,
            elapsed_ms=round((time.perf_counter() - started) * 1000.0, 1),
        )
        return HttpResponse.json_response(response)

    if request.path == "/api/library/delete":
        capture_id = CaptureIdRequest.from_mapping(request.json).id
        response = LibraryDeleteResponse.from_mapping(
            state.delete_capture(capture_id)
        ).to_mapping()
        return HttpResponse.json_response(response)

    if request.path == "/api/library/dust-tiles/plan":
        body = dict(request.json) if request.json is not None else {}
        capture_id = str(body.get("id", "")).strip()
        if not capture_id or not state.capture_known(capture_id):
            raise ValueError("unknown scan")
        geometry = dict(body["geometry"]) if isinstance(body.get("geometry"), Mapping) else None
        target_size = int(body.get("target_size", 1000) or 1000)
        plan = state.capture_dust_tile_plan(capture_id, geometry=geometry, target_size=target_size)
        return HttpResponse.json_response(plan)

    if request.path == "/api/library/dust-tiles/tile":
        body = dict(request.json) if request.json is not None else {}
        capture_id = str(body.get("id", "")).strip()
        if not capture_id or not state.capture_known(capture_id):
            raise ValueError("unknown scan")
        tile_index = int(body.get("index", 0))
        geometry = dict(body["geometry"]) if isinstance(body.get("geometry"), Mapping) else None
        edit = dict(body["edit"]) if isinstance(body.get("edit"), Mapping) else None
        target_size = int(body.get("target_size", 1000) or 1000)
        packet = state.capture_dust_tile(
            capture_id,
            tile_index,
            geometry=geometry,
            edit=edit,
            target_size=target_size,
        )
        return HttpResponse.bytes(
            packet,
            "application/octet-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Nkcolor-Dust-Tile": "1",
            },
        )

    if request.path == "/api/library/dust-feedback":
        body = dict(request.json) if request.json is not None else {}
        capture_id = str(body.get("id", "")).strip()
        events = body.get("events")
        if not capture_id or not state.capture_known(capture_id):
            raise ValueError("unknown scan")
        if not isinstance(events, list):
            raise ValueError("events must be a list")
        recorded = state.record_dust_feedback(capture_id, events)
        return HttpResponse.json_response({"ok": True, "recorded": recorded})

    return None
