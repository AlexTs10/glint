"""How far could an ideal selector go on already recorded proposals? No training or inference."""

import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median

from .osworld.prepare import LOGS, ROOT, fetch
from .report import save

SUMS = "d49f0a85900535918509116d0bf29a4ec67572bd16d525913523ae3ea35ba5f8"
ARMS = {"short": (64, 50), "standard": (64, 100), "extended": (361, 100)}


def selected(root):
    cache = root / "logs"
    url = f"https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/resolve/{LOGS}"
    sums = fetch(f"{url}/SHA256SUMS", cache / "SHA256SUMS", SUMS)
    hashes = {name: sha for sha, name in (r.split(None, 1) for r in sums.read_text().splitlines())}

    def verified(rel):
        return fetch(f"{url}/{rel}", cache / rel, hashes[rel])

    with verified("scores.csv").open() as source:
        rows = list(csv.DictReader(source))
    ids = {r["task_id"] for r in rows if r["run"] == "Skydive-Neo-OSS-64-100"}
    by_id = {key: {} for key in sorted(ids)}
    extended = []
    for arm, (count, steps) in ARMS.items():
        name = f"Skydive-Neo-OSS-{count}-{steps}"
        subset = [r for r in rows if r["run"] == name]
        scores = {r["task_id"]: r for r in subset}
        if len(subset) != count or len(scores) != count or not ids <= scores.keys():
            raise ValueError("Unexpected coverage")
        logs = defaultdict(list)
        file = verified(f"Skydive-Neo-OSS/{count}-tasks-{steps}-steps/calls.jsonl")
        with file.open() as stream:
            for line in stream:
                call = json.loads(line)
                task = call["task_id"]
                if (
                    task in scores
                    and call["request_index"] is not None
                    and call["attempt"] == int(scores[task]["selected_attempt"])
                ):
                    logs[task].append(call)
        for key, row in scores.items():
            n = int(row["steps"])
            if (
                row["status"] == "error"
                and key not in ids
                and not n
                and not logs[key]
                and Decimal(row["reward"]) == 0
            ):
                continue
            if row["status"] != "completed":
                raise ValueError("Unexpected attempt status")
            if not n or sorted(c["request_index"] for c in logs[key]) != list(range(1, n + 1)):
                raise ValueError("Numbered calls disagree with score archive")
            elapsed = [Decimal(str(c["post_speech_or_step_ms"])) for c in logs[key]]
            reward = Decimal(row["reward"])
            if any(not t.is_finite() or t <= 0 for t in elapsed) or not 0 <= reward <= 1:
                raise ValueError("Invalid clock or reward")
            record = {"reward": reward, "ms": sum(elapsed), "steps": n}
            if arm == "extended":
                extended.append(record)
            if key not in ids:
                continue
            if by_id[key].setdefault("domain", row["domain"]) != row["domain"]:
                raise ValueError("Different domain on the same ID")
            by_id[key][arm] = record
    if len(extended) != 359:
        raise ValueError("Expected 359 attempts with time and two errors without actions")
    return list(by_id.values()), extended


def horizons(rows):
    """Count complete recorded call sequences. Do not assign rewards at unobserved cutoffs."""
    credit = sum(r["reward"] for r in rows)
    result = []
    for seconds in (30, 60, 95, 120, 300, 600):
        inside = [r for r in rows if r["ms"] <= seconds * 1000]
        earned = sum(r["reward"] for r in inside)
        result.append(
            {
                "call_budget_s": seconds,
                "recorded_sequences_within_budget": len(inside),
                "share_of_total_recorded_credit_pct": round(float(100 * earned / credit), 2)
                if credit
                else None,
                "longer_sequences": len(rows) - len(inside),
            }
        )
    return result


def totals(rows):
    reward = sum(r["reward"] for r in rows)
    ms = sum(r["ms"] for r in rows)
    return {
        "n": len(rows),
        "mean_reward_pct": round(float(100 * reward / len(rows)), 4),
        "numbered_calls": sum(r["steps"] for r in rows),
        "sum_call_s": round(float(ms / 1000), 3),
        "call_s_on_zero_reward": round(float(sum(r["ms"] for r in rows if r["reward"] == 0) / 1000), 3),
        "median_task_call_s": round(float(median(r["ms"] for r in rows) / 1000), 3),
        "call_seconds_per_reward": round(float(ms / 1000 / reward), 3) if reward else None,
    }


def compare(rows, a, b):
    pairs = [(row[a], row[b]) for row in rows]
    delta = [y["reward"] - x["reward"] for x, y in pairs]
    best = [max((x, y), key=lambda p: (p["reward"], -p["ms"])) for x, y in pairs]
    wins_only = [y if y["reward"] > x["reward"] else x for x, y in pairs]
    off = []
    for domain in {r["domain"] for r in rows}:
        remaining = [v for r, v in zip(rows, delta, strict=True) if r["domain"] != domain]
        if remaining:
            off.append(round(float(100 * sum(remaining) / len(remaining)), 3))
    return {
        "runs": [a, b],
        "first_higher": sum(d < 0 for d in delta),
        "second_higher": sum(d > 0 for d in delta),
        "equal": sum(d == 0 for d in delta),
        "second_minus_first_pp": round(float(100 * sum(delta) / len(delta)), 3),
        "omit_one_domain_pp_range": [min(off), max(off)] if off else None,
        "both_zero": sum(x["reward"] == y["reward"] == 0 for x, y in pairs),
        "both_full": sum(x["reward"] == y["reward"] == 1 for x, y in pairs),
        "second_recorded_s": {
            outcome: round(
                float(sum(y["ms"] for x, y in pairs if test(y["reward"] - x["reward"])) / 1000), 3
            )
            for outcome, test in (
                ("higher", lambda change: change > 0),
                ("equal", lambda change: change == 0),
                ("lower", lambda change: change < 0),
            )
        },
        "best_recorded": totals(best),
        "second_only_for_strict_wins": totals(wins_only),
        "run_both_s": round(float(sum(x["ms"] + y["ms"] for x, y in pairs) / 1000), 3),
    }


def union(path, n, groups):
    by_variant = defaultdict(dict)
    with path.open() as stream:
        for r in csv.DictReader(stream):
            records = by_variant[r["variant"]]
            if r["id"] in records or r["hit"] not in {"0", "1"}:
                raise ValueError("Unexpected duplicate or hit label")
            records[r["id"]] = int(r["hit"])
    ids = set().union(*(row.keys() for row in by_variant.values()))
    if len(ids) != n or any(v.keys() != ids for v in by_variant.values()):
        raise ValueError("Unequal coverage")
    result = {}
    for group, names in groups.items():
        hits = sum(any(by_variant[name][k] for name in names) for k in ids)
        result[group] = {"variants": names, "any_hit": hits, "n": n, "percent": round(100 * hits / n, 2)}
    return result


def measure(results, records, extended):
    full = ["neo-voice", "neo-voice-boundary", "neo-text"]
    fixed = [f"{quant}-fixed-{edge}" for quant in ("hybrid", "int4") for edge in (1280, 1920)]
    text = [s.replace("fixed", "text") for s in fixed]
    return {
        "scope": "Upper bounds using observed task outcomes and answer keys. No implemented router.",
        "release_revision": LOGS,
        "cohort": "Isolated OSS 64-task releases and the same IDs in OSS 361",
        "runs": {k: totals([r[k] for r in records]) for k in ARMS},
        "timing_audit": {
            "interpretation": "Post hoc. A full recorded sequence must fit before its credit is counted. No scoring of interrupted trajectories.",
            "matched": {k: horizons([r[k] for r in records]) for k in ARMS},
            "extended_361": {
                "errors_without_steps": 2,
                "completed_attempts": totals(extended),
                "timed_sequences": horizons(extended),
            },
        },
        "matched": [compare(records, "standard", "extended"), compare(records, "standard", "short")],
        "grounding": union(
            results / "screenspot.csv", 1581, {"voice_text": [full[0], full[2]], "all": full}
        ),
        "paired": union(
            results / "precision.csv", 256, {"fixed": fixed, "written": text, "all": fixed + text}
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("results/evaluation"))
    args = parser.parse_args()
    save(args.results / "reasoning.json", measure(args.results, *selected(ROOT)))
