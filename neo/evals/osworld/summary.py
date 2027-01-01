"""Reconcile reported local subsets with their controls and the public Neo score archive."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median

from evals.hearing.observe import summarize
from evals.report import dist, save

from .prepare import LOGS, ROOT, fetch, inventory

AUTHOR = "Skydive-Neo-OSS-361-100"
SIZE = {"office": 54, "extra": 36, "apps": 12}
CALLS = "Skydive-Neo-OSS/361-tasks-100-steps/calls.jsonl"


def reference(root):
    plan = inventory(root)
    with (root / "logs/scores.csv").open() as source:
        rows = [r for r in csv.DictReader(source) if r["run"] == AUTHOR]
    index = {r["task_id"]: r for r in rows}
    if not len(index) == len(rows) == 361:
        raise ValueError("Incomplete public score file")
    file = fetch(
        f"https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/resolve/{LOGS}/{CALLS}",
        root / "logs" / CALLS,
        "e4fa10d81e205617911066a2eb955e8a178acf0ec654713bcb3f64c24c6a0287",
    )
    calls = defaultdict(list)
    with file.open() as stream:
        for line in stream:
            call = json.loads(line)
            task = call["task_id"]
            if call["request_index"] is not None and call["attempt"] == int(
                index[task]["selected_attempt"]
            ):
                calls[task].append(call)
    for task, row in index.items():
        selected = calls[task]
        row["logged_call_s"] = sum(c["post_speech_or_step_ms"] / 1000 for c in selected)
        row["effort"] = Counter(c["reasoning_effort"] for c in selected)
    return {
        r["id"]: {
            **index["osworld_" + r["domain"] + "_" + r["id"][:8]],
            "matched": r["in_matched64"],
        }
        for r in plan
    }


def check(control, run, name):
    rows = run["rows"]
    known = {r["id"]: r["domain"] for r in control["rows"]}
    ids = {r["id"]: r["domain"] for r in rows}
    if (
        control["subset"] != run["subset"]
        or control["missing_or_failed"]
        or control["nonzero_rewards"]
        or any(r["reward"] != 0 for r in control["rows"])
        or len(known) != len(control["rows"])
        or len(known) != SIZE[name]
    ):
        raise ValueError("Incomplete or nonzero control")
    if len(ids) != len(rows) or not ids.items() <= known.items():
        raise ValueError("A task was duplicated or is missing its control")
    for row in rows:
        if "reward" in row and not 0 <= row["reward"] <= 1:
            raise ValueError("Invalid task reward")
    return rows


def summary(loaded, ref):
    ids, groups = set(), {"all": []}
    planned, errors = 0, {}
    for key, (control, model) in loaded.items():
        rows = check(control, model, key)
        planned += SIZE[key]
        for r in rows:
            uid = r["id"]
            if uid in ids or ref[uid]["domain"] != r["domain"]:
                raise ValueError("Unexpected overlap or domain")
            ids.add(uid)
            if "reward" not in r:
                errors[uid] = r.get("postcondition", "unscored")
                continue
            for name in ("all", key, r["domain"]):
                groups.setdefault(name, []).append(r)

    def stats(rows):
        if not rows:
            return {"n": 0}
        published = [ref[r["id"]] for r in rows]
        prior = sum(Decimal(r["reward"]) for r in published)
        credited = [r for r in rows if r["reward"] > 0]
        posted = [r for r in rows if r["posted"]]
        done = [r for r in rows if r["stop"] == "done"]
        no_end = [r for r in rows if not r["signals"].get("end")]
        first = [r["first_action_after_speech_ms"] for r in posted]
        if any(t is None for t in first):
            raise ValueError("Missing time for a posted input")
        # A single action supplies no rate and contributes no interval.
        series = [r for r in posted if r["posted"] >= 2 and "timing" in r]
        intervals = sum(r["posted"] - 1 for r in series)
        observation_ms = sum(r["timing"]["span_ms"] for r in series)
        rates = [r["timing"]["rate_after_first_hz"] for r in series]
        median_apply = [r["timing"]["application_ms"]["p50"] for r in posted if "timing" in r]
        captures = [r.get("xvfb_capture_and_jpeg_median_ms") for r in rows]
        timed_out = [r for r in rows if r["stop"] == "timeout"]
        tails = [r["timing"]["after_last_input_s"] for r in timed_out if r["posted"] and "timing" in r]
        return {
            "n": len(rows),
            "first_turn_observation": summarize(rows),
            "mean_reward_pct": round(100 * sum(r["reward"] for r in rows) / len(rows), 3),
            "full_credit": sum(r["reward"] == 1 for r in rows),
            "partial_credit": sum(0 < r["reward"] < 1 for r in rows),
            "zero_credit": len(rows) - len(credited),
            "posted_any": len(posted),
            "no_end": len(no_end),
            "neither_end_nor_input": sum(not r["posted"] for r in no_end),
            "done": len(done),
            "done_zero_credit": sum(r["reward"] == 0 for r in done),
            "end_states": dict(Counter(r["stop"] for r in rows)),
            "timeout_without_input": sum(not r["posted"] for r in timed_out),
            "timeout_posted_in_final_2s": sum(t <= 2 for t in tails),
            "timeout_last_input_to_cutoff_s": dist(tails),
            "posted_inputs": sum(r["posted"] for r in rows),
            "session_rate_hz": round(
                sum(r["posted"] for r in rows) / sum(r["duration_s"] for r in rows), 4
            ),
            "under_300_ms_after_speech": sum(0 <= t < 300 for t in first),
            "before_speech_end": sum(t < 0 for t in first),
            "first_input_ms": dist(first),
            "first_applied_ms": dist([r.get("first_applied_after_speech_ms") for r in posted]),
            "task_median_apply_ms": dist(median_apply),
            "task_median_xvfb_capture_and_jpeg_ms": dist(captures),
            "task_rates_after_first_hz": dist(rates),
            "tasks_at_least_5_hz": sum(t >= 5 for t in rates),
            "input_intervals": intervals,
            "pooled_rate_after_first_hz": round(1000 * intervals / observation_ms, 4)
            if observation_ms
            else None,
            "duration_s": dist([r["duration_s"] for r in rows]),
            "posted_actions": dist([r["posted"] for r in rows]),
            "author_same_ids": {
                "matched64_overlap": sum(r["matched"] for r in published),
                "mean_reward_pct": float((100 * prior / len(rows)).quantize(Decimal("0.001"))),
                "median_selected_attempt_s": median(float(r["elapsed_s"]) for r in published),
                "median_steps": median(int(r["steps"]) for r in published),
                "n_multiple_attempts": sum(int(r["attempts"]) > 1 for r in published),
                "n_elapsed_above_95_s": sum(float(r["elapsed_s"]) > 95 for r in published),
                "calls_by_effort": dict(sum((r["effort"] for r in published), Counter())),
                "median_call_sum_s": round(median(r["logged_call_s"] for r in published), 3),
                "n_call_sum_above_95_s": sum(r["logged_call_s"] > 95 for r in published),
            },
        }

    return {
        "scope": "Adapted local tasks. Release metrics cover different sessions, speech, software and time budgets.",
        "official": False,
        "public_run": AUTHOR,
        "log_revision": LOGS,
        "planned": planned,
        "attempted": len(ids),
        "unscored": errors,
        "unmeasured_of_361": 361 - len(groups["all"]),
        "statistics": {k: stats(rows) for k, rows in groups.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("results/evaluation"))
    parser.add_argument("--suites", nargs="+", choices=list(SIZE), default=list(SIZE))
    args = parser.parse_args()
    pairs = {
        name: [
            json.loads((args.reports / f"{name}{suffix}.json").read_bytes()) for suffix in ("-controls", "")
        ]
        for name in args.suites
    }
    result = summary(pairs, reference(ROOT))
    save(args.reports / "desktop.json", result)
    print(result["statistics"]["all"])


if __name__ == "__main__":
    main()
