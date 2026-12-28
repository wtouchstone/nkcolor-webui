from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nkcolor_webui.routes import HttpRequest
from nkcolor_webui.routes import project as project_routes
from nkcolor_webui.work_queue import WorkPriority


IMMUTABLE = "private, max-age=31536000, immutable"


def _item(item_id="frame-a", *, active=True, nikon_available=True):
    return {
        "id": item_id,
        "name": f"{item_id}.tiff",
        "active": active,
        "process": "negative",
        "nikon_available": nikon_available,
        "infrared_available": False,
        "warning": None,
        "preview": False,
        "frame": 0,
        "frame_offset": 0,
        "frame_rotation": 0,
        "prepared": True,
        "cache_ready": True,
        "cache_error": None,
        "thumbnail_version": 3,
    }


class FakeWorkQueue:
    def __init__(self):
        self.calls = []

    def run(self, name, priority, function, **options):
        context = object()
        self.calls.append((name, priority, options, context))
        return function(context)


class FakeProjectState:
    def __init__(self):
        self.work_queue = FakeWorkQueue()
        self.project = SimpleNamespace(root=Path("/roll/old"))
        self.project_generation = 4
        self.active_capture_id = "frame-a"
        self.editor = SimpleNamespace(cms_supported=True)
        self.captures = {"frame-a": {"nikon_available": True, "name": "Roll (001).tiff"}}
        self.selection_serial = 9
        self.events = []

    def capture_label(self, capture_id):
        return str(self.captures.get(capture_id, {}).get("name") or capture_id)

    @property
    def active_selection(self):
        return self.active_capture_id, self.selection_serial

    def browse_folders(self, requested):
        self.events.append(("browse", requested))
        return {
            "path": requested or "/roll",
            "parent": "/",
            "folders": [{"name": "one", "path": "/roll/one"}],
            "breadcrumbs": [{"name": "roll", "path": "/roll"}],
            "places": [{"name": "Pictures", "path": "/Pictures"}],
            "writable": True,
        }

    def capture_thumbnail(self, capture_id):
        self.events.append(("thumbnail", capture_id))
        return b"raw-thumbnail"

    def capture_known(self, capture_id):
        return capture_id != "gone"

    def capture_edited_thumbnail(self, capture_id, *, allow_unprepared, nikon_balance=None):
        self.events.append(("edited-thumbnail", capture_id, allow_unprepared))
        self.events.append(("nikon-balance", nikon_balance))
        return b"edited-thumbnail"

    def create_folder(self, parent, name):
        self.events.append(("create", parent, name))
        path = str(Path(parent) / name)
        return {
            "path": path,
            "parent": parent,
            "folders": [],
            "breadcrumbs": [{"name": name, "path": path}],
            "places": [],
            "writable": True,
        }

    def clear_scanner_ephemera(self):
        self.events.append(("clear-scanner",))

    def open_project(self, path, *, select_first, as_scan_folder, background):
        self.events.append(
            ("open-project", path, select_first, as_scan_folder, background)
        )
        self.project = SimpleNamespace(root=path)

    def library_items(self):
        return [_item()]

    def open_capture(self, capture_id, operation_id=None):
        event = ("open-capture", capture_id)
        if operation_id is not None:
            event += (operation_id,)
        self.events.append(event)
        self.active_capture_id = capture_id

    def delete_capture(self, capture_id):
        self.events.append(("delete", capture_id))
        return {
            "deleted": capture_id,
            "recoverable_from": "/Trash/frame-a.tiff",
            "active_capture_id": None,
            "library": [],
        }


def _json(response):
    return json.loads(response.body)


def _assert_json(response, status=200):
    assert response.status == status
    assert response.content_type == "application/json"
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["Content-Length"] == str(len(response.body))
    assert response.headers["Cache-Control"] == "no-store"


def _assert_immutable_jpeg(response, body):
    assert response.status == 200
    assert response.body == body
    assert response.content_type == "image/jpeg"
    assert response.headers["Content-Type"] == "image/jpeg"
    assert response.headers["Content-Length"] == str(len(body))
    assert response.headers["Cache-Control"] == IMMUTABLE


def test_folder_browse_get_preserves_query_and_json_contract():
    state = FakeProjectState()

    response = project_routes.get(
        HttpRequest.from_target("GET", "/api/folders?path=%2Froll%2Fone"), state
    )

    _assert_json(response)
    assert state.events == [("browse", "/roll/one")]
    assert _json(response)["path"] == "/roll/one"


def test_raw_library_thumbnail_get_preserves_immutable_jpeg_contract():
    state = FakeProjectState()

    response = project_routes.get(
        HttpRequest.from_target("GET", "/api/library/thumb.jpg?id=frame-a&v=7"),
        state,
    )

    _assert_immutable_jpeg(response, b"raw-thumbnail")
    assert state.events == [("thumbnail", "frame-a")]


def test_edited_library_thumbnail_get_uses_the_exact_work_queue_call():
    state = FakeProjectState()

    response = project_routes.get(
        HttpRequest.from_target(
            "GET", "/api/library/edited-thumb.jpg?id=frame-a&v=revision-4"
        ),
        state,
    )

    _assert_immutable_jpeg(response, b"edited-thumbnail")
    assert state.events == [("edited-thumbnail", "frame-a", True), ("nikon-balance", None)]
    assert state.work_queue.calls[0][:3] == (
        "Update thumbnail Roll (001).tiff",
        WorkPriority.THUMBNAIL,
        {
            "category": "thumbnail",
            "key": "edited-thumbnail:frame-a:revision-4:None",
            "group": "background",
        },
    )


def test_edited_library_thumbnail_can_hide_nikon_balance_for_viewing():
    # "Preview without Nikon color balance" (2026-11-27): the Pre-calibration
    # card is rendered without Nikon's balance, under its own work key.
    state = FakeProjectState()
    project_routes.get(
        HttpRequest.from_target(
            "GET", "/api/library/edited-thumb.jpg?id=frame-a&v=revision-4&nikon_balance=0"
        ),
        state,
    )
    assert state.events == [("edited-thumbnail", "frame-a", True), ("nikon-balance", False)]
    assert state.work_queue.calls[0][2]["key"] == "edited-thumbnail:frame-a:revision-4:False"


def test_negative_download_get_sends_an_attached_tiff_from_the_work_queue():
    state = FakeProjectState()
    state.capture_negative = lambda capture_id, max_side: (
        state.events.append(("negative", capture_id, max_side))
        or (b"II*\x00tiff", "frame (1 in 4).tiff")
    )

    response = project_routes.get(
        HttpRequest.from_target(
            "GET", "/api/library/negative.tiff?id=frame-a&max_side=1500"
        ),
        state,
    )

    assert response.body == b"II*\x00tiff"
    assert response.headers["Content-Type"] == "image/tiff"
    assert response.headers["Content-Disposition"] == (
        'attachment; filename="frame (1 in 4).tiff"'
    )
    assert state.events == [("negative", "frame-a", 1500)]
    assert state.work_queue.calls[0][:3] == (
        "Download negative Roll (001).tiff",
        WorkPriority.THUMBNAIL,
        {
            "category": "thumbnail",
            "key": "negative-download:frame-a:1500",
            "group": "background",
        },
    )

def test_create_folder_post_preserves_201_and_named_response():
    state = FakeProjectState()

    response = project_routes.post(
        HttpRequest.from_target(
            "POST",
            "/api/folders/create",
            {"parent": "/roll", "name": "new"},
        ),
        state,
    )

    _assert_json(response, 201)
    assert state.events == [("create", "/roll", "new")]
    assert _json(response)["path"] == str(Path("/roll/new"))


def test_open_project_post_preserves_order_work_queue_and_response():
    state = FakeProjectState()

    response = project_routes.post(
        HttpRequest.from_target("POST", "/api/project/open", {"path": "/roll/new"}),
        state,
    )

    _assert_json(response)
    assert state.events == [
        ("clear-scanner",),
        ("open-project", Path("/roll/new"), False, True, True),
    ]
    assert state.work_queue.calls[0][:3] == (
        "Open folder new",
        WorkPriority.IMMEDIATE,
        {"category": "project"},
    )
    assert _json(response) == {
        "project_path": str(Path("/roll/new")),
        "project_generation": 4,
        "active_capture_id": "frame-a",
        "library": [_item()],
    }


def test_select_library_item_post_preserves_work_queue_and_flags():
    state = FakeProjectState()

    response = project_routes.post(
        HttpRequest.from_target("POST", "/api/library/select", {"id": "frame-a"}),
        state,
    )

    _assert_json(response)
    assert state.events == [("open-capture", "frame-a")]
    assert state.work_queue.calls[0][:3] == (
        "Open selected image",
        WorkPriority.IMMEDIATE,
        {"category": "image", "key": "open-capture:frame-a"},
    )
    body = _json(response)
    assert body["active_capture_id"] == "frame-a"
    # The selection count lets the browser reject older answers that name
    # another image (user report, 2026-10-30).
    assert body["active_serial"] == 9
    assert body["cms_supported"] is True
    assert body["nikon_available"] is True
    assert body["library"] == [_item()]


def test_select_library_item_carries_the_browser_operation_id_to_open_capture(caplog):
    state = FakeProjectState()

    with caplog.at_level("INFO", logger="nkcolor.webui"):
        response = project_routes.post(
            HttpRequest.from_target(
                "POST",
                "/api/library/select",
                {"id": "frame-a", "operation_id": "browser-12"},
            ),
            state,
        )

    _assert_json(response)
    assert state.events == [("open-capture", "frame-a", "browser-12")]
    assert '"operation_id":"browser-12"' in caplog.text
    assert '"stage":"select-request"' in caplog.text
    assert '"stage":"select-response"' in caplog.text


def test_delete_library_item_post_preserves_named_response():
    state = FakeProjectState()

    response = project_routes.post(
        HttpRequest.from_target("POST", "/api/library/delete", {"id": "frame-a"}),
        state,
    )

    _assert_json(response)
    assert state.events == [("delete", "frame-a")]
    assert _json(response) == {
        "deleted": "frame-a",
        "recoverable_from": "/Trash/frame-a.tiff",
        "active_capture_id": None,
        "library": [],
    }


@pytest.mark.parametrize(
    ("method", "target", "body"),
    [
        ("GET", "/api/folders?path=1", None),
        ("GET", "/api/library/thumb.jpg", None),
        ("GET", "/api/library/edited-thumb.jpg", None),
        ("GET", "/api/library/negative.tiff", None),
        ("GET", "/api/library/negative.tiff?id=frame-a&max_side=100", None),
        ("POST", "/api/folders/create", {"parent": "/roll"}),
        ("POST", "/api/project/open", {"path": "   "}),
        ("POST", "/api/library/select", {}),
        ("POST", "/api/library/delete", {}),
    ],
)
def test_project_routes_validate_each_named_request(method, target, body):
    request = HttpRequest.from_target(method, target, body)
    if target.startswith("/api/folders?path="):
        request = HttpRequest(method="GET", path="/api/folders", query={"path": []})
    with pytest.raises((TypeError, ValueError)):
        (project_routes.get if method == "GET" else project_routes.post)(
            request, FakeProjectState()
        )


def test_project_routes_return_none_for_unmatched_paths():
    state = FakeProjectState()
    assert project_routes.get(HttpRequest.from_target("GET", "/api/status"), state) is None
    assert project_routes.post(HttpRequest.from_target("POST", "/api/export", {}), state) is None
    assert state.events == []
    assert state.work_queue.calls == []


def test_work_status_names_an_image_by_its_file_name():
    """User report, 2026-11-13: the header status showed a long id for a
    thumbnail task. It shows the image's file name, and the id only for an
    image the server no longer lists."""
    from nkcolor_webui import app

    state = app.State.__new__(app.State)
    state.captures = {"3f6a116d30f24e80": {"name": "Scan (001).tiff"}}
    assert state.capture_label("3f6a116d30f24e80") == "Scan (001).tiff"
    assert state.capture_label("gone") == "gone"


def test_a_thumbnail_for_a_capture_that_went_away_is_not_queued_work():
    """User report 2026-12-04: "tired of these fucking failed items in the
    queue". A page asked for the edited thumbnails of two scanner previews
    cleared at eject; each request became an "Update thumbnail" work item that
    failed with "unknown scan" and stayed in the failed list."""
    state = FakeProjectState()

    with pytest.raises(ValueError, match="unknown scan"):
        project_routes.get(
            HttpRequest.from_target("GET", "/api/library/edited-thumb.jpg?id=gone&v=1"),
            state,
        )

    assert state.work_queue.calls == []
    assert state.events == []
