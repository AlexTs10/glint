"""Build shareable measurement tables from the isolated runner. Never publish raw logs."""

import argparse
import itertools
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

from neo_drive.protocol import LOOKAHEAD, POINTER, RATE, STRIDE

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
                "first_turn": trial.get("first_turn"),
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
        row["first_turn"] = r.get("first_turn")
        rows.append(row)
    summary = safety_summary(data["rows"])
    if summary != data["summary"]:
        raise ValueError("Recorded timings disagree with traces")
    summary["no_completion"] = sum(r["stop"] == "no_completion" for r in rows)
    summary["no_end_signal"] = sum(not r["signal_histogram"].get("end") for r in rows)
    summary["reactions_under_200_ms"] = sum(dt < 200 for r in rows for dt in r["reaction_ms"])
    return {"source": "Glint synthetic board", "official": False, "summary": summary, "rows": rows}


def repeated_inputs(events):
    """Describe the final repeated action types. An identical type can have different arguments."""
    kinds = [e.get("action") for e in events]
    allowed = POINTER | {"type", "key", "hold_key", "key_down", "key_up"}
    if not kinds or not set(kinds) <= allowed:
        return {}
    count, pattern = 0, []
    for size in (1, 2, 3):
        unit = kinds[-size:]
        for n in range(2, len(kinds) // size + 1):
            if kinds[-size * n : -size * (n - 1)] != unit:
                break
            if size * n > count:
                count, pattern = size * n, unit
    result = {
        "trailing_pattern": pattern,
        "posts_in_pattern": count,
        "first_to_last_post_s": (
            round((events[-1]["applied_ms"] - events[-count]["applied_ms"]) / 1000, 3) if count else 0
        ),
    }
    for key in ("same_input", "unchanged_capture"):
        observed = [e[key] for e in events if key in e]
        if observed:
            if not all(type(v) is bool for v in observed):
                raise ValueError("Expected boolean action comparisons")
            result[key] = {"true": sum(observed), "measured": len(observed)}
    return result


def posted_timing(raw):
    """Keep actuator timing separate from model output. Never include typed content."""
    events = [e for e in raw["events"] if e.get("status") == "posted"]
    if len(events) != raw["posted"] or any(e["type"] != "action" for e in events):
        raise ValueError("Posted action count disagrees with trace")
    apply = [e["applied_ms"] - e["ms"] for e in events]
    gaps = [b["applied_ms"] - a["applied_ms"] for a, b in itertools.pairwise(events)]
    if any(t < 0 for t in apply) or any(t <= 0 for t in gaps):
        raise ValueError("Invalid input timing")
    tail = raw["duration_s"] - events[-1]["applied_ms"] / 1000 if events else None
    if tail is not None and tail < -0.001:
        raise ValueError("An input ran past the measured task")
    return {
        "after_last_input_s": round(max(0, tail), 3) if events else None,
        "cancel_count": sum(e["type"] == "cancel" for e in raw["events"]),
        "application_ms": dist(apply),
        "posted_gap_ms": dist(gaps),
        "span_ms": round(sum(gaps), 1),
        "rate_after_first_hz": round(1000 * len(gaps) / sum(gaps), 4) if gaps else None,
        "repetition": repeated_inputs(events),
    }


def office(data):
    if data.get("benchmark") in {"office_unchanged_files_after_save", "apps_no_input"}:
        raise ValueError("A scorer control cannot be used as a model result")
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
        "first_turn",
        "evaluation_save_posted",
        "postcondition",
        "reward",
    )
    rows = [{k: r[k] for k in fields if k in r} for r in data["results"]]
    for row, raw in zip(rows, data["results"], strict=True):
        if "reward" in row and "events" in raw:
            row["timing"] = posted_timing(raw)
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
            "no_end_signal": sum(r.get("signals", {}).get("end", 0) == 0 for r in group if "signals" in r),
            "done_without_credit": sum(r.get("stop") == "done" and not r["reward"] for r in group),
            "reward_given_input": (
                float(np.mean([r["reward"] for r in group if r.get("posted")]))
                if any(r.get("posted") for r in group)
                else None
            ),
            "first_input_ms": dist([r.get("first_action_after_speech_ms") for r in group]),
            "duration_s": dist([r["duration_s"] for r in group]),
        }
    return {
        "source": (
            "Adapted OSWorld-Verified application subset"
            if data.get("subset") == "applications"
            else "Adapted OSWorld-Verified Office subset"
        ),
        "subset": data.get("subset", "original"),
        "official": False,
        "attempted": len(rows),
        "errors": len(rows) - len(scored),
        "summary": summaries,
        "rows": rows,
    }


def controls(data):
    if data.get("benchmark") not in {"office_unchanged_files_after_save", "apps_no_input"}:
        raise ValueError("Expected a no-input control")
    applications = data["benchmark"] == "apps_no_input"
    rows = [
        {
            k: row[k]
            for k in ("id", "domain", "evaluation_save_posted", "postcondition", "reward")
            if k in row
        }
        for row in data["results"]
    ]
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate no-input control")
    return {
        "source": (
            "Ubuntu app startup and evaluation postcondition without any model"
            if applications
            else "Ubuntu LibreOffice open and save without any model"
        ),
        "subset": data["subset"],
        "attempted": len(rows),
        "missing_or_failed": data["eligible"] - sum("reward" in r for r in rows),
        "save_shortcuts": sum(bool(r.get("evaluation_save_posted")) for r in rows),
        "nonzero_rewards": sum(r.get("reward", 0) > 0 for r in rows),
        "rows": rows,
    }


def combine_office(parts):
    """Keep the original and extended denominators separate and verify matched controls."""
    rows, seen = [], set()
    for data, control in parts:
        clean = controls(control)
        if (
            clean["missing_or_failed"]
            or clean["nonzero_rewards"]
            or clean["save_shortcuts"] != clean["attempted"]
        ):
            raise ValueError("Review failed or nonzero no-input controls before pooling")
        if data.get("subset", "original") != clean["subset"]:
            raise ValueError("Unmatched control subset")
        for k in ("scorers", "asset_revision", "historical_manifest", "eligible"):
            if data[k] != control[k]:
                raise ValueError("Unmatched control configuration")
        if data["step_limit"] != 100 or data["time_limit_s"] != 95 or data.get("errors", 0):
            raise ValueError("Mismatched Office evaluation budget")
        ids = {r["id"]: r["domain"] for r in data["results"]}
        if len(ids) != len(data["results"]) or seen.intersection(ids):
            raise ValueError("Office tasks must be unique")
        if ids != {r["id"]: r["domain"] for r in clean["rows"]}:
            raise ValueError("Unmatched task controls")
        seen.update(ids)
        rows.extend(data["results"])
    return office({"results": rows, "subset": "original and additional"})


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
    parser.add_argument(
        "--combine-office",
        nargs=3,
        type=Path,
        metavar=("BASELINE_CONTROL", "ADDITIONAL_RUN", "ADDITIONAL_CONTROL"),
    )
    args = parser.parse_args()
    modes = {
        "duplex": duplex,
        "safety": safety,
        "operator": arena,
        "idle": arena,
        "office": office,
        "extra": office,
        "apps": office,
        "apps-controls": controls,
        "office-controls": controls,
        "extra-controls": controls,
    }
    for name in args.suites:
        data = json.loads((args.run / (name + ".json")).read_bytes())
        result = modes[name](data)
        save(args.out / (name + ".json"), result)
        print(name, len(result["rows"]), "cases")
    if args.first_attempt:
        data = json.loads((args.first_attempt / "duplex.json").read_bytes())
        save(args.out / "duplex-interrupted.json", duplex(data, allow_partial=True))
    if args.combine_office:
        base_controls, extra, extra_controls = args.combine_office
        parts = [
            (
                json.loads((run / f"{key}.json").read_bytes()),
                json.loads((control / f"{key}-controls.json").read_bytes()),
            )
            for key, run, control in (("office", args.run, base_controls), ("extra", extra, extra_controls))
        ]
        result = combine_office(parts)
        save(args.out / "office-combined.json", result)
        print("combined", len(result["rows"]), "cases")


if __name__ == "__main__":
    main()
