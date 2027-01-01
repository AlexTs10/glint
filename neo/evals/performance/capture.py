"""Check every numbered synthetic change and summarize capture and JPEG clocks separately."""

import argparse
import json
from pathlib import Path

from evals.report import dist, save

ORDER = ["shot", "stream", "stream", "shot"]
TIMES = ("received_ms", "ready_ms", "jpeg_ms")


def stats(samples):
    return {
        "n": len(samples),
        "under_16_ms": sum(r["received_ms"] < 16 for r in samples),
        "stale_before_match": sum(r["stale"] for r in samples),
        "jpeg_bytes": dist([r["size"] for r in samples]),
        **{field: dist([r[field] for r in samples]) for field in TIMES},
    }


def summarize(records):
    if len(records) != 220:
        raise ValueError("Incomplete panel run")
    groups = {"shot": [], "stream": []}
    blocks = []
    for i, method in enumerate(ORDER):
        data = records[55 * i : 55 * (i + 1)]
        for idx, r in enumerate(data):
            if (r["code"], r["block"], r["method"]) != (i * 55 + idx + 1, i, method):
                raise ValueError("Wrong method or unverified marker")
            if not (
                0 <= r["stale"] <= 12
                and 0 < r["received_ms"] <= r["ready_ms"]
                and r["size"] > 0
                and 0 < r["jpeg_ms"] <= r["ready_ms"] - r["received_ms"] + 1e-5
            ):
                raise ValueError("Inconsistent clocks or capture")
        groups[method].extend(data[5:])
        blocks.append(
            {"method": method, "first": {k: data[0][k] for k in TIMES}, "warmed": stats(data[5:])}
        )
    a, b = stats(groups["shot"]), stats(groups["stream"])
    return {
        "blocks": blocks,
        "shot": a,
        "stream": b,
        "median_reduction_pct": round((1 - b["received_ms"]["p50"] / a["received_ms"]["p50"]) * 100, 2),
        "merits_full_display_test": (
            b["received_ms"]["p50"] < a["received_ms"]["p50"]
            and b["received_ms"]["p95"] <= a["received_ms"]["p95"]
            and b["ready_ms"]["p50"] <= a["ready_ms"]["p50"]
            and b["ready_ms"]["p95"] <= a["ready_ms"]["p95"]
        ),
    }


def report(folder):
    result = {
        "scope": "Single synthetic window, 1470 x 956 points, 1280 x 832 pixels, no cursor or audio. Time starts after flush, stream setup excluded.",
        "scored_per_block": 50,
        "warmups_per_block": 5,
        "jpeg_quality": 0.78,
    }
    for key, name in (
        ("verify_before_jpeg", "capture-samples.json"),
        ("verify_after_jpeg", "capture-direct.json"),
    ):
        result[key] = summarize(json.loads((folder / name).read_bytes()))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("artifacts/performance"))
    parser.add_argument("--out", type=Path, default=Path("results/evaluation/mac-capture.json"))
    args = parser.parse_args()
    save(args.out, report(args.root))
