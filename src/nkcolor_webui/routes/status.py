"""Document, status, shared-state, and debug-log HTTP routes."""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

from nkcolor_webui import log_tail, perf_trace
from nkcolor_webui.services.export_service import export_format_availability
from nkcolor_webui.models import (
    DebugEventRequest,
    DebugLogResponse,
    EmptyJsonRequest,
    EmptyRequest,
    LogTailQuery,
    OkResponse,
    RootQuery,
    ServerRestartRequest,
    SharedStateEnvelope,
    SharedStateUpdateEnvelope,
    StaticAssetQuery,
    StatusResponse,
    TraceEventsRequest,
    TraceStatusResponse,
    TraceSwitchRequest,
)

from .primitives import HttpRequest, HttpResponse, HttpStatusResponse, NOT_FOUND


RouteResponse = Optional[Union[HttpResponse, HttpStatusResponse]]

_STATIC_TYPES = {
    "app.js": "text/javascript; charset=utf-8",
    "api-client.js": "text/javascript; charset=utf-8",
    "api-models.js": "text/javascript; charset=utf-8",
    "browser-resources.js": "text/javascript; charset=utf-8",
    "browser-state.js": "text/javascript; charset=utf-8",
    "curve-editor.js": "text/javascript; charset=utf-8",
    "density-curves.js": "text/javascript; charset=utf-8",
    "hue-curve.js": "text/javascript; charset=utf-8",
    "frame-card.js": "text/javascript; charset=utf-8",
    "glyphs.js": "text/javascript; charset=utf-8",
    "features/preferences.js": "text/javascript; charset=utf-8",
    "features/export.js": "text/javascript; charset=utf-8",
    "features/edit.js": "text/javascript; charset=utf-8",
    "features/edit-preview.js": "text/javascript; charset=utf-8",
    "features/edit-render.js": "text/javascript; charset=utf-8",
    "features/edit-color.js": "text/javascript; charset=utf-8",
    "features/saved-edit-state.js": "text/javascript; charset=utf-8",
    "features/session-document.js": "text/javascript; charset=utf-8",
    "features/workspace-state.js": "text/javascript; charset=utf-8",
    "features/frame-list-coordinator.js": "text/javascript; charset=utf-8",
    "features/application-startup.js": "text/javascript; charset=utf-8",
    "features/scan-workspace.js": "text/javascript; charset=utf-8",
    "features/edit-workspace.js": "text/javascript; charset=utf-8",
    "features/edit-pixels.js": "text/javascript; charset=utf-8",
    "features/edit-viewport.js": "text/javascript; charset=utf-8",
    "features/edit-geometry.js": "text/javascript; charset=utf-8",
    "features/edit-heal.js": "text/javascript; charset=utf-8",
    "features/dust-tile-engine.js": "text/javascript; charset=utf-8",
    "features/dust-mode.js": "text/javascript; charset=utf-8",
    "features/frame-library.js": "text/javascript; charset=utf-8",
    "features/precalibration-client.js": "text/javascript; charset=utf-8",
    "features/banding.js": "text/javascript; charset=utf-8",
    "features/edit-hsl.js": "text/javascript; charset=utf-8",
    "features/edit-quick-tones.js": "text/javascript; charset=utf-8",
    "features/edit-lens-correction.js": "text/javascript; charset=utf-8",
    "features/roll-analysis.js": "text/javascript; charset=utf-8",
    "features/test-chart-identifier.js": "text/javascript; charset=utf-8",
    "features/precalibration.js": "text/javascript; charset=utf-8",
    "features/roll-negative.js": "text/javascript; charset=utf-8",
    "features/project.js": "text/javascript; charset=utf-8",
    "features/scan.js": "text/javascript; charset=utf-8",
    "features/scan-frames.js": "text/javascript; charset=utf-8",
    "features/session.js": "text/javascript; charset=utf-8",
    "features/shell.js": "text/javascript; charset=utf-8",
    "image-thumbnail.js": "text/javascript; charset=utf-8",
    "histogram-view.js": "text/javascript; charset=utf-8",
    "latest-request.js": "text/javascript; charset=utf-8",
    "precal-worker.js": "text/javascript; charset=utf-8",
    "perf-trace.js": "text/javascript; charset=utf-8",
    "nkcolor-native.wasm": "application/wasm",
    "native-math.js": "text/javascript; charset=utf-8",
    "gpu-math.js": "text/javascript; charset=utf-8",
    "range-control.js": "text/javascript; charset=utf-8",
    "rectangle-tool.js": "text/javascript; charset=utf-8",
    "scrub-number.js": "text/javascript; charset=utf-8",
    "styles/index.css": "text/css; charset=utf-8",
    "styles/variables.css": "text/css; charset=utf-8",
    "styles/layout.css": "text/css; charset=utf-8",
    "styles/components.css": "text/css; charset=utf-8",
    "styles/feature-scan.css": "text/css; charset=utf-8",
    "styles/feature-precalibration.css": "text/css; charset=utf-8",
    "styles/feature-edit.css": "text/css; charset=utf-8",
    "styles/responsive.css": "text/css; charset=utf-8",
    "styles/layout-overrides.css": "text/css; charset=utf-8",
    "styles/components-overrides.css": "text/css; charset=utf-8",
    "styles/feature-scan-overrides.css": "text/css; charset=utf-8",
    "styles/feature-precalibration-overrides.css": "text/css; charset=utf-8",
    "styles/feature-edit-overrides.css": "text/css; charset=utf-8",
    "styles/feature-export.css": "text/css; charset=utf-8",
    "styles/feature-preferences.css": "text/css; charset=utf-8",
    "styles/responsive-overrides.css": "text/css; charset=utf-8",
    "image-viewport.js": "text/javascript; charset=utf-8",
    "crop-geometry.js": "text/javascript; charset=utf-8",
    "nikon-evidence.js": "text/javascript; charset=utf-8",
    "frame-status.js": "text/javascript; charset=utf-8",
    "features/hotkeys.js": "text/javascript; charset=utf-8",
}


def _json(model, status: int = 200) -> HttpResponse:
    return HttpResponse.json_response(model.to_mapping(), status=status)


def _log_tail(path: Optional[Path], query: LogTailQuery) -> RouteResponse:
    """Send the end of one log file as text, with the offset for the next read."""
    if path is None:
        return NOT_FOUND
    try:
        tail = log_tail.read_tail(Path(path), query.lines, query.since)
    except FileNotFoundError:
        return NOT_FOUND
    return HttpResponse.bytes(
        tail.body,
        "text/plain; charset=utf-8",
        headers={
            "X-Nkcolor-Log-File": Path(path).name,
            "X-Nkcolor-Log-Offset": str(tail.offset),
            "X-Nkcolor-Log-Size": str(tail.size),
            "X-Nkcolor-Log-Reset": "1" if tail.reset else "0",
        },
    )


def _status_response(state) -> StatusResponse:
    lock = getattr(state, "capture_lock", None)
    if lock is not None:
        with lock:
            active_capture_id, active_serial = state.active_selection
            active_item = (
                state.captures.get(active_capture_id)
                if active_capture_id is not None
                else None
            )
            editor = state.editor
            active_autocrop = state.autocrop
    else:
        active_capture_id, active_serial = state.active_selection
        active_item = (
            state.captures.get(active_capture_id)
            if active_capture_id is not None
            else None
        )
        editor = state.editor
        active_autocrop = state.autocrop
    capture = None if active_item is None else str(active_item["path"])
    autocrop = (
        None
        if active_autocrop is None
        else {
            "bounds": active_autocrop.bounds,
            "confidence": active_autocrop.confidence,
            "angle": active_autocrop.angle,
        }
    )
    from nkcolor.nikon.optical_heal import (
        DEFAULT_OPTICAL_DUST_MODEL,
        OPTICAL_DUST_ML_LABEL,
        OPTICAL_DUST_ML_VERSION,
    )

    nkscan_version = state.scan_service.version()
    response = {
        "capture": capture,
        "active_capture_id": active_capture_id,
        "active_serial": active_serial,
        "library": state.library_items(),
        "editor": editor is not None,
        "cms_supported": bool(editor and editor.cms_supported),
        # Whether the LS-5000 black setting changes this image (LS-8000 only)
        "ls5000_black_available": bool(getattr(editor, "ls5000_black_applies", False)),
        "nikon_available": bool(
            active_item and active_item.get("nikon_available")
        ),
        "autocrop": autocrop,
        "nkscan_version": nkscan_version,
        "dust_drivers": {
            "off": {"available": True},
            "nkscan": {"available": nkscan_version is not None},
        },
        "optical_dust_default_model": DEFAULT_OPTICAL_DUST_MODEL,
        "optical_dust_ml_version": OPTICAL_DUST_ML_VERSION,
        "optical_dust_ml_label": OPTICAL_DUST_ML_LABEL,
        "direct_scanner": state.scan_service.direct_available,
        "devices": (
            state.scan_service.cached_devices()
            if hasattr(state.scan_service, "cached_devices")
            else state.scan_service.devices()
        ),
        "job": state.job.status(),
        "render": state.editor_service.render_activity_snapshot(),
        "work": state.work_queue.snapshot(),
        "project_path": None if state.project is None else str(state.project.root),
        "project_generation": int(state.project_generation),
        "export_formats": export_format_availability(),
        # The native library state and the implementation of each step
        # (user direction, 2026-11-11: no silent Python fallback)
        "native": native_state(),
    }
    return StatusResponse.from_mapping(response)


def native_state() -> dict:
    """The server's native library state and the browser WebAssembly build."""
    from nkcolor.native_core import native_status

    from nkcolor_webui.prepared_image import browser_native_sha256

    return {**native_status(), "browser_webassembly_sha256": browser_native_sha256()}


def get(
    request: HttpRequest,
    state,
    *,
    static_root: Path,
    token: str,
) -> RouteResponse:
    """Handle one route from the GET status group."""
    if request.method != "GET":
        return None

    if request.path == "/":
        root = RootQuery.from_mapping(request.query)
        headers = {}
        if root.token == token:
            headers["Set-Cookie"] = (
                "nkcolor_token=" + token + "; SameSite=Strict; Path=/"
            )
        return HttpResponse.bytes(
            (Path(static_root) / "index.html").read_bytes(),
            "text/html; charset=utf-8",
            headers=headers,
        )

    if request.path.startswith("/static/"):
        asset = StaticAssetQuery.from_mapping(
            {
                **request.query,
                "name": request.path.split("/", 2)[-1],
            }
        )
        path = Path(static_root) / asset.name
        if not path.is_file():
            return NOT_FOUND
        return HttpResponse.bytes(path.read_bytes(), _STATIC_TYPES[asset.name])

    if request.path == "/api/status":
        EmptyRequest.from_mapping(request.query)
        return _json(_status_response(state))

    if request.path == "/api/ui-state":
        query = EmptyRequest.from_mapping(request.query).extra_fields
        try:
            known_revision = int(query["revision"]) if "revision" in query else None
        except (TypeError, ValueError):
            known_revision = None
        known_server_id = query.get("server_id", "")
        return _json(state.shared_ui_envelope(
            known_server_id if isinstance(known_server_id, str) else "", known_revision
        ))

    if request.path == "/api/debug-log":
        EmptyRequest.from_mapping(request.query)
        response = DebugLogResponse.from_mapping(state.debug_log())
        return _json(response)

    if request.path == "/api/trace":
        EmptyRequest.from_mapping(request.query)
        server_log = getattr(state, "crash_log_path", None)
        folder = None if server_log is None else Path(server_log).parent
        return _json(TraceStatusResponse.from_mapping(
            {**perf_trace.status(), "full_next_start": perf_trace.full_next_start(folder)}
        ))

    if request.path == "/api/trace.txt":
        # The current trace, or the last one of this server run when it is off
        return _log_tail(perf_trace.last_trace_path(), LogTailQuery.from_mapping(request.query))

    if request.path == "/api/server-log.txt":
        return _log_tail(getattr(state, "crash_log_path", None), LogTailQuery.from_mapping(request.query))

    if request.path == "/api/debug-log.txt":
        EmptyRequest.from_mapping(request.query)
        response = DebugLogResponse.from_mapping(state.debug_log())
        body = ("\n".join(response.lines) + "\n").encode()
        return HttpResponse.bytes(body, "text/plain; charset=utf-8")

    return None


def post(request: HttpRequest, state) -> RouteResponse:
    """Handle one route from the POST status group."""
    if request.method != "POST":
        return None

    if request.path == "/api/ui-state":
        update = SharedStateUpdateEnvelope.from_mapping(request.json)
        # Real State accepts the validated envelope directly and returns an
        # already-validated response dict; test doubles expect a plain mapping.
        if hasattr(state, "_shared_ui_envelope_for"):
            result = state.update_shared_ui_state(update)
            return HttpResponse.json_response(result)
        response = SharedStateEnvelope.from_mapping(
            state.update_shared_ui_state(update.to_mapping())
        )
        return _json(response)

    if request.path == "/api/debug-log":
        event = DebugEventRequest.from_mapping(request.json)
        state.add_debug_event(
            event.event,
            event.details,
            client_id=event.client_id,
        )
        return _json(OkResponse.from_mapping({"ok": True}))

    if request.path == "/api/trace":
        written = perf_trace.client_events(TraceEventsRequest.from_mapping(request.json).events)
        return _json(OkResponse.from_mapping({"ok": True, "written": written}))

    if request.path == "/api/trace/switch":
        switch = TraceSwitchRequest.from_mapping(request.json)
        server_log = getattr(state, "crash_log_path", None)
        result = perf_trace.switch(
            switch.on,
            level=switch.level,
            minutes=perf_trace.DEFAULT_MINUTES if switch.minutes is None else switch.minutes,
            log_folder=None if server_log is None else Path(server_log).parent,
        )
        return _json(TraceStatusResponse.from_mapping(result))

    if request.path == "/api/debug-log/clear":
        EmptyJsonRequest.from_mapping(request.json)
        response = DebugLogResponse.from_mapping(state.clear_debug_log())
        return _json(response)

    if request.path == "/api/server/restart":
        restart = ServerRestartRequest.from_mapping(request.json)
        handler = getattr(state, "request_server_restart", None)
        if handler is None:
            return HttpResponse.json_response(
                {"error": "Server restart is not supported in this configuration."},
                status=501,
            )
        result = handler(force=restart.force)
        if not result.get("ok"):
            return HttpResponse.json_response(
                {"error": str(result.get("error") or "The server cannot restart right now.")},
                status=int(result.get("status", 409)),
            )
        return _json(OkResponse.from_mapping(result))

    return None
