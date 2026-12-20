"""Transport-only request and response values for Web UI routes."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from http import HTTPStatus
import json
from types import MappingProxyType
from typing import Dict, Mapping, Optional
from urllib.parse import parse_qs, urlparse

from nkcolor_webui.models import (
    ApiError,
    ClientCml4AssetsBinaryMetadata,
    ClientPrecalAssetsBinaryMetadata,
    ClientPrecalContextBinaryMetadata,
    ClientPrecalReferenceBinaryMetadata,
    ClientPrecalModelBinaryMetadata,
    ClientPrecalLightBinaryMetadata,
    ClientPrecalSourceBinaryMetadata,
    EmptyJsonRequest,
    HtmlResponseMetadata,
    JpegResponseMetadata,
    PngResponseMetadata,
    StaticResponseMetadata,
    TextResponseMetadata,
    TiffResponseMetadata,
)


MAX_JSON_BODY_BYTES = 2_000_000


def _copy_mapping(value: Mapping[str, object]) -> Mapping[str, object]:
    return MappingProxyType(copy.deepcopy(dict(value)))


@dataclass(frozen=True)
class HttpRequest:
    """One parsed request with isolated query and JSON values."""

    method: str
    path: str
    query: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))
    json: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))

    @classmethod
    def from_target(
        cls,
        method: str,
        target: str,
        body: Optional[Mapping[str, object]] = None,
    ) -> "HttpRequest":
        parsed = urlparse(target)
        query = {
            key: values[0] if values else ""
            for key, values in parse_qs(
                parsed.query, keep_blank_values=True
            ).items()
        }
        return cls(
            method=str(method).upper(),
            path=parsed.path,
            query=_copy_mapping(query),
            json=_copy_mapping(body or {}),
        )


def _validated_headers(
    body: bytes,
    content_type: str,
    headers: Optional[Mapping[str, object]],
) -> Dict[str, str]:
    supplied = {name: str(value) for name, value in dict(headers or {}).items()}
    reserved = {"content-type", "content-length"}
    if any(name.lower() in reserved for name in supplied):
        raise ValueError("response headers must not replace content type or length")
    result = {
        "Content-Type": content_type,
        "Content-Length": str(len(body)),
        "Cache-Control": supplied.get("Cache-Control", "no-store"),
        **supplied,
    }
    if content_type == "text/html; charset=utf-8":
        HtmlResponseMetadata.from_mapping(result)
    elif content_type in ("text/javascript; charset=utf-8", "text/css; charset=utf-8"):
        StaticResponseMetadata.from_mapping(result)
    elif content_type == "text/plain; charset=utf-8":
        TextResponseMetadata.from_mapping(result)
    elif content_type == "image/jpeg":
        JpegResponseMetadata.from_mapping(result)
    elif content_type == "image/png":
        PngResponseMetadata.from_mapping(result)
    elif content_type == "image/tiff":
        TiffResponseMetadata.from_mapping(result)
    elif content_type == "application/octet-stream":
        if "X-Nkcolor-Dust-Tile" in result:
            return result
        model = (
            ClientPrecalModelBinaryMetadata
            if "X-Nkcolor-Table-Length" in result
            else ClientPrecalLightBinaryMetadata
            if "X-Nkcolor-Light-Key" in result
            else ClientPrecalReferenceBinaryMetadata
            if "X-Nkcolor-Table-Bytes" in result
            else ClientCml4AssetsBinaryMetadata
            if "X-Nkcolor-CML4" in result
            else ClientPrecalAssetsBinaryMetadata
            if "X-Nkcolor-Part-Lengths" in result
            else ClientPrecalContextBinaryMetadata
            if "X-Nkcolor-Meter-Exposures" in result
            else ClientPrecalSourceBinaryMetadata
        )
        model.from_mapping(result)
    return result


@dataclass(frozen=True)
class HttpResponse:
    """One fully validated HTTP response independent of a live server."""

    body: bytes
    content_type: str
    status: int = 200
    headers: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    @classmethod
    def bytes(
        cls,
        body: bytes,
        content_type: str,
        status: int = 200,
        headers: Optional[Mapping[str, object]] = None,
    ) -> "HttpResponse":
        payload = bytes(body)
        validated = _validated_headers(payload, content_type, headers)
        return cls(
            body=payload,
            content_type=content_type,
            status=int(status),
            headers=MappingProxyType(validated),
        )

    @classmethod
    def json_response(cls, value: object, status: int = 200) -> "HttpResponse":
        return cls.bytes(
            json.dumps(value).encode(), "application/json", status=status
        )

    @classmethod
    def error(cls, error: Exception, status: Optional[int] = None) -> "HttpResponse":
        response_status = request_error_status(error) if status is None else int(status)
        return cls.json_response(
            ApiError.from_mapping({"error": str(error)}).to_mapping(),
            status=response_status,
        )


@dataclass(frozen=True)
class HttpStatusResponse:
    """Ask the server adapter to emit its native status response."""

    status: int


NOT_FOUND = HttpStatusResponse(status=HTTPStatus.NOT_FOUND)


def decode_json_body(length_value: object, body: bytes) -> Dict[str, object]:
    """Decode the bounded JSON object used by all POST routes."""
    length = int(length_value or 0)
    if length < 0 or length > MAX_JSON_BODY_BYTES:
        raise ValueError("request body is too large")
    if len(body) != length:
        raise ValueError("request body is incomplete")
    value = json.loads(body or b"{}")
    return EmptyJsonRequest.from_mapping(value).to_mapping()


def read_json_body(stream, length_value: object) -> Dict[str, object]:
    """Validate the declared size before reading a request stream."""
    length = int(length_value or 0)
    if length < 0 or length > MAX_JSON_BODY_BYTES:
        raise ValueError("request body is too large")
    return decode_json_body(length, stream.read(length))


def authorize_request(token: str, target: str, cookie: str = "") -> bool:
    """Check the one shared query-token or cookie-token rule."""
    if not token:
        return True
    query = parse_qs(urlparse(target).query)
    if query.get("token", [""])[0] == token:
        return True
    return f"nkcolor_token={token}" in str(cookie).split("; ")


def request_error_status(error: Exception) -> HTTPStatus:
    """Map malformed client data to 400, a missing native library to 503,
    and other unexpected failures to 500."""
    from nkcolor.native_core import NativeCoreUnavailable

    if isinstance(error, NativeCoreUnavailable):
        return HTTPStatus.SERVICE_UNAVAILABLE
    if isinstance(error, (ValueError, TypeError, KeyError, json.JSONDecodeError)):
        return HTTPStatus.BAD_REQUEST
    return HTTPStatus.INTERNAL_SERVER_ERROR


def write_http_response(handler, response: HttpResponse) -> None:
    """Write one response and tolerate a client that disconnected."""
    try:
        handler._response_bytes = len(response.body)
        handler.send_response(response.status)
        for name, value in response.headers.items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(response.body)
    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
        pass
