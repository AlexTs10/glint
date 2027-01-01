"""Replay paired full-frame point agreement without inference or label-based routing."""

import argparse
import csv
import json
from pathlib import Path

from evals.report import save

RESULTS = Path(__file__).resolve().parents[2] / "results/evaluation"


def point(row):
    if row["status"] in ("left_click", "right_click", "double_click", "triple_click"):
        x, y = float(row["x"]), float(row["y"])
        if not (0 <= x <= 1000 and 0 <= y <= 1000):
            raise ValueError("Invalid normalized point")
        return x, y
    if row["x"] or row["y"] or int(row["hit"]):
        raise ValueError("Unexpected point for a non-click")
    return None


def view(rows):
    if len({r["id"] for r in rows}) != len(rows) or not rows:
        raise ValueError("Expected distinct targets")
    points = {}
    for row in rows:
        hit = int(row["hit"])
        ms = float(row["elapsed_ms"])
        if hit not in (0, 1) or not 0 < ms < float("inf"):
            raise ValueError("Unexpected outcome")
        points[row["id"]] = (point(row), hit, ms)
    return points


def rate(seconds, hits):
    return round(seconds / hits, 3) if hits else None


def compare(small, large):
    if small.keys() != large.keys():
        raise ValueError("Unpaired inputs")
    pairs = [(small[k], large[k]) for k in sorted(small)]
    sec = sum(row[2] for pair in pairs for row in pair) / 1000
    base = {}
    for name, arm in (("1280", small), ("1920", large)):
        hits = sum(row[1] for row in arm.values())
        clicks = sum(row[0] is not None for row in arm.values())
        base[name] = {
            "hits": hits,
            "clicks": clicks,
            "wrong_clicks": clicks - hits,
            "decoder_s_per_hit": rate(sum(row[2] for row in arm.values()) / 1000, hits),
        }
    large_s = sum(r[2] for r in large.values()) / 1000
    outcomes = {}
    for threshold in (0, 5, 10, 20):
        selected = [
            y
            for x, y in pairs
            if x[0] is not None
            and y[0] is not None
            and max(abs(a - b) for a, b in zip(x[0], y[0], strict=True)) <= threshold
        ]
        hits = sum(row[1] for row in selected)
        wrong = len(selected) - hits
        avoided = base["1920"]["wrong_clicks"] - wrong
        outcomes[str(threshold)] = {
            "agreed": len(selected),
            "correct": hits,
            "wrong": wrong,
            "abstain": len(pairs) - len(selected),
            "correct_pct_on_accepted": round(100 * hits / len(selected), 2) if selected else None,
            "correct_pct_on_all": round(100 * hits / len(pairs), 2),
            "lost_large_hits": base["1920"]["hits"] - hits,
            "avoided_wrong_clicks": avoided,
            "decoder_s_per_hit": rate(sec, hits),
            "extra_decoder_s_per_wrong_click_avoided": rate(sec - large_s, avoided),
        }
    return {
        "n": len(pairs),
        "single_view": base,
        "both_views_decoder_s": round(sec, 3),
        "small_hit_only": sum(x[1] and not y[1] for x, y in pairs),
        "large_hit_only": sum(y[1] and not x[1] for x, y in pairs),
        "both_miss": sum(not x[1] and not y[1] for x, y in pairs),
        "both_hit": sum(x[1] and y[1] for x, y in pairs),
        "threshold_per_axis": outcomes,
    }


def audit(base):
    with (base / "precision.csv").open() as source:
        rows = list(csv.DictReader(source))
    published = json.loads((base / "precision.json").read_bytes())["conditions"]
    result = {}
    tasks = None
    for worker in ("hybrid", "int4"):
        arms = []
        for edge in (1280, 1920):
            name = f"{worker}-fixed-{edge}"
            values = view([r for r in rows if r["variant"] == name])
            score = published[name]["accuracy_on_attempted"]
            if score["n"] != len(values) or score["correct"] != sum(v[1] for v in values.values()):
                raise ValueError("Single-view score discrepancy")
            if tasks is not None and values.keys() != tasks:
                raise ValueError("Mismatched tasks")
            tasks = values.keys()
            arms.append(values)
        result[worker] = compare(*arms)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=RESULTS)
    args = parser.parse_args()
    save(args.base / "agreement.json", audit(args.base))
