from __future__ import annotations

import json

import pytest

from nkcolor_webui.routes import HttpRequest
from nkcolor_webui.routes import export as export_routes
from nkcolor_webui.work_queue import WorkPriority


def _request():
    return HttpRequest.from_target(
        "POST",
        "/api/export",
        {
            "folder": "/roll/exports",
            "format": "png",
            "bit_depth": 16,
            "items": [{"id": "frame-a", "edit": {}}],
        },
    )


def _result():
    return {
        "folder": "/roll/exports",
        "files": [
            {
                "id": "frame-a",
                "path": "/roll/exports/frame-a.png",
                "width": 1200,
                "height": 800,
                "bit_depth": 16,
                "format": "png",
            }
        ],
    }


class FakeWorkQueue:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def run(self, name, priority, function, **options):
        context = object()
        self.calls.append((name, priority, options, context))
        if self.error is not None:
            raise self.error
        return function(context)


class FakeExportState:
    def __init__(self, result=None, error=None):
        self.work_queue = FakeWorkQueue(result=result, error=error)
        self.export_calls = []
        self.activity = []

    def export_images(self, payload, context):
        self.export_calls.append((payload, context))
        return self.work_queue.result

    def update_render_activity(self, phase, progress):
        self.activity.append((phase, progress))


def test_export_post_preserves_request_work_queue_and_json_contract():
    state = FakeExportState(result=_result())

    response = export_routes.post(_request(), state)

    assert response.status == 200
    assert response.content_type == "application/json"
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["Content-Length"] == str(len(response.body))
    assert response.headers["Cache-Control"] == "no-store"
    assert json.loads(response.body) == {
        **_result(),
        "uploads": [],
        "album": None,
    }
    assert state.work_queue.calls[0][:3] == (
        "Export full-resolution images",
        WorkPriority.INTERACTIVE,
        {"category": "export", "group": "background"},
    )
    payload, context = state.export_calls[0]
    assert context is state.work_queue.calls[0][3]
    assert payload["folder"] == "/roll/exports"
    assert payload["format"] == "png"
    assert payload["bit_depth"] == 16
    assert payload["items"][0]["id"] == "frame-a"
    assert payload["upload"]["destination"] == "none"
    assert state.activity == []


def test_export_post_validates_request_before_scheduling_work():
    state = FakeExportState(result=_result())

    with pytest.raises(ValueError, match="select at least one image"):
        export_routes.post(
            HttpRequest.from_target("POST", "/api/export", {"items": []}), state
        )

    assert state.work_queue.calls == []
    assert state.export_calls == []
    assert state.activity == []


def test_export_post_validates_response_and_marks_failed_activity():
    state = FakeExportState(result={"folder": "/roll/exports", "files": {}})

    with pytest.raises(TypeError, match="files must be a list"):
        export_routes.post(_request(), state)

    assert state.activity == [("failed", None)]


def test_export_post_marks_failed_activity_and_reraises_work_failure():
    failure = RuntimeError("export stopped")
    state = FakeExportState(error=failure)

    with pytest.raises(RuntimeError, match="export stopped") as raised:
        export_routes.post(_request(), state)

    assert raised.value is failure
    assert state.activity == [("failed", None)]


def test_export_post_returns_none_for_an_unmatched_path():
    state = FakeExportState(result=_result())

    assert export_routes.post(
        HttpRequest.from_target("POST", "/api/project/open", {}), state
    ) is None
    assert state.work_queue.calls == []
    assert state.export_calls == []
    assert state.activity == []


def test_export_cancel_route_calls_state_cancel_export():
    class CancelState(FakeExportState):
        def __init__(self):
            super().__init__(result=_result())
            self.cancel_calls = 0

        def cancel_export(self):
            self.cancel_calls += 1
            return {"state": "cancelling"}

    state = CancelState()
    response = export_routes.post(
        HttpRequest.from_target("POST", "/api/export/cancel", {}), state
    )

    assert response.status == 200
    assert json.loads(response.body) == {"state": "cancelling"}
    assert state.cancel_calls == 1


def test_export_post_returns_conflict_when_export_is_cancelled():
    from nkcolor_webui.services.export_service import ExportCancelledError

    class CancelledState(FakeExportState):
        def export_images(self, payload, context):
            self.export_calls.append((payload, context))
            raise ExportCancelledError("Export cancelled.")

    state = CancelledState()
    response = export_routes.post(_request(), state)

    assert response.status == 409
    assert json.loads(response.body) == {
        "error": "Export cancelled.",
        "cancelled": True,
    }
    assert state.activity == [("cancelled", None)]
