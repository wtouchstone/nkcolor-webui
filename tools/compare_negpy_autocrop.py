#!/usr/bin/env python3
"""Run NegPy's checked-out autocrop code against one image.

This loads the source file directly. It supplies only the small type and image
helpers that the detector imports from the rest of NegPy. This lets the Web UI
compare its saved result with the exact upstream detector without installing
NegPy's desktop application.
"""

from __future__ import annotations

import argparse
import json
import sys
import types
from pathlib import Path

import numpy as np
import tifffile


class _Value(str):
    @property
    def value(self):
        return str(self)


class AspectRatio:
    FREE = _Value("Free")
    ORIGINAL = _Value("Original")
    R_1_1 = _Value("1:1")
    R_3_2 = _Value("3:2")
    R_2_3 = _Value("2:3")
    R_4_3 = _Value("4:3")
    R_3_4 = _Value("3:4")
    R_5_4 = _Value("5:4")
    R_4_5 = _Value("4:5")
    R_6_7 = _Value("6:7")
    R_7_6 = _Value("7:6")
    R_7_5 = _Value("7:5")
    R_5_7 = _Value("5:7")
    R_65_24 = _Value("65:24")
    R_24_65 = _Value("24:65")


class AutocropMode:
    IMAGE = "image"
    FILM = "film"


class GeometryConfig:
    pass


def _stub_modules() -> None:
    modules = {
        "negpy": types.ModuleType("negpy"),
        "negpy.domain": types.ModuleType("negpy.domain"),
        "negpy.features": types.ModuleType("negpy.features"),
        "negpy.features.geometry": types.ModuleType("negpy.features.geometry"),
        "negpy.kernel": types.ModuleType("negpy.kernel"),
        "negpy.kernel.image": types.ModuleType("negpy.kernel.image"),
    }
    domain = types.ModuleType("negpy.domain.types")
    domain.ROI = tuple
    domain.ImageBuffer = np.ndarray
    models = types.ModuleType("negpy.features.geometry.models")
    models.FILM_FORMAT_RATIOS = [
        AspectRatio.R_1_1,
        AspectRatio.R_3_2,
        AspectRatio.R_2_3,
        AspectRatio.R_4_3,
        AspectRatio.R_3_4,
        AspectRatio.R_5_4,
        AspectRatio.R_4_5,
        AspectRatio.R_6_7,
        AspectRatio.R_7_6,
        AspectRatio.R_65_24,
        AspectRatio.R_24_65,
    ]
    models.FINE_ROTATION_LIMIT = 45.0
    models.AspectRatio = AspectRatio
    models.AutocropMode = AutocropMode
    models.GeometryConfig = GeometryConfig
    image_logic = types.ModuleType("negpy.kernel.image.logic")
    image_logic.get_luminance = lambda image: (
        0.2126 * image[..., 0] + 0.7152 * image[..., 1] + 0.0722 * image[..., 2]
    ).astype(np.float32)
    validation = types.ModuleType("negpy.kernel.image.validation")
    validation.ensure_image = lambda image: np.asarray(image, dtype=np.float32)
    modules.update(
        {
            domain.__name__: domain,
            models.__name__: models,
            image_logic.__name__: image_logic,
            validation.__name__: validation,
        }
    )
    sys.modules.update(modules)


def load_logic(path: Path):
    _stub_modules()
    module = types.ModuleType("negpy.features.geometry.logic")
    module.__file__ = str(path)
    sys.modules[module.__name__] = module
    source = "from __future__ import annotations\n" + path.read_text()
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    parser.add_argument("--logic", type=Path, required=True)
    args = parser.parse_args()
    image = tifffile.imread(args.image)
    if np.issubdtype(image.dtype, np.integer):
        image = image.astype(np.float32) / np.iinfo(image.dtype).max
    logic = load_logic(args.logic)
    reduced, scale = logic._normalize_detection_input(image, logic.AUTOCROP_DETECT_RES)
    detection = logic.detect_film_bounds_with_confidence(reduced)
    fallback = logic._get_threshold_autocrop_coords(reduced, None)
    luminance = logic._detection_luma(reduced)
    opaque_trim = logic._trim_opaque_border(luminance, fallback)
    edge_trim = logic._trim_film_edges(luminance, opaque_trim)
    roi = logic.get_autocrop_coords(
        image,
        target_ratio_str=AspectRatio.FREE,
        mode=AutocropMode.IMAGE,
    )
    height, width = image.shape[:2]
    top, bottom, left, right = roi
    print(json.dumps({
        "detect_scale": scale,
        "film_pixels_at_detection_size": detection.roi,
        "film_confidence": detection.confidence,
        "film_angle": detection.correction_angle,
        "film_evidence": detection.evidence_sources,
        "fallback_at_detection_size": fallback,
        "opaque_trim_at_detection_size": opaque_trim,
        "edge_trim_at_detection_size": edge_trim,
        "pixels": [left, top, right, bottom],
        "bounds": [left / width, top / height, right / width, bottom / height],
    }, indent=2))


if __name__ == "__main__":
    main()
