"""Persistent preview data for fast image selection."""

from __future__ import annotations

from dataclasses import dataclass
import json
import hashlib
import os
from pathlib import Path
import threading
import uuid
from typing import Dict, Mapping, Optional

import numpy as np

from nkcolor.density_bounds import DENSITY_BOUNDS_METHOD
from nkcolor.native_core import selected_python_reference
from nkcolor.emulation.io import BitLayout

from .render.dependencies import (
    CmsKey,
    DeeKey,
    DragKey,
    EncodeKey,
    GeometryKey,
    InversionKey,
    OutputKey,
    PrecalibrationKey,
    SourceKey,
)


FORMAT = "nkcolor-prepared-image-v2"
QUALITIES = ("draft", "display", "editor")
_BUILD: Optional[str] = None


_COMPILED_SUFFIXES = (".so", ".pyd", ".dylib", ".dll")
BROWSER_NATIVE = Path(__file__).resolve().parent / "static" / "nkcolor-native.wasm"


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _nkscan_extension_files() -> list:
    """The compiled files of the ``nkscan`` Python extension (Rust), if any.

    The extension removes infrared dust in the render, so its code is part of
    what renders.
    """
    import importlib.util

    try:
        spec = importlib.util.find_spec("nkscan")
    except (ImportError, ValueError):
        return []
    origin = None if spec is None else spec.origin
    if not origin or not Path(origin).is_file():
        return []
    origin = Path(origin)
    if origin.suffix in _COMPILED_SUFFIXES:
        return [origin]
    return sorted(path for path in origin.parent.iterdir() if path.suffix in _COMPILED_SUFFIXES)


def native_build_parts() -> list:
    """Name and SHA-256 of each native file that renders on the server.

    The nkcolor native library does the image work (user direction,
    2026-11-11), and the ``nkscan`` extension removes infrared dust. A change
    in either one must render the saved previews and thumbnails again. The
    browser WebAssembly is not part of this list: it renders only in the
    browser, and the server does not save its output.
    """
    from nkcolor.native_core import native_load

    load = native_load()
    parts = [("nkcolor-native", load.sha256 or f"missing: {load.error}")]
    for path in _nkscan_extension_files():
        try:
            parts.append((f"nkscan/{path.name}", _file_digest(path)))
        except OSError as error:
            parts.append((f"nkscan/{path.name}", f"unreadable: {error}"))
    return parts


_BROWSER_NATIVE: Dict[tuple, Optional[str]] = {}


def browser_native_sha256() -> Optional[str]:
    """SHA-256 of the browser WebAssembly file, for the status report."""
    try:
        stat = BROWSER_NATIVE.stat()
    except OSError:
        return None
    key = (stat.st_size, stat.st_mtime_ns)
    if key not in _BROWSER_NATIVE:
        try:
            _BROWSER_NATIVE.clear()
            _BROWSER_NATIVE[key] = _file_digest(BROWSER_NATIVE)
        except OSError:
            return None
    return _BROWSER_NATIVE[key]


def render_build() -> str:
    """One hash of the code that renders, so a new build renders anew.

    Stored renders are keyed by their settings. Without the build in the key,
    a new build showed thumbnails that an older one had rendered (user report,
    2026-10-30). The hash covers the Python files, a frozen executable, and
    the native files that render (``native_build_parts``). In the Mac
    standalone build the native library is a separate file beside the
    executable, and in the Windows test package the Python files are loose,
    so the native files must be in the hash on their own (2026-11-11).
    """
    global _BUILD
    if _BUILD is None:
        import sys
        import nkcolor
        digest = hashlib.sha256()
        if getattr(sys, "frozen", False):
            # A frozen build carries its code inside the executable
            with open(sys.executable, "rb") as handle:
                for block in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(block)
        for package in (Path(nkcolor.__file__).parent, Path(__file__).parent):
            for path in sorted(package.rglob("*.py")):
                digest.update(str(path.relative_to(package.parent)).encode("utf-8"))
                try:
                    digest.update(path.read_bytes())
                except OSError:
                    pass
        for name, value in native_build_parts():
            digest.update(f"native:{name}={value}".encode("utf-8"))
        _BUILD = digest.hexdigest()[:16]
    return _BUILD


@dataclass(frozen=True)
class PreparedImage:
    sources: Mapping[str, np.ndarray]
    infrared_sources: Mapping[str, np.ndarray]
    density_bounds: Optional[np.ndarray]
    full_shape: tuple
    layout: Optional[BitLayout]


class PreparedImageStore:
    """Keep exact preview inputs on disk and validate them against the source."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.locks: Dict[str, threading.RLock] = {}
        self.locks_lock = threading.Lock()

    def _lock(self, key: str) -> threading.RLock:
        with self.locks_lock:
            return self.locks.setdefault(str(key), threading.RLock())

    def _folder(self, key: str) -> Path:
        return self.root / str(key)

    @staticmethod
    def _source_record(source: Path) -> Dict[str, object]:
        stat = Path(source).stat()
        return {
            "path": str(Path(source).resolve()),
            "size": int(stat.st_size),
            "mtime_ns": int(stat.st_mtime_ns),
        }

    def _metadata(self, key: str, source: Path) -> Optional[Dict[str, object]]:
        try:
            metadata = json.loads(
                (self._folder(key) / "prepared.json").read_text(encoding="utf-8")
            )
            if metadata.get("format") != FORMAT:
                return None
            if metadata.get("source") != self._source_record(source):
                return None
            return metadata
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def load(self, key: str, source: Path) -> Optional[PreparedImage]:
        with self._lock(key):
            folder = self._folder(key)
            try:
                metadata = self._metadata(key, source)
                if metadata is None:
                    return None
                sources = {
                    quality: np.load(folder / f"{quality}.npy", mmap_mode="r", allow_pickle=False)
                    for quality in QUALITIES
                }
                if any(
                    image.dtype != np.uint16 or image.ndim != 3 or image.shape[2] != 3
                    for image in sources.values()
                ):
                    return None
                infrared_sources = {}
                if metadata.get("infrared"):
                    infrared_sources = {
                        quality: np.load(
                            folder / f"{quality}-infrared.npy",
                            mmap_mode="r",
                            allow_pickle=False,
                        )
                        for quality in QUALITIES
                    }
                    if any(
                        image.dtype != np.uint16 or image.ndim != 2
                        for image in infrared_sources.values()
                    ):
                        return None
                    if any(
                        infrared_sources[quality].shape != sources[quality].shape[:2]
                        for quality in QUALITIES
                    ):
                        return None
                bounds = None
                if metadata.get("density_bounds_method") == DENSITY_BOUNDS_METHOD:
                    bounds = np.asarray(metadata["density_bounds"], dtype=np.float32).reshape(3, 2)
                full_shape = tuple(int(value) for value in metadata["full_shape"])
                raw_layout = metadata.get("layout")
                layout = None
                if isinstance(raw_layout, dict):
                    layout = BitLayout(
                        int(raw_layout["container_bits"]),
                        int(raw_layout["effective_bits"]),
                        int(raw_layout["shift"]),
                        bool(raw_layout["confident"]),
                        int(raw_layout["observed_max"]),
                    )
                return PreparedImage(sources, infrared_sources, bounds, full_shape, layout)
            except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
                return None

    def save(
        self,
        key: str,
        source: Path,
        sources: Mapping[str, np.ndarray],
        density_bounds: np.ndarray,
        full_shape,
        layout: Optional[BitLayout] = None,
        infrared_sources: Optional[Mapping[str, np.ndarray]] = None,
        density_bounds_method: Optional[str] = None,
    ) -> PreparedImage:
        """Save the prepared sources. ``density_bounds_method`` names how the
        bounds were made; None is the measured axis (``DENSITY_BOUNDS_METHOD``).
        Bounds saved under another name load as no bounds."""
        with self._lock(key):
            folder = self._folder(key)
            folder.mkdir(parents=True, exist_ok=True)
            for quality in QUALITIES:
                target = folder / f"{quality}.npy"
                temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
                try:
                    with temporary.open("wb") as stream:
                        np.save(
                            stream,
                            np.ascontiguousarray(sources[quality], dtype=np.uint16),
                            allow_pickle=False,
                        )
                    os.replace(temporary, target)
                finally:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass
            if infrared_sources:
                for quality in QUALITIES:
                    target = folder / f"{quality}-infrared.npy"
                    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
                    try:
                        with temporary.open("wb") as stream:
                            np.save(
                                stream,
                                np.ascontiguousarray(infrared_sources[quality], dtype=np.uint16),
                                allow_pickle=False,
                            )
                        os.replace(temporary, target)
                    finally:
                        try:
                            temporary.unlink(missing_ok=True)
                        except OSError:
                            pass
            metadata = {
                "format": FORMAT,
                "source": self._source_record(source),
                "density_bounds": np.asarray(density_bounds, dtype=np.float32).reshape(3, 2).tolist(),
                "density_bounds_method": density_bounds_method or DENSITY_BOUNDS_METHOD,
                "full_shape": [int(value) for value in full_shape],
                "infrared": bool(infrared_sources),
                "layout": None if layout is None else {
                    "container_bits": layout.container_bits,
                    "effective_bits": layout.effective_bits,
                    "shift": layout.shift,
                    "confident": layout.confident,
                    "observed_max": layout.observed_max,
                },
            }
            target = folder / "prepared.json"
            temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            try:
                temporary.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
                os.replace(temporary, target)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        loaded = self.load(key, source)
        if loaded is None:
            raise RuntimeError("could not read the prepared image data")
        return loaded

    def update_density_bounds(
        self,
        key: str,
        source: Path,
        density_bounds: np.ndarray,
    ) -> None:
        """Upgrade old bounds without rewriting the prepared image arrays."""
        with self._lock(key):
            metadata = self._metadata(key, source)
            if metadata is None:
                return
            metadata["density_bounds"] = np.asarray(
                density_bounds, dtype=np.float32
            ).reshape(3, 2).tolist()
            metadata["density_bounds_method"] = DENSITY_BOUNDS_METHOD
            target = self._folder(key) / "prepared.json"
            temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            try:
                temporary.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
                os.replace(temporary, target)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    @staticmethod
    def render_key(
        payload: Mapping[str, object],
        apply_output: bool,
        source_record: Optional[Mapping[str, object]] = None,
    ) -> str:
        source_data = {} if source_record is None else dict(source_record)
        # The roll conversion (film base, grey line) changes the pixels but
        # is not an edit setting, so it joins the source revision.
        if payload.get("_roll_conversion") is not None:
            source_data["roll_conversion"] = str(payload["_roll_conversion"])
        source_data["build"] = render_build()
        # A step that a setting switches to its Python reference renders
        # other pixels (2026-11-11).
        python_reference = selected_python_reference()
        if python_reference:
            source_data["python_reference"] = list(python_reference)
        source_path = str(source_data.get("path", "prepared-image"))
        revision = json.dumps(source_data, sort_keys=True, separators=(",", ":"))
        source = SourceKey(source_path, revision or "prepared-image", "editor")
        precalibration = PrecalibrationKey.from_payload(source, payload)
        inversion = InversionKey.from_payload(precalibration, payload)
        drag = DragKey.from_payload(inversion, payload)
        dee = DeeKey.from_payload(drag, payload)
        cms = CmsKey.from_payload(dee, payload)
        output = OutputKey.from_payload(cms, payload, apply_output=apply_output)
        geometry = GeometryKey.from_payload(output, {})
        key_value = EncodeKey.from_options(
            geometry, format="jpeg", options={"prepared": True}
        )
        encoded = repr(key_value).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def load_render(
        self,
        key: str,
        source: Path,
        payload: Mapping[str, object],
        apply_output: bool,
    ):
        with self._lock(key):
            if self._metadata(key, source) is None:
                return None
            render_key = self.render_key(
                payload, apply_output, self._source_record(source)
            )
            folder = self._folder(key)
            try:
                metadata = json.loads(
                    (folder / f"render-{render_key}.json").read_text(encoding="utf-8")
                )
                image = (folder / f"render-{render_key}.jpg").read_bytes()
                if not image or not isinstance(metadata, dict):
                    return None
                return image, metadata
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return None

    def save_render(
        self,
        key: str,
        source: Path,
        payload: Mapping[str, object],
        apply_output: bool,
        image: bytes,
        metadata: Mapping[str, object],
    ) -> None:
        with self._lock(key):
            if self._metadata(key, source) is None:
                return
            render_key = self.render_key(
                payload, apply_output, self._source_record(source)
            )
            folder = self._folder(key)
            image_path = folder / f"render-{render_key}.jpg"
            metadata_path = folder / f"render-{render_key}.json"
            image_temp = image_path.with_name(f".{image_path.name}.{uuid.uuid4().hex}.tmp")
            metadata_temp = metadata_path.with_name(
                f".{metadata_path.name}.{uuid.uuid4().hex}.tmp"
            )
            try:
                image_temp.write_bytes(bytes(image))
                os.replace(image_temp, image_path)
                metadata_temp.write_text(
                    json.dumps(dict(metadata), separators=(",", ":")) + "\n",
                    encoding="utf-8",
                )
                os.replace(metadata_temp, metadata_path)
            finally:
                for temporary in (image_temp, metadata_temp):
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass
