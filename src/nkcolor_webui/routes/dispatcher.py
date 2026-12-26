"""Central dispatch for the five Web UI route groups."""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import Callable, Mapping, Optional, Tuple

from . import editor, export, project, scanner, status
from .primitives import HttpRequest, HttpResponse, HttpStatusResponse


RouteResult = Optional[object]


GET_HANDLERS: Mapping[str, Callable] = MappingProxyType({
    "/": status.get,
    "/static/{name}": status.get,
    "/api/status": status.get,
    "/api/folders": project.get,
    "/api/ui-state": status.get,
    "/api/debug-log": status.get,
    "/api/debug-log.txt": status.get,
    "/api/trace": status.get,
    "/api/trace.txt": status.get,
    "/api/server-log.txt": status.get,
    "/api/histograms": editor.get,
    "/api/analysis-image.jpg": editor.get,
    "/api/presets": editor.get,
    "/api/precalibration/roll-negative": editor.get,
    "/api/precalibration/roll-analysis": editor.get,
    "/api/precalibration/test-chart/image.jpg": editor.get,
    "/api/scan-presets": scanner.get,
    "/api/scanner/job": scanner.get,
    "/api/scanner/status": scanner.get,
    "/api/scanner/strip-thumbnail.jpg": scanner.get,
    "/api/scanner/name-suggestion": scanner.get,
    "/api/library/thumb.jpg": project.get,
    "/api/library/edited-thumb.jpg": project.get,
    "/api/library/negative.tiff": project.get,
    "/api/library/dust-mask.jpg": project.get,
})

POST_HANDLERS: Mapping[str, Callable] = MappingProxyType({
    "/api/render": editor.post,
    "/api/scanner/scan-folder": scanner.post,
    "/api/scanner/frames/orientation": scanner.post,
    "/api/scanner/banding/diagnostics": scanner.post,
    "/api/precalibration/roll-analysis/collect": editor.post,
    "/api/precalibration/roll-analysis/neutralize": editor.post,
    "/api/precalibration/roll-film": editor.post,
    "/api/precalibration/roll-negative/remeasure": editor.post,
    "/api/precalibration/roll-negative/clear": editor.post,
    "/api/precalibration/roll-analysis/light": editor.post,
    "/api/edit/banding": editor.post,
    "/api/precalibration/test-chart": editor.post,
    "/api/raw-negative.jpg": editor.post,
    "/api/crop-source.jpg": editor.post,
    "/api/edit-base.jpg": editor.post,
    "/api/library/precal-source.bin": editor.post,
    "/api/library/precal-context.bin": editor.post,
    "/api/library/precal-assets.bin": editor.post,
    "/api/library/cml4-assets.bin": editor.post,
    "/api/library/precal-reference.bin": editor.post,
    "/api/library/precal-model.bin": editor.post,
    "/api/library/precal-light.bin": editor.post,
    "/api/geometry": editor.post,
    "/api/pixel-probe": editor.post,
    "/api/precalibration/point": editor.post,
    "/api/precalibration/grey-picks": editor.post,
    "/api/precalibration/grey-picks/clear": editor.post,
    "/api/builder": editor.post,
    "/api/level": editor.post,
    "/api/presets": editor.post,
    "/api/presets/delete": editor.post,
    "/api/scan-presets": scanner.post,
    "/api/ui-state": status.post,
    "/api/debug-log": status.post,
    "/api/debug-log/clear": status.post,
    "/api/trace": status.post,
    "/api/trace/switch": status.post,
    "/api/server/restart": status.post,
    "/api/folders/create": project.post,
    "/api/scanner/capabilities": scanner.post,
    "/api/scanner/name-suggestion": scanner.post,
    "/api/scanner/discover": scanner.post,
    "/api/scanner/focus": scanner.post,
    "/api/scanner/preview": scanner.post,
    "/api/scanner/scan": scanner.post,
    "/api/project/open": project.post,
    "/api/library/select": project.post,
    "/api/library/thumbnail-edit": project.post,
    "/api/library/delete": project.post,
    "/api/library/dust-tiles/plan": project.post,
    "/api/library/dust-tiles/tile": project.post,
    "/api/library/dust-feedback": project.post,
    "/api/export": export.post,
    "/api/export/cancel": export.post,
    "/api/scanner/cancel": scanner.post,
    "/api/scanner/eject": scanner.post,
    "/api/scanner/calibrate": scanner.post,
})


#: Routes that exist only while the experimental pre-calibration preference is
#: on. Off, they answer as unknown routes (user direction, 2026-11-09: "there
#: should be no disabled text because it doesn't exist").
PRECALIBRATION_PATHS = frozenset({
    "/api/histograms",
    "/api/presets",
    "/api/presets/delete",
    "/api/precalibration/roll-negative",
    "/api/precalibration/roll-analysis",
    "/api/precalibration/roll-analysis/collect",
    "/api/precalibration/roll-analysis/neutralize",
    "/api/precalibration/roll-analysis/light",
    "/api/precalibration/roll-film",
    "/api/precalibration/roll-negative/remeasure",
    "/api/precalibration/roll-negative/clear",
    "/api/precalibration/test-chart",
    "/api/precalibration/test-chart/image.jpg",
})


def route_keys() -> Tuple[Tuple[str, str], ...]:
    return tuple(
        [("GET", path) for path in GET_HANDLERS]
        + [("POST", path) for path in POST_HANDLERS]
    )


class RouteDispatcher:
    """Connect parsed requests to route modules without HTTP server objects."""

    def __init__(
        self,
        state,
        *,
        static_root: Path,
        token: str,
        geometry_handler: Callable,
        timing_header: Callable,
    ):
        self._state = state
        self._static_root = Path(static_root)
        self._token = str(token)
        self._geometry_handler = geometry_handler
        self._timing_header = timing_header

    def _precalibration_enabled(self) -> bool:
        enabled = getattr(self._state, "precalibration_enabled", None)
        return True if enabled is None else bool(enabled())

    @staticmethod
    def _route_path(request: HttpRequest) -> str:
        if request.method == "GET" and request.path.startswith("/static/"):
            return "/static/{name}"
        return request.path

    def dispatch(self, request: HttpRequest) -> RouteResult:
        if request.path in PRECALIBRATION_PATHS and not self._precalibration_enabled():
            return None
        if request.method == "GET":
            handler = GET_HANDLERS.get(self._route_path(request))
            if handler is None:
                return None
            if handler is status.get:
                return handler(
                    request,
                    self._state,
                    static_root=self._static_root,
                    token=self._token,
                )
            return handler(request, self._state)
        if request.method == "POST":
            handler = POST_HANDLERS.get(request.path)
            if handler is None:
                return None
            if handler is editor.post:
                return handler(
                    request,
                    self._state,
                    geometry_handler=self._geometry_handler,
                    timing_header=self._timing_header,
                )
            return handler(request, self._state)
        return None


__all__ = (
    "PRECALIBRATION_PATHS",
    "GET_HANDLERS",
    "POST_HANDLERS",
    "RouteDispatcher",
    "route_keys",
)
