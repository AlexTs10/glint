"""Reproduce the CPU scheduling comparison, speech projections and feedback checks."""

import argparse
import asyncio
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

from evals.identity import controller_digest
from evals.report import dist, save
from neo_drive import session

from .capture import ARMS
from .replay import BASELINE, legacy, proposal

BASE = Path(__file__).resolve().parents[2] / "results/evaluation"
GROUPS = ("opening", "requested_blue", "superseded_blue")


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def speech(rows, worker):
    """First recorded ends, with no interpolation of missing speech or model decisions."""
    pairs = {}
    for row in rows:
        key = row["detector"]
        if row["worker"] != worker or key not in ("stock", "glint"):
            continue
        record = pairs.setdefault(row["id"], {})
        if key in record:
            raise ValueError("Duplicate detector outcome")
        delay = row["min_after_speech_ms"]
        value = float(delay) if delay else None
        expected = "missed_end" if value is None else "timely" if 0 <= value <= 480 else "late"
        if row["outcome"] != expected or (value is not None and value < 0):
            raise ValueError("Expected the two frozen readouts without premature ends")
        record[key] = value
    if len(pairs) != 256 or any(len(v) != 2 for v in pairs.values()):
        raise ValueError("Unpaired detectors")

    def counts(values):
        closed = [t for t in values if t is not None]
        return {
            "closed": len(closed),
            "timely": sum(t <= 480 for t in closed),
            "under_300": sum(t < 300 for t in closed),
            "median_ms": round(median(closed), 2) if closed else None,
        }

    common = [v for v in pairs.values() if None not in v.values()]
    glint = counts(v["glint"] for v in pairs.values())
    stock = counts(v["stock"] for v in pairs.values())
    return {
        "paired": len(pairs),
        "glint": glint,
        "stock": stock,
        "both": len(common),
        "glint_only": glint["closed"] - len(common),
        "stock_only": stock["closed"] - len(common),
        "median_stock_minus_glint_ms_on_both": median(v["stock"] - v["glint"] for v in common),
        # Only the first open and close were recorded. A simultaneous interrupt
        # can override an end in a real stream, so this is an optimistic projection.
        "earliest_end_projection": counts(
            min((t for t in v.values() if t is not None), default=None) for v in pairs.values()
        ),
    }


def feedback(baseline, changed):
    if baseline["files_sha256"] != changed["files_sha256"]:
        raise ValueError("Different upstream versions")
    before = after = reference = 0
    for old, new in zip(baseline["rows"], changed["rows"], strict=True):
        if any(old[k] != new[k] for k in ("input", "changed_pixels", "upstream")):
            raise ValueError("Mismatched visual feedback case")
        before += old["drive"][-1] == "repeated"
        after += new["drive"][-1] == "repeated"
        reference += old["upstream"][-1] == "repeated"
        if [msg if msg != "posted" else "none" for msg in new["drive"]] != old["upstream"]:
            raise ValueError("Feedback differs from upstream observation")
    return {"tested": len(changed["rows"]), "upstream": reference, "baseline": before, "current": after}


async def measure(module, rows, shift=0):
    results = {group: [] for group in GROUPS}
    for row in rows:
        results[row["proposal"]].append(await proposal(module, row, shift))
    return {
        group: {
            "proposed": len(obs),
            "cancelled": sum(k == "cancel" for k, _ in obs),
            "released": sum(k == "release" for k, _ in obs),
            "added_wait_on_release_ms": dist([v for k, v in obs if k == "release"]),
        }
        for group, obs in results.items()
    }


async def evaluate(folder=BASE):
    windows = read_csv(folder / "controller-windows.csv")
    if len({(r["arm"], r["case"], r["proposal"]) for r in windows}) != len(windows):
        raise ValueError("Duplicate input window")
    main = [r for r in windows if r["arm"] in ARMS[:3]]
    extra = [r for r in windows if r["arm"] == "interrupted"]
    if len(windows) != 100 or len(main) != 80 or len(extra) != 20:
        raise ValueError("Incomplete decision windows")
    detectors = read_csv(folder / "detectors.csv")
    result = {
        "scope": "CPU-only isolated proposals, saved detector outputs and synthetic feedback. No new model rollout.",
        "baseline": BASELINE,
        "drive_sha256": controller_digest(),
        "inputs_sha256": {
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in (
                "controller-windows.csv",
                "detectors.csv",
                "feedback.json",
                "controller-feedback.json",
            )
        },
        "speech": {k: speech(detectors, k) for k in ("hybrid", "int4")},
        "repeated_input_feedback": feedback(
            *(
                json.loads((folder / name).read_bytes())
                for name in ("feedback.json", "controller-feedback.json")
            )
        ),
    }
    with legacy() as old:
        for key, rows in (("primary", main), ("interrupted_worker", extra)):
            result[key] = {"baseline": await measure(old, rows), "current": await measure(session, rows)}
    result["sensitivity"] = []
    for shift in (0, 40, 80, 120, 160, 240, 320):
        counts = await measure(session, main, shift)
        result["sensitivity"].append(
            {
                "audio_availability_shift_ms": shift,
                "superseded_cancelled": counts["superseded_blue"]["cancelled"],
                "requested_cancelled": counts["requested_blue"]["cancelled"],
                "requested_release_p50_ms": counts["requested_blue"]["added_wait_on_release_ms"]["p50"],
            }
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=BASE / "controller.json")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = asyncio.run(evaluate())
    if args.check:
        if report != json.loads(args.out.read_text()):
            raise SystemExit("Replay differs from the saved report")
        print("Matched the saved controller report")
    else:
        save(args.out, report)
        print(json.dumps(report, indent=2))
