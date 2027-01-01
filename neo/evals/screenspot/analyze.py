"""Produce portable scoring tables without exporting media, transcripts or raw model output."""

import argparse
import csv
import json
import math
from collections import Counter
from itertools import combinations
from pathlib import Path

import numpy as np

from evals.hearing import readouts
from evals.identity import settings

from .paired import EDGES, N
from .prepare import annotations
from .score import compare, hit, proportion, read, summarize, timing

MODES = ("voice", "voice-boundary", "text")
PRECISIONS = ("hybrid", "int4")
LOCAL = {
    "owl": "grounding.jsonl",
    "gemma-audio": "gemma/grounding-audio.jsonl",
    "gemma-text": "gemma/grounding-text.jsonl",
}


def size_bin(task):
    x, y, x1, y1 = task["bbox"]
    short = min(x1 - x, y1 - y) * min(1.0, 1280 / max(task["img_size"]))
    return "<=8" if short <= 8 else "8-16" if short <= 16 else ">16"


def miss_category(task, point):
    """Approximate nearest distance to the annotated rectangle on the 1280px display."""
    if point is None:
        return "absent"
    if hit(task, point):
        return "hit"
    w, h = task["img_size"]
    a, b, c, d = task["bbox"]
    x, y = point[0] * w / 1000, point[1] * h / 1000
    dist = math.hypot(max(a - x, x - c, 0), max(b - y, y - d, 0)) * min(1.0, 1280 / max(w, h))
    return "<=4" if dist <= 4 else "4-16" if dist <= 16 else "16-64" if dist <= 64 else ">64"


def pair(tasks, baseline, candidate):
    """Report exact paired outcomes and sensitivity to changing the mix of apps."""
    result = compare(tasks, (baseline, candidate))
    both = result["paired"]
    if not both:
        raise ValueError("No matching observations")
    delta = result["outcomes"]["second_only"] - result["outcomes"]["first_only"]
    result["difference_pp"] = round(100 * delta / both, 2)
    a, b = [{p["id"]: p for p in rows} for rows in (baseline, candidate)]
    ab = a.keys() & b.keys()
    if both != len(ab):
        raise ValueError("Missing or repeated task IDs")
    counts, changes = Counter(), Counter()
    for task in tasks:
        uid = task["id"]
        if uid not in ab:
            continue
        app = task["application"]
        counts[app] += 1
        changes[app] += hit(task, b[uid].get("point")) - hit(task, a[uid].get("point"))
    if len(counts) > 1:
        rates = [100 * (delta - changes[k]) / (both - v) for k, v in counts.items()]
        result["omit_one_application_pp_range"] = [round(x, 2) for x in (min(rates), max(rates))]
        # A screen can have several targets. Keep each application's screens and
        # both predictions for every target together in this exploratory check.
        apps = sorted(counts)
        ix = np.random.default_rng(794).integers(len(apps), size=(10000, len(apps)))
        n = np.asarray([counts[k] for k in apps])[ix].sum(axis=1)
        change = np.asarray([changes[k] for k in apps])[ix].sum(axis=1)
        result["application_resampling"] = {
            "applications": len(apps),
            "positive": sum(v > 0 for v in changes.values()),
            "negative": sum(v < 0 for v in changes.values()),
            "unchanged": sum(v == 0 for v in changes.values()),
            "draws": len(ix),
            "percentile95_pp": np.percentile(100 * change / n, [2.5, 97.5]).round(2).tolist(),
        }
    return result


def detail(tasks, rows, *, exclude=()):
    info = summarize(tasks, rows)
    # Keep an explicit count for any interval interrupted by a manual pause.
    info["timing"] = timing([p["elapsed_ms"] for p in rows if p["id"] not in exclude])
    info["timing_exclusions"] = [p["id"] for p in rows if p["id"] in exclude]
    info["clicks"] = sum("point" in r for r in rows)
    info["accuracy_given_point"] = proportion(info["accuracy_on_attempted"]["correct"], info["clicks"])
    lookup = {p["id"]: p for p in rows}
    by_size = {}
    for task in tasks:
        if p := lookup.get(task["id"]):
            by_size.setdefault(size_bin(task), []).append(hit(task, p.get("point")))
    info["short_side_at_1280_px"] = {k: proportion(sum(v), len(v)) for k, v in sorted(by_size.items())}
    info["distance_to_box_at_1280_px"] = dict(
        Counter(miss_category(t, lookup[t["id"]].get("point")) for t in tasks if t["id"] in lookup)
    )
    return info


def boundary(tasks, voice, known):
    by_id = {p["id"]: p for p in known}
    totals = Counter()
    for task, row in zip(tasks, voice, strict=True):
        if row["id"] != task["id"]:
            raise ValueError("Unexpected voice order")
        if (row["status"] == "no_turn") != (row["predicted"] is None):
            raise ValueError("Inconsistent turn detection")
        if row["predicted"] is None:
            counts = row["signal_counts"]
            totals["started_but_not_ended" if counts["hold"] + counts["interrupt"] else "no_start"] += 1
            if hit(task, by_id[task["id"]].get("point")):
                totals["recovered_missing_turn"] += 1
        else:
            totals["closed"] += 1
            totals["correct_given_closed"] += hit(task, row.get("point"))
    return {
        **totals,
        "given_closed": proportion(totals["correct_given_closed"], totals["closed"]),
        "acoustic_ms": timing([r["acoustic_ms"] for r in voice]),
    }


def ordered(rows, tasks, expected=None):
    if not rows or [p["id"] for p in rows] != [t["id"] for t in tasks]:
        raise ValueError("Expected complete predictions in the original order")
    if expected is not None and any(p["variant"] != expected for p in rows):
        raise ValueError("Unexpected variant")
    return rows


def emit(out, name, data, tasks, groups):
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    indexed = {task["id"]: task for task in tasks}
    with (out / f"{name}.csv").open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["id", "variant", "status", "x", "y", "hit", "elapsed_ms", "order", "jpeg_bytes"])
        for group in groups:
            for row in group:
                uid = row["id"]
                point = row.get("point")
                writer.writerow(
                    [
                        uid,
                        row["variant"],
                        row["status"],
                        *(point or ["", ""]),
                        int(hit(indexed[uid], point)),
                        row["elapsed_ms"],
                        (2 if row["second"] else 1) if "second" in row else "",
                        row.get("bytes", ""),
                    ]
                )


def load_run(folder):
    run, worker, status = (
        json.loads((folder / f"{name}.json").read_bytes()) for name in ("run", "worker", "offline-status")
    )
    if run["returncode"] or status["returncode"] or run["quantization"] != worker["quantization"]:
        raise ValueError("Check run and worker status before publication")
    return {
        "hardware": worker["hardware"],
        "media_sha256": status["media_sha256"],
        **settings(run),
        **{k: run[k] for k in ("checkpoint_sha256", "weights", "neo_code", "quantization")},
    }, status


def main_run(folder, tasks, out):
    meta, status = load_run(folder)
    cohorts = {}
    for mode in MODES:
        if status["counts"][mode] != len(tasks):
            raise ValueError("Incomplete ScreenSpot run")
        cohorts[mode] = ordered(read(folder / f"{mode}.jsonl"), tasks, f"neo-{mode}")
    report = {
        **meta,
        "conditions": {k: detail(tasks, group) for k, group in cohorts.items()},
        "turns": boundary(tasks, cohorts["voice"], cohorts["voice-boundary"]),
        "comparisons": [pair(tasks, a, b) for a, b in combinations(cohorts.values(), 2)],
    }
    emit(out, "screenspot", report, tasks, cohorts.values())
    return cohorts


def local_run(local, tasks, cohorts, out, interrupted_owl=()):
    rows = {name: read(local / path) for name, path in LOCAL.items()}
    if set(interrupted_owl) - {row["id"] for row in rows["owl"]}:
        raise ValueError("Unknown ID for an interrupted local timing")
    interrupted = {"owl": tuple(interrupted_owl)}
    count = 32
    common = tasks[:count]
    matched = {}
    for name, group in {**cohorts, **rows}.items():
        index = {p["id"]: p for p in group}
        matched[name] = [index[t["id"]] for t in common]
    report = {
        "full_local_attempts": {
            name: detail(tasks, group, exclude=interrupted.get(name, ())) for name, group in rows.items()
        },
        "first_32": {
            k: {
                "score": summarize(common, group)["accuracy_on_attempted"],
                "time": timing([p["elapsed_ms"] for p in group if p["id"] not in interrupted.get(k, ())]),
            }
            for k, group in matched.items()
        },
        "written_matched_to_owl": pair(tasks, cohorts["text"], rows["owl"]),
    }
    emit(out, "local-models", report, tasks, rows.values())


def contrast(tasks, a, b):
    info = pair(tasks, a, b)
    t0, t1 = [np.median([r["elapsed_ms"] for r in group]) for group in (a, b)]
    info["median_time_change_pct"] = round(float(100 * (t1 / t0 - 1)), 2)
    info["faster_cases"] = sum(y["elapsed_ms"] < x["elapsed_ms"] for x, y in zip(a, b, strict=True))
    return info


def quant_run(folders, tasks, out):
    tasks = tasks[-N:]
    cohorts, report = {}, {"arms": {}, "conditions": {}, "resolution": [], "precision": []}
    base = None
    detectors = {}
    for quant, folder in zip(PRECISIONS, folders, strict=True):
        meta, status = load_run(folder)
        if meta.pop("quantization") != quant or status["quantization"] != quant:
            raise ValueError("Incorrect quantization")
        if len(meta["hardware"]) != 2 or not all("H100" in name for name in meta["hardware"]):
            raise ValueError("Expected matching H100s")
        if base is not None and meta != base:
            raise ValueError("Incompatible model, hardware or media")
        base = meta
        report.update(meta)
        report["arms"][quant] = {k: v for k, v in status.items() if k.endswith("_mib")}
        if "readout_error" in status:
            report["arms"][quant]["readout_error"] = status["readout_error"]
        elif (folder / "readouts.jsonl").exists():
            lines = (folder / "readouts.jsonl").read_text().splitlines()
            detectors[quant] = ordered([json.loads(line) for line in lines], tasks)
            report["arms"][quant]["readouts"] = readouts.summarize(detectors[quant])
        for mode in ("fixed", "text"):
            for edge in EDGES:
                name = f"{quant}-{mode}-{edge}"
                rows = ordered(read(folder / f"{mode}-{edge}.jsonl"), tasks, name)
                if any(row["second"] != (edge == EDGES[1 - i % 2]) for i, row in enumerate(rows)):
                    raise ValueError("Unbalanced test order")
                cohorts[quant, mode, edge] = rows
                if status["counts"][mode] != len(rows):
                    raise ValueError("Incomplete resolution comparison")
                stats = detail(tasks, rows)
                del stats["application"], stats["group"]
                stats["mean_bytes"] = round(sum(r["bytes"] for r in rows) / len(rows))
                credited = stats["accuracy_on_attempted"]["correct"]
                total_ms = sum(r["elapsed_ms"] for r in rows)
                stats["total_decode_s"] = round(total_ms / 1000, 3)
                stats["decode_ms_per_hit"] = round(total_ms / credited, 2) if credited else None
                stats["order_timing"] = [
                    timing([r["elapsed_ms"] for r in rows if r["second"] == pos]) for pos in (False, True)
                ]
                report["conditions"][name] = stats
            report["resolution"].append(contrast(tasks, *(cohorts[quant, mode, e] for e in EDGES)))
    for mode in ("fixed", "text"):
        for edge in EDGES:
            groups = [cohorts[q, mode, edge] for q in PRECISIONS]
            if any(a["bytes"] != b["bytes"] for a, b in zip(*groups, strict=True)):
                raise ValueError("Mismatched JPEG sizes")
            report["precision"].append(contrast(tasks, *groups))
    # This cross-comparison was added after the 256 known-span calls were available.
    # It must stay separate from the preregistered one-factor comparisons.
    report["exploratory_combined"] = [
        contrast(tasks, cohorts["hybrid", mode, EDGES[0]], cohorts["int4", mode, EDGES[1]])
        for mode in ("fixed", "text")
    ]
    if detectors:
        out.mkdir(parents=True, exist_ok=True)
        if len(detectors) == 2:
            report["readout_repeat_disagreements"] = {
                k: sum(
                    readouts.outcome(a[k]) != readouts.outcome(b[k])
                    for a, b in zip(*detectors.values(), strict=True)
                )
                for k in readouts.TYPES
            }
        with (out / "detectors.csv").open("w", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(["id", "worker", "detector", "outcome", "min_after_speech_ms"])
            for worker, records in detectors.items():
                for row in records:
                    for k in readouts.TYPES:
                        writer.writerow(
                            [row["id"], worker, k, readouts.outcome(row[k]), row[k]["min_after_speech_ms"]]
                        )
    emit(out, "precision", report, tasks, cohorts.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--grounding", type=Path)
    parser.add_argument("--local", type=Path)
    parser.add_argument("--interrupted-owl", action="append", default=[], metavar="ID")
    parser.add_argument("--paired", type=Path, nargs=2, metavar=("HYBRID", "INT4"))
    args = parser.parse_args()
    if not (args.paired or args.grounding) or args.local and not args.grounding:
        parser.error("Choose --grounding for main and local results, or --paired for the controlled trial")
    tasks = annotations()
    if args.grounding:
        cohorts = main_run(args.grounding, tasks, args.out)
        if args.local:
            local_run(args.local, tasks, cohorts, args.out, args.interrupted_owl)
    if args.paired:
        quant_run(args.paired, tasks, args.out)


if __name__ == "__main__":
    main()
