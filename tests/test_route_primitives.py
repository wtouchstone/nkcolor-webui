from __future__ import annotations

from dataclasses import FrozenInstanceError
from io import BytesIO
from types import MappingProxyType

import pytest

from nkcolor_webui.routes import (
    HttpRequest,
    HttpResponse,
    HttpStatusResponse,
    NOT_FOUND,
    authorize_request,
    decode_json_body,
    read_json_body,
    request_error_status,
    write_http_response,
)


def test_request_parses_and_isolates_query_and_json_values():
    body = {"value": [1]}
    request = HttpRequest.from_target("post", "/api/test?a=one&a=two&empty=", body)
    body["value"].append(2)

    assert request.method == "POST"
    assert request.path == "/api/test"
    assert request.query == {"a": "one", "empty": ""}
    assert request.json == {"value": [1]}
    assert isinstance(request.query, MappingProxyType)
    with pytest.raises(FrozenInstanceError):
        request.path = "/changed"


def test_json_response_has_exact_body_and_standard_headers():
    response = HttpResponse.json_response({"ok": True}, status=201)

    assert response.status == 201
    assert response.body == b'{"ok": true}'
    assert response.headers == {
        "Content-Type": "application/json",
        "Content-Length": "12",
        "Cache-Control": "no-store",
    }
    with pytest.raises(TypeError):
        response.headers["Changed"] = "yes"


def test_native_status_response_is_an_immutable_transport_signal():
    assert NOT_FOUND == HttpStatusResponse(status=404)
    with pytest.raises(FrozenInstanceError):
        NOT_FOUND.status = 500


@pytest.mark.parametrize("name", ["Content-Type", "content-length"])
def test_response_rejects_replacement_of_computed_headers(name):
    with pytest.raises(ValueError, match="must not replace"):
        HttpResponse.bytes(b"x", "application/json", headers={name: "wrong"})


def test_binary_response_validates_its_named_headers():
    response = HttpResponse.bytes(
        b"pixels",
        "application/octet-stream",
        headers={
            "X-Nkcolor-Shape": "2,3,3",
            "X-Nkcolor-Native-Bits": 14,
            "X-Nkcolor-Captured-Exposures": "1,2,3",
        },
    )

    assert response.headers["Content-Length"] == "6"
    assert response.headers["X-Nkcolor-Native-Bits"] == "14"


@pytest.mark.parametrize(
    ("length", "body", "message"),
    [
        (-1, b"", "too large"),
        (2_000_001, b"{}", "too large"),
        (3, b"{}", "incomplete"),
        (1, b"[", "Expecting value"),
        (2, b"[]", "must be an object"),
    ],
)
def test_json_body_rejects_invalid_input(length, body, message):
    with pytest.raises((TypeError, ValueError), match=message):
        decode_json_body(length, body)


def test_json_body_accepts_an_empty_or_object_body():
    assert decode_json_body(0, b"") == {}
    assert decode_json_body(7, b'{"a":1}') == {"a": 1}


def test_stream_is_not_read_when_declared_body_is_too_large():
    class Unreadable:
        def read(self, _length):
            raise AssertionError("the oversized request body was read")

    with pytest.raises(ValueError, match="too large"):
        read_json_body(Unreadable(), 2_000_001)
    with pytest.raises(ValueError):
        read_json_body(Unreadable(), "not-a-number")


def test_authorization_uses_one_exact_query_or_cookie_rule():
    assert authorize_request("", "/api/status")
    assert authorize_request("secret", "/?token=secret")
    assert authorize_request("secret", "/api/status", "a=1; nkcolor_token=secret")
    assert not authorize_request("secret", "/api/status?token=wrong", "a=1")
    assert not authorize_request("secret", "/api/status", "nkcolor_token=secretx")


@pytest.mark.parametrize(
    "error",
    [ValueError("bad"), TypeError("bad"), KeyError("bad")],
)
def test_client_input_errors_map_to_bad_request(error):
    assert request_error_status(error) == 400


def test_error_status_and_json_shape_are_shared():
    assert request_error_status(RuntimeError("failed")) == 500
    response = HttpResponse.error(ValueError("bad"))
    assert response.status == 400
    assert response.body == b'{"error": "bad"}'


class _Handler:
    def __init__(self, stream=None):
        self.wfile = stream or BytesIO()
        self.status = None
        self.headers = []
        self.ended = False

    def send_response(self, status):
        self.status = status

    def send_header(self, name, value):
        self.headers.append((name, value))

    def end_headers(self):
        self.ended = True


def test_writer_emits_one_complete_response():
    handler = _Handler()
    response = HttpResponse.bytes(b"hello", "text/plain; charset=utf-8")

    write_http_response(handler, response)

    assert handler.status == 200
    assert handler.headers == list(response.headers.items())
    assert handler.ended is True
    assert handler.wfile.getvalue() == b"hello"
    assert handler._response_bytes == 5


@pytest.mark.parametrize(
    ("stage", "error"),
    [
        ("status", BrokenPipeError()),
        ("header", ConnectionResetError()),
        ("end", BrokenPipeError()),
        ("body", ConnectionResetError()),
        ("body", ConnectionAbortedError()),
    ],
)
def test_writer_tolerates_a_cancelled_client_at_each_stage(stage, error):
    class BrokenStream:
        def write(self, _body):
            if stage == "body":
                raise error

    class DisconnectingHandler(_Handler):
        def send_response(self, status):
            super().send_response(status)
            if stage == "status":
                raise error

        def send_header(self, name, value):
            super().send_header(name, value)
            if stage == "header":
                raise error

        def end_headers(self):
            super().end_headers()
            if stage == "end":
                raise error

    handler = DisconnectingHandler(BrokenStream())
    write_http_response(
        handler, HttpResponse.bytes(b"hello", "text/plain; charset=utf-8")
    )

    assert handler.status == 200
    if stage in ("end", "body"):
        assert handler.ended is True
