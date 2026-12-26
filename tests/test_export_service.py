from __future__ import annotations

import importlib.util
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
from types import MappingProxyType

import numpy as np
import pytest

from nkcolor_webui.models import EXPORT_FORMATS, ExportEncoding
from nkcolor_webui.services import export_service
from nkcolor_webui.services.export_service import (
    ExportService,
    export_format_availability,
    write_export_image,
)


def _source(tmp_path: Path, name: str = "scan.tiff") -> Path:
    path = tmp_path / name
    path.write_bytes(b"raw scan")
    return path


def _renderer(source: Path, *, name="scan.tiff", frame=None, calls=None):
    def render(requested_item, bit_depth, progress):
        if calls is not None:
            calls.append((requested_item, bit_depth, progress))
        dtype = np.uint8 if bit_depth == 8 else np.uint16
        pixels = np.full((3, 5, 3), bit_depth, dtype=dtype)
        metadata = MappingProxyType({"name": name, "frame": frame})
        return pixels, metadata, source

    return render


def _writer(calls):
    def write(path, pixels, format_name, encoding, bit_depth):
        calls.append((path, pixels, format_name))
        path.write_bytes(b"written")

    return write


@pytest.mark.parametrize(
    "format_name, suffix",
    [("tiff", ".tiff"), ("png", ".png")],
)
def test_real_image_writer_keeps_its_void_return_contract(tmp_path, format_name, suffix):
    path = tmp_path / f"output{suffix}"
    image = np.arange(6 * 8 * 3, dtype=np.uint16).reshape(6, 8, 3)

    result = write_export_image(path, image, format_name)

    assert path.is_file()
    assert result is None


@pytest.mark.parametrize(
    "format_name, timing_names",
    [
        ("tiff", {"writer_contiguous", "writer_encode_write"}),
        ("png", {"writer_contiguous", "writer_encode", "writer_disk_write"}),
    ],
)
def test_default_writer_adds_encoding_and_disk_stages_to_the_item_profile(
    tmp_path, format_name, timing_names
):
    source = _source(tmp_path)
    records = []
    service = ExportService(
        profile_callback=lambda stage, details: records.append((stage, details))
    )

    service.export(
        {
            "items": [{"id": "frame"}],
            "folder": str(tmp_path / "out"),
            "format": format_name,
        },
        project_root=None,
        render_item=_renderer(source),
    )

    item = next(details for stage, details in records if stage == "item")
    assert set(item["timings_ms"]) >= timing_names


def test_profile_callback_failure_does_not_change_the_export_result(tmp_path):
    source = _source(tmp_path)

    def fail_profile(_stage, _details):
        raise RuntimeError("log stopped")

    service = ExportService(
        image_writer=_writer([]),
        profile_callback=fail_profile,
    )

    result = service.export(
        {"items": [{"id": "frame"}]},
        project_root=tmp_path,
        render_item=_renderer(source),
    )

    assert result["files"][0]["id"] == "frame"


@pytest.mark.parametrize(
    "format_name, bit_depth",
    [
        (name, depth)
        for name, value in EXPORT_FORMATS.items()
        for depth in value.bit_depths
    ],
)
def test_all_formats_and_bit_depths_reach_renderer_and_writer(
    tmp_path, format_name, bit_depth
):
    source = _source(tmp_path)
    render_calls = []
    write_calls = []
    service = ExportService(
        available_formats=dict.fromkeys(EXPORT_FORMATS, True),
        image_writer=_writer(write_calls),
    )

    result = service.export(
        {
            "items": [{"id": "frame", "edit": {"cms": False}}],
            "format": format_name,
            "bit_depth": bit_depth,
        },
        project_root=tmp_path,
        render_item=_renderer(source, calls=render_calls),
    )

    assert render_calls[0][0] == {"id": "frame", "edit": {"cms": False}}
    assert render_calls[0][1] == (8 if bit_depth == 8 else 16)
    path, pixels, written_format = write_calls[0]
    assert path.suffix == {
        "tiff": ".tiff",
        "png": ".png",
        "jxl": ".jxl",
        "jpeg": ".jpg",
        "webp": ".webp",
        "avif": ".avif",
    }[format_name]
    assert pixels.dtype == (np.uint8 if bit_depth == 8 else np.uint16)
    assert written_format == format_name
    assert result["files"][0] == {
        "id": "frame",
        "path": str(path),
        "width": 5,
        "height": 3,
        "bit_depth": bit_depth,
        "format": format_name,
    }


@pytest.mark.parametrize(
    "data, message",
    [
        ({"items": [{"id": "frame"}], "format": "gif"}, "TIFF, PNG, JPEG XL, JPEG, WebP, or AVIF"),
        ({"items": [{"id": "frame"}], "bit_depth": 12}, "TIFF export bit depth must be 8 or 16"),
        ({"items": [{"id": "frame"}], "format": "jpeg", "bit_depth": 16}, "JPEG export bit depth must be 8"),
        (
            {"items": [{"id": "frame"}], "format": "avif", "bit_depth": 16},
            "AVIF export bit depth must be 8, 10, or 12",
        ),
        (
            {"items": [{"id": "frame"}], "format": "jxl", "encoding": {"distance": 30}},
            "JPEG XL distance must be from 0.0 to 25.0",
        ),
        (
            {"items": [{"id": "frame"}], "format": "png", "encoding": {"quality": 90}},
            "PNG export has no setting named quality",
        ),
        (
            {"items": [{"id": "frame"}], "encoding": {"compression": "jpeg"}},
            "TIFF compression must be one of deflate, lzw, zstd, none",
        ),
        ({"items": []}, "select at least one image"),
        ({}, "select at least one image"),
        (
            {"items": [{"id": str(index)} for index in range(201)]},
            "at most 200",
        ),
    ],
)
def test_request_validation_happens_before_destination_creation(tmp_path, data, message):
    destination = tmp_path / "unused"
    service = ExportService(image_writer=lambda *_args: None)

    with pytest.raises((TypeError, ValueError), match=message):
        service.export(
            {**data, "folder": str(destination)},
            project_root=None,
            render_item=lambda *_args: None,
        )

    assert destination.exists() is False


def test_jpegxl_availability_is_checked_before_destination_creation(tmp_path):
    destination = tmp_path / "unused"
    service = ExportService(
        available_formats={"tiff": True, "png": True}, image_writer=lambda *_args: None
    )

    with pytest.raises(RuntimeError, match="JPEG XL support"):
        service.export(
            {"items": [{"id": "frame"}], "format": "jxl", "folder": str(destination)},
            project_root=None,
            render_item=lambda *_args: None,
        )

    assert destination.exists() is False


def test_export_names_avoid_existing_and_same_request_collisions(tmp_path):
    source = _source(tmp_path)
    destination = tmp_path / "out"
    destination.mkdir()
    (destination / "scan_edited.tiff").write_bytes(b"existing")
    writes = []
    service = ExportService(image_writer=_writer(writes))

    result = service.export(
        {
            "items": [{"id": "first"}, {"id": "second"}],
            "folder": str(destination),
        },
        project_root=None,
        render_item=_renderer(source),
    )

    assert [Path(item["path"]).name for item in result["files"]] == [
        "scan_edited-2.tiff",
        "scan_edited-3.tiff",
    ]


def test_default_project_and_explicit_destinations(tmp_path, monkeypatch):
    source = _source(tmp_path)
    writes = []
    service = ExportService(image_writer=_writer(writes))

    project_result = service.export(
        {"items": [{"id": "project"}]},
        project_root=tmp_path / "roll",
        render_item=_renderer(source, name="project.tiff"),
    )
    explicit = tmp_path / "chosen"
    explicit_result = service.export(
        {"items": [{"id": "explicit"}], "folder": str(explicit)},
        project_root=tmp_path / "ignored",
        render_item=_renderer(source, name="explicit.tiff"),
    )
    temporary = tmp_path / "temporary"

    def make_temporary(prefix):
        assert prefix == "nkcolor-exports-"
        temporary.mkdir()
        return str(temporary)

    monkeypatch.setattr(
        "nkcolor_webui.services.export_service.tempfile.mkdtemp",
        make_temporary,
    )
    temporary_result = service.export(
        {"items": [{"id": "temporary"}]},
        project_root=None,
        render_item=_renderer(source, name="temporary.tiff"),
    )

    assert project_result["folder"] == str((tmp_path / "roll" / "exports").resolve())
    assert explicit_result["folder"] == str(explicit.resolve())
    assert temporary_result["folder"] == str(temporary.resolve())


def test_writer_receives_exact_pixels_path_and_format(tmp_path):
    source = _source(tmp_path, "original.tiff")
    pixels = np.arange(4 * 7 * 3, dtype=np.uint16).reshape(4, 7, 3)
    calls = []

    def render(requested_item, bit_depth, progress):
        return pixels, MappingProxyType({"name": "original.tiff", "frame": None}), source

    service = ExportService(image_writer=_writer(calls))
    result = service.export(
        {
            "items": [{"id": "frame"}],
            "folder": str(tmp_path / "out"),
            "format": "png",
            "bit_depth": 16,
            "name_template": "{{original name}}-{{index}}",
        },
        project_root=None,
        render_item=render,
    )

    path, written_pixels, format_name = calls[0]
    assert path == tmp_path / "out" / "original-1.png"
    assert written_pixels is pixels
    assert format_name == "png"
    assert result["files"][0]["width"] == 7
    assert result["files"][0]["height"] == 4


class _WorkContext:
    def __init__(self):
        self.updates = []

    def progress(self, fraction, phase):
        self.updates.append((fraction, phase))


def test_render_and_work_progress_use_item_local_ranges(tmp_path):
    source = _source(tmp_path)
    activity = []
    work = _WorkContext()
    service = ExportService(
        image_writer=_writer([]),
        activity_callback=lambda phase, amount: activity.append((phase, amount)),
    )

    def render(requested_item, bit_depth, progress):
        progress("start", None)
        progress("middle", 0.5)
        progress("end", 2.0)
        return np.zeros((2, 2, 3), dtype=np.uint16), {
            "name": requested_item["id"] + ".tiff",
            "frame": None,
        }, source

    service.export(
        {"items": [{"id": "first"}, {"id": "second"}]},
        project_root=tmp_path,
        render_item=render,
        work_context=work,
    )

    assert ("Export 1/2 · start", None) in activity
    assert ("Export 1/2 · middle", 0.2375) in activity
    assert ("Export 1/2 · end", 0.475) in activity
    assert ("Export 2/2 · middle", 0.7375) in activity
    assert activity[-1] == ("complete", 1.0)
    assert (0.2375, "Image 1/2 · middle") in work.updates
    assert (0.7375, "Image 2/2 · middle") in work.updates


def test_renderer_failure_removes_this_export_files_and_new_empty_destination(tmp_path):
    source = _source(tmp_path)
    destination = tmp_path / "new-output"
    activity = []
    calls = 0

    def render(requested_item, bit_depth, progress):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("render stopped")
        return np.zeros((2, 2, 3), dtype=np.uint16), {
            "name": "first.tiff",
            "frame": None,
        }, source

    service = ExportService(
        image_writer=_writer([]),
        activity_callback=lambda phase, amount: activity.append((phase, amount)),
    )

    with pytest.raises(RuntimeError, match="render stopped"):
        service.export(
            {
                "items": [{"id": "first"}, {"id": "second"}],
                "folder": str(destination),
            },
            project_root=None,
            render_item=render,
        )

    assert destination.exists() is False
    assert activity[-1] == ("failed", None)


class _Immich:
    def __init__(self):
        self.uploads = []
        self.albums = []

    def upload_asset(self, path, **options):
        self.uploads.append((path, options))
        return {"id": f"asset-{len(self.uploads)}", "status": "created"}

    def create_album(self, name, asset_ids):
        self.albums.append((name, list(asset_ids)))
        return {"id": "album-1", "albumName": name}


def test_immich_uploads_export_and_raw_paths_then_creates_album(tmp_path):
    source = _source(tmp_path, "scan.tiff")
    client = _Immich()
    factory_calls = []

    def factory(server_url, api_key):
        factory_calls.append((server_url, api_key))
        return client

    service = ExportService(
        image_writer=_writer([]),
        immich_factory=factory,
    )
    result = service.export(
        {
            "items": [{"id": "frame"}],
            "folder": str(tmp_path / "out"),
            "upload": {
                "destination": "immich",
                "server_url": "https://photos.example.test",
                "api_key": "secret",
                "raw_scans": True,
                "create_album": True,
                "album_name": "Roll 1",
            },
        },
        project_root=None,
        render_item=_renderer(source, name="scan.tiff", frame=2),
    )

    assert factory_calls == [("https://photos.example.test", "secret")]
    edited_path, edited_options = client.uploads[0]
    assert edited_path.name == "frame-03_edited.tiff"
    assert edited_options["filename"] == "frame-03_edited.tiff"
    assert edited_options["captured_at"].endswith("Z")
    assert client.uploads[1] == (source, {"filename": "scan.tiff"})
    assert client.albums == [("Roll 1", ["asset-1", "asset-2"])]
    assert [item["kind"] for item in result["uploads"]] == ["export", "raw"]
    assert result["album"] == {"id": "album-1", "albumName": "Roll 1"}


def test_concurrent_exports_keep_results_and_progress_separate(tmp_path):
    source = _source(tmp_path)
    barrier = threading.Barrier(2, timeout=3)
    profiles = []
    service = ExportService(
        image_writer=_writer([]),
        profile_callback=lambda stage, details: profiles.append((stage, details)),
    )
    work = {"one": _WorkContext(), "two": _WorkContext()}

    def render(requested_item, bit_depth, progress):
        progress(requested_item["id"], 0.5)
        barrier.wait()
        return np.zeros((2, 2, 3), dtype=np.uint16), {
            "name": "same.tiff",
            "frame": None,
        }, source

    def run(item_id):
        return service.export(
            {"items": [{"id": item_id}]},
            project_root=tmp_path,
            render_item=render,
            work_context=work[item_id],
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = {name: executor.submit(run, name) for name in ("one", "two")}
        results = {name: future.result(timeout=5) for name, future in futures.items()}

    output_names = {Path(result["files"][0]["path"]).name for result in results.values()}
    assert output_names == {"same_edited.tiff", "same_edited-2.tiff"}
    assert work["one"].updates[0][1] == "Image 1/1 · one"
    assert work["two"].updates[0][1] == "Image 1/1 · two"
    item_profiles = [details for stage, details in profiles if stage == "item"]
    batch_profiles = [details for stage, details in profiles if stage == "batch"]
    assert {item["capture_id"] for item in item_profiles} == {"one", "two"}
    assert len({item["export_id"] for item in item_profiles}) == 2
    assert {item["export_id"] for item in item_profiles} == {
        item["export_id"] for item in batch_profiles
    }


def test_export_profiles_each_item_and_the_complete_batch(tmp_path):
    source = _source(tmp_path)
    records = []
    service = ExportService(
        image_writer=_writer([]),
        profile_callback=lambda stage, details: records.append((stage, details)),
    )

    def render(requested_item, bit_depth, progress):
        profile = progress.export_profile
        profile.add("editor_open", 12.5)
        profile.add("base_inversion", 34.5)
        return np.zeros((2, 3, 3), dtype=np.uint16), {
            "name": requested_item["id"] + ".tiff",
            "frame": None,
        }, source

    service.export(
        {"items": [{"id": "first"}, {"id": "second"}]},
        project_root=tmp_path,
        render_item=render,
        export_id="export-test",
    )

    assert [stage for stage, _details in records] == ["item", "item", "batch"]
    first = records[0][1]
    assert first["export_id"] == "export-test"
    assert first["capture_id"] == "first"
    assert first["width"] == 3
    assert first["height"] == 2
    assert first["output_bytes"] == len(b"written")
    assert first["timings_ms"]["editor_open"] == 12.5
    assert first["timings_ms"]["base_inversion"] == 34.5
    assert "render_callback" in first["timings_ms"]
    assert "write_total" in first["timings_ms"]
    assert records[-1][1]["export_id"] == "export-test"


def test_export_profile_records_the_failed_stage_and_partial_times(tmp_path):
    source = _source(tmp_path)
    records = []

    def fail_write(_path, _pixels, _format_name, _encoding, _bit_depth):
        raise RuntimeError("disk stopped")

    service = ExportService(
        image_writer=fail_write,
        profile_callback=lambda stage, details: records.append((stage, details)),
    )

    with pytest.raises(RuntimeError, match="disk stopped"):
        service.export(
            {"items": [{"id": "frame"}]},
            project_root=tmp_path,
            render_item=_renderer(source),
            export_id="failed-test",
        )

    assert [stage for stage, _details in records] == ["item-failed", "batch-failed"]
    failed = records[0][1]
    assert failed["export_id"] == "failed-test"
    assert failed["capture_id"] == "frame"
    assert failed["failed_stage"] == "write"
    assert "render_callback" in failed["timings_ms"]
    assert "write_total" in failed["timings_ms"]


def _decode(path: Path, format_name: str) -> np.ndarray:
    import cv2
    import tifffile

    if format_name == "tiff":
        return tifffile.imread(path)
    if format_name in ("png", "jpeg", "webp"):
        return cv2.cvtColor(cv2.imread(str(path), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGR2RGB)
    import imagecodecs

    decoder = {"jxl": "jpegxl", "jpeg": "jpeg8", "webp": "webp", "avif": "avif"}[format_name]
    return getattr(imagecodecs, f"{decoder}_decode")(path.read_bytes())


@pytest.mark.parametrize(
    "format_name, encoding, bit_depth, exact",
    [
        ("tiff", {"compression": "none"}, 16, True),
        ("tiff", {"compression": "lzw"}, 16, True),
        ("tiff", {"compression": "zstd"}, 8, True),
        ("png", {"level": 9}, 16, True),
        ("jxl", {}, 16, True),
        ("jxl", {"lossless": False, "distance": 0.5, "effort": 3}, 16, False),
        ("jpeg", {"quality": 95, "chroma": "420"}, 8, False),
        ("webp", {"lossless": True, "effort": 2}, 8, True),
        ("webp", {"quality": 95}, 8, False),
        ("avif", {"lossless": True}, 12, True),
        ("avif", {"lossless": True}, 10, True),
        ("avif", {"quality": 90, "chroma": "422"}, 8, False),
    ],
)
def test_real_writer_applies_each_formats_settings(
    tmp_path, format_name, encoding, bit_depth, exact
):
    if not export_format_availability()[format_name]:
        pytest.skip(f"{format_name} is not available in this build")
    if encoding.get("compression") in ("lzw", "zstd") and export_service.imagecodecs is None:
        pytest.skip("tifffile reads TIFF LZW and Zstandard only with imagecodecs")
    ramp = np.linspace(0, 65535, 64 * 48 * 3).reshape(48, 64, 3)
    image = (ramp / 257).astype(np.uint8) if bit_depth == 8 else ramp.astype(np.uint16)
    path = tmp_path / f"output.{format_name}"

    write_export_image(
        path,
        image,
        format_name,
        ExportEncoding.from_mapping(format_name, encoding),
        bit_depth,
    )

    decoded = _decode(path, format_name)
    expected = image
    if bit_depth in (10, 12):
        top = (1 << bit_depth) - 1
        expected = ((image.astype(np.uint32) * top + 32767) // 65535).astype(np.uint16)
    assert decoded.shape == expected.shape
    if exact:
        np.testing.assert_array_equal(decoded, expected)
    else:
        scale = 255 if bit_depth == 8 else (1 << bit_depth) - 1
        error = np.abs(decoded.astype(float) - expected.astype(float)).mean() / scale
        assert error < 0.02


def test_tiff_compressions_do_not_need_imagecodecs(tmp_path, monkeypatch):
    """Since 2026-11-11 the native library writes every TIFF compression;
    imagecodecs is no longer needed for LZW or Zstandard."""
    tifffile = pytest.importorskip("tifffile")
    monkeypatch.setattr(export_service, "imagecodecs", None)
    image = np.arange(4 * 5 * 3, dtype=np.uint16).reshape(4, 5, 3) * 997
    for compression in ("deflate", "lzw", "zstd", "none"):
        target = tmp_path / f"output-{compression}.tiff"
        write_export_image(
            target,
            image,
            "tiff",
            ExportEncoding.from_mapping("tiff", {"compression": compression}),
        )
        assert target.is_file()
        # tifffile reads LZW and Zstandard only with imagecodecs.
        if compression in ("none", "deflate") or importlib.util.find_spec("imagecodecs"):
            np.testing.assert_array_equal(tifffile.imread(target), image)


def test_jpeg_xl_distance_zero_is_lossless(monkeypatch):
    """User direction (2026-11-06): distance 0 is lossless. libjxl gives the
    same file for distance 0 and the lossless switch (measured)."""
    from nkcolor_webui.services import export_service

    calls = []

    class Codec:
        available = True

    fake = type("ImageCodecs", (), {
        "JPEGXL": Codec,
        "jpegxl_encode": staticmethod(lambda image, **options: calls.append(options) or b"jxl"),
    })
    monkeypatch.setattr(export_service, "imagecodecs", fake)
    encoding = export_service.ExportEncoding.from_mapping("jxl", {"lossless": False, "distance": 0})
    export_service._encode(np.zeros((2, 2, 3), np.uint16), encoding, 16)
    assert calls[-1]["lossless"] is True and calls[-1]["distance"] is None


def test_jpeg_xl_encodes_on_every_core(monkeypatch):
    """User choice (2026-11-06): libjxl ran on one core without numthreads."""
    import os

    from nkcolor_webui.services import export_service

    calls = []

    class Codec:
        available = True

    fake = type("ImageCodecs", (), {
        "JPEGXL": Codec,
        "jpegxl_encode": staticmethod(lambda image, **options: calls.append(options) or b"jxl"),
    })
    monkeypatch.setattr(export_service, "imagecodecs", fake)
    encoding = export_service.ExportEncoding.from_mapping("jxl", {})
    export_service._encode(np.zeros((2, 2, 3), np.uint16), encoding, 16)
    assert calls[-1]["numthreads"] == (os.cpu_count() or 1)


def test_jpeg_xl_is_labelled_srgb_at_every_bit_depth(monkeypatch):
    """User report, 2026-11-06: 16-bit JPEG XL looked flatter than 8-bit.
    imagecodecs labels 16-bit files linear unless told the encoding."""
    from nkcolor_webui.services import export_service

    calls = []

    class Codec:
        available = True

    fake = type("ImageCodecs", (), {
        "JPEGXL": Codec,
        "jpegxl_encode": staticmethod(lambda image, **options: calls.append(options) or b"jxl"),
    })
    monkeypatch.setattr(export_service, "imagecodecs", fake)
    encoding = export_service.ExportEncoding.from_mapping("jxl", {})
    export_service._encode(np.zeros((2, 2, 3), np.uint8), encoding, 8)
    export_service._encode(np.zeros((2, 2, 3), np.uint16), encoding, 16)
    assert [(c["primaries"], c["transfer"], c["bitspersample"]) for c in calls] == [
        ("srgb", "srgb", 8), ("srgb", "srgb", 16)]


@pytest.mark.parametrize("format_name", ["tiff", "png", "jpeg", "webp", "avif"])
def test_every_export_says_it_is_srgb(tmp_path, format_name):
    """User report, 2026-11-13: exported files had no colour profile.
    PNG, JPEG, WebP and TIFF carry Nikon's sRGB profile whole; AVIF says
    sRGB in its colour box (primaries 1, transfer 13)."""
    from nkcolor.nikon.profiles import output_icc_profile

    if format_name == "avif" and not export_format_availability().get("avif", True):
        pytest.skip("imagecodecs has no AVIF encoder")
    path = tmp_path / f"output.{format_name}"
    image = np.arange(6 * 8 * 3, dtype=np.uint16).reshape(6, 8, 3).astype(np.uint8)
    write_export_image(path, image, format_name)
    data = path.read_bytes()
    icc = output_icc_profile()
    if format_name == "avif":
        at = data.index(b"colrnclx") + 8
        assert data[at : at + 4] == b"\x00\x01\x00\x0d"
    elif format_name == "png":
        import zlib

        at = data.index(b"iCCPICC Profile\0\0") + 17
        assert zlib.decompressobj().decompress(data[at:]) == icc
    else:
        assert icc in data


@pytest.mark.parametrize("format_name", ["tiff", "png", "jpeg", "webp", "avif", "jxl"])
def test_grayscale_exports_are_one_channel_with_the_gray_profile(tmp_path, format_name):
    """User request, 2026-11-13: Grayscale output for smaller black and white
    files. Nikon's mix (2 R + 5 G + B) >> 3, one channel where the format
    has a gray picture, Nikon's gray gamma 2.2 profile where it takes one."""
    from nkcolor.nikon.profiles import output_gray_icc_profile

    if not export_format_availability().get(format_name, True):
        pytest.skip("imagecodecs has no encoder for this format")
    rendered = np.zeros((6, 8, 3), np.uint8)
    rendered[..., 0], rendered[..., 1], rendered[..., 2] = 200, 100, 40
    calls = []

    def writer(path, pixels, name, encoding, bit_depth):
        calls.append(pixels.shape)
        write_export_image(path, pixels, name, encoding, bit_depth)

    service = ExportService(image_writer=writer)
    result = service.export(
        {"items": [{"id": "a"}], "folder": str(tmp_path), "format": format_name,
         "bit_depth": 8, "color": "gray"},
        project_root=None,
        render_item=lambda item, depth, progress: (rendered, {"name": "a.tiff"}, tmp_path / "a.tiff"),
    )
    assert calls == [(6, 8)]
    data = Path(result["files"][0]["path"]).read_bytes()
    gray = (2 * 200 + 5 * 100 + 40) >> 3
    if format_name in ("tiff", "png", "jpeg"):
        assert output_gray_icc_profile() in data or format_name == "png"
    if format_name == "tiff":
        import tifffile

        with tifffile.TiffFile(result["files"][0]["path"]) as tif:
            assert tif.pages[0].samplesperpixel == 1
            assert int(tif.pages[0].asarray()[0, 0]) == gray
    if format_name == "png":
        assert data[25] == 0  # colour type 0, gray


def test_cancel_active_stops_export_in_progress_and_cleans_partial_files(tmp_path):
    from nkcolor_webui.services.export_service import ExportCancelledError

    source = _source(tmp_path)
    destination = tmp_path / "cancelled-output"
    activity = []
    profiles = []
    calls = 0

    service = ExportService(
        image_writer=_writer([]),
        activity_callback=lambda phase, amount: activity.append((phase, amount)),
        profile_callback=lambda stage, details: profiles.append((stage, details)),
    )

    assert service.cancel_active() is False

    def render(requested_item, bit_depth, progress):
        nonlocal calls
        calls += 1
        if calls == 2:
            assert service.cancel_active() is True
            progress("mid-render", 0.5)
        return np.zeros((2, 2, 3), dtype=np.uint16), {
            "name": f"frame-{calls}.tiff",
            "frame": None,
        }, source

    with pytest.raises(ExportCancelledError, match="Export cancelled"):
        service.export(
            {
                "items": [{"id": "first"}, {"id": "second"}, {"id": "third"}],
                "folder": str(destination),
            },
            project_root=None,
            render_item=render,
        )

    assert calls == 2
    assert destination.exists() is False
    assert activity[-1] == ("cancelled", None)
    assert any(stage == "batch-cancelled" for stage, _ in profiles)
    assert service.cancel_active() is False
