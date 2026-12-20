from __future__ import annotations

import json
import os
import threading
import time
from http.server import ThreadingHTTPServer

from nkcolor_webui.app import RESTART_EXIT_CODE, State
from nkcolor_webui.routes.dispatcher import RouteDispatcher
from nkcolor_webui.routes.primitives import HttpRequest


class _FakeJob:
    def __init__(self, state_name: str = "idle"):
        self._state = state_name

    def status(self):
        return {"state": self._state}


class _FakeServer:
    def __init__(self):
        self.shutdown_event = threading.Event()

    def shutdown(self):
        self.shutdown_event.set()


class _RestartStateStub:
    def __init__(self, job_state: str = "idle"):
        self.job = _FakeJob(job_state)
        self._restart_lock = threading.Lock()
        self._restart_requested = False
        self._http_server = _FakeServer()

    attach_http_server = State.attach_http_server
    restart_requested = State.restart_requested
    request_server_restart = State.request_server_restart


def _make_dispatcher(state) -> RouteDispatcher:
    return RouteDispatcher(
        state,
        static_root=".",
        token="",
        geometry_handler=lambda *_args, **_kwargs: {},
        timing_header=lambda *_args, **_kwargs: "",
    )


def test_server_restart_schedules_clean_shutdown(monkeypatch):
    monkeypatch.setenv("NKCOLOR_LAUNCHER_RESTART", "1")
    state = _RestartStateStub("idle")
    dispatcher = _make_dispatcher(state)

    response = dispatcher.dispatch(
        HttpRequest.from_target("POST", "/api/server/restart", {})
    )
    assert response is not None
    assert response.status == 200
    payload = json.loads(response.body.decode("utf-8"))
    assert payload["ok"] is True
    assert payload["restarting"] is True
    assert payload["exit_code"] == RESTART_EXIT_CODE
    assert payload["launcher_managed"] is True
    assert state.restart_requested is True
    assert state._http_server.shutdown_event.wait(timeout=2.0)


def test_server_restart_refuses_active_scan_unless_forced():
    state = _RestartStateStub("running")
    dispatcher = _make_dispatcher(state)

    blocked = dispatcher.dispatch(
        HttpRequest.from_target("POST", "/api/server/restart", {})
    )
    assert blocked is not None
    assert blocked.status == 409
    assert state.restart_requested is False

    forced = dispatcher.dispatch(
        HttpRequest.from_target("POST", "/api/server/restart", {"force": True})
    )
    assert forced is not None
    assert forced.status == 200
    assert state.restart_requested is True
    assert state._http_server.shutdown_event.wait(timeout=2.0)
