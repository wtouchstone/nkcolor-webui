"""The verbose performance trace (user request, 2026-11-04)."""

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
        setattr(calls, function.__name__, perf_trace._wrap(function, function.__name__, tracer))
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
