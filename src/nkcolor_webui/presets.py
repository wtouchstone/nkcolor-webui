"""Local pre-calibration presets selected by stock and development process."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Mapping

from nkcolor.nikon import EditSettings

from .state_store import write_durable


#: The scan settings a saved preset keeps: every Scan tab control except the
#: device, folder, naming and eject-after-scan (``SCAN_PRESET_EXCLUDED`` in
#: ``static/features/scan.js``). ``test_scan_presets_keep_every_scan_control``
#: compares the two lists (2026-11-21: "some settings are not saved by saved
#: scan settings"; overscan and full width were dropped).
SCAN_SETTING_KEYS = (
    "film",
    "format",
    "dpi",
    "previewDpi",
    "overscan",
    "fullWidth",
    "samples",
    "superfine",
    "irDustRemoval",
    "dustQuality",
    "opticalCaptureIr",
    "scanOpticalDust",
    "whiteBalance",
    "lockAe",
    "meter",
    "nikonMeter",
    "focusMode",
    "focusX",
    "focusY",
    "focusPosition",
    "forceAutofocus",
    "exposureR",
    "exposureG",
    "exposureB",
    "lockPipeline",
)

from .models.persistence import PrecalPresetFileRecord, ScanPresetFileRecord  # noqa: E402


class PresetStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def list(self) -> List[Dict[str, object]]:
        result: List[Dict[str, object]] = [
            {
                "id": "neutral",
                "stock": "Any stock",
                "development": "No pre-calibration",
                "curves": {},
                "matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                "shadow_rolloff": False,
                "film": {"type": "c41", "ecn2_development": False, "balance": "daylight"},
                "built_in": True,
            }
        ]
        for path in sorted(self.root.glob("*.json")):
            try:
                value = PrecalPresetFileRecord.from_mapping(
                    json.loads(path.read_text())
                ).to_mapping()
                value.setdefault("shadow_rolloff", False)
                result.append({**value, "id": path.stem, "built_in": False})
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
        return result

    def save(self, data: Mapping[str, object]) -> Dict[str, object]:
        stock = str(data.get("stock", "")).strip()
        development = str(data.get("development", "")).strip()
        if not stock or not development:
            raise ValueError("enter both a stock and a development process")
        settings = EditSettings.from_mapping(data)
        slug = re.sub(r"[^a-z0-9]+", "-", f"{stock}-{development}".lower()).strip("-")
        if not slug:
            raise ValueError("the preset name has no usable characters")
        value: Dict[str, object] = {
            "format": "nkcolor-precalibration-v1",
            "stock": stock,
            "development": development,
            "curves": {
                name: [list(point) for point in settings.curves[index]]
                for index, name in enumerate(("red", "green", "blue"))
            },
            "matrix": settings.matrix.tolist(),
            "shadow_rolloff": bool(settings.shadow_rolloff),
        }
        if isinstance(data.get("density_curves"), Mapping):
            value["density_curves"] = data["density_curves"]
        if isinstance(data.get("film"), Mapping):
            value["film"] = data["film"]
        value = PrecalPresetFileRecord.from_mapping(value).to_mapping()
        write_durable(self.root / f"{slug}.json", json.dumps(value, indent=2) + "\n")
        return {**value, "id": slug, "built_in": False}

    def delete(self, preset_id: str) -> List[Dict[str, object]]:
        slug = str(preset_id or "").strip()
        if not slug or "/" in slug or "\\" in slug or ".." in slug:
            raise ValueError("invalid preset id")
        if slug == "neutral":
            raise ValueError("the built-in neutral preset cannot be deleted")
        target = self.root / f"{slug}.json"
        if not target.is_file():
            raise ValueError("unknown preset")
        target.unlink()
        return self.list()


class ScanPresetStore:
    """Named scanner settings that stay available across project folders."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def list(self) -> List[Dict[str, object]]:
        result = []
        for path in sorted(self.root.glob("*.json")):
            try:
                value = ScanPresetFileRecord.from_mapping(
                    json.loads(path.read_text())
                ).to_mapping()
                result.append({**value, "id": path.stem})
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
        return result

    def save(self, data: Mapping[str, object]) -> Dict[str, object]:
        name = str(data.get("name", "")).strip()
        if not name:
            raise ValueError("enter a name for these scan settings")
        submitted = data.get("settings", {})
        if not isinstance(submitted, Mapping):
            raise ValueError("scan settings must be an object")
        settings = {key: submitted[key] for key in SCAN_SETTING_KEYS if key in submitted}
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if not slug:
            raise ValueError("the settings name has no usable characters")
        value = {
            "format": "nkcolor-scan-preset-v1",
            "name": name,
            "settings": settings,
        }
        value = ScanPresetFileRecord.from_mapping(value).to_mapping()
        write_durable(self.root / f"{slug}.json", json.dumps(value, indent=2) + "\n")
        return {**value, "id": slug}
