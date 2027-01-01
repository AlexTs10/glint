"""Score normalized click points with the inclusive ScreenSpot-Pro criterion on the Mac."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

from .prepare import annotations


def hit(task, point):
    if (
        not isinstance(point, (list, tuple))
        or len(point) != 2
        or not all(type(v) in (float, int) and 0 <= v <= 1000 for v in point)
    ):
        return False
    x, y = point
    left, top, right, bottom = task["bbox"]
    w, h = task["img_size"]
    return left * 1000 <= x * w <= right * 1000 and top * 1000 <= y * h <= bottom * 1000


def proportion(right, n):
    if not n:
        return {"correct": right, "n": n, "percent": None}
    # Wilson interval describes a hypothetical sample of similar tasks, not label uncertainty.
    z = 1.959963984540054
    p, scale = right / n, 1 + z * z / n
    center = (p + z * z / (2 * n)) / scale
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / scale
    return {
        "correct": right,
        "n": n,
        "percent": round(100 * p, 2),
        "wilson95_percent": [round(100 * (center - half), 2), round(100 * (center + half), 2)],
    }


def timing(values):
    if not values:
        return None
    return {"n": len(values), **{f"p{p}_ms": round(float(np.percentile(values, p)), 2) for p in (50, 95)}}


def read(path):
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError(f"Duplicate task ID in {path}")
    if len({r["variant"] for r in rows}) > 1:
        raise ValueError(f"Mixed model variants in {path}")
    return rows


def summarize(tasks, predictions):
    task_map = {r["id"]: r for r in tasks}
    rows = []
    for pred in predictions:
        task = task_map[pred["id"]]
        rows.append((task, pred, int(hit(task, pred.get("point")))))
    if len({t["id"] for t, _, _ in rows}) != len(rows):
        raise ValueError("Duplicate prediction")
    correct = sum(h for _, _, h in rows)
    out = {
        "variant": predictions[0]["variant"] if predictions else None,
        "total": len(tasks),
        "attempted": len(rows),
        "unattempted": len(tasks) - len(rows),
        "complete": len(tasks) == len(rows),
        "accuracy_on_attempted": proportion(correct, len(rows)),
        "responses": dict(Counter(p["status"] for _, p, _ in rows)),
        "timing": timing([p["elapsed_ms"] for _, p, _ in rows if "elapsed_ms" in p]),
    }
    for key in ["group", "platform", "ui_type", "application"]:
        out[key] = {}
        for tag in sorted({t[key] for t in tasks}):
            values = [v for t, _, v in rows if t[key] == tag]
            out[key][tag] = proportion(sum(values), len(values))
    return out


def compare(tasks, predictions):
    if len(predictions) != 2:
        raise ValueError("Pass two cohorts")
    a, b = ({p["id"]: p for p in cohort} for cohort in predictions)
    outcomes = Counter()
    for task in tasks:
        uid = task["id"]
        if uid in a and uid in b:
            x, y = (hit(task, cohort[uid].get("point")) for cohort in (a, b))
            outcomes[("both" if y else "first_only") if x else ("second_only" if y else "neither")] += 1
    return {
        "variants": [next(iter(x.values()))["variant"] for x in (a, b)],
        "paired": sum(outcomes.values()),
        "outcomes": {k: outcomes[k] for k in ("both", "first_only", "second_only", "neither")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    tasks = annotations()
    cohorts = [read(p) for p in args.predictions]
    if not all(cohorts):
        raise ValueError("Empty or missing predictions")
    report = {"cohorts": [summarize(tasks, c) for c in cohorts]}
    if len(cohorts) == 2:
        report["comparison"] = compare(tasks, cohorts)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    for r in report["cohorts"]:
        print(r["variant"], r["accuracy_on_attempted"], r["timing"], r["responses"])


if __name__ == "__main__":
    main()
