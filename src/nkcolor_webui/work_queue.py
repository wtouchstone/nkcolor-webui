"""Small priority worker pool for image and background work."""

from __future__ import annotations

from concurrent.futures import Future
from collections import deque
from dataclasses import dataclass, field
from enum import IntEnum
import heapq
import itertools
import threading
import time
import uuid
from typing import Callable, Dict, Optional

from . import perf_trace


def worker_limits(available_workers: int, requested_workers: Optional[int] = None) -> tuple[int, int]:
    """Return total and background worker limits for image work."""
    available = max(2, int(available_workers))
    requested = min(8, available) if requested_workers is None else int(requested_workers)
    workers = min(max(2, requested), available)
    # Four concurrent image operations saturated the measured ten-core Mac.
    # Keep the remaining workers available for the active image and requests.
    background = max(1, min(4, workers - 1))
    return workers, background


# A failure leaves the work status after 30 minutes. That is long enough for
# the user to step away during a long scan or export and still see what went
# wrong on return. It is short enough that a failure from earlier work does
# not stay on screen for the rest of the session.
FAILURE_MAX_AGE_S = 30 * 60.0


class WorkPriority(IntEnum):
    IMMEDIATE = 0
    INTERACTIVE = 10
    VISIBLE = 30
    THUMBNAIL = 60
    BACKGROUND = 100
    INTEGRITY = 120


@dataclass(order=True)
class _Task:
    priority: int
    sequence: int
    id: str = field(compare=False)
    name: str = field(compare=False)
    category: str = field(compare=False)
    function: Callable[["WorkContext"], object] = field(compare=False)
    future: Future = field(compare=False)
    key: Optional[str] = field(compare=False, default=None)
    group: Optional[str] = field(compare=False, default=None)
    queued_at: float = field(compare=False, default_factory=time.monotonic)


class WorkContext:
    def __init__(self, queue: "PriorityWorkQueue", task_id: str):
        self._queue = queue
        self.task_id = task_id

    def progress(self, value: Optional[float], detail: str = "") -> None:
        self._queue.update_progress(self.task_id, value, detail)

    @property
    def cancelled(self) -> bool:
        return self._queue.cancelled(self.task_id)


class PriorityWorkQueue:
    """Run bounded work by priority and expose a compact status snapshot."""

    def __init__(
        self,
        workers: int = 2,
        group_limits: Optional[Dict[str, int]] = None,
        event: Optional[Callable[[str, Dict[str, object]], None]] = None,
        *,
        failure_max_age_s: float = FAILURE_MAX_AGE_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.workers = max(1, int(workers))
        self.group_limits = {
            str(name): max(1, int(limit)) for name, limit in (group_limits or {}).items()
        }
        self.event = event
        self.condition = threading.Condition()
        self.sequence = itertools.count()
        self.pending = []
        self.active: Dict[str, Dict[str, object]] = {}
        self.tasks: Dict[str, _Task] = {}
        self.keys: Dict[str, Future] = {}
        self.active_groups: Dict[str, int] = {}
        # Each entry is (recorded_at, work key, status record). The status
        # record is what the work status shows; the time and the key decide
        # when the failure no longer applies.
        self.failures = deque(maxlen=8)
        self.failure_max_age_s = float(failure_max_age_s)
        self.clock = clock
        self.stopping = False
        self.threads = [
            threading.Thread(target=self._worker, name=f"nkcolor-work-{index + 1}", daemon=True)
            for index in range(self.workers)
        ]
        for thread in self.threads:
            thread.start()

    def submit(
        self,
        name: str,
        priority: WorkPriority,
        function: Callable[[WorkContext], object],
        *,
        category: str = "work",
        key: Optional[str] = None,
        group: Optional[str] = None,
    ) -> Future:
        with self.condition:
            if self.stopping:
                raise RuntimeError("the work queue is stopped")
            if key and key in self.keys:
                future = self.keys[key]
                reused = next(
                    (task for task in self.tasks.values() if task.future is future),
                    None,
                )
                if reused is not None:
                    self._event("work.reused", self._task_details(reused))
                return future
            future = Future()
            task = _Task(
                int(priority),
                next(self.sequence),
                uuid.uuid4().hex[:12],
                str(name),
                str(category),
                function,
                future,
                str(key) if key else None,
                str(group) if group else None,
            )
            self.tasks[task.id] = task
            if task.key:
                self.keys[task.key] = future
            heapq.heappush(self.pending, task)
            self.condition.notify()
        self._event("work.queued", self._task_details(task))
        perf_trace.event("work.queued", task=task.name, key=task.key, queued=len(self.pending))
        return future

    def run(self, name: str, priority: WorkPriority, function, **options):
        return self.submit(name, priority, function, **options).result()

    def update_progress(self, task_id: str, value: Optional[float], detail: str = "") -> None:
        with self.condition:
            item = self.active.get(task_id)
            if item is None:
                return
            item["progress"] = None if value is None else max(0.0, min(1.0, float(value)))
            if detail:
                item["detail"] = str(detail)[:160]

    def record_failure(self, name: str, error: object, category: str = "work") -> None:
        """Keep a completed failure visible after it leaves the active queue."""
        with self.condition:
            self._add_failure(None, {
                "id": uuid.uuid4().hex[:12],
                "name": str(name),
                "category": str(category),
                "priority": int(WorkPriority.BACKGROUND),
                "group": None,
                "error": str(error),
                "elapsed_ms": 0.0,
            })

    def dismiss_failure(self, failure_id: str) -> bool:
        """Remove one failure from the work status. Return whether it was there."""
        with self.condition:
            kept = [entry for entry in self.failures if entry[2]["id"] != str(failure_id)]
            removed = len(kept) != len(self.failures)
            self.failures = deque(kept, maxlen=self.failures.maxlen)
        return removed

    def clear_failures(self) -> int:
        """Remove every failure from the work status. Return how many it removed."""
        with self.condition:
            count = len(self.failures)
            self.failures.clear()
        return count

    def cancelled(self, task_id: str) -> bool:
        with self.condition:
            task = self.tasks.get(task_id)
            return task is None or task.future.cancelled()

    def snapshot(self, queued_limit: int = 12) -> Dict[str, object]:
        now = time.monotonic()
        with self.condition:
            active = [dict(item) for item in self.active.values()]
            queued = sorted(self.pending)[:queued_limit]
            self._prune_failures()
            failed = [dict(entry[2]) for entry in self.failures]
        for item in active:
            item["elapsed_ms"] = round((now - float(item.pop("started_at"))) * 1000.0, 1)
        return {
            "workers": self.workers,
            "active": active,
            "queued": [
                {
                    "id": task.id,
                    "name": task.name,
                    "category": task.category,
                    "priority": task.priority,
                    "wait_ms": round((now - task.queued_at) * 1000.0, 1),
                }
                for task in queued
                if not task.future.cancelled()
            ],
            "queued_count": sum(1 for task in self.pending if not task.future.cancelled()),
            "failed": failed,
        }

    def shutdown(self, wait: bool = True, cancel_pending: bool = True) -> None:
        with self.condition:
            self.stopping = True
            if cancel_pending:
                for task in self.pending:
                    task.future.cancel()
                    self._remove_task(task)
                self.pending.clear()
            self.condition.notify_all()
        if wait:
            for thread in self.threads:
                thread.join()

    def _event(self, name: str, details: Dict[str, object]) -> None:
        if self.event:
            try:
                self.event(name, details)
            except Exception:
                # Diagnostics must never stop submitted work.
                pass

    @staticmethod
    def _task_details(task: _Task) -> Dict[str, object]:
        return {
            "id": task.id,
            "name": task.name,
            "category": task.category,
            "priority": task.priority,
            "group": task.group,
        }

    def _runnable_task(self) -> Optional[_Task]:
        blocked = []
        selected = None
        while self.pending:
            task = heapq.heappop(self.pending)
            if task.future.cancelled():
                self._remove_task(task)
                continue
            limit = self.group_limits.get(task.group or "")
            if limit is None or self.active_groups.get(task.group or "", 0) < limit:
                selected = task
                break
            blocked.append(task)
        for task in blocked:
            heapq.heappush(self.pending, task)
        return selected

    def _add_failure(self, key: Optional[str], record: Dict[str, object]) -> None:
        """Record one failure. Hold the condition lock when you call this."""
        self._prune_failures()
        self.failures.append((self.clock(), key, record))

    def _prune_failures(self) -> None:
        """Drop failures older than the age limit. Hold the condition lock."""
        oldest = self.clock() - self.failure_max_age_s
        while self.failures and self.failures[0][0] < oldest:
            self.failures.popleft()

    def _clear_resolved_failures(self, task: _Task) -> None:
        """Drop earlier failures that a successful task makes obsolete.

        A failure no longer applies when the same work later succeeds. The
        same work has the same work key or the same name. The name match also
        covers work whose key carries a version, such as a thumbnail that
        failed for one edit and then succeeded for the next edit. Hold the
        condition lock when you call this.
        """
        kept = [
            entry
            for entry in self.failures
            if not ((task.key and entry[1] == task.key) or entry[2]["name"] == task.name)
        ]
        if len(kept) != len(self.failures):
            self.failures = deque(kept, maxlen=self.failures.maxlen)

    def _remove_task(self, task: _Task) -> None:
        self.tasks.pop(task.id, None)
        if task.key and self.keys.get(task.key) is task.future:
            self.keys.pop(task.key, None)

    def _worker(self) -> None:
        while True:
            with self.condition:
                task = self._runnable_task()
                while task is None and not self.stopping:
                    self.condition.wait()
                    task = self._runnable_task()
                if task is None and self.stopping:
                    return
                if not task.future.set_running_or_notify_cancel():
                    self._remove_task(task)
                    continue
                started = time.monotonic()
                self.active[task.id] = {
                    **self._task_details(task),
                    "progress": None,
                    "detail": "",
                    "started_at": started,
                }
                if task.group:
                    self.active_groups[task.group] = self.active_groups.get(task.group, 0) + 1
            self._event(
                "work.started",
                {
                    **self._task_details(task),
                    "wait_ms": round((started - task.queued_at) * 1000.0, 1),
                },
            )
            try:
                with perf_trace.span(
                    f"work {task.name}", key=task.key, category=task.category, group=task.group,
                    priority=task.priority, wait_ms=round((started - task.queued_at) * 1000.0, 1),
                ):
                    result = task.function(WorkContext(self, task.id))
            except BaseException as error:
                failure: Optional[BaseException] = error
                outcome = {"error": str(error)}
            else:
                failure = None
                outcome = {}
            elapsed_ms = (time.monotonic() - started) * 1000.0
            with self.condition:
                self.active.pop(task.id, None)
                if task.group:
                    remaining = self.active_groups.get(task.group, 1) - 1
                    if remaining > 0:
                        self.active_groups[task.group] = remaining
                    else:
                        self.active_groups.pop(task.group, None)
                if failure is not None:
                    self._add_failure(task.key, {
                        **self._task_details(task),
                        "error": outcome["error"],
                        "elapsed_ms": round(elapsed_ms, 1),
                    })
                else:
                    self._clear_resolved_failures(task)
                self._remove_task(task)
                self.condition.notify_all()
            # Settle the future after the status is updated, so a caller that
            # waits on it sees the finished task in the next snapshot.
            if failure is not None:
                task.future.set_exception(failure)
            else:
                task.future.set_result(result)
            self._event(
                "work.finished",
                {**self._task_details(task), "elapsed_ms": round(elapsed_ms, 1), **outcome},
            )
