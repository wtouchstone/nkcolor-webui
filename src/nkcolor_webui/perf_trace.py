"""Verbose performance trace (user request, 2026-11-04).

The user asked for one Windows build that records the start and end of every
separate step, so one run explains a slow roll open. The trace is off unless
``NKCOLOR_TRACE=1`` is set or the server starts with ``--trace``. When it is
on, it writes one file, ``nkcolor-trace-<date>-<time>.log``, beside the
server log. Each start keeps its own file, so the next start does not delete
it.

The trace has two levels. The light level holds:

- START and END of every HTTP request and every work task, with the error
  of a task that fails;
- every record of the ``nkcolor`` and ``nkcolor_webui`` loggers, so the
  scanner lifecycle lines, failures and warnings are in the trace too;
- every nkscan output line of a scanner job;
- a stack sample of every busy thread ``SAMPLE_HZ`` times a second, with
  the process CPU time, summarized every ``SUMMARY_SECONDS``;
- the browser's own events, sent to ``/api/trace``.

The full level adds START and END of every function and method in the
``nkcolor`` and ``nkcolor_webui`` packages that takes ``MIN_MS`` or longer.
A shorter call is counted in the summaries only. A call that runs longer
than ``OPEN_SECONDS`` shows its START while it still runs.

``switch`` turns the trace on or off while the server runs (user request,
2026-11-10: "dynamic trace logs you can flip on for live debugging"). Each
switch on starts a new file, and a switch off closes the file. The light
level can be switched at any time. The full level replaces every package
function with a timing wrapper, and the server can only do that safely when
it starts: a callback, thread target or stored bound method that the server
took before the switch keeps the old function, and one taken during the
trace keeps the wrapper after it. So the full level is only available when
the server started with the trace on. Those wrappers then stay for the life
of the process; while the trace is off or light, each one only checks the
trace and calls the original function. A server that started without the
trace has no wrappers at all.

Line format: milliseconds since the trace started, thread, kind, name, then
the duration and a JSON object where they apply.
"""

from __future__ import annotations

import atexit
import collections
from contextlib import contextmanager
import functools
import importlib
import inspect
import itertools
import json
import os
from pathlib import Path
import pkgutil
import platform
import sys
import threading
import time
import types
import logging
from typing import Dict, Iterable, List, Optional

#: A call shorter than this is counted, not written.
MIN_MS = 1.0
#: A call that runs longer than this shows its START while it still runs.
OPEN_SECONDS = 1.0
SAMPLE_HZ = 20
SUMMARY_SECONDS = 15.0
#: Stack frames kept for each sample, innermost first.
SAMPLE_DEPTH = 14
#: Trace levels. ``full`` adds the per-function timing to ``light``.
LIGHT = "light"
FULL = "full"
LEVELS = (LIGHT, FULL)
#: A trace switched on while the server runs turns itself off after this many
#: minutes, unless the request names another limit. A trace that someone
#: forgets grows without limit, so the default is long enough for one live
#: problem and short enough that a forgotten trace cannot fill the disk.
#: A trace turned on when the server starts has no time limit.
DEFAULT_MINUTES = 30
#: The loggers whose records the trace copies.
LOGGERS = ("nkcolor", "nkcolor_webui")
#: Packages whose functions are timed.
PACKAGES = ("nkcolor", "nkcolor_webui")
#: Modules not timed: this module, the log writers, the route models, which
#: only check request and response fields, and the routes, which the HTTP
#: spans time and whose dispatcher picks handlers by identity.
EXCLUDED_MODULES = (
    "nkcolor_webui.perf_trace",
    "nkcolor_webui.status_logging",
    "nkcolor_webui.runtime_logging",
    "nkcolor_webui.models",
    "nkcolor_webui.routes",
)
#: A thread whose innermost Python frame is one of these waits; it is idle.
IDLE_FUNCTIONS = frozenset({
    "wait", "select", "poll", "accept", "readinto", "recv_into", "_recv_into",
    "get", "_wait_for_tstate_lock", "serve_forever", "sleep", "readline",
    "_read_status", "read", "recv", "join",
})

_TRACER: Optional["Tracer"] = None
#: The trace file of this process that was written last, on or off.
_LAST_PATH: Optional[Path] = None
#: True when the package functions have their timing wrappers.
_INSTRUMENTED = False
#: Serializes start, stop and switch.
_CONTROL = threading.RLock()
_TIMER: Optional[threading.Timer] = None


def enabled() -> bool:
    return _TRACER is not None


def trace_path() -> Optional[Path]:
    return None if _TRACER is None else _TRACER.path


def last_trace_path() -> Optional[Path]:
    """The current trace file, or the last one of this process when off."""
    return _LAST_PATH


def full_available() -> bool:
    """True when the full level can be switched on (see the module notes)."""
    return _INSTRUMENTED


def status() -> dict:
    """Describe the trace for the status route."""
    tracer = _TRACER
    return {
        "on": tracer is not None,
        "path": "" if tracer is None else str(tracer.path),
        "level": "" if tracer is None else tracer.level,
        "ends_at": None if tracer is None else tracer.ends_at,
        "full_available": _INSTRUMENTED,
    }


class _Frame:
    __slots__ = ("id", "name", "start", "fields", "written", "error", "thread")

    def __init__(self, ident: int, name: str, start: float, fields, thread: str):
        self.id = ident
        self.name = name
        self.start = start
        self.fields = fields
        self.written = False
        self.error = None
        self.thread = thread


def _json(value: object) -> str:
    try:
        return json.dumps(value, separators=(",", ":"), default=str)[:4000]
    except (TypeError, ValueError):
        return json.dumps(str(value)[:4000])


class Tracer:
    """Write trace lines from every thread through one background writer."""

    def __init__(self, path: Path, *, min_ms: float = MIN_MS, level: str = FULL,
                 minutes: Optional[float] = None):
        if level not in LEVELS:
            raise ValueError(f"The trace level must be one of {', '.join(LEVELS)}.")
        self.path = Path(path)
        self.min_ms = float(min_ms)
        self.level = level
        #: True when the function wrappers write their calls.
        self.timing = level == FULL
        self.origin = time.perf_counter()
        self.wall_origin = time.time()
        #: The wall time, in seconds, when the time limit ends the trace.
        self.ends_at = None if not minutes else self.wall_origin + float(minutes) * 60.0
        self.closed = False
        self.lock = threading.Lock()
        self.pending: List[str] = []
        self.local = threading.local()
        self.stacks: Dict[int, tuple] = {}
        self.ids = itertools.count(1)
        self.stats: Dict[str, List[float]] = {}
        self.samples: collections.Counter = collections.Counter()
        self.stopping = threading.Event()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open("w", encoding="utf-8")
        self.writer = threading.Thread(target=self._write_loop, name="nkcolor-trace-writer", daemon=True)
        self.sampler = threading.Thread(target=self._sample_loop, name="nkcolor-trace-sampler", daemon=True)
        self.writer.start()
        self.sampler.start()

    # Lines ---------------------------------------------------------------

    def _ms(self, moment: float) -> float:
        return (moment - self.origin) * 1000.0

    def _put(self, moment: float, thread: str, kind: str, name: str, rest: str = "") -> None:
        if self.closed:
            # A span that began before the trace closed ends here unwritten
            return
        line = f"{self._ms(moment):12.3f} {thread[:28]:<28} {kind:<6} {name}"
        self.pending.append(line + (" " + rest if rest else "") + "\n")

    def text(self, kind: str, name: str, body: str, *, thread: str, epoch: float) -> None:
        """Write one line of plain text, such as a log record, at a wall time."""
        rest = str(body).rstrip("\n").replace("\n", "\n" + " " * 8)
        with self.lock:
            self._put(self.origin + (epoch - self.wall_origin), thread, kind, name, rest)

    def _start_line(self, frame: _Frame) -> None:
        frame.written = True
        rest = f"#{frame.id}"
        if frame.fields:
            rest += " " + _json(frame.fields)
        self._put(frame.start, frame.thread, "START", frame.name, rest)

    def _write_open(self, frames: Iterable[_Frame]) -> None:
        for frame in frames:
            if not frame.written:
                self._start_line(frame)

    def write(self, kind: str, name: str, fields: Optional[dict] = None, *, thread: Optional[str] = None,
              moment: Optional[float] = None) -> None:
        with self.lock:
            self._put(
                time.perf_counter() if moment is None else moment,
                thread or threading.current_thread().name, kind, name,
                _json(fields) if fields else "",
            )

    # Spans ---------------------------------------------------------------

    def _stack(self) -> list:
        stack = getattr(self.local, "stack", None)
        if stack is None:
            stack = []
            self.local.stack = stack
            current = threading.current_thread()
            with self.lock:
                self.stacks[threading.get_ident()] = (current.name, stack)
        return stack

    def begin(self, name: str, fields=None, *, always: bool = False) -> _Frame:
        stack = self._stack()
        frame = _Frame(next(self.ids), name, time.perf_counter(), fields, threading.current_thread().name)
        stack.append(frame)
        if always:
            with self.lock:
                self._write_open(stack)
        return frame

    def end(self, frame: _Frame, fields=None) -> float:
        now = time.perf_counter()
        stack = self._stack()
        if stack and stack[-1] is frame:
            stack.pop()
        elif frame in stack:
            stack.remove(frame)
        elapsed = (now - frame.start) * 1000.0
        with self.lock:
            totals = self.stats.get(frame.name)
            if totals is None:
                totals = self.stats[frame.name] = [0, 0.0, 0.0]
            totals[0] += 1
            totals[1] += elapsed
            totals[2] = max(totals[2], elapsed)
            if not frame.written and (elapsed >= self.min_ms or frame.error):
                self._write_open(stack)
                self._start_line(frame)
            if frame.written:
                rest = f"#{frame.id} {elapsed:.3f}ms"
                extra = dict(fields or {})
                if frame.error:
                    extra["error"] = frame.error
                if extra:
                    rest += " " + _json(extra)
                self._put(now, frame.thread, "END", frame.name, rest)
        return elapsed

    # Background threads -------------------------------------------------

    def _write_loop(self) -> None:
        while not self.stopping.wait(0.25):
            self.flush()
        self.flush()

    def flush(self) -> None:
        with self.lock:
            lines, self.pending = self.pending, []
        if lines:
            try:
                self.stream.writelines(lines)
                self.stream.flush()
            except (OSError, ValueError):
                pass

    def _sample_loop(self) -> None:
        interval = 1.0 / SAMPLE_HZ
        skip = {self.writer.ident, threading.get_ident()}
        last_summary = time.perf_counter()
        last_open = last_summary
        cpu = time.process_time()
        while not self.stopping.wait(interval):
            names = {thread.ident: thread.name for thread in threading.enumerate()}
            for ident, frame in sys._current_frames().items():
                if ident in skip:
                    continue
                stack = []
                depth = 0
                while frame is not None and len(stack) < SAMPLE_DEPTH and depth < 200:
                    code = frame.f_code
                    if not code.co_filename.endswith("perf_trace.py"):
                        stack.append(f"{os.path.basename(code.co_filename)}:{code.co_name}:{frame.f_lineno}")
                    frame = frame.f_back
                    depth += 1
                if not stack or stack[0].split(":")[1] in IDLE_FUNCTIONS:
                    continue
                self.samples[(_thread_kind(names.get(ident, "?")), tuple(stack))] += 1
            now = time.perf_counter()
            if now - last_open >= 0.5:
                last_open = now
                self._write_long_open(now)
            if now - last_summary >= SUMMARY_SECONDS:
                used = time.process_time()
                self.summary(now - last_summary, used - cpu)
                last_summary, cpu = now, used

    def _write_long_open(self, now: float) -> None:
        with self.lock:
            for _name, stack in list(self.stacks.values()):
                frames = list(stack)
                for index, frame in enumerate(frames):
                    if not frame.written and now - frame.start >= OPEN_SECONDS:
                        self._write_open(frames[: index + 1])

    def summary(self, window: float, cpu_seconds: float) -> None:
        """Write the busy stacks, the slowest functions, and the CPU use."""
        with self.lock:
            samples, self.samples = self.samples, collections.Counter()
            stats, self.stats = self.stats, {}
        lines = [
            f"window {window:.1f}s cpu {cpu_seconds:.2f}s ({100.0 * cpu_seconds / max(window, 1e-6):.0f}% of one core)"
            f" threads {threading.active_count()}{_memory_text()}",
        ]
        for (kind, stack), count in samples.most_common(30):
            lines.append(f"  {count:5d} samples ~{count * 1000.0 / SAMPLE_HZ:8.0f}ms {kind}: " + " < ".join(stack))
        ranked = sorted(stats.items(), key=lambda item: item[1][1], reverse=True)[:60]
        for name, (count, total, longest) in ranked:
            lines.append(f"  calls {int(count):7d} total {total:10.1f}ms max {longest:9.1f}ms {name}")
        with self.lock:
            self._put(time.perf_counter(), "nkcolor-trace-sampler", "SUMMARY", "begin")
            self.pending.extend(line + "\n" for line in lines)
            self._put(time.perf_counter(), "nkcolor-trace-sampler", "SUMMARY", "end")

    def close(self) -> None:
        if self.stopping.is_set():
            return
        self.summary(0.0, 0.0)
        self.stopping.set()
        self.writer.join(timeout=2.0)
        self.sampler.join(timeout=2.0)
        self.flush()
        with self.lock:
            self.closed = True
            self.pending = []
        try:
            self.stream.close()
        except OSError:
            pass


def _thread_kind(name: str) -> str:
    if "process_request_thread" in name:
        return "http-request"
    return name.rstrip("0123456789").rstrip("-_ ") or name


def _memory_text() -> str:
    try:
        import psutil  # type: ignore

        info = psutil.Process().memory_info()
        return f" rss {info.rss / 1048576:.0f}MB"
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = Counters()
            counters.cb = ctypes.sizeof(Counters)
            # The process handle is pointer-sized; the default int return
            # cut it on 64-bit Windows, so no memory was written (2026-11-05)
            kernel32 = ctypes.WinDLL("kernel32")
            psapi = ctypes.WinDLL("psapi")
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD)
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            process = kernel32.GetCurrentProcess()
            text = ""
            if psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
                text = f" working-set {counters.WorkingSetSize / 1048576:.0f}MB page-faults {counters.PageFaultCount}"

            class IoCounters(ctypes.Structure):
                _fields_ = [(name, ctypes.c_ulonglong) for name in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            io = IoCounters()
            kernel32.GetProcessIoCounters.argtypes = (wintypes.HANDLE, ctypes.POINTER(IoCounters))
            kernel32.GetProcessIoCounters.restype = wintypes.BOOL
            if kernel32.GetProcessIoCounters(process, ctypes.byref(io)):
                # Totals since the process started; file reads through a
                # mapping show as page faults, not here
                text += (f" io-read {io.ReadTransferCount / 1048576:.0f}MB/{io.ReadOperationCount}"
                         f" io-write {io.WriteTransferCount / 1048576:.0f}MB")
            if text:
                return text
        except Exception:
            pass
    try:
        import resource

        return f" max-rss {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576:.0f}MB"
    except Exception:
        return ""


# Public helpers ----------------------------------------------------------

@contextmanager
def span(name: str, /, **fields):
    """Time one step. START and END are always written."""
    tracer = _TRACER
    if tracer is None:
        yield None
        return
    frame = tracer.begin(name, fields or None, always=True)
    result: Dict[str, object] = {}
    try:
        yield result
    except BaseException as error:
        frame.error = f"{type(error).__name__}: {error}"[:300]
        raise
    finally:
        tracer.end(frame, result or None)


def event(name: str, /, **fields) -> None:
    """Write one point event."""
    if _TRACER is not None:
        _TRACER.write("EVENT", name, fields or None)


def client_events(events: Iterable[dict]) -> int:
    """Write events the browser sent. Each has ``epoch`` ms and ``ms`` length."""
    tracer = _TRACER
    if tracer is None:
        return 0
    count = 0
    with tracer.lock:
        for item in events:
            if not isinstance(item, dict):
                continue
            try:
                epoch = float(item.get("epoch", 0.0)) / 1000.0
            except (TypeError, ValueError):
                epoch = time.time()
            moment = tracer.origin + (epoch - tracer.wall_origin)
            source = str(item.get("source", "browser"))[:20]
            kind = str(item.get("kind", "event"))[:12]
            name = str(item.get("name", "?"))[:300]
            fields = {k: v for k, v in item.items() if k not in ("epoch", "source", "kind", "name")}
            tracer._put(moment, source, "CLIENT", f"{kind} {name}", _json(fields))
            count += 1
    return count


class _LogHandler(logging.Handler):
    """Copy every log record into the trace while it is on."""

    _formatter = logging.Formatter()

    def emit(self, record: logging.LogRecord) -> None:
        tracer = _TRACER
        if tracer is None:
            return
        try:
            message = record.getMessage()
            if record.exc_info:
                message += "\n" + self._formatter.formatException(record.exc_info)
            tracer.text(
                "LOG", f"{record.levelname} {record.name}", message,
                thread=record.threadName or "?", epoch=record.created,
            )
        except Exception:
            # The trace must never break the code that logs
            pass


_LOG_HANDLER = _LogHandler()


def _attach_log_handler() -> None:
    for name in LOGGERS:
        logger = logging.getLogger(name)
        if _LOG_HANDLER not in logger.handlers:
            logger.addHandler(_LOG_HANDLER)


def _detach_log_handler() -> None:
    for name in LOGGERS:
        logging.getLogger(name).removeHandler(_LOG_HANDLER)


# Function timing --------------------------------------------------------

def _wrap(function, name: str):
    """Time a function while the trace is on at the full level.

    The wrapper reads the current trace on each call, so it keeps working
    across a switch off and on, and it calls the function directly while the
    trace is off or light.
    """

    @functools.wraps(function)
    def traced(*args, **kwargs):
        tracer = _TRACER
        if tracer is None or not tracer.timing:
            return function(*args, **kwargs)
        frame = tracer.begin(name)
        try:
            return function(*args, **kwargs)
        except BaseException as error:
            frame.error = type(error).__name__
            raise
        finally:
            tracer.end(frame)

    traced.__nkcolor_traced__ = function
    return traced


def _timed_attribute(value) -> bool:
    return isinstance(value, types.FunctionType) and not hasattr(value, "__nkcolor_traced__")


def _skip_name(name: str) -> bool:
    return name.startswith("__") and name not in ("__init__", "__call__")


def _modules(packages: Iterable[str]) -> List[types.ModuleType]:
    """Import every module of the packages, so lazy imports are timed too."""
    found = []
    for package_name in packages:
        try:
            package = importlib.import_module(package_name)
        except Exception as error:  # a missing optional package
            event("trace.import-failed", module=package_name, error=str(error))
            continue
        found.append(package)
        for info in pkgutil.walk_packages(package.__path__, package_name + "."):
            name = info.name
            if name.endswith(".__main__") or any(name == item or name.startswith(item + ".") for item in EXCLUDED_MODULES):
                continue
            try:
                found.append(importlib.import_module(name))
            except Exception as error:  # optional dependencies stay optional
                event("trace.import-failed", module=name, error=f"{type(error).__name__}: {error}"[:300])
    return found


def instrument(packages: Iterable[str] = PACKAGES) -> int:
    """Time every function and method defined in the packages."""
    if _TRACER is None:
        return 0
    replaced: Dict[int, tuple] = {}
    methods = 0
    modules = [
        module for module in _modules(packages)
        if not any(module.__name__ == item or module.__name__.startswith(item + ".") for item in EXCLUDED_MODULES)
    ]
    for module in modules:
        for attribute, value in list(vars(module).items()):
            if _skip_name(attribute):
                continue
            if _timed_attribute(value) and value.__module__ == module.__name__:
                wrapped = _wrap(value, f"{module.__name__}.{value.__qualname__}")
                setattr(module, attribute, wrapped)
                replaced[id(value)] = (value, wrapped)
            elif inspect.isclass(value) and value.__module__ == module.__name__:
                methods += _instrument_class(value, module.__name__)
    # ``from x import f`` copies: point them at the timed function too
    for module in list(sys.modules.values()):
        name = getattr(module, "__name__", "")
        if not any(name == item or name.startswith(item + ".") for item in packages):
            continue
        for attribute, value in list(vars(module).items()):
            pair = replaced.get(id(value))
            if pair is not None and pair[0] is value:
                setattr(module, attribute, pair[1])
    return len(replaced) + methods


def _instrument_class(cls, module_name: str) -> int:
    count = 0
    for attribute, value in list(vars(cls).items()):
        if _skip_name(attribute):
            continue
        name = f"{module_name}.{cls.__qualname__}.{attribute}"
        try:
            if isinstance(value, staticmethod) and _timed_attribute(value.__func__):
                setattr(cls, attribute, staticmethod(_wrap(value.__func__, name)))
            elif isinstance(value, classmethod) and _timed_attribute(value.__func__):
                setattr(cls, attribute, classmethod(_wrap(value.__func__, name)))
            elif _timed_attribute(value):
                setattr(cls, attribute, _wrap(value, name))
            else:
                continue
            count += 1
        except (AttributeError, TypeError):
            # A class that refuses new attributes stays untimed
            pass
    return count


def _new_path(log_folder: Path) -> Path:
    """Name a new trace file. A second start in the same second gets a suffix."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = Path(log_folder) / f"nkcolor-trace-{stamp}.log"
    count = 2
    while path.exists():
        path = Path(log_folder) / f"nkcolor-trace-{stamp}-{count}.log"
        count += 1
    return path


def start(log_folder: Path, *, level: str = FULL, minutes: Optional[float] = None,
          packages: Iterable[str] = PACKAGES) -> Path:
    """Turn the trace on, describe the machine, and time the packages.

    The full level wraps the package functions the first time it starts. Only
    the server start calls it at that level (see the module notes).
    """
    global _TRACER, _LAST_PATH, _INSTRUMENTED, _TIMER
    with _CONTROL:
        if _TRACER is not None:
            return _TRACER.path
        tracer = Tracer(_new_path(log_folder), level=level, minutes=minutes)
        _TRACER = tracer
        _LAST_PATH = tracer.path
        _attach_log_handler()
        _install_library_hooks()
        if minutes:
            _TIMER = threading.Timer(float(minutes) * 60.0, _time_limit, (tracer,))
            _TIMER.name = "nkcolor-trace-time-limit"
            _TIMER.daemon = True
            _TIMER.start()
        _describe(level, minutes)
        if level == FULL and not _INSTRUMENTED:
            with span("trace.instrument") as result:
                result["functions"] = instrument(packages)
            _INSTRUMENTED = True
        return tracer.path


def stop(reason: str = "request") -> Optional[Path]:
    """Turn the trace off and close its file. Return the closed file."""
    global _TRACER, _TIMER
    with _CONTROL:
        tracer = _TRACER
        if tracer is None:
            return None
        tracer.write("EVENT", "trace.stop", {"reason": reason})
        _TRACER = None
        _detach_log_handler()
        _remove_library_hooks()
        if _TIMER is not None:
            _TIMER.cancel()
            _TIMER = None
        tracer.close()
        return tracer.path


def _install_library_hooks() -> None:
    """Let the colour library write its own steps (``nkcolor.trace_hooks``):
    disk reads, lock waits, the headroom grid (2026-11-18)."""
    try:
        from nkcolor import trace_hooks
    except Exception:
        return
    trace_hooks.install(span, event)


def _remove_library_hooks() -> None:
    try:
        from nkcolor import trace_hooks
    except Exception:
        return
    trace_hooks.install(None, None)


#: A marker file beside the server log: the next server start turns the
#: full trace on (user request, 2026-11-18: "add more advanced tracing").
NEXT_START_FILE = "trace-full-next-start.json"


def request_full_next_start(log_folder: Path) -> Path:
    """Ask the next server start for the full trace level."""
    path = Path(log_folder) / NEXT_START_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"level": FULL, "asked": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
    return path


def full_next_start(log_folder: Optional[Path]) -> bool:
    return log_folder is not None and (Path(log_folder) / NEXT_START_FILE).is_file()


def take_full_next_start(log_folder: Path) -> bool:
    """True once when a full trace was asked for this start; the marker goes."""
    path = Path(log_folder) / NEXT_START_FILE
    if not path.is_file():
        return False
    try:
        path.unlink()
    except OSError:
        pass
    return True


@atexit.register
def _close_at_exit() -> None:
    stop("exit")


def _time_limit(tracer: Tracer) -> None:
    with _CONTROL:
        if _TRACER is tracer:
            stop("time limit")


def switch(on: bool, *, level: str = LIGHT, minutes: Optional[float] = DEFAULT_MINUTES,
           log_folder: Optional[Path] = None) -> dict:
    """Turn the trace on or off while the server runs, and describe it.

    On always starts a new file, and closes the current one first. The full
    level needs the wrappers from a server start with the trace on.
    """
    with _CONTROL:
        if not on:
            stop("request")
            return status()
        if level not in LEVELS:
            raise ValueError(f"The trace level must be one of {', '.join(LEVELS)}.")
        if log_folder is None:
            if _LAST_PATH is not None:
                log_folder = _LAST_PATH.parent
            else:
                from .runtime_logging import default_log_path

                log_folder = default_log_path().parent
        if level == FULL and not _INSTRUMENTED:
            # The full level times every function, which only a server start
            # can set up: ask the next start for it, and run the light level now
            request_full_next_start(log_folder)
            level = LIGHT
        stop("restart")
        start(log_folder, level=level, minutes=minutes)
        return {**status(), "full_next_start": full_next_start(log_folder)}


def _describe(level: str, minutes: Optional[float]) -> None:
    event(
        "trace.start",
        level=level,
        minutes=minutes,
        wall_time=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        epoch=_TRACER.wall_origin,
        platform=platform.platform(),
        machine=platform.machine(),
        processor=platform.processor(),
        python=sys.version,
        executable=sys.executable,
        cpu_count=os.cpu_count(),
        argv=sys.argv,
        environment={k: v for k, v in os.environ.items() if k.startswith(("NKCOLOR", "PYTHON"))},
    )


def requested(argv: Iterable[str] = ()) -> bool:
    return os.environ.get("NKCOLOR_TRACE", "").strip() not in ("", "0") or "--trace" in list(argv)


__all__ = (
    "DEFAULT_MINUTES", "FULL", "LEVELS", "LIGHT", "MIN_MS", "Tracer", "client_events",
    "enabled", "event", "full_available", "instrument", "last_trace_path", "requested",
    "span", "start", "status", "stop", "switch", "trace_path",
)
