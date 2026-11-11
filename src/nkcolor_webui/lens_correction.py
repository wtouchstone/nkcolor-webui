"""Colour fringe correction for the Edit tab "Lens correction" (user request, 2026-11-11).

The correction (``nkcolor.lens_fringe``, which runs in the native core) works
on the picture after Nikon's inversion and CMS and before the output edits.
Each frame is measured at full size, in the background, and the measurement
is kept beside the frame's other app data. Until a measurement is ready the
picture shows without the correction; when it is ready, the frame's
``fringe_version`` goes up and the browser asks for the picture again.

A render request carries the measurement as a token (``_fringe``): the
digest of the measurement itself. The token is part of every stage key after
CMS, so a new measurement gives new previews, and the same measurement on
another request finds the cached result.

The measurement depends on every setting before the correction. When one of
them changes, the frame keeps its last measurement while a new one runs, so
the picture does not lose the correction during an edit.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import logging
from pathlib import Path
import threading
from typing import Callable, Dict, Mapping, Optional, Tuple

import numpy as np

from nkcolor import lens_fringe

from .work_queue import WorkPriority


LOGGER = logging.getLogger(__name__)

#: The per-frame edit field (the Edit tab check box), off by default.
FIELD = "fringe_correction"
#: The render payload key that carries the measurement token.
TOKEN = "_fringe"
FORMAT = "nkcolor-webui-lens-fringe-v1"
CACHE_NAME = "lens-fringe.json"

MEASURING = "measuring"
READY = "ready"
FAILED = "failed"


def requested(payload: Mapping[str, object]) -> bool:
    """Whether a render payload asks for the colour fringe correction."""
    return payload.get(FIELD) is True


def measurement_token(measurement: lens_fringe.FringeMeasurement) -> str:
    encoded = json.dumps(measurement.to_mapping(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()[:24]


class MeasurementStore:
    """Measurements by token. A token is the digest of its measurement, so it
    names the same measurement for every frame and every server state."""

    def __init__(self, limit: int = 512):
        self._limit = int(limit)
        self._lock = threading.Lock()
        self._values: "OrderedDict[str, lens_fringe.FringeMeasurement]" = OrderedDict()

    def register(self, measurement: lens_fringe.FringeMeasurement) -> str:
        token = measurement_token(measurement)
        with self._lock:
            self._values[token] = measurement
            self._values.move_to_end(token)
            while len(self._values) > self._limit:
                self._values.popitem(last=False)
        return token

    def get(self, token: object) -> Optional[lens_fringe.FringeMeasurement]:
        with self._lock:
            return self._values.get(str(token)) if token else None


STORE = MeasurementStore()


def picture_px(editor, shape) -> float:
    """Pixels per 4000 dpi pixel of a picture of ``shape`` rendered by ``editor``.

    A Nikon scan knows its resolution. A plain TIFF does not, and counts as
    4000 dpi. A reduced preview scales by its long side against the scan's.
    """
    dpi = getattr(editor, "scan_dpi", None)
    base = float(dpi) / 4000.0 if dpi else 1.0
    full = getattr(editor, "full_source_shape", None) or shape
    return base * max(int(shape[0]), int(shape[1])) / max(int(full[0]), int(full[1]))


def apply_to(editor, image: np.ndarray, payload: Mapping[str, object]) -> np.ndarray:
    """``image`` with the colour fringe correction the payload's token names.

    No token, or a token this server does not know, leaves the image as it is.
    """
    measurement = STORE.get(payload.get(TOKEN))
    if measurement is None:
        return image
    return lens_fringe.apply(image, measurement, picture_px(editor, image.shape))


@dataclass(frozen=True)
class _Entry:
    scan_hash: str
    render_key: str
    token: str


@dataclass(frozen=True)
class FringeFrame:
    """What the service needs to know about one frame."""

    capture_id: str
    name: str
    scan_hash: str
    cache_path: Path


class FringeService:
    """Measure each frame once per set of render settings, in the background.

    ``render(capture_id, payload)`` returns the frame's full-size picture
    after CMS and its pixels per 4000 dpi pixel. ``changed(capture_id,
    state, measured)`` reports a new state (``MEASURING``, ``READY`` or
    ``FAILED``), and whether a new measurement is ready, so the browser can
    show the state and ask for the picture again.
    """

    def __init__(
        self,
        work_queue,
        render: Callable[[str, Dict[str, object]], Tuple[np.ndarray, float]],
        changed: Callable[[str, str, bool], None],
        store: MeasurementStore = STORE,
    ):
        self.work_queue = work_queue
        self.render = render
        self.changed = changed
        self.store = store
        self._lock = threading.Lock()
        self._latest: Dict[str, _Entry] = {}
        self._wanted: Dict[str, str] = {}
        # A measurement that failed is not tried again for the same settings.
        self._failed: set = set()

    def _load(self, frame: FringeFrame) -> Optional[_Entry]:
        try:
            saved = json.loads(frame.cache_path.read_text())
            if saved.get("format") != FORMAT or saved.get("scan_sha256") != frame.scan_hash:
                return None
            measurement = lens_fringe.FringeMeasurement.from_mapping(saved["measurement"])
            return _Entry(frame.scan_hash, str(saved["render_key"]), self.store.register(measurement))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def latest(self, frame: FringeFrame) -> Optional[_Entry]:
        """The frame's last measurement for its current scan, from memory or disk."""
        with self._lock:
            entry = self._latest.get(frame.capture_id)
        if entry is not None and entry.scan_hash == frame.scan_hash and self.store.get(entry.token):
            return entry
        entry = self._load(frame)
        if entry is not None:
            with self._lock:
                self._latest[frame.capture_id] = entry
        return entry

    def token(
        self,
        frame: FringeFrame,
        render_key: str,
        payload: Mapping[str, object],
        *,
        schedule: bool = True,
        wait: bool = False,
    ) -> Optional[str]:
        """The measurement token to render ``frame`` with.

        The measurement for ``render_key`` when it exists. Otherwise the
        frame's last measurement, and a new measurement in the background
        when ``schedule`` is set. ``wait`` measures now when the frame has
        no measurement at all (export).
        """
        entry = self.latest(frame)
        if entry is not None and entry.render_key == render_key:
            return entry.token
        if wait and entry is None:
            return self._measure(frame, render_key, dict(payload))
        if schedule:
            self._schedule(frame, render_key, dict(payload))
        return None if entry is None else entry.token

    def _schedule(self, frame: FringeFrame, render_key: str, payload: Dict[str, object]) -> None:
        with self._lock:
            if self._wanted.get(frame.capture_id) == render_key:
                return
            if (frame.capture_id, frame.scan_hash, render_key) in self._failed:
                return
            self._wanted[frame.capture_id] = render_key
        self.changed(frame.capture_id, MEASURING, False)

        def work(_context) -> None:
            with self._lock:
                if self._wanted.get(frame.capture_id) != render_key:
                    return  # newer settings replaced this request
            self._measure(frame, render_key, payload)

        self.work_queue.submit(
            f"Measure color fringes {frame.name}",
            WorkPriority.VISIBLE,
            work,
            category="image",
            key=f"lens-fringe:{frame.capture_id}:{render_key}",
            group="background",
        )

    def _measure(self, frame: FringeFrame, render_key: str, payload: Dict[str, object]) -> str:
        try:
            picture, px = self.render(frame.capture_id, payload)
            measurement = lens_fringe.measure(picture, px)
            del picture
        except Exception:
            with self._lock:
                self._failed.add((frame.capture_id, frame.scan_hash, render_key))
                if self._wanted.get(frame.capture_id) == render_key:
                    self._wanted.pop(frame.capture_id, None)
            self.changed(frame.capture_id, FAILED, False)
            raise
        token = self.store.register(measurement)
        entry = _Entry(frame.scan_hash, render_key, token)
        try:
            frame.cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = frame.cache_path.with_suffix(".tmp")
            temporary.write_text(json.dumps({
                "format": FORMAT,
                "scan_sha256": frame.scan_hash,
                "render_key": render_key,
                "measurement": measurement.to_mapping(),
            }))
            temporary.replace(frame.cache_path)
        except OSError as error:
            LOGGER.warning("The colour fringe measurement was not saved: %s", error)
        with self._lock:
            self._latest[frame.capture_id] = entry
            if self._wanted.get(frame.capture_id) == render_key:
                self._wanted.pop(frame.capture_id, None)
            still_measuring = frame.capture_id in self._wanted
        self.changed(frame.capture_id, MEASURING if still_measuring else READY, True)
        return token


__all__ = (
    "FIELD",
    "TOKEN",
    "FringeFrame",
    "FringeService",
    "MeasurementStore",
    "STORE",
    "apply_to",
    "picture_px",
    "requested",
)
