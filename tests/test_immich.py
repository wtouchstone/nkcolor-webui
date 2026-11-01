import json
from pathlib import Path

import pytest

from nkcolor_webui.immich import ImmichClient


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self.payload = json.dumps(payload).encode("utf-8")

    def read(self):
        return self.payload


class FakeConnection:
    def __init__(self, response):
        self.response = response
        self.method = None
        self.path = None
        self.headers = {}
        self.body = bytearray()
        self.closed = False

    def putrequest(self, method, path):
        self.method = method
        self.path = path

    def putheader(self, name, value):
        self.headers[name.lower()] = str(value)

    def endheaders(self):
        pass

    def send(self, value):
        self.body.extend(value)

    def request(self, method, path, body=None, headers=None):
        self.method = method
        self.path = path
        self.headers = {name.lower(): str(value) for name, value in (headers or {}).items()}
        self.body.extend(body or b"")

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def test_immich_upload_streams_required_asset_fields(tmp_path: Path, monkeypatch):
    source = tmp_path / "edited image.tiff"
    source.write_bytes(b"scan-pixels")
    connection = FakeConnection(FakeResponse(201, {"id": "asset-id", "status": "created"}))
    client = ImmichClient("https://photos.example.test", "secret")
    monkeypatch.setattr(client, "_connection", lambda: connection)

    result = client.upload_asset(
        source,
        filename="named export.tiff",
        captured_at="2026-09-08T12:00:00.000Z",
    )

    assert result["id"] == "asset-id"
    assert connection.method == "POST"
    assert connection.path == "/api/assets"
    assert connection.headers["x-api-key"] == "secret"
    assert int(connection.headers["content-length"]) == len(connection.body)
    assert b'name="assetData"' in connection.body
    assert b'name="fileCreatedAt"' in connection.body
    assert b'name="fileModifiedAt"' in connection.body
    assert b'name="filename"' in connection.body
    assert b"scan-pixels" in connection.body
    assert connection.closed


def test_immich_album_contains_uploaded_asset_ids(monkeypatch):
    connection = FakeConnection(FakeResponse(201, {"id": "album-id", "albumName": "Roll 1"}))
    client = ImmichClient("http://photos.example.test/immich/api/", "secret")
    monkeypatch.setattr(client, "_connection", lambda: connection)

    result = client.create_album("Roll 1", ["first", "second", "first"])

    assert result["id"] == "album-id"
    assert connection.path == "/immich/api/albums"
    assert json.loads(connection.body) == {
        "albumName": "Roll 1",
        "assetIds": ["first", "second"],
    }
    assert connection.headers["x-api-key"] == "secret"


def test_immich_requires_http_url_and_api_key():
    with pytest.raises(ValueError, match="http"):
        ImmichClient("photos.example.test", "secret")
    with pytest.raises(ValueError, match="API key"):
        ImmichClient("https://photos.example.test", "")
