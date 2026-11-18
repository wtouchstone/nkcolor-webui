"""The verbose performance trace (user request, 2026-11-04)."""

import functools
from pathlib import Path
import sys
import time
import types

import pytest

from nkcolor_webui import perf_trace


@pytest.fixture
def tracer(tmp_path, monkeypatch):
    value = perf_trace.Tracer(tmp_path / "trace.log", min_ms=5.0)
    monkeypatch.setattr(perf_trace, "_TRACER", value)
    yield value
    value.close()


def _lines(tracer):
    tracer.flush()
    return tracer.path.read_text().splitlines()


def test_the_trace_is_off_by_default_and_costs_nothing(monkeypatch):
    monkeypatch.setattr(perf_trace, "_TRACER", None)
    monkeypatch.delenv("NKCOLOR_TRACE", raising=False)
    assert not perf_trace.requested([]) and perf_trace.requested(["--trace"])
    monkeypatch.setenv("NKCOLOR_TRACE", "1")
    assert perf_trace.requested([])
    with perf_trace.span("off", name="kept") as result:
        assert result is None
    perf_trace.event("off", name="kept")
    assert perf_trace.client_events([{"name": "x"}]) == 0 and perf_trace.trace_path() is None


def test_a_span_writes_start_and_end_with_its_fields(tracer):
    with perf_trace.span("http GET /api/status", name="field named name") as result:
        result["status"] = 200
    lines = _lines(tracer)
    assert "START  http GET /api/status #" in lines[0] and '"name":"field named name"' in lines[0]
    assert "END    http GET /api/status #" in lines[1] and '"status":200' in lines[1]


def test_short_calls_are_counted_and_slow_calls_written_with_their_callers(tracer):
    calls = types.SimpleNamespace()

    def quick():
        return 1

    def slow():
        time.sleep(0.02)
        return calls.quick()

    def outer():
        return calls.slow() + calls.quick()

    for function in (quick, slow, outer):
        setattr(calls, function.__name__, perf_trace._wrap(function, function.__name__))
    assert calls.outer() == 2
    tracer.summary(1.0, 0.1)
    lines = _lines(tracer)
    written = [line.split()[2:4] for line in lines if " START " in line or " END " in line]
    assert written[:2] == [["START", "outer"], ["START", "slow"]]
    assert ["START", "quick"] not in written
    assert any("calls" in line and line.rstrip().endswith(" quick") for line in lines)


def test_instrument_times_classes_and_rebinds_imported_copies(tracer, monkeypatch):
    package = types.ModuleType("nkfake")
    package.__path__ = []
    worker = types.ModuleType("nkfake.worker")
    user = types.ModuleType("nkfake.user")

    def compute():
        time.sleep(0.01)
        return 3

    compute.__module__ = worker.__name__
    compute.__qualname__ = "compute"

    class Engine:
        def run(self):
            time.sleep(0.01)
            return "ran"

        @staticmethod
        def helper():
            return "help"

    Engine.__module__, Engine.__qualname__ = worker.__name__, "Engine"
    worker.compute, worker.Engine = compute, Engine
    user.compute = compute
    for module in (package, worker, user):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(perf_trace, "_modules", lambda packages: [package, worker, user])
    assert perf_trace.instrument(("nkfake",)) == 3
    assert user.compute is worker.compute and worker.compute.__nkcolor_traced__ is compute
    assert user.compute() == 3 and Engine().run() == "ran" and Engine.helper() == "help"
    names = " ".join(_lines(tracer))
    assert "nkfake.worker.compute" in names and "nkfake.worker.Engine.run" in names


def test_browser_events_land_on_the_trace_clock(tracer):
    epoch = (tracer.wall_origin + 0.5) * 1000.0
    written = perf_trace.client_events([
        {"source": "browser", "kind": "resource", "name": "/api/status", "epoch": epoch, "ms": 12.5},
        "not an event",
    ])
    assert written == 1
    line = _lines(tracer)[0]
    assert line.split()[1:5] == ["browser", "CLIENT", "resource", "/api/status"]
    assert abs(float(line.split()[0]) - 500.0) < 50.0 and '"ms":12.5' in line


# Runtime switch (user request, 2026-11-10) --------------------------------

@pytest.fixture
def switchable(monkeypatch):
    """A process with no trace and no timing wrappers, as after a plain start."""
    monkeypatch.setattr(perf_trace, "_TRACER", None)
    monkeypatch.setattr(perf_trace, "_LAST_PATH", None)
    monkeypatch.setattr(perf_trace, "_INSTRUMENTED", False)
    yield
    perf_trace.stop("test end")


def _wrapped_functions():
    """Every timing wrapper in the loaded nkcolor and nkcolor_webui modules."""
    found = []
    for name, module in list(sys.modules.items()):
        if module is None or not name.startswith(("nkcolor.", "nkcolor_webui.")):
            continue
        for value in list(vars(module).values()):
            if hasattr(value, "__nkcolor_traced__"):
                found.append(f"{name}.{getattr(value, '__name__', '?')}")
            elif isinstance(value, type) and value.__module__ == name:
                for attribute in vars(value).values():
                    target = getattr(attribute, "__func__", attribute)
                    if hasattr(target, "__nkcolor_traced__"):
                        found.append(f"{name}.{value.__name__}.{target.__name__}")
    return found


def test_the_light_level_switches_on_and_off_live_without_wrapping(switchable, tmp_path, monkeypatch, request):
    import logging

    import nkcolor_webui.services.scan_service  # noqa: F401  (load the scanner code)

    def no_wrapping(_packages=()):
        raise AssertionError("the light level must not wrap functions")

    monkeypatch.setattr(perf_trace, "instrument", no_wrapping)
    # The server log level (``configure_logging``)
    logger = logging.getLogger("nkcolor")
    request.addfinalizer(functools.partial(logger.setLevel, logger.level))
    logger.setLevel(logging.INFO)
    before = _wrapped_functions()
    status = perf_trace.switch(True, level=perf_trace.LIGHT, minutes=30, log_folder=tmp_path)
    assert status["on"] and status["level"] == "light" and not status["full_available"]
    assert abs(status["ends_at"] - (time.time() + 1800)) < 60
    first = perf_trace.trace_path()
    assert first.parent == tmp_path and first.name.startswith("nkcolor-trace-")
    with perf_trace.span("work slow-preview", key="frame-1"):
        pass
    logging.getLogger("nkcolor.webui").info("scanner lifecycle: nkscan scan process started pid=%s", 42)
    status = perf_trace.switch(False)
    assert status == {"on": False, "path": "", "level": "", "ends_at": None, "full_available": False}
    text = first.read_text()
    assert "START  work slow-preview" in text and "END    work slow-preview" in text
    assert "LOG    INFO nkcolor.webui scanner lifecycle: nkscan scan process started pid=42" in text
    assert '"reason":"request"' in text and "SUMMARY end" in text
    # Off leaves nothing behind: no wrappers, no log handler, no trace
    assert _wrapped_functions() == before == []
    assert all(perf_trace._LOG_HANDLER not in logging.getLogger(name).handlers for name in perf_trace.LOGGERS)
    perf_trace.event("after off")
    assert "after off" not in first.read_text() and perf_trace.last_trace_path() == first


def test_each_switch_on_starts_a_new_file(switchable, tmp_path):
    first = perf_trace.switch(True, log_folder=tmp_path)["path"]
    second = perf_trace.switch(True, log_folder=tmp_path)["path"]
    assert first != second
    assert '"reason":"restart"' in open(first).read()
    assert perf_trace.trace_path() == Path(second)


def test_the_time_limit_turns_the_trace_off(switchable, tmp_path):
    path = perf_trace.start(tmp_path, level=perf_trace.LIGHT, minutes=0.002)
    deadline = time.time() + 5
    while perf_trace.enabled() and time.time() < deadline:
        time.sleep(0.02)
    assert not perf_trace.enabled()
    assert '"reason":"time limit"' in path.read_text()


def test_the_full_level_needs_a_start_with_the_trace_on(switchable, tmp_path, monkeypatch):
    # Without the wrappers the switch asks the next start for the full level
    asked = perf_trace.switch(True, level=perf_trace.FULL, log_folder=tmp_path)
    assert asked["level"] == perf_trace.LIGHT and asked["full_next_start"] is True
    assert (tmp_path / perf_trace.NEXT_START_FILE).is_file()
    perf_trace.switch(False)
    assert not perf_trace.enabled()

    # A server started with --trace has its wrappers: the full level switches
    # live, and the light level and off leave each wrapper calling through.
    monkeypatch.setattr(perf_trace, "_INSTRUMENTED", True)

    def slow():
        time.sleep(0.003)
        return "done"

    timed = perf_trace._wrap(slow, "fake.slow")
    first = Path(perf_trace.switch(True, level=perf_trace.FULL, log_folder=tmp_path)["path"])
    assert timed() == "done"
    second = Path(perf_trace.switch(True, level=perf_trace.LIGHT, log_folder=tmp_path)["path"])
    assert timed() == "done"
    perf_trace.switch(False)
    assert timed() == "done"
    assert "START  fake.slow" in first.read_text()
    assert "fake.slow" not in second.read_text()


def test_work_failures_and_nkscan_output_reach_the_light_trace(switchable, tmp_path):
    from nkcolor_webui.services.scan_service import ScanJob
    from nkcolor_webui.work_queue import PriorityWorkQueue, WorkPriority

    path = Path(perf_trace.switch(True, log_folder=tmp_path)["path"])
    queue = PriorityWorkQueue(workers=1)

    def broken(_context):
        raise RuntimeError("the preview source is missing")

    future = queue.submit("edit-preview", WorkPriority.INTERACTIVE, broken)
    with pytest.raises(RuntimeError):
        future.result(timeout=5)
    queue.shutdown()
    ScanJob(object(), tmp_path / "library")._append("NKSCAN_PROGRESS phase=scan bytes=10 total=20\n")
    perf_trace.switch(False)
    text = path.read_text()
    assert "END    work edit-preview" in text and "RuntimeError: the preview source is missing" in text
    assert '"line":"NKSCAN_PROGRESS phase=scan bytes=10 total=20"' in text


def test_the_colour_library_writes_its_steps_and_lock_waits(switchable, tmp_path):
    """User request (2026-11-18): more advanced tracing. The colour library's
    hooks (nkcolor.trace_hooks) write while the trace is on, and are no-ops
    when it is off."""
    import threading
    from nkcolor import trace_hooks

    path = Path(perf_trace.switch(True, level=perf_trace.LIGHT, log_folder=tmp_path)["path"])
    assert trace_hooks.active()
    with trace_hooks.span("headroom.grid", step=6) as traced:
        traced["pixels"] = 10
    lock = trace_hooks.TracedLock("scan-disk-reads")
    lock.acquire()
    waiter = threading.Thread(target=lambda: (lock.acquire(), lock.release()))
    waiter.start()
    time.sleep(0.05)
    lock.release()
    waiter.join()
    perf_trace.switch(False)
    assert not trace_hooks.active()
    with trace_hooks.span("after.off"):
        pass
    text = path.read_text()
    assert "START  headroom.grid" in text and '"pixels":10' in text
    assert "lock.wait" in text and "scan-disk-reads" in text
    assert "after.off" not in text
