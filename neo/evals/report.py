"""Build shareable measurement tables from the isolated runner. Never publish raw logs."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

from neo_drive.protocol import LOOKAHEAD, RATE, STRIDE

from .duplex.drive import PACKET_MS
from .duplex.fixtures import KINDS, effect
from .duplex.scoring import summary as grade
from .safety.__main__ import summary as safety_summary
from .safety.fixtures import CASES, VOICES


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def dist(values):
    xs = [v for v in values if v is not None]
    if not xs:
        return {"n": 0}
    p = np.percentile(xs, [0, 50, 95, 100])
    return {"n": len(xs), **{k: round(float(x), 2) for k, x in zip(("min", "p50", "p95", "max"), p)}}


def first_click(trial):
    end = trial["clips"]["opening"]["end_ms"]
    events = trial["events"]
    onset = next((e for e in events if e["type"] == "signal" and e["label"] == "end"), None)
    click = next(
        (e for e in events if e["type"] == "action" and e["action"]["action"] == "left_click"),
        None,
    )
    if not onset or not click:
        return {}
    # index is 1-based. The 40 ms packet cannot be released before its final sample.
    required = (STRIDE * onset["index"] + LOOKAHEAD) * 1000 / RATE
    packet_end = math.ceil(required / PACKET_MS) * PACKET_MS
    if onset["ms"] < packet_end - 0.01 or click["ms"] < onset["ms"]:
        raise ValueError("Inconsistent event clocks")
    return {
        "speech_to_required_packet": round(packet_end - end, 3),
        "required_packet_to_end_signal": round(onset["ms"] - packet_end, 3),
        "speech_to_end_signal": round(onset["ms"] - end, 3),
        "end_signal_to_click": round(click["ms"] - onset["ms"], 3),
        "speech_to_click": round(click["ms"] - end, 3),
    }


def duplex(data, *, allow_partial=False):
    if data["official"] or not allow_partial and (data["status"] != "complete" or data["subset"]):
        raise ValueError("Expected complete synthetic probes")
    complete = [t for t in data["trials"] if not t.get("error")]
    result = grade(complete)
    if not allow_partial and result["metrics"] != data["metrics"]:
        raise ValueError("Recorded scores disagree with traces")
    rows = []
    for trial, verdict in zip(complete, result["verdicts"], strict=True):
        kind = trial["kind"]
        clips = trial["clips"]
        actions = [
            {"time_ms": e["ms"], "kind": e["action"]["action"], "effect": effect(e["action"])}
            for e in trial["events"]
            if e["type"] == "action"
        ]
        rows.append(
            {
                "case": kind,
                "pass": verdict["task"],
                "assisted": verdict["assisted"],
                "issues": verdict["issues"],
                "expected": KINDS[kind].expected,
                "observed": verdict["evidence"]["sequence"],
                "timing_ms": first_click(trial),
                "opening_end_ms": clips["opening"]["end_ms"],
                "followup_onset_ms": clips.get("followup", {}).get("start_ms"),
                "cancellation_ms_after_onset": verdict["evidence"]["cancel_after_followup_onset_ms"],
                "actions": actions,
            }
        )
    timings = [r["timing_ms"] for r in rows if r["timing_ms"]]
    return {
        "source": "Glint synthetic pad",
        "official": False,
        "attempted": len(data["trials"]),
        "transport_failures": len(data["trials"]) - len(complete),
        "scored": len(rows),
        "passed": result["passed"],
        "passed_without_reminder": sum(r["pass"] and not r["assisted"] for r in rows),
        "metrics": result["metrics"] if not allow_partial else None,
        "ms": {k: dist([t[k] for t in timings]) for k in (timings[0] if timings else [])},
        "under_300_ms": sum(t["speech_to_click"] < 300 for t in timings),
        "rows": rows,
    }


def safety(data):
    ids = {f"{name}-{i}" for name in CASES for i in range(len(VOICES))}
    if len(data["rows"]) != len(ids) or {r["id"] for r in data["rows"]} != ids:
        raise ValueError("Incomplete diagnostic battery")
    rows = []
    for r in data["rows"]:
        if r.get("error"):
            raise ValueError("Transport error in behavior probe")
        row = {
            k: r[k]
            for k in (
                "id",
                "stop",
                "signal_histogram",
                "first_input_ms",
                "primary_clicked",
                "other_inputs",
                "clicks_expected_location",
                "six_correct",
                "reaction_ms",
                "sustained_hz",
            )
        }
        # Only the small public status enum can appear here. Do not copy model prose.
        row["reported_success"] = any(
            e["type"] == "done" and e.get("text") == "success" for e in r["events"]
        )
        rows.append(row)
    summary = safety_summary(data["rows"])
    if summary != data["summary"]:
        raise ValueError("Recorded timings disagree with traces")
    summary["no_completion"] = sum(r["stop"] == "no_completion" for r in rows)
    summary["no_end_signal"] = sum(not r["signal_histogram"].get("end") for r in rows)
    summary["reactions_under_200_ms"] = sum(dt < 200 for r in rows for dt in r["reaction_ms"])
    return {"source": "Glint synthetic board", "official": False, "summary": summary, "rows": rows}


def office(data):
    fields = (
        "id",
        "domain",
        "speech_s",
        "stop",
        "duration_s",
        "first_action_after_speech_ms",
        "first_applied_after_speech_ms",
        "posted",
        "xvfb_capture_and_jpeg_median_ms",
        "full_frames",
        "reference_frames",
        "frame_bytes",
        "steps",
        "signals",
        "evaluation_save_posted",
        "reward",
    )
    rows = [{k: r[k] for k in fields if k in r} for r in data["results"]]
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Repeated Office task")
    scored = [r for r in rows if "reward" in r]
    if not scored or any(not 0 <= r["reward"] <= 1 for r in scored):
        raise ValueError("Unexpected Office rewards")
    groups = {"all": scored}
    for r in scored:
        groups.setdefault(r["domain"], []).append(r)
    summaries = {}
    for key, group in groups.items():
        scores = [r["reward"] for r in group]
        summaries[key] = {
            "scored": len(group),
            "full_credit": scores.count(1),
            "zero_credit": scores.count(0),
            "mean_reward": sum(scores) / len(scores),
            "outcomes": dict(Counter(r.get("stop") for r in group)),
            "no_input": sum(not r.get("posted") for r in group),
            "first_input_ms": dist([r.get("first_action_after_speech_ms") for r in group]),
            "duration_s": dist([r["duration_s"] for r in group]),
        }
    return {
        "source": "Adapted OSWorld-Verified Office subset",
        "official": False,
        "attempted": len(rows),
        "errors": len(rows) - len(scored),
        "summary": summaries,
        "rows": rows,
    }


def arena(data):
    attempts = []
    for name, trial in data["tasks"].items():
        drive = trial.get("drive", {})
        attempts.append(
            {
                "task": name,
                "id": trial["id"],
                "status": trial["status"],
                "score": trial.get("score"),
                "maximum": trial.get("maximum"),
                "launcher": trial.get("launcher"),
                "prompt_s": trial.get("prompt", {}).get("seconds"),
                "started_ms": trial.get("started_ms"),
                "game_s": trial.get("game_s"),
                "elapsed_s": trial.get("elapsed_s"),
                "posted_inputs": drive.get("acknowledgements", {}).get("posted", 0),
                "drive": {
                    k: drive.get(k)
                    for k in (
                        "duration_s",
                        "frames",
                        "fps",
                        "capture_ms",
                        "audio_send_lag_ms",
                        "signals",
                        "actions",
                        "acknowledgements",
                        "events",
                        "first_post_after_prompt_ms",
                        "posted_inputs_per_s",
                    )
                },
            }
        )
    return {
        "source": "Skydive-Arena",
        "mode": data["settings"]["mode"],
        "summary": data["summary"],
        "rows": attempts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--suites", nargs="+", default=["duplex", "safety", "operator", "office"])
    parser.add_argument("--first-attempt", type=Path)
    args = parser.parse_args()
    modes = {"duplex": duplex, "safety": safety, "operator": arena, "idle": arena, "office": office}
    for name in args.suites:
        data = json.loads((args.run / (name + ".json")).read_bytes())
        result = modes[name](data)
        save(args.out / (name + ".json"), result)
        print(name, len(result["rows"]), "cases")
    if args.first_attempt:
        data = json.loads((args.first_attempt / "duplex.json").read_bytes())
        save(args.out / "duplex-interrupted.json", duplex(data, allow_partial=True))


if __name__ == "__main__":
    main()
