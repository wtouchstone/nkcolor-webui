"""Deterministic output-name policy for scanner captures."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Iterable, List, Optional, Set, Tuple


class ScanNameConflict(ValueError):
    """The requested scan names already exist in the destination folder."""

    def __init__(self, paths: Iterable[Path]):
        self.paths = tuple(Path(path).resolve() for path in paths)
        names = ", ".join(path.name for path in self.paths)
        super().__init__(f"scan output already exists: {names}")


@dataclass(frozen=True)
class ScanNameSpec:
    prefix: str = ""
    digits: int = 3
    suffix: str = ""

    def __post_init__(self) -> None:
        for value, name in ((self.prefix, "scan name prefix"), (self.suffix, "scan name suffix")):
            if not isinstance(value, str):
                raise TypeError(f"{name} must be text")
            if any(ord(character) < 32 for character in value):
                raise ValueError(f"{name} must not contain control characters")
            if "/" in value or "\\" in value:
                raise ValueError(f"{name} must not contain a path separator")
            if any(character in '<>:"|?*' for character in value):
                raise ValueError(f"{name} contains a character that Windows file names do not allow")
        if not isinstance(self.digits, int) or isinstance(self.digits, bool):
            raise TypeError("scan name digits must be an integer")
        if not 1 <= self.digits <= 9:
            raise ValueError("scan name digits must be from 1 through 9")

    def filename(self, index: int) -> str:
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("scan index must be a non-negative integer")
        result = f"{self.prefix}{index:0{self.digits}d}{self.suffix}.tiff"
        if len(result) > 240:
            raise ValueError("scan file name must not exceed 240 characters")
        return result

    def path(self, folder: Path, index: int) -> Path:
        return Path(folder).resolve() / self.filename(index)

    def _pattern(self) -> re.Pattern[str]:
        return re.compile(
            rf"^{re.escape(self.prefix)}(\d+){re.escape(self.suffix)}\.tiff$",
            re.IGNORECASE,
        )

    def matching_indices(self, folder: Path) -> Tuple[int, ...]:
        root = Path(folder)
        if not root.is_dir():
            return ()
        pattern = self._pattern()
        values = []
        for candidate in root.iterdir():
            if not candidate.is_file():
                continue
            match = pattern.match(candidate.name)
            if match:
                values.append(int(match.group(1)))
        return tuple(sorted(set(values)))

    def next_index(self, folder: Path) -> int:
        values = self.matching_indices(folder)
        return (max(values) + 1) if values else 1


def scan_name_spec(options: dict[str, object]) -> ScanNameSpec:
    """Read the public naming controls from a scan request."""
    digits = options.get("name_digits", 3)
    if isinstance(digits, str) and digits.strip():
        try:
            digits = int(digits)
        except ValueError:
            raise ValueError("scan name digits must be an integer") from None
    return ScanNameSpec(
        prefix=str(options.get("name_prefix", "")),
        digits=digits,
        suffix=str(options.get("name_suffix", "")),
    )


def requested_index(item: dict[str, object], position: int, starting_index: int) -> int:
    value: Optional[object] = item.get("scan_index")
    if value in (None, ""):
        value = starting_index + position
    if isinstance(value, str) and value.strip():
        try:
            value = int(value)
        except ValueError:
            raise ValueError("scan index must be an integer") from None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("scan index must be a non-negative integer")
    return value


def requested_paths(
    folder: Path, options: dict, frame_items: List[dict]
) -> Tuple[Path, ...]:
    spec = scan_name_spec(options)
    starting = options.get("starting_index", 1)
    if isinstance(starting, str) and starting.strip():
        try:
            starting = int(starting)
        except ValueError:
            raise ValueError("scan starting index must be an integer") from None
    if isinstance(starting, bool) or not isinstance(starting, int) or starting < 0:
        raise ValueError("scan starting index must be a non-negative integer")
    return tuple(
        spec.path(folder, requested_index(item, position, starting))
        for position, item in enumerate(frame_items)
    )


def existing_conflicts(
    folder: Path,
    options: dict,
    frame_items: List[dict],
    *,
    replacements: Optional[Set[Path]] = None,
) -> Tuple[Path, ...]:
    """Return existing targets, excluding the file being replaced in-place."""
    allowed = {Path(path).resolve() for path in (replacements or set())}
    paths = requested_paths(folder, options, frame_items)
    if len({path.name.casefold() for path in paths}) != len(paths):
        raise ValueError("scan indexes must produce unique output file names")
    actual_names = {
        candidate.name.casefold(): candidate.resolve()
        for candidate in Path(folder).iterdir()
        if candidate.is_file()
    } if Path(folder).is_dir() else {}
    collisions = {
        actual_names.get(path.name.casefold(), path)
        for path in paths
        if path.name.casefold() in actual_names
        and actual_names[path.name.casefold()] not in allowed
    }
    return tuple(
        sorted(
            collisions,
            key=lambda path: path.name.lower(),
        )
    )


def naming_response(folder: Path, options: dict) -> dict:
    spec = scan_name_spec(options)
    root = Path(folder).resolve()
    start = spec.next_index(root)
    return {
        "starting_index": start,
        "example": spec.filename(start),
        "matches": [spec.filename(index) for index in spec.matching_indices(root)],
    }


def publish_without_overwrite(source: Path, target: Path) -> None:
    """Publish one completed file atomically and fail if the target now exists."""
    if os.name == "nt":
        os.rename(source, target)
    else:
        os.link(source, target)
        source.unlink()


__all__ = (
    "ScanNameConflict",
    "ScanNameSpec",
    "existing_conflicts",
    "naming_response",
    "publish_without_overwrite",
    "requested_index",
    "requested_paths",
    "scan_name_spec",
)
