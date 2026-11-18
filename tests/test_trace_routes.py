"""Trace switch and log tail routes (user request, 2026-11-10).

A developer on another machine turns the trace on during a live problem,
reads the trace and the server log over the network, and turns it off.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nkcolor_webui import perf_trace
from nkcolor_webui.log_tail import MAX_LINES
from nkcolor_webui.routes.dispatcher import GET_HANDLERS, POST_HANDLERS
from nkcolor_webui.routes.primitives import HttpRequest, NOT_FOUND
from nkcolor_webui.routes.status import get, post


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(perf_trace, "_TRACER", None)
    monkeypatch.setattr(perf_trace, "_LAST_PATH", None)
    monkeypatch.setattr(perf_trace, "_INSTRUMENTED", False)
    folder = tmp_path / "logs"
    folder.mkdir()
    yield SimpleNamespace(crash_log_path=folder / "nkcolor-server.log")
    perf_trace.stop("test end")


def _get(state, target):
    return get(HttpRequest.from_target("GET", target), state, static_root=Path("."), token="")


def _post(state, target, body):
    return post(HttpRequest.from_target("POST", target, body), state)


def _json(response):
    return json.loads(response.body)


def test_the_switch_turns_the_trace_on_and_off_and_the_status_follows(state):
    assert _json(_get(state, "/api/trace"))["on"] is False
    response = _post(state, "/api/trace/switch", {"on": True})
    on = _json(response)
    assert response.status == 200
    assert on["on"] is True and on["level"] == "light" and on["full_available"] is False
    assert Path(on["path"]).parent == state.crash_log_path.parent
    assert isinstance(on["ends_at"], float)
    assert _json(_get(state, "/api/trace")) == on

    off = _json(_post(state, "/api/trace/switch", {"on": False}))
    assert off == {"on": False, "path": "", "level": "", "ends_at": None, "full_available": False,
                   "full_next_start": False}
    assert _json(_get(state, "/api/trace")) == off
    # The closed trace stays readable
    text = _get(state, "/api/trace.txt?lines=5000").body.decode()
    assert "trace.start" in text and '"reason":"request"' in text


def test_the_switch_takes_a_time_limit_and_refuses_bad_requests(state):
    on = _json(_post(state, "/api/trace/switch", {"on": True, "level": "light", "minutes": 5}))
    started = perf_trace._TRACER.wall_origin
    assert abs(on["ends_at"] - (started + 300)) < 1
    for body in (
        {},
        {"on": "yes"},
        {"on": True, "level": "verbose"},
        {"on": True, "minutes": 0},
        {"on": True, "minutes": 24 * 60 + 1},
        {"on": True, "path": "/tmp/elsewhere"},
    ):
        with pytest.raises((TypeError, ValueError)):
            _post(state, "/api/trace/switch", body)
    # The full level times every function, so only a server start can set it
    # up: the switch asks the next start for it and runs the light level now
    # (2026-11-18), and the next start takes the request once
    asked = _json(_post(state, "/api/trace/switch", {"on": True, "level": "full"}))
    assert asked["on"] is True and asked["level"] == "light" and asked["full_next_start"] is True
    assert _json(_get(state, "/api/trace"))["full_next_start"] is True
    from nkcolor_webui import perf_trace as trace_module

    assert trace_module.take_full_next_start(state.crash_log_path.parent) is True
    assert trace_module.take_full_next_start(state.crash_log_path.parent) is False
    _post(state, "/api/trace/switch", {"on": False})


def test_the_server_log_tail_follows_a_growing_file(state):
    log = state.crash_log_path
    log.write_bytes(b"".join(f"line {index}\n".encode() for index in range(10)))
    response = _get(state, "/api/server-log.txt?lines=3")
    assert response.content_type == "text/plain; charset=utf-8"
    assert response.body == b"line 7\nline 8\nline 9\n"
    offset = int(response.headers["X-Nkcolor-Log-Offset"])
    assert offset == log.stat().st_size == int(response.headers["X-Nkcolor-Log-Size"])
    assert response.headers["X-Nkcolor-Log-File"] == "nkcolor-server.log"
    assert response.headers["X-Nkcolor-Log-Reset"] == "0"

    with log.open("ab") as stream:
        stream.write(b"line 10\nline 11\r\nhalf a li")
    response = _get(state, f"/api/server-log.txt?since={offset}")
    # A line that is still being written waits for the next read
    assert response.body == b"line 10\nline 11\r\n"
    offset = int(response.headers["X-Nkcolor-Log-Offset"])
    with log.open("ab") as stream:
        stream.write(b"ne\n")
    response = _get(state, f"/api/server-log.txt?since={offset}")
    assert response.body == b"half a line\n"
    offset = int(response.headers["X-Nkcolor-Log-Offset"])
    assert _get(state, f"/api/server-log.txt?since={offset}").body == b""

    # A restarted log is shorter than the offset: the read starts again
    log.write_bytes(b"new start\n")
    response = _get(state, f"/api/server-log.txt?since={offset}")
    assert response.body == b"new start\n" and response.headers["X-Nkcolor-Log-Reset"] == "1"


def test_a_tail_holds_at_most_the_line_cap(state):
    state.crash_log_path.write_bytes(b"".join(f"{index}\n".encode() for index in range(MAX_LINES + 500)))
    tail = _get(state, "/api/server-log.txt?lines=999999").body.splitlines()
    assert len(tail) == MAX_LINES and tail[-1] == str(MAX_LINES + 499).encode()
    since = _get(state, "/api/server-log.txt?lines=999999&since=0").body.splitlines()
    assert len(since) == MAX_LINES and since[0] == b"0"
    assert _get(state, "/api/server-log.txt").body.count(b"\n") == 200
    for target in ("/api/server-log.txt?lines=0", "/api/server-log.txt?since=-1", "/api/server-log.txt?lines=many"):
        with pytest.raises((TypeError, ValueError)):
            _get(state, target)


def test_a_request_cannot_choose_the_file(state, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("private\n")
    state.crash_log_path.write_text("server\n")
    for route in ("/api/server-log.txt", "/api/trace.txt"):
        for field in ("path", "file", "name"):
            with pytest.raises(ValueError, match="does not accept"):
                _get(state, f"{route}?{field}={secret}")
    assert _get(state, f"/api/server-log.txt/../{secret.name}") is None
    # Only the two log routes read files, and neither has a path parameter
    assert {path for path in GET_HANDLERS if path.endswith(".txt")} == {
        "/api/debug-log.txt", "/api/trace.txt", "/api/server-log.txt",
    }
    assert "/api/trace/switch" in POST_HANDLERS


def test_the_trace_tail_reads_the_current_trace_and_needs_one(state):
    assert _get(state, "/api/trace.txt") is NOT_FOUND
    state.crash_log_path.unlink(missing_ok=True)
    assert _get(state, "/api/server-log.txt") is NOT_FOUND
    path = Path(_json(_post(state, "/api/trace/switch", {"on": True}))["path"])
    perf_trace.event("live.problem", frame=3)
    perf_trace._TRACER.flush()
    response = _get(state, "/api/trace.txt?lines=50")
    assert response.headers["X-Nkcolor-Log-File"] == path.name
    assert '"frame":3' in response.body.decode()
