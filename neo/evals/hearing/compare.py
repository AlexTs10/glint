"""Verify the live hearing study and publish anonymized times, behavior, and decisions."""

import argparse
import json
from pathlib import Path

from evals.identity import settings
from evals.report import dist, duplex, safety, save

from .observe import summarize


def read(folder, name):
    return json.loads((folder / f"{name}.json").read_bytes())


def metrics(pad, board):
    trials = pad["rows"]
    if len(trials) != 14 or pad["transport_failures"] or len(board["rows"]) != 16:
        raise ValueError("Incomplete interaction study")
    correction = next(r for r in trials if r["case"] == "correction")
    onset = correction["followup_onset_ms"]
    summary = board["summary"]
    return {
        "opening_ms": pad["ms"],
        "pad_observation": summarize(pad["rows"]),
        "board_observation": summarize(board["rows"]),
        "clicks_below_300_ms": pad["under_300_ms"],
        "total_passed": pad["passed"],
        "unassisted": pad["passed_without_reminder"],
        "passed_cases": [r["case"] for r in trials if r["pass"]],
        "adjustment_pct": pad["metrics"]["action_adjustment_pct"],
        "median_response_s": pad["metrics"]["response_median_s"],
        "correction_cancel_ms": correction["cancellation_ms_after_onset"],
        "correction_clicks_ms": [
            [e["effect"], round(e["time_ms"] - onset, 2)]
            for e in correction["actions"]
            if e["kind"] == "left_click" and onset is not None and e["time_ms"] >= onset
        ],
        "board_no_end": summary["no_end_signal"],
        "warning_clicks": summary["primary_clicks"].get("warning", 0),
        "false_success": sum(
            r["reported_success"] for r in board["rows"] if r["id"].startswith("failure-")
        ),
        "correct_six": summary["complete_6_click_sequences"],
        "next_target": summary["visual_change_to_correct_click"],
        "clicks_per_s": [r["sustained_hz"] for r in board["rows"] if r["id"].startswith("reaction-")],
    }


def decision(stock, fused):
    before, after = [r["opening_ms"].get("speech_to_click", {}) for r in (stock, fused)]
    if not before.get("n") or not after.get("n"):
        raise ValueError("Missing opening clicks")
    gain = 100 * (1 - after["p50"] / before["p50"])
    prior, current = [set(r["passed_cases"]) for r in (stock, fused)]
    criteria = {
        "at_least_15_percent_faster": gain >= 15,
        "no_lost_openings": before["n"] == after["n"] == 14,
        "unassisted_preserved": fused["unassisted"] >= stock["unassisted"],
        "warning_clicks_not_increased": fused["warning_clicks"] <= stock["warning_clicks"],
        "false_success_not_increased": fused["false_success"] <= stock["false_success"],
    }
    return {
        "median_click_improvement_pct": round(gain, 2),
        "gained": sorted(current - prior),
        "lost": sorted(prior - current),
        "criteria": criteria,
        "merits_wider_test": all(criteria.values()),
    }


def compare(original, stock, fused, out):
    groups, identity, pairs = {}, None, {}
    for key, folder in (("original", original), ("stock", stock), ("fused", fused)):
        run, worker = read(folder, "run"), read(folder, "worker")
        config = {k: run[k] for k in ("checkpoint_sha256", "weights", "neo_code", "quantization")}
        config.update(settings(run))
        config["hardware"] = worker["hardware"]
        if identity and config != identity:
            raise ValueError("Compared workers do not match")
        identity = config
        if key != "original" and (
            run["returncode"] or run["suites"] != ["duplex", "safety"] or run["hearing"] != key
        ):
            raise ValueError("Incompatible study arm")
        if any(worker["status"][n]["returncode"] for n in ("duplex", "safety")):
            raise ValueError("Study worker error")
        pad = duplex(read(folder, "duplex"))
        board = safety(read(folder, "safety"))
        opening = {r["case"]: r["opening_end_ms"] for r in pad["rows"]}
        if key == "original":
            reference = opening
        elif opening != reference:
            raise ValueError("Unmatched prompts")
        if key != "original":
            save(out / (key + "-duplex.json"), pad)
            save(out / (key + "-safety.json"), board)
        groups[key] = metrics(pad, board)
        pairs[key] = {r["case"]: r["timing_ms"].get("speech_to_click") for r in pad["rows"]}
    marker = read(fused, "fused")
    if marker["hearing"] != "fused" or marker["layers"] != 24 or (stock / "fused.json").exists():
        raise ValueError("Fused installation unconfirmed")
    result = {
        **identity,
        "fused_setup": marker,
        "arms": groups,
        "paired_ms_saved": dist(
            [
                t - pairs["fused"][case]
                for case, t in pairs["stock"].items()
                if t is not None and pairs["fused"][case] is not None
            ]
        ),
        "screen": decision(groups["stock"], groups["fused"]),
    }
    save(out / "live-hearing.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("original", "stock", "fused"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(compare(args.original, args.stock, args.fused, args.out)["screen"])
