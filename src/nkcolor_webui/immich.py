"""Small streaming client for the Immich asset and album APIs."""

from __future__ import annotations

from datetime import datetime, timezone
import http.client
import json
import mimetypes
from pathlib import Path
import re
from typing import Dict, Iterable, Optional
from urllib.parse import quote, urlsplit
import uuid


def _api_location(server_url: str):
    value = str(server_url).strip().rstrip("/")
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Immich server URL must start with http:// or https://")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Immich server URL must not contain credentials, a query, or a fragment")
    base_path = parsed.path.rstrip("/")
    if not base_path.endswith("/api"):
        base_path += "/api"
    return parsed, base_path


def _timestamp(path: Path) -> str:
    value = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _safe_header_filename(value: str) -> str:
    return re.sub(r"[^\x20-\x7e]", "_", value).replace('"', "_").replace("\\", "_")


class ImmichClient:
    """Upload files and create albums without buffering large scans in memory."""

    def __init__(self, server_url: str, api_key: str, timeout: float = 300.0):
        self.location, self.base_path = _api_location(server_url)
        self.api_key = str(api_key).strip()
        if not self.api_key:
            raise ValueError("Immich API key is required")
        self.timeout = float(timeout)

    def _connection(self):
        connection_type = (
            http.client.HTTPSConnection
            if self.location.scheme == "https"
            else http.client.HTTPConnection
        )
        return connection_type(
            self.location.hostname,
            self.location.port,
            timeout=self.timeout,
        )

    def _path(self, endpoint: str) -> str:
        return self.base_path + "/" + endpoint.lstrip("/")

    @staticmethod
    def _response_json(response, allowed_statuses) -> Dict[str, object]:
        body = response.read()
        if response.status not in allowed_statuses:
            detail = body.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Immich returned HTTP {response.status}"
                + (f": {detail[:500]}" if detail else "")
            )
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RuntimeError("Immich returned an invalid JSON response") from error
        if not isinstance(payload, dict):
            raise RuntimeError("Immich returned an unexpected response")
        return payload

    def upload_asset(
        self,
        path: Path,
        *,
        filename: Optional[str] = None,
        captured_at: Optional[str] = None,
    ) -> Dict[str, object]:
        source = Path(path)
        if not source.is_file():
            raise FileNotFoundError(source)
        shown_name = str(filename or source.name)
        taken = str(captured_at or _timestamp(source))
        boundary = "nkcolor-" + uuid.uuid4().hex
        fields = (
            ("fileCreatedAt", taken),
            ("fileModifiedAt", taken),
            ("filename", shown_name),
        )
        leading = bytearray()
        for name, value in fields:
            leading.extend(f"--{boundary}\r\n".encode("ascii"))
            leading.extend(
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("ascii")
            )
            leading.extend(str(value).encode("utf-8"))
            leading.extend(b"\r\n")
        fallback = _safe_header_filename(shown_name)
        leading.extend(f"--{boundary}\r\n".encode("ascii"))
        leading.extend(
            (
                'Content-Disposition: form-data; name="assetData"; '
                f'filename="{fallback}"; filename*=UTF-8\'\'{quote(shown_name)}\r\n'
            ).encode("ascii")
        )
        content_type = mimetypes.guess_type(shown_name)[0] or "application/octet-stream"
        leading.extend(f"Content-Type: {content_type}\r\n\r\n".encode("ascii"))
        trailing = f"\r\n--{boundary}--\r\n".encode("ascii")
        content_length = len(leading) + source.stat().st_size + len(trailing)

        connection = self._connection()
        try:
            connection.putrequest("POST", self._path("assets"))
            connection.putheader("Accept", "application/json")
            connection.putheader("X-API-Key", self.api_key)
            connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            connection.putheader("Content-Length", str(content_length))
            connection.endheaders()
            connection.send(leading)
            with source.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    connection.send(chunk)
            connection.send(trailing)
            result = self._response_json(connection.getresponse(), {200, 201})
        finally:
            connection.close()
        if not result.get("id"):
            raise RuntimeError("Immich upload response did not contain an asset ID")
        return result

    def create_album(self, name: str, asset_ids: Iterable[str]) -> Dict[str, object]:
        album_name = str(name).strip()
        if not album_name:
            raise ValueError("Immich album name is required")
        unique_ids = list(dict.fromkeys(str(value) for value in asset_ids if value))
        body = json.dumps(
            {"albumName": album_name, "assetIds": unique_ids},
            separators=(",", ":"),
        ).encode("utf-8")
        connection = self._connection()
        try:
            connection.request(
                "POST",
                self._path("albums"),
                body=body,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "Content-Length": str(len(body)),
                    "X-API-Key": self.api_key,
                },
            )
            result = self._response_json(connection.getresponse(), {201})
        finally:
            connection.close()
        if not result.get("id"):
            raise RuntimeError("Immich album response did not contain an album ID")
        return result
