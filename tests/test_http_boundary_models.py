from types import MappingProxyType

import pytest

from nkcolor_webui.models.http_boundaries import (
    AnalysisImageQuery,
    ClientCml4AssetsBinaryMetadata,
    ClientPrecalModelBinaryMetadata,
    ClientPrecalSourceBinaryMetadata,
    EditedThumbnailQuery,
    EmptyRequest,
    FolderBrowseQuery,
    HtmlResponseMetadata,
    JpegResponseMetadata,
    LibraryThumbnailQuery,
    PngResponseMetadata,
    RootQuery,
    ScannerStatusQuery,
    ScannerStripThumbnailQuery,
    StaticAssetQuery,
    StaticResponseMetadata,
    TextResponseMetadata,
)


def test_simple_query_defaults_match_current_get_routes():
    assert EmptyRequest.from_mapping({}).to_mapping() == {}
    assert RootQuery.from_mapping({}).to_mapping() == {"token": ""}
    assert FolderBrowseQuery.from_mapping({}).to_mapping() == {"path": ""}
    assert ScannerStatusQuery.from_mapping({}).to_mapping() == {"device": ""}
    assert AnalysisImageQuery.from_mapping({}).to_mapping() == {"v": ""}
    assert ScannerStripThumbnailQuery.from_mapping({}).to_mapping() == {"v": ""}


def test_empty_request_preserves_ignored_query_values():
    assert EmptyRequest.from_mapping({"v": "1"}).to_mapping() == {"v": "1"}


def test_query_records_preserve_unknown_fields_and_normalize_integers():
    assert RootQuery.from_mapping({"token": "abc", "future": [1]}).to_mapping() == {
        "token": "abc",
        "future": [1],
    }
    assert StaticAssetQuery.from_mapping({"name": "api-models.js", "build": "1"}).to_mapping() == {
        "name": "api-models.js",
        "build": "1",
    }


def test_thumbnail_queries_match_current_id_and_version_fields():
    source = {"id": "capture-a", "v": "abc123", "future": 2}
    assert LibraryThumbnailQuery.from_mapping(source).to_mapping() == source
    assert EditedThumbnailQuery.from_mapping(source).to_mapping() == source


@pytest.mark.parametrize(
    "model,value,message",
    [
        (RootQuery, [], "must be an object"),
        (StaticAssetQuery, {"name": "../app.py"}, "not served"),
        (LibraryThumbnailQuery, {}, "needs an id"),
        (EditedThumbnailQuery, {"id": ""}, "must not be empty"),
    ],
)
def test_query_records_reject_invalid_values(model, value, message):
    with pytest.raises((TypeError, ValueError), match=message):
        model.from_mapping(value)


def standard(content_type, **extra):
    return {
        "Content-Type": content_type,
        "Content-Length": "123",
        "Cache-Control": "no-store",
        **extra,
    }


def test_textual_response_metadata_matches_current_headers_and_is_immutable():
    html = standard("text/html; charset=utf-8", **{"Set-Cookie": "nkcolor_token=x; SameSite=Strict; Path=/", "X-Future": "yes"})
    model = HtmlResponseMetadata.from_mapping(html)
    assert model.to_mapping() == html
    assert isinstance(model.headers, MappingProxyType)
    assert StaticResponseMetadata.from_mapping(standard("text/javascript; charset=utf-8")).to_mapping()["Content-Type"] == "text/javascript; charset=utf-8"
    assert StaticResponseMetadata.from_mapping(standard("text/css; charset=utf-8")).to_mapping()["Content-Type"] == "text/css; charset=utf-8"
    assert StaticResponseMetadata.from_mapping(standard("application/wasm")).to_mapping()["Content-Type"] == "application/wasm"
    assert TextResponseMetadata.from_mapping(standard("text/plain; charset=utf-8")).to_mapping()["Content-Type"] == "text/plain; charset=utf-8"


def test_jpeg_metadata_covers_thumbnail_analysis_raw_and_rendered_images():
    thumbnail = {**standard("image/jpeg"), "Cache-Control": "private, max-age=31536000, immutable"}
    assert JpegResponseMetadata.from_mapping(thumbnail).to_mapping() == thumbnail

    analysis = standard(
        "image/jpeg",
        **{
            "X-Nkcolor-Capture-Id": "capture-a",
            "X-Nkcolor-Analysis-Shape": "[120,240]",
            "X-Nkcolor-Analysis-Rect": "[0.1,0.2,0.9,0.8]",
        },
    )
    assert JpegResponseMetadata.from_mapping(analysis).to_mapping() == analysis

    rendered = standard(
        "image/jpeg",
        **{
            "X-Nkcolor-Render-Ms": "12.5",
            "X-Nkcolor-Quality": "display",
            "X-Nkcolor-Shape": "1200,1800,3",
            "Server-Timing": "render;dur=12.5",
            "X-Future": "kept",
        },
    )
    assert JpegResponseMetadata.from_mapping(rendered).to_mapping() == rendered


def png_headers():
    crop = {
        "detected_crop": [0.1, 0.1, 0.9, 0.9],
        "detected_polygon": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
        "real_crop": [0.1, 0.1, 0.9, 0.9],
        "safe_crop": [0.05, 0.05, 0.95, 0.95],
        "movement_crop": [0, 0, 1, 1],
        "buffered_crop": [0.1, 0.1, 0.9, 0.9],
        "debug_crop": False,
    }
    import json

    return standard(
        "image/png",
        **{
            "X-Nkcolor-Render-Ms": "44.2",
            "X-Nkcolor-Quality": "display",
            "X-Nkcolor-Exposures": "1000,2000,3000",
            "X-Nkcolor-Crop": json.dumps(crop, separators=(",", ":")),
        },
    )


def test_png_metadata_validates_render_exposures_and_crop():
    headers = png_headers()
    assert PngResponseMetadata.from_mapping(headers).to_mapping() == headers


def test_octet_stream_metadata_covers_source_and_model_headers():
    source = standard(
        "application/octet-stream",
        **{
            "X-Nkcolor-Shape": "480,720,3",
            "X-Nkcolor-Native-Bits": "14",
            "X-Nkcolor-Captured-Exposures": "1000,2000,3000",
            "X-Future": "kept",
        },
    )
    assert ClientPrecalSourceBinaryMetadata.from_mapping(source).to_mapping() == source

    model = standard(
        "application/octet-stream",
        **{
            "X-Nkcolor-Native-Bits": "14",
            "X-Nkcolor-Selected-Exposures": "1100,2100,3100",
            "X-Nkcolor-Final-Reference": "0.1,0.2,0.3",
            "X-Nkcolor-Density-Bounds": "[[0,1],[0.1,1.1],[0.2,1.2]]",
            "X-Nkcolor-Table-Length": "16384",
        },
    )
    assert ClientPrecalModelBinaryMetadata.from_mapping(model).to_mapping() == model

    cml4 = standard(
        "application/octet-stream",
        **{
            "X-Nkcolor-CML4": "1",
            "X-Nkcolor-Profile": "LS-8000",
            "X-Nkcolor-Part-Lengths": "1,2,3,4,5,6,7,8,9",
        },
    )
    assert ClientCml4AssetsBinaryMetadata.from_mapping(cml4).to_mapping() == cml4


@pytest.mark.parametrize(
    "model,headers,message",
    [
        (HtmlResponseMetadata, standard("image/jpeg"), "wrong Content-Type"),
        (TextResponseMetadata, {"Content-Type": "text/plain; charset=utf-8"}, "Content-Length"),
        (
            JpegResponseMetadata,
            standard("image/jpeg", **{"X-Nkcolor-Analysis-Shape": "[10,20]"}),
            "needs capture id, shape, and rectangle",
        ),
        (
            JpegResponseMetadata,
            standard("image/jpeg", **{"X-Nkcolor-Render-Ms": "1", "X-Nkcolor-Quality": "display"}),
            "needs render time, quality, shape, and Server-Timing",
        ),
        (
            PngResponseMetadata,
            {**png_headers(), "X-Nkcolor-Exposures": "1000,0,3000"},
            "must be positive",
        ),
        (
            ClientPrecalSourceBinaryMetadata,
            {**standard("application/octet-stream"), "X-Nkcolor-Shape": "480,720,4", "X-Nkcolor-Native-Bits": "14", "X-Nkcolor-Captured-Exposures": "1,2,3"},
            "three channels",
        ),
        (
            ClientPrecalModelBinaryMetadata,
            {**standard("application/octet-stream"), "X-Nkcolor-Native-Bits": "17", "X-Nkcolor-Selected-Exposures": "1,2,3", "X-Nkcolor-Final-Reference": "0,0,0", "X-Nkcolor-Density-Bounds": "[[0,1],[0,1],[0,1]]", "X-Nkcolor-Table-Length": "16384"},
            "from 1 through 16",
        ),
    ],
)
def test_response_metadata_rejects_invalid_headers(model, headers, message):
    with pytest.raises((TypeError, ValueError), match=message):
        model.from_mapping(headers)
