import threading
import time

from nkcolor_webui.work_queue import PriorityWorkQueue, WorkPriority, worker_limits


def test_worker_limits_keep_measured_mac_background_parallelism_bounded():
    assert worker_limits(10) == (8, 4)
    assert worker_limits(10, 6) == (6, 4)
    assert worker_limits(4, 8) == (4, 3)
    assert worker_limits(2, 1) == (2, 1)


def test_interactive_work_passes_queued_background_work():
    queue = PriorityWorkQueue(workers=1)
    release = threading.Event()
    order = []
    first = queue.submit(
        "first",
        WorkPriority.BACKGROUND,
        lambda _context: (release.wait(), order.append("first")),
    )
    while not queue.snapshot()["active"]:
        time.sleep(0.001)
    last = queue.submit("last", WorkPriority.BACKGROUND, lambda _context: order.append("last"))
    immediate = queue.submit(
        "immediate", WorkPriority.IMMEDIATE, lambda _context: order.append("immediate")
    )
    release.set()
    first.result()
    immediate.result()
    last.result()
    queue.shutdown()

    assert order == ["first", "immediate", "last"]


def test_duplicate_work_key_shares_one_future():
    events = []
    queue = PriorityWorkQueue(workers=1, event=lambda name, details: events.append((name, details)))
    release = threading.Event()
    calls = []

    first = queue.submit(
        "thumbnail",
        WorkPriority.THUMBNAIL,
        lambda _context: (release.wait(), calls.append(1), b"image")[-1],
        key="thumb:1",
    )
    second = queue.submit(
        "thumbnail",
        WorkPriority.THUMBNAIL,
        lambda _context: calls.append(2),
        key="thumb:1",
    )
    release.set()

    assert first is second
    assert second.result() == b"image"
    queue.shutdown()
    assert calls == [1]
    assert any(name == "work.reused" and details["name"] == "thumbnail" for name, details in events)
    started = [details for name, details in events if name == "work.started"]
    assert len(started) == 1
    assert started[0]["wait_ms"] >= 0


def test_work_status_reports_active_and_next_tasks():
    queue = PriorityWorkQueue(workers=1)
    release = threading.Event()
    active = queue.submit("open image", WorkPriority.IMMEDIATE, lambda context: release.wait())
    while not queue.snapshot()["active"]:
        time.sleep(0.001)
    queued = queue.submit("thumbnail", WorkPriority.THUMBNAIL, lambda _context: None)

    status = queue.snapshot()
    assert status["active"][0]["name"] == "open image"
    assert status["queued"][0]["name"] == "thumbnail"

    release.set()
    active.result()
    queued.result()
    queue.shutdown()


def test_background_group_leaves_a_worker_for_current_image_work():
    queue = PriorityWorkQueue(workers=2, group_limits={"background": 1})
    release = threading.Event()
    order = []
    first = queue.submit(
        "full scan",
        WorkPriority.BACKGROUND,
        lambda _context: (release.wait(), order.append("full scan")),
        group="background",
    )
    while not queue.snapshot()["active"]:
        time.sleep(0.001)
    second = queue.submit(
        "thumbnail",
        WorkPriority.THUMBNAIL,
        lambda _context: order.append("thumbnail"),
        group="background",
    )
    immediate = queue.submit(
        "current image",
        WorkPriority.IMMEDIATE,
        lambda _context: order.append("current image"),
    )

    immediate.result(timeout=1)
    assert order == ["current image"]
    release.set()
    first.result()
    second.result()
    queue.shutdown()
    assert order == ["current image", "full scan", "thumbnail"]


def test_background_group_can_use_all_but_one_worker():
    queue = PriorityWorkQueue(workers=4, group_limits={"background": 3})
    release = threading.Event()
    futures = [
        queue.submit(
            f"background {index}",
            WorkPriority.BACKGROUND,
            lambda _context: release.wait(),
            group="background",
        )
        for index in range(4)
    ]
    deadline = time.monotonic() + 1
    while len(queue.snapshot()["active"]) < 3 and time.monotonic() < deadline:
        time.sleep(0.001)

    assert len(queue.snapshot()["active"]) == 3
    immediate = queue.submit(
        "current image", WorkPriority.IMMEDIATE, lambda _context: "ready"
    )
    assert immediate.result(timeout=1) == "ready"
    release.set()
    for future in futures:
        future.result(timeout=1)
    queue.shutdown()


def test_shutdown_cancels_work_that_has_not_started():
    queue = PriorityWorkQueue(workers=1)
    release = threading.Event()
    active = queue.submit("active", WorkPriority.BACKGROUND, lambda _context: release.wait())
    while not queue.snapshot()["active"]:
        time.sleep(0.001)
    pending = queue.submit("pending", WorkPriority.BACKGROUND, lambda _context: None)

    queue.shutdown(wait=False)

    assert pending.cancelled()
    release.set()
    active.result(timeout=1)


def test_failed_work_remains_visible_after_it_leaves_the_queue():
    queue = PriorityWorkQueue(workers=1)

    def fail(_context):
        raise RuntimeError("packed TIFF failed")

    future = queue.submit("Prepare frame 1", WorkPriority.BACKGROUND, fail)
    try:
        future.result(timeout=1)
    except RuntimeError:
        pass
    status = queue.snapshot()
    queue.shutdown()

    assert status["active"] == []
    assert status["queued"] == []
    assert status["failed"][-1]["name"] == "Prepare frame 1"
    assert status["failed"][-1]["error"] == "packed TIFF failed"
