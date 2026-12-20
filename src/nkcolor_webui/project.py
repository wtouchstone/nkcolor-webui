"""Folder projects and NegPy-compatible film-process detection."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import tempfile
import time
from typing import Callable, Dict, Optional

import numpy as np
import tifffile

from nkcolor.emulation.io import detect_bit_layout
from nkcolor.capture import CaptureBundle
from nkcolor.packed_tiff import is_packed_tiff

from nkcolor.nikon.slides import SlideCapture, capture_slide
from nkcolor_webui.nikon_evidence import nikon_evidence, nikon_monochrome, nikon_note, slide_note

TIFF_SUFFIXES = {".tif", ".tiff"}
#: Record that names the pixels behind one image's derived files.
IMAGE_IDENTITY_FORMAT = "nkcolor-image-identity-v1"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _linear_rgb(path: Path) -> np.ndarray:
    image = np.asarray(tifffile.imread(path))
    if image.ndim != 3 or image.shape[2] < 3:
        raise ValueError("the TIFF must contain at least three color channels")
    image = image[..., :3]
    if not np.issubdtype(image.dtype, np.integer):
        raise TypeError("the TIFF must contain integer pixels")
    layout = detect_bit_layout(image)
    return image.astype(np.float32) / np.float32(layout.full_scale)


def _analysis_crop(image: np.ndarray, fraction: float = 0.12) -> np.ndarray:
    height, width = image.shape[:2]
    y = int(round(height * fraction))
    x = int(round(width * fraction))
    return image[y : max(y + 1, height - y), x : max(x + 1, width - x)]


def _correlation(first: np.ndarray, second: np.ndarray) -> float:
    first = first.ravel() - float(first.mean())
    second = second.ravel() - float(second.mean())
    denominator = float(np.sqrt(np.sum(first * first) * np.sum(second * second))) + 1e-12
    return float(np.sum(first * second) / denominator)


def detect_process(path: Path) -> str:
    """Return ``negative``, ``monochrome-negative``, or ``positive``.

    This is the current NegPy process detector. It uses the center of the raw
    pixels, channel correlation, and the orange or purple film-base cast.
    """
    image = _analysis_crop(_linear_rgb(path))
    longest = max(image.shape[:2])
    if longest > 256:
        step = int(np.ceil(longest / 256))
        image = image[::step, ::step]
    image = np.clip(np.nan_to_num(image, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)
    red, green, blue = image[..., 0], image[..., 1], image[..., 2]
    if min(
        _correlation(red, green),
        _correlation(green, blue),
        _correlation(red, blue),
    ) > 0.99:
        return "monochrome-negative"

    red_mean, blue_mean = float(red.mean()), float(blue.mean())
    red_p25, blue_p25 = float(np.percentile(red, 25)), float(np.percentile(blue, 25))
    red_p98, green_p98, blue_p98 = (
        float(np.percentile(red, 98)),
        float(np.percentile(green, 98)),
        float(np.percentile(blue, 98)),
    )
    orange = max(
        (red_mean + 1e-6) / (blue_mean + 1e-6),
        (red_p25 + 1e-6) / (blue_p25 + 1e-6),
        (red_p98 + 1e-6) / (blue_p98 + 1e-6),
    )
    purple_deficit = (red_p98 + blue_p98) / 2.0 - green_p98
    purple_balance = min(red_p98, blue_p98) / (green_p98 + 1e-6)
    if orange > 1.5 or (purple_deficit > 0.05 and purple_balance > 1.05):
        return "negative"
    return "positive"


@dataclass(frozen=True)
class ProjectItem:
    id: str
    image: Path
    process: str
    capture: Optional[Path]
    warning: Optional[str]
    frame: Optional[int] = None
    metadata: Optional[Path] = None
    scan_hash: Optional[str] = None
    infrared_available: bool = False
    #: The scan command asked for Super Fine (one CCD row); False when unknown
    super_fine: bool = False
    #: Marks an exact Nikon pipeline that is not validated (``nikon_note``)
    nikon_note: Optional[str] = None
    #: Nikon's slide tables for a slide scan (2026-11-13)
    slide: Optional[SlideCapture] = None
    #: A black and white negative that ends in the Grayscale mix (2026-11-17)
    monochrome: bool = False


def scanned_command(bundle) -> Optional[list]:
    """The nkscan command line the capture keeps, or None."""
    if "evidence/command.json" not in bundle.manifest.get("sha256", {}):
        return None
    try:
        raw = bundle.read_bytes("evidence/command.json")
        command = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, KeyError, UnicodeDecodeError):
        return None
    return command if isinstance(command, list) else None


def scanned_super_fine(bundle) -> bool:
    """True only when the capture's scan command asked for Super Fine.

    Super Fine reads one CCD row, so the scan has no multi-line banding. A
    capture without its command, or with an unreadable one, is not known to
    be Super Fine (user direction, 2026-11-06: say Super Fine only when it is
    certain).
    """
    command = scanned_command(bundle)
    return command is not None and "--superfine" in command


class Project:
    def __init__(self, root: Path, data_root: Optional[Path] = None):
        root = Path(root).expanduser().resolve()
        if not root.is_dir():
            raise NotADirectoryError(root)
        self.root = root
        if data_root is None:
            data_root = Path(tempfile.gettempdir()) / "nkcolor-project-cache"
        project_key = hashlib.sha1(str(root).encode()).hexdigest()[:16]
        self.sidecar = Path(data_root).expanduser().resolve() / project_key
        self.captures = self.sidecar
        self.last_discovery_stats: Dict[str, object] = {}
        self.sidecar.mkdir(parents=True, exist_ok=True)

    def metadata_for(self, image: Path) -> Path:
        image = Path(image).resolve()
        if image.parent != self.root:
            raise ValueError("the image is outside the open folder")
        return self.sidecar / self.item_id(image)

    def capture_for(self, image: Path) -> Path:
        image = Path(image).resolve()
        if image.parent != self.root:
            raise ValueError("the image is outside the open folder")
        return image

    def next_scan_image(self, default_name: str) -> Path:
        candidate = self.root / Path(default_name).name
        if not candidate.exists():
            return candidate
        stem = candidate.stem
        suffix = candidate.suffix
        number = 2
        while True:
            numbered = self.root / f"{stem}-{number}{suffix}"
            if not numbered.exists():
                return numbered
            number += 1

    def note_scan_identity(self, image: Path, scan_hash: str) -> bool:
        """Drop derived files when new pixels replace this image on disk.

        The application keeps each image's files under a folder named from the
        image path. A new scan written over the same name keeps that folder.
        Remove the files that describe the previous pixels. Keep the user's
        saved edits.
        """
        folder = self.metadata_for(image) / "nkcolor"
        record = folder / "identity.json"
        try:
            saved = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        current = {"format": IMAGE_IDENTITY_FORMAT, "scan_sha256": str(scan_hash)}
        if saved == current:
            return False
        replaced = isinstance(saved, dict) and saved.get("format") == IMAGE_IDENTITY_FORMAT
        folder.mkdir(parents=True, exist_ok=True)
        if replaced:
            for name in ("thumbnail.jpg", "autocrop.json"):
                try:
                    (folder / name).unlink()
                except OSError:
                    pass
        record.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
        return replaced

    @staticmethod
    def item_id(path: Path) -> str:
        return hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:16]

    def provisional_items(self):
        """List packed TIFFs without reading their pixels or hashes."""
        return [
            ProjectItem(
                self.item_id(image),
                image,
                "pending",
                None,
                "Analyzing this scan.",
                metadata=self.metadata_for(image),
            )
            for image in sorted(
                path
                for path in self.root.iterdir()
                if (
                    path.is_file()
                    and path.suffix.lower() in TIFF_SUFFIXES
                    and is_packed_tiff(path)
                )
            )
        ]

    def discover(
        self,
        on_item: Optional[Callable[[ProjectItem], bool]] = None,
        *,
        verify: bool = True,
    ):
        """Inspect project TIFFs and optionally publish each completed item.

        ``on_item`` runs after one image is identified. Returning false stops
        discovery. Set ``verify`` false to inspect only the packed metadata.
        The caller can then run ``verify_item`` after interactive work.
        """
        started = time.perf_counter()
        images = sorted(
            path
            for path in self.root.iterdir()
            if (
                path.is_file()
                and path.suffix.lower() in TIFF_SUFFIXES
                and is_packed_tiff(path)
            )
        )
        items = []
        for image in images:
            try:
                bundle = CaptureBundle.load(
                    image,
                    verify=verify,
                    cache_root=self.sidecar / "packed-cache",
                )
                manifest = bundle.manifest
                scan = manifest["scan"]
                scan_hash = str(manifest["sha256"][scan["file"]])
                infrared_available = scan.get("infrared_channel") == 3
                command = scanned_command(bundle)
                super_fine = command is not None and "--superfine" in command
                _nikon_available, warning = nikon_evidence(manifest)
                slide = capture_slide(manifest, command)
                if slide is not None:
                    # A slide renders with Nikon's slide tables; the negative
                    # meter warning does not apply to it
                    warning = None
                frame_number = manifest.get("frame", {}).get("number")
                frame = int(frame_number) - 1 if frame_number is not None else None
                metadata = self.metadata_for(image)
                self.note_scan_identity(image, scan_hash)
                item = ProjectItem(
                    self.item_id(image),
                    image,
                    "positive" if slide is not None else "negative",
                    image,
                    warning,
                    frame,
                    metadata,
                    scan_hash,
                    infrared_available,
                    super_fine,
                    slide_note(slide) if slide is not None else nikon_note(manifest),
                    slide,
                    slide is None and nikon_monochrome(manifest),
                )
                items.append(item)
            except Exception as error:
                try:
                    metadata = self.metadata_for(image)
                except Exception:
                    metadata = self.sidecar / self.item_id(image)
                item = ProjectItem(
                    self.item_id(image), image, "unreadable", None, str(error),
                    metadata=metadata,
                )
                items.append(item)
            if on_item is not None and on_item(item) is False:
                break
        self.last_discovery_stats = {
            "files": len(images),
            "packed_inspected": sum(item.process != "unreadable" for item in items),
            "packed_verified": (
                sum(item.process != "unreadable" for item in items) if verify else 0
            ),
            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
        }
        return items

    def verify_item(self, image: Path) -> None:
        """Verify all embedded data and pixels for one discovered TIFF."""
        image = Path(image).resolve()
        if image.parent != self.root:
            raise ValueError("the image is outside the open folder")
        CaptureBundle.load(
            image,
            verify=True,
            cache_root=self.sidecar / "packed-cache",
        )
