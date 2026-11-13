import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nkcolor_webui.models.shared_state import SharedStateEnvelope
from nkcolor_webui.routes.primitives import HttpRequest, HttpResponse, NOT_FOUND
from nkcolor_webui.routes.status import get, post


class FakeScanService:
    direct_available = True

    def version(self):
        return "nkscan 1.0"

    def devices(self):
        return [{"location": "usb:1", "name": "LS-50 ED"}]


class FakeJob:
    def status(self):
        return {"state": "idle", "items": [], "log": []}


class FakeEditorService:
    def render_activity_snapshot(self):
        return {"state": "idle", "phase": "", "progress": None}


class FakeWorkQueue:
    def snapshot(self):
        return {
            "workers": 4,
            "active": [],
            "queued": [],
            "queued_count": 0,
            "failed": [],
        }


class FakeState:
    def __init__(self):
        self.active_capture_id = "capture-1"
        self.envelope_requests = []
        self.captures = {
            "capture-1": {
                "path": Path("/tmp/roll/frame-01.tiff"),
                "nikon_available": True,
            }
        }
        self.editor = SimpleNamespace(cms_supported=True)
        self.autocrop = SimpleNamespace(
            bounds=[0.1, 0.2, 0.9, 0.8], confidence=0.8, angle=0.0
        )
        self.scan_service = FakeScanService()
        self.job = FakeJob()
        self.editor_service = FakeEditorService()
        self.work_queue = FakeWorkQueue()
        self.project = SimpleNamespace(root=Path("/tmp/roll"))
        self.project_generation = 4
        self.selection_serial = 6
        self.events = []
        self.updates = []
        self.clear_count = 0

    @property
    def active_selection(self):
        return self.active_capture_id, self.selection_serial

    def library_items(self):
        return [{"id": "capture-1", "name": "frame-01.tiff", "prepared": True}]

    def shared_ui_state(self):
        return {
            "server_id": "server-1",
            "revision": 3,
            "author": "client-1",
            "state": {"schema": 10},
            "project_path": "/tmp/roll",
            "active_capture_id": "capture-1",
            "library": self.library_items(),
            "job": self.job.status(),
            "render": self.editor_service.render_activity_snapshot(),
            "work": self.work_queue.snapshot(),
        }

    def shared_ui_envelope(self, known_server_id="", known_revision=None):
        self.envelope_requests.append((known_server_id, known_revision))
        result = self.shared_ui_state()
        if known_server_id == result["server_id"] and known_revision == result["revision"]:
            result["state"] = {}
        return SharedStateEnvelope.from_mapping(result)

    def update_shared_ui_state(self, value):
        self.updates.append(value)
        response = self.shared_ui_state()
        response["revision"] = 4
        response["author"] = value["author"]
        response["state"] = value["state"]
        return response

    def debug_log(self):
        return {
            "path": "/tmp/debug.log",
            "server_log_path": "/tmp/server.log",
            "lines": ["first", "second"],
        }

    def add_debug_event(self, event, details, *, client_id):
        self.events.append((event, details, client_id))

    def clear_debug_log(self):
        self.clear_count += 1
        return {
            "path": "/tmp/debug.log",
            "server_log_path": "/tmp/server.log",
            "lines": [],
        }


@pytest.fixture
def static_root(tmp_path):
    files = {
        "index.html": b"<html>nkcolor</html>",
        "app.js": b"app",
        "api-client.js": b"client",
        "api-models.js": b"models",
        "browser-resources.js": b"resources",
        "browser-state.js": b"state",
        "curve-editor.js": b"curve",
        "frame-card.js": b"card",
        "glyphs.js": b"glyphs",
        "features/preferences.js": b"preferences",
        "features/export.js": b"export",
        "features/edit.js": b"edit",
        "features/edit-preview.js": b"edit-preview",
        "features/edit-render.js": b"edit-render",
        "features/saved-edit-state.js": b"saved-edit-state",
        "features/session-document.js": b"session-document",
        "features/workspace-state.js": b"workspace-state",
        "features/frame-list-coordinator.js": b"FrameListCoordinator",
        "features/application-startup.js": b"ApplicationStartupController",
        "features/scan-workspace.js": b"ScanWorkspaceCoordinator",
        "features/edit-workspace.js": b"EditWorkspaceCoordinator",
        "features/edit-pixels.js": b"edit-pixels",
        "features/edit-viewport.js": b"edit-viewport",
        "features/edit-geometry.js": b"edit-geometry",
        "features/frame-library.js": b"frame-library",
        "features/precalibration-client.js": b"precalibration-client",
        "features/banding.js": b"banding",
        "features/precalibration.js": b"precalibration",
        "features/project.js": b"project",
        "features/scan.js": b"scan",
        "features/scan-frames.js": b"scan-frames",
        "features/session.js": b"session",
        "image-thumbnail.js": b"thumbnail",
        "histogram-view.js": b"histogram",
        "latest-request.js": b"latest",
        "precal-worker.js": b"worker",
        "nkcolor-native.wasm": b"wasm",
        "native-math.js": b"native-math",
        "gpu-math.js": b"gpu-math",
        "range-control.js": b"range",
        "rectangle-tool.js": b"rectangle",
        "scrub-number.js": b"scrub",
        "styles/index.css": b"index",
        "styles/variables.css": b"variables",
        "styles/layout.css": b"layout",
        "styles/components.css": b"components",
        "styles/feature-scan.css": b"scan-css",
        "styles/feature-precalibration.css": b"precalibration-css",
        "styles/feature-edit.css": b"edit-css",
        "styles/responsive.css": b"responsive",
        "styles/layout-overrides.css": b"layout-overrides",
        "styles/components-overrides.css": b"components-overrides",
        "styles/feature-scan-overrides.css": b"scan-overrides",
        "styles/feature-precalibration-overrides.css": b"precalibration-overrides",
        "styles/feature-edit-overrides.css": b"edit-overrides",
        "styles/feature-export.css": b"export-css",
        "styles/feature-preferences.css": b"preferences-css",
        "styles/responsive-overrides.css": b"responsive-overrides",
        "image-viewport.js": b"viewport",
    }
    for name, body in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return tmp_path


def request(method, target, body=None):
    return HttpRequest.from_target(method, target, body)


def decoded(response):
    assert isinstance(response, HttpResponse)
    return json.loads(response.body)


def assert_json_response(response, status=200):
    assert isinstance(response, HttpResponse)
    assert response.status == status
    assert response.content_type == "application/json"
    assert response.headers["Content-Type"] == "application/json"
    assert response.headers["Content-Length"] == str(len(response.body))
    assert response.headers["Cache-Control"] == "no-store"


def test_root_sets_the_cookie_only_for_the_matching_query_token(static_root):
    state = FakeState()
    matched = get(
        request("GET", "/?token=secret"),
        state,
        static_root=static_root,
        token="secret",
    )
    unmatched = get(
        request("GET", "/?token=wrong"),
        state,
        static_root=static_root,
        token="secret",
    )

    assert matched.body == b"<html>nkcolor</html>"
    assert matched.content_type == "text/html; charset=utf-8"
    assert matched.status == 200
    assert matched.headers["Set-Cookie"] == (
        "nkcolor_token=secret; SameSite=Strict; Path=/"
    )
    assert matched.headers["Cache-Control"] == "no-store"
    assert "Set-Cookie" not in unmatched.headers


@pytest.mark.parametrize(
    ("name", "content_type"),
    [
        ("app.js", "text/javascript; charset=utf-8"),
        ("api-client.js", "text/javascript; charset=utf-8"),
        ("api-models.js", "text/javascript; charset=utf-8"),
        ("browser-resources.js", "text/javascript; charset=utf-8"),
        ("browser-state.js", "text/javascript; charset=utf-8"),
        ("curve-editor.js", "text/javascript; charset=utf-8"),
        ("frame-card.js", "text/javascript; charset=utf-8"),
        ("glyphs.js", "text/javascript; charset=utf-8"),
        ("features/preferences.js", "text/javascript; charset=utf-8"),
        ("features/export.js", "text/javascript; charset=utf-8"),
        ("features/edit.js", "text/javascript; charset=utf-8"),
        ("features/edit-preview.js", "text/javascript; charset=utf-8"),
        ("features/edit-render.js", "text/javascript; charset=utf-8"),
        ("features/saved-edit-state.js", "text/javascript; charset=utf-8"),
        ("features/session-document.js", "text/javascript; charset=utf-8"),
        ("features/workspace-state.js", "text/javascript; charset=utf-8"),
        ("features/frame-list-coordinator.js", "text/javascript; charset=utf-8"),
        ("features/application-startup.js", "text/javascript; charset=utf-8"),
        ("features/scan-workspace.js", "text/javascript; charset=utf-8"),
        ("features/edit-workspace.js", "text/javascript; charset=utf-8"),
        ("features/edit-pixels.js", "text/javascript; charset=utf-8"),
        ("features/edit-viewport.js", "text/javascript; charset=utf-8"),
        ("features/edit-geometry.js", "text/javascript; charset=utf-8"),
        ("features/frame-library.js", "text/javascript; charset=utf-8"),
        ("features/precalibration-client.js", "text/javascript; charset=utf-8"),
        ("features/banding.js", "text/javascript; charset=utf-8"),
        ("features/precalibration.js", "text/javascript; charset=utf-8"),
        ("features/project.js", "text/javascript; charset=utf-8"),
        ("features/scan.js", "text/javascript; charset=utf-8"),
        ("features/scan-frames.js", "text/javascript; charset=utf-8"),
        ("features/session.js", "text/javascript; charset=utf-8"),
        ("image-thumbnail.js", "text/javascript; charset=utf-8"),
        ("histogram-view.js", "text/javascript; charset=utf-8"),
        ("latest-request.js", "text/javascript; charset=utf-8"),
        ("precal-worker.js", "text/javascript; charset=utf-8"),
        ("nkcolor-native.wasm", "application/wasm"),
        ("native-math.js", "text/javascript; charset=utf-8"),
        ("gpu-math.js", "text/javascript; charset=utf-8"),
        ("range-control.js", "text/javascript; charset=utf-8"),
        ("rectangle-tool.js", "text/javascript; charset=utf-8"),
        ("scrub-number.js", "text/javascript; charset=utf-8"),
        ("styles/index.css", "text/css; charset=utf-8"),
        ("styles/variables.css", "text/css; charset=utf-8"),
        ("styles/layout.css", "text/css; charset=utf-8"),
        ("styles/components.css", "text/css; charset=utf-8"),
        ("styles/feature-scan.css", "text/css; charset=utf-8"),
        ("styles/feature-precalibration.css", "text/css; charset=utf-8"),
        ("styles/feature-edit.css", "text/css; charset=utf-8"),
        ("styles/responsive.css", "text/css; charset=utf-8"),
        ("styles/layout-overrides.css", "text/css; charset=utf-8"),
        ("styles/components-overrides.css", "text/css; charset=utf-8"),
        ("styles/feature-scan-overrides.css", "text/css; charset=utf-8"),
        ("styles/feature-precalibration-overrides.css", "text/css; charset=utf-8"),
        ("styles/feature-edit-overrides.css", "text/css; charset=utf-8"),
        ("styles/feature-export.css", "text/css; charset=utf-8"),
        ("styles/feature-preferences.css", "text/css; charset=utf-8"),
        ("styles/responsive-overrides.css", "text/css; charset=utf-8"),
        ("image-viewport.js", "text/javascript; charset=utf-8"),
    ],
)
def test_static_routes_return_each_allowed_asset(static_root, name, content_type):
    response = get(
        request("GET", "/static/" + name),
        FakeState(),
        static_root=static_root,
        token="",
    )

    assert isinstance(response, HttpResponse)
    assert response.status == 200
    assert response.content_type == content_type
    assert response.headers["Cache-Control"] == "no-store"
    assert response.body == (static_root / name).read_bytes()


def test_allowed_but_missing_static_asset_returns_native_not_found(static_root):
    (static_root / "app.js").unlink()

    response = get(
        request("GET", "/static/app.js"),
        FakeState(),
        static_root=static_root,
        token="",
    )

    assert response is NOT_FOUND


def test_retired_legacy_stylesheet_is_not_an_allowed_static_asset(static_root):
    (static_root / "style.css").write_bytes(b"legacy")

    with pytest.raises(ValueError, match="static asset name is not served"):
        get(
            request("GET", "/static/style.css"),
            FakeState(),
            static_root=static_root,
            token="",
        )


def test_status_route_preserves_the_complete_current_response(static_root, monkeypatch):
    import nkcolor_webui.routes.status as status_routes

    import nkcolor_webui.services.export_service as export_service

    monkeypatch.setattr(export_service, "imagecodecs", None)
    response = get(
        request("GET", "/api/status"),
        FakeState(),
        static_root=static_root,
        token="",
    )

    assert_json_response(response)
    body = decoded(response)
    assert body["capture"] == "/tmp/roll/frame-01.tiff"
    assert body["active_capture_id"] == "capture-1"
    assert body["library"][0]["name"] == "frame-01.tiff"
    assert body["cms_supported"] is True
    assert body["nikon_available"] is True
    assert body["autocrop"] == {
        "bounds": [0.1, 0.2, 0.9, 0.8],
        "confidence": 0.8,
        "angle": 0.0,
    }
    assert body["nkscan_version"] == "nkscan 1.0"
    assert body["direct_scanner"] is True
    assert body["devices"] == [{"location": "usb:1", "name": "LS-50 ED"}]
    assert body["job"]["state"] == "idle"
    assert body["render"]["state"] == "idle"
    assert body["work"]["workers"] == 4
    assert body["project_path"] == "/tmp/roll"
    assert body["export_formats"] == {
        "tiff": True,
        "png": True,
        "jxl": False,
        # JPEG and WebP are written in Rust, so they do not need imagecodecs
        "jpeg": True,
        "webp": True,
        "avif": False,
    }


def test_shared_state_and_debug_get_routes(static_root):
    state = FakeState()

    shared = get(
        request("GET", "/api/ui-state?v=1"),
        state,
        static_root=static_root,
        token="",
    )
    debug = get(
        request("GET", "/api/debug-log"),
        state,
        static_root=static_root,
        token="",
    )
    text = get(
        request("GET", "/api/debug-log.txt"),
        state,
        static_root=static_root,
        token="",
    )

    assert_json_response(shared)
    assert decoded(shared)["revision"] == 3
    assert decoded(shared)["state"] == {"schema": 10}

    # The page sends the revision it has; the same revision answers no state
    unchanged = get(
        request("GET", "/api/ui-state?server_id=server-1&revision=3"),
        state,
        static_root=static_root,
        token="",
    )
    other_server = get(
        request("GET", "/api/ui-state?server_id=server-2&revision=3"),
        state,
        static_root=static_root,
        token="",
    )
    bad_revision = get(
        request("GET", "/api/ui-state?server_id=server-1&revision=x"),
        state,
        static_root=static_root,
        token="",
    )
    assert decoded(unchanged)["state"] == {}
    assert decoded(unchanged)["revision"] == 3
    assert decoded(other_server)["state"] == {"schema": 10}
    assert decoded(bad_revision)["state"] == {"schema": 10}
    assert state.envelope_requests == [
        ("", None), ("server-1", 3), ("server-2", 3), ("server-1", None),
    ]
    assert_json_response(debug)
    assert decoded(debug)["lines"] == ["first", "second"]
    assert text.body == b"first\nsecond\n"
    assert text.content_type == "text/plain; charset=utf-8"
    assert text.headers["Cache-Control"] == "no-store"


def test_shared_state_post_validates_updates_and_returns_the_new_envelope():
    state = FakeState()
    response = post(
        request(
            "POST",
            "/api/ui-state",
            {
                "server_id": "server-1",
                "author": "client-2",
                "base_revision": 3,
                "base_state": {"schema": 10},
                "state": {"schema": 10, "tab": "edit"},
            },
        ),
        state,
    )

    assert_json_response(response)
    assert decoded(response)["revision"] == 4
    assert decoded(response)["state"]["tab"] == "edit"
    assert state.updates[0]["base_revision"] == 3


def test_debug_post_and_clear_preserve_calls_and_responses():
    state = FakeState()
    event = post(
        request(
            "POST",
            "/api/debug-log",
            {"event": "frame.open", "details": {"id": "one"}, "client_id": "c1"},
        ),
        state,
    )
    cleared = post(
        request("POST", "/api/debug-log/clear", {"future": True}), state
    )

    assert_json_response(event)
    assert decoded(event) == {"ok": True}
    assert state.events == [("frame.open", {"id": "one"}, "c1")]
    assert_json_response(cleared)
    assert decoded(cleared)["lines"] == []
    assert state.clear_count == 1


def test_unmatched_paths_and_wrong_methods_are_not_claimed(static_root):
    state = FakeState()
    assert get(
        request("GET", "/api/not-here"),
        state,
        static_root=static_root,
        token="",
    ) is None
    assert get(
        request("POST", "/api/status"),
        state,
        static_root=static_root,
        token="",
    ) is None
    assert post(request("GET", "/api/ui-state"), state) is None
    assert post(request("POST", "/api/not-here"), state) is None


def test_each_route_validates_its_request_and_response(static_root):
    state = FakeState()
    with pytest.raises(ValueError, match="not served"):
        get(
            request("GET", "/static/not-served.js"),
            state,
            static_root=static_root,
            token="",
        )
    with pytest.raises(ValueError, match="at least -1"):
        post(
            request("POST", "/api/ui-state", {"base_revision": -2}),
            state,
        )
    with pytest.raises(TypeError, match="JSON value"):
        post(
            request("POST", "/api/debug-log", {"details": {1, 2}}),
            state,
        )

    state.debug_log = lambda: {
        "path": "/tmp/debug.log",
        "server_log_path": None,
        "lines": [1],
    }
    with pytest.raises(TypeError, match="must be a string"):
        get(
            request("GET", "/api/debug-log.txt"),
            state,
            static_root=static_root,
            token="",
        )
