"""Reconcile monotonic worker clocks with the timestamped, public-stage lines in Modal logs."""

import argparse
import json
from datetime import datetime
from pathlib import Path
from statistics import median

from evals.report import save

MARKERS = {
    "hardware": "Hardware [",
    "bridge": "Loaded 549/549 bridge tensors",
    "table_begin": "Populating shared UVA PLE table",
    "table_mapped": "Shared Zero-Copy UVA PLE table mapped",
    "kernel_check": "Verified register M-step GDN kernel",
    "graphs": "Captured all CUDA Graphs",
    "first_prefill": "Quantized MoE decode=HYBRID",
    "prefix": "Pre-cached SLOT_SYS",
    "warmup": "Warming Qwen3-Omni Streaming Hearing",
    "health": "Warm engine ",
}


def stages(lines, worker):
    if (
        worker["quantization"] != "hybrid"
        or len(worker["hardware"]) != 2
        or not all("H100" in item for item in worker["hardware"])
    ):
        raise ValueError("Expected a hybrid H100 pair")
    stamps = {}
    for line in lines:
        for key, marker in MARKERS.items():
            if marker in line[26:]:
                # The engine prints a second prefill status after speaker graph setup.
                if key == "first_prefill" and key in stamps:
                    continue
                if key in stamps:
                    raise ValueError("Multiple intervals in log")
                stamps[key] = datetime.fromisoformat(line[:25])
                if key == "health" and float(line.split(marker)[-1]) != worker["ready_s"]:
                    raise ValueError("Health time does not match worker")
    if list(stamps) != list(MARKERS):
        raise ValueError("Incomplete or out-of-order startup markers")
    previous = "hardware"
    spans = {}
    for current in list(MARKERS)[1:]:
        dt = (stamps[current] - stamps[previous]).total_seconds()
        if dt < 0:
            raise ValueError("Clock moved backwards")
        spans[f"{previous}_to_{current}"] = dt
        previous = current
    if abs(sum(spans.values()) - worker["ready_s"]) > 2:
        raise ValueError("Provider and worker clocks do not agree")
    return {"ready_s": worker["ready_s"], "cache_s": worker["cache_s"], "interval_s": spans}


def aggregate(rows):
    if not rows:
        raise ValueError("At least one startup is required")
    times = [r["ready_s"] for r in rows.values()]
    intervals = list(next(iter(rows.values()))["interval_s"])
    return {
        "scope": "Two H100s per isolated boot. Whole-second log boundaries. Ranges include intervening work.",
        "n": len(rows),
        "ready_s": {"min": min(times), "median": median(times), "max": max(times)},
        "median_cache_restore_s": median(r["cache_s"] for r in rows.values()),
        "median_interval_s": {
            name: median(row["interval_s"][name] for row in rows.values()) for name in intervals
        },
        "trials": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("artifacts/evaluation"))
    parser.add_argument("--out", type=Path, default=Path("results/evaluation/startup.json"))
    parser.add_argument(
        "pairs", nargs="+", help="label=directory, with timestamped output in boot/label.log"
    )
    args = parser.parse_args()
    rows = {}
    for pair in args.pairs:
        name, folder = pair.split("=", 1)
        if name in rows:
            parser.error("Duplicate label")
        lines = (args.root / "boot" / (name + ".log")).read_text().splitlines()
        info = json.loads((args.root / folder / "worker.json").read_bytes())
        rows[name] = stages(lines, info)
    save(args.out, aggregate(rows))
