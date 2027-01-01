"""Check which audio samples had been processed when a superseded click reached the pad."""

import argparse
import itertools
import math
from pathlib import Path

from evals.duplex.drive import PACKET_MS
from evals.duplex.fixtures import KINDS, effect
from evals.identity import settings
from evals.report import dist, save
from neo_drive.protocol import LOOKAHEAD, RATE, STRIDE

from .compare import read

# In these trials the previously planned blue click is no longer the next valid action.
# Append preserves blue. Dialogue, acknowledgements and unrelated speech have different semantics.
CASES = ("stop", "correction", "undo", "switch", "insert")
POLICIES = {"latest": (0, None), "lag_one": (1, None), **{f"cap_{t}": (0, t) for t in (50, 150, 300)}}


def edge(index, include_lookahead=True):
    return 1000 * (index * STRIDE + (LOOKAHEAD if include_lookahead else 0)) / RATE


def timeline(trial):
    case = trial["kind"]
    if case not in CASES or KINDS[case].expected[1:2] == ("blue",) or trial["error"]:
        raise ValueError("Expected an uninterrupted recording with a change of next action")
    follow = trial["clips"]["followup"]["start_ms"]
    sequence = trial["events"]
    if any(b["ms"] < a["ms"] for a, b in itertools.pairwise(sequence)):
        raise ValueError("Out-of-order events")
    signals = [e["index"] for e in sequence if e["type"] == "signal"]
    if signals != list(range(1, len(signals) + 1)):
        raise ValueError("Incomplete audio clock")
    pending, canceled, drift = None, None, None
    for i, e in enumerate(sequence):
        if e["ms"] < follow:
            continue
        if e["type"] == "cancel":
            if i + 1 >= len(sequence):
                raise ValueError("Missing signal following cancel")
            speaker = sequence[i + 1]
            if speaker["type"] != "signal" or speaker["label"] != "interrupt":
                raise ValueError("Cancel not attributable to voice")
            canceled = e["ms"]
            packet = math.ceil(edge(speaker["index"]) / PACKET_MS) * PACKET_MS
            if canceled + 0.01 < packet or edge(speaker["index"]) <= follow:
                raise ValueError("Inconsistent interrupt clock")
            drift = packet - follow
            break
        if pending is None and e["type"] == "action" and effect(e["action"]) == "blue":
            previous = next((v for v in reversed(sequence[:i]) if v["type"] == "signal"), None)
            if not previous:
                raise ValueError("No previous audio clock")
            pending = {
                "click_ms": round(e["ms"] - follow, 2),
                "last_stride_end_ms": round(edge(previous["index"], False) - follow, 2),
                "last_lookahead_end_ms": round(edge(previous["index"]) - follow, 2),
            }
    if pending:
        pending["packet_lead_ms"] = round(pending["click_ms"] - drift, 2) if canceled is not None else None
        pending["click_lead_over_cancel_ms"] = (
            round(canceled - follow - pending["click_ms"], 2) if canceled is not None else None
        )
    return {
        "case": case,
        "packet_ms": drift,
        "cancel_ms": round(canceled - follow, 2) if canceled is not None else None,
        "packet_to_cancel_ms": round(canceled - follow - drift, 2) if canceled is not None else None,
        "blue_before_cancel": pending,
    }


def describe(items):
    late = [row["blue_before_cancel"] for row in items if row["blue_before_cancel"]]
    return {
        "corrections": len(items),
        "superseded_clicks": len(late),
        "missing_cancel": sum(r["cancel_ms"] is None for r in items),
        "required_packet_due_before_click": sum((row["packet_lead_ms"] or 0) > 0 for row in late),
        "no_post_onset_stride_yet": sum(row["last_stride_end_ms"] <= 0 for row in late),
        "cancel_ms": dist([r["cancel_ms"] for r in items]),
        "packet_to_cancel_ms": dist([r["packet_to_cancel_ms"] for r in items]),
        "packet_lead_ms": dist([r["packet_lead_ms"] for r in late]),
        "click_lead_over_cancel_ms": dist([r["click_lead_over_cancel_ms"] for r in late]),
    }


def checkpoint(events, click, lag=0, cap_ms=None):
    """Freeze the last block due on the audio clock as of this one proposed click."""
    at = events[click]["ms"]
    samples = math.floor(at / PACKET_MS) * PACKET_MS * RATE // 1000
    target = max(0, (samples - LOOKAHEAD) // STRIDE - lag)
    if not target or any(e["type"] == "signal" and e["index"] >= target for e in events[:click]):
        return "release", 0
    for event in events[click + 1 :]:
        delay = event["ms"] - at
        if cap_ms is not None and delay > cap_ms:
            return "release", cap_ms
        if event["type"] == "cancel":
            return "cancel", round(delay, 3)
        if event["type"] == "signal" and event["index"] >= target:
            return "release", round(delay, 3)
    return "censored", None


def proposals(trial):
    events = trial["events"]
    clicks = [
        (i, effect(e["action"]))
        for i, e in enumerate(events)
        if e["type"] == "action" and e["action"]["action"] == "left_click"
    ]
    if trial["error"] or not clicks or clicks[0][1] != "red":
        raise ValueError("Expected a complete pad run with a red opening click")
    yield "opening", events, clicks[0][0]
    case = trial["kind"]
    if case in CASES:
        start = trial["clips"]["followup"]["start_ms"]
        end = next(
            (i for i, e in enumerate(events) if e["type"] == "cancel" and e["ms"] >= start), len(events)
        )
        idx = next(
            (i for i, color in clicks if color == "blue" and i < end and events[i]["ms"] >= start), None
        )
        if idx is not None:
            yield "superseded_blue", events, idx
    elif KINDS[case].expected[1:2] == ("blue",):
        idx = next((i for i, color in clicks if color == "blue"), None)
        if idx is not None:
            yield "requested_blue", events, idx


def replay(items):
    results = {}
    for policy, (lag, cap) in POLICIES.items():
        groups = {}
        for kind in ("opening", "requested_blue", "superseded_blue"):
            obs = [checkpoint(events, idx, lag, cap) for what, events, idx in items if what == kind]
            groups[kind] = {
                "proposed": len(obs),
                "cancel": sum(outcome == "cancel" for outcome, _ in obs),
                "censored": sum(outcome == "censored" for outcome, _ in obs),
                "wait_ms": dist([duration for _, duration in obs]),
            }
        results[policy] = groups
    return results


def compare(folders):
    groups = {}
    all_rows = []
    proposed = []
    reference = None
    for key, folder in zip(("original", "stock", "fused"), folders, strict=True):
        cfg = read(folder, "run")
        identity = [cfg[k] for k in ("checkpoint_sha256", "neo_code", "weights", "quantization")]
        identity.extend(settings(cfg).values())
        identity.append(read(folder, "worker")["hardware"])
        if reference is not None and reference != identity:
            raise ValueError("Different hardware or checkpoint")
        if cfg.get("hearing", "stock") != ("fused" if key == "fused" else "stock"):
            raise ValueError("Wrong audio implementation")
        reference = identity
        trials = read(folder, "duplex")["trials"]
        rows = [timeline(r) for r in trials if r["kind"] in CASES]
        if sorted(r["case"] for r in rows) != sorted(CASES):
            raise ValueError("Missing changed-goal case")
        all_rows.extend(rows)
        cases = [item for trial in trials for item in proposals(trial)]
        if sum(kind == "superseded_blue" for kind, _, _ in cases) != describe(rows)["superseded_clicks"]:
            raise ValueError("Superseded input counts disagree")
        proposed.extend(cases)
        groups[key] = {"summary": describe(rows), "rows": rows, "replay": replay(cases)}
    return {
        "clock": "milliseconds relative to onset of the follow-up clip",
        "arms": groups,
        "all": describe(all_rows),
        "replay": replay(proposed),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs=3, type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.folders)
    save(args.out, result)
    print(result["all"])
