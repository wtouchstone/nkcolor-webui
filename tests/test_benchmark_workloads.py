import importlib.util
from pathlib import Path
import threading

import numpy as np
import pytest


TOOL = Path(__file__).parents[1] / "tools" / "benchmark_workloads.py"
SPEC = importlib.util.spec_from_file_location("benchmark_workloads", TOOL)
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)

PHASE0_CAPTURE = (
    Path(__file__).resolve().parents[2]
    / "images/verification/ls8000/Packed Nikon Captures"
    / "LS-8000 Frame 2 - packed.tiff"
)
PHASE0_OUTPUTS = {
    "first_display": "4f2ec83b97aec94a8a796cf29cab9f4758978d3b88cd196ff3a69900222dbcf6",
    "output_edit": "6c9b23c162ce67e052300b3818f34e779ad1d5c18db2eaf88085df8bffcce19a",
    "precalibration_tables": "2bd7f42ad5f76fcff0afbb32abbb6283424605e2422650eb96b95ec5578b42ef",
    "precalibration_display": "2e4543f5ea661ef796d58bc4f8afd0c40b0c90aaac3d2adc023eb3926c515cca",
    "thumbnail_series": "eb00ee901d909526a4df1e1ec06d9fde8ffc06ad76eb73b824000f92a0b50bee",
}


@pytest.fixture(scope="module")
def phase11_server_characterization():
    if not PHASE0_CAPTURE.is_file():
        pytest.skip("the Phase 0 packed LS-8000 fixture is not available")

    identity = benchmark.SavedEdit({"cms": False})
    output_edit = benchmark.SavedEdit(
        {"cms": False, "output": benchmark.OUTPUT_EDIT}
    )
    precalibration = benchmark.SavedEdit(benchmark.PRECAL_EDIT)
    session = benchmark.NikonEditSession(PHASE0_CAPTURE)
    first_display, _metadata = benchmark.render_edit(session, identity, "thumbnail")
    edited, _metadata = benchmark.render_edit(session, output_edit, "thumbnail")
    _parameters, _preoutput, tables = session._build(precalibration.settings)
    precalibration_display, _metadata = benchmark.render_edit(session, precalibration, "thumbnail")

    bounds = session.absolute_density_bounds()
    sessions = [session]
    sessions.extend(
        benchmark.NikonEditSession(
            PHASE0_CAPTURE,
            preview_sources=session.sources,
            density_bounds=bounds,
            verify=False,
        )
        for _index in range(37)
    )

    queue = benchmark.PriorityWorkQueue(
        workers=8,
        group_limits={"background": 4},
    )
    release_background = threading.Event()
    background_ready = threading.Event()
    started_lock = threading.Lock()
    started = []

    def render_background(index, item):
        with started_lock:
            started.append(index)
            if len(started) == 4:
                background_ready.set()
        if not release_background.wait(timeout=30):
            raise TimeoutError("background render gate did not open")
        return benchmark.render_thumbnail(item, precalibration, quality="thumbnail")

    futures = [
        queue.submit(
            f"precal thumbnail {index + 1}",
            benchmark.WorkPriority.THUMBNAIL,
            lambda _context, index=index, item=item: render_background(index, item),
            category="thumbnail",
            group="background",
        )
        for index, item in enumerate(sessions)
    ]
    try:
        assert background_ready.wait(timeout=10)
        blocked = queue.snapshot(queued_limit=38)
        foreground = queue.submit(
            "current image",
            benchmark.WorkPriority.IMMEDIATE,
            lambda _context: benchmark.render_edit(session, identity, "thumbnail")[0],
            category="image",
        )
        foreground_pixels = foreground.result(timeout=30)
        before_release = queue.snapshot(queued_limit=38)
        release_background.set()
        thumbnails = [future.result(timeout=120) for future in futures]
        complete = queue.snapshot(queued_limit=38)
    finally:
        release_background.set()
        queue.shutdown()

    return {
        "identifiers": {
            "first_display": benchmark.array_sha256(first_display),
            "output_edit": benchmark.array_sha256(edited),
            "precalibration_tables": benchmark.array_sha256(tables),
            "precalibration_display": benchmark.array_sha256(precalibration_display),
            "thumbnail_series": benchmark.byte_series_sha256(thumbnails),
        },
        "foreground_sha256": benchmark.array_sha256(foreground_pixels),
        "started_before_release": sorted(started[:4]),
        "blocked": blocked,
        "before_release": before_release,
        "complete": complete,
        "completed_count": sum(future.done() and not future.cancelled() for future in futures),
    }


def test_timing_summary_reports_all_samples():
    assert benchmark.timing_summary([3, 1, 2]) == {
        "samples_ms": [3.0, 1.0, 2.0],
        "min_ms": 1.0,
        "median_ms": 2.0,
        "max_ms": 3.0,
    }


def test_timing_summary_rejects_an_empty_run():
    with pytest.raises(ValueError, match="at least one timing"):
        benchmark.timing_summary([])


def test_array_hash_covers_shape_type_and_logical_pixels():
    pixels = np.arange(24, dtype=np.uint16).reshape(2, 4, 3)
    assert benchmark.array_sha256(pixels) == benchmark.array_sha256(pixels.copy())
    assert benchmark.array_sha256(pixels) != benchmark.array_sha256(
        pixels.reshape(4, 2, 3)
    )
    assert benchmark.array_sha256(pixels) != benchmark.array_sha256(
        pixels.astype(np.uint32)
    )


def test_byte_series_hash_keeps_item_boundaries():
    assert benchmark.byte_series_sha256([b"ab", b"c"]) != benchmark.byte_series_sha256(
        [b"a", b"bc"]
    )


def test_machine_report_names_required_host_details():
    details = benchmark.machine_details(None)
    assert details["system"]
    assert details["machine"]
    assert details["python"]
    assert details["logical_cpu_count"] >= 1


def test_thumbnail_refresh_reports_first_and_complete_results(monkeypatch):
    monkeypatch.setattr(
        benchmark,
        "render_thumbnail",
        lambda session, settings, quality: session,
    )
    result = benchmark.run_thumbnail_refresh(
        [b"first", b"second"], object(), workers=1, background_limit=1
    )
    assert result["image_count"] == 2
    assert result["first_thumbnail_ms"] <= result["elapsed_ms"]
    assert result["jpeg_bytes"] == 11
    assert result["jpeg_series_sha256"] == benchmark.byte_series_sha256(
        [b"first", b"second"]
    )


def test_phase0_output_identifiers_remain_exact(phase11_server_characterization):
    assert phase11_server_characterization["identifiers"] == PHASE0_OUTPUTS
    assert phase11_server_characterization["foreground_sha256"] == (
        PHASE0_OUTPUTS["first_display"]
    )


def test_38_image_background_work_leaves_capacity_for_the_active_render(
    phase11_server_characterization,
):
    result = phase11_server_characterization

    assert result["started_before_release"] == [0, 1, 2, 3]
    assert len(result["blocked"]["active"]) == 4
    assert result["blocked"]["queued_count"] == 34
    assert len(result["before_release"]["active"]) == 4
    assert result["before_release"]["queued_count"] == 34
    assert result["completed_count"] == 38
    assert result["complete"]["active"] == []
    assert result["complete"]["queued"] == []
    assert result["complete"]["queued_count"] == 0
