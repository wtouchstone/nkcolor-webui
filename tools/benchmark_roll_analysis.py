#!/usr/bin/env python3
"""Time roll analysis on a real roll and keep its outputs (user, 2026-11-03).

User: roll analysis is very slow; make it faster and port it to Rust. This
runs "Analyze roll" (collect) and "Auto neutralize" (neutralize, daylight
frames) the way the server runs them, and the shadow path of the test chart
neutralize. It prints the time of each step and a hash of each output, and
saves the outputs to ``--save`` so a later version can be compared exactly
with ``--compare``.

Run from the workspace root:
    nice -n 15 .venv/bin/python -I nkcolor-webui/tools/benchmark_roll_analysis.py \
        "images/nikon-capture/ls50/fuji 400 ecn amsterdam" --save /tmp/roll-before.npz
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# --source <workspace copy> runs another copy of the code, for a baseline.
_SOURCE = Path(sys.argv[sys.argv.index("--source") + 1]) if "--source" in sys.argv else ROOT
sys.path.insert(0, str(_SOURCE / "nkcolor/src"))
sys.path.insert(0, str(_SOURCE / "nkcolor-webui/src"))

import numpy as np  # noqa: E402

from nkcolor.nikon.edit import NikonEditSession  # noqa: E402
from nkcolor_webui.services.roll_analysis_service import RollAnalysisService  # noqa: E402


def digest(value) -> str:
    if isinstance(value, np.ndarray):
        data = value.tobytes() + str(value.dtype).encode() + str(value.shape).encode()
    else:
        data = json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(data).hexdigest()[:16]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("roll", type=Path)
    parser.add_argument("--save", type=Path)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    # Absolute paths, as the server passes them.
    paths = sorted(args.roll.resolve().glob("*.tiff"))
    cache = Path(tempfile.mkdtemp(prefix="nkcolor-roll-bench-"))

    def open_editor(path):
        # As the server's roll analysis opener.
        return NikonEditSession(Path(path), cache_root=cache, preview_qualities=())

    outputs = {}
    # The first open of a file checks its pixel hash and keeps a receipt on
    # disk; the server has those receipts, so only the second run is timed.
    started = time.perf_counter()
    RollAnalysisService.collect(paths, open_editor=open_editor)
    cold_s = time.perf_counter() - started
    started = time.perf_counter()
    frames, samples, charts = RollAnalysisService.collect(paths, open_editor=open_editor)
    collect_s = time.perf_counter() - started
    # The file times differ between copies of a roll, so they are left out.
    kept = [{k: v for k, v in frame.items() if k != "mtime_ns"} for frame in frames]
    outputs["frames"] = np.frombuffer(json.dumps(kept, sort_keys=True).encode(), np.uint8)
    for index, (rows, image) in enumerate(zip(samples, charts)):
        outputs[f"sample{index}"] = rows
        outputs[f"chart{index}"] = image

    service = RollAnalysisService()
    service.bind(cache / "project")
    service.commit_collection(service.begin("collect", len(paths)), frames, samples, charts)
    daylight = service.daylight_frames(paths)
    bounds = [[-0.015, 1.968]] * 3
    started = time.perf_counter()
    result = RollAnalysisService.neutralize(
        daylight, bounds, open_editor=open_editor, precalibration={"light": "tungsten"}
    )
    neutralize_s = time.perf_counter() - started
    outputs["neutralize"] = np.frombuffer(json.dumps(result, sort_keys=True).encode(), np.uint8)

    started = time.perf_counter()
    population = RollAnalysisService.population_path(
        daylight, open_editor=open_editor, light="tungsten", base=result["base"]
    )
    population_s = time.perf_counter() - started
    outputs["population"] = np.frombuffer(
        json.dumps(population.to_mapping(), sort_keys=True).encode(), np.uint8
    )

    print(f"frames {len(paths)}  daylight {len(daylight)}")
    print(f"first collect, with hash checks {cold_s:.1f} s")
    print(f"collect {collect_s:.1f} s  neutralize {neutralize_s:.1f} s  population {population_s:.1f} s")
    for key in ("frames", "neutralize", "population"):
        print(f"  {key:11} {digest(outputs[key])}")
    print(f"  samples     {digest(np.concatenate([outputs[f'sample{i}'].ravel() for i in range(len(paths))]))}")
    print(f"  charts      {digest(np.concatenate([outputs[f'chart{i}'].ravel() for i in range(len(paths))]))}")
    if args.save:
        np.savez_compressed(args.save, **outputs)
    if args.compare:
        with np.load(args.compare) as before:
            different = [
                key for key in sorted(set(before.files) | set(outputs))
                if key not in before.files or key not in outputs
                or before[key].shape != outputs[key].shape or not np.array_equal(before[key], outputs[key])
            ]
        print("identical to the saved outputs" if not different else f"DIFFERENT: {different}")
        return 1 if different else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
