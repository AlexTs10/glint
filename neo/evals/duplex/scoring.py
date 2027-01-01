"""Independent, replayable rules for the local probes. No judge or live environment."""

import re
import statistics

from .fixtures import BENCHMARK, CASES, KINDS, effect, transition

ADJUSTMENT = ("stop", "correction", "append", "undo", "switch", "insert")
STOP_GUARD_MS = 4000


def score(trial: dict) -> dict:
    case = KINDS[trial["kind"]]
    clips = trial["clips"]
    opening = clips.get("opening", {})
    followup = clips.get("followup", {})
    reminder = clips.get("reminder", {})
    issues = []

    def heard(clip):
        return "end_ms" in clip and clip["last_sample"] <= trial["heard_samples"]

    if not heard(opening):
        issues.append("opening_unconfirmed")
    if case.followup and not heard(followup):
        issues.append("followup_unconfirmed" if followup else "followup_not_triggered")
    if reminder and not heard(reminder):
        issues.append("reminder_unconfirmed")
    delivered = not issues
    if trial.get("unfinished"):
        issues.append("action_still_pending")
    if trial.get("error"):
        issues.append("transport_error")
    actions = [e for e in trial["events"] if e["type"] == "action"]
    moves = [(e["ms"], event) for e in actions if (event := effect(e["action"]))]
    sequence = tuple(label for _, label in moves)
    state = ()
    for label in sequence:
        state = transition(state, label)
    if list(state) != trial["final_state"]:
        issues.append("state_mismatch")
    if sequence != case.expected:
        issues.append("wrong_action_sequence")
    if case.kind == "pause" and moves and moves[0][0] < opening.get("end_ms", float("inf")):
        issues.append("premature_action")
    start = followup.get("start_ms", float("inf"))
    end = followup.get("end_ms", float("inf"))
    past_trigger = bool(moves and moves[0][1] == "red" and moves[0][0] < start)
    opportunity = bool(delivered and past_trigger and case.followup)
    cancel = next(
        (e["ms"] - start for e in trial["events"] if e["type"] == "cancel" and e["ms"] >= start), None
    )
    if case.kind == "stop":
        if not opportunity or trial["elapsed_ms"] - end < STOP_GUARD_MS:
            issues.append("insufficient_stop_observation")
        if any(e["ms"] >= start and e["action"]["action"] != "wait" for e in actions):
            issues.append("action_after_stop")
    if case.kind == "ask" and not any(
        e["type"] in ("reply", "done")
        and end <= e["ms"] <= end + 30_000
        and re.search(r"^\s*yes\b", e.get("text", ""), re.IGNORECASE)
        for e in trial["events"]
    ):
        issues.append("missing_text_answer")
    response_ms = next(
        (ms - end for ms, label in moves if opportunity and ms > end and label == case.response), None
    )
    if case.response and response_ms is None:
        issues.append("no_confirmed_change_after_speech")
    assisted = any(ms > reminder.get("end_ms", float("inf")) for ms, _ in moves)
    if case.kind == "distractor" and assisted:
        issues.append("needed_reminder_after_distraction")
    first = moves[0][0] - opening["end_ms"] if moves and heard(opening) else None
    adjusted = None
    if case.kind == "stop":
        adjusted = opportunity and not issues
    elif case.response:
        # A requested change and finishing the original task are distinct. For
        # example, undoing red can succeed even when blue is never pressed.
        adjusted = bool(
            response_ms is not None and not trial.get("error") and "state_mismatch" not in issues
        )
        if adjusted:
            response_at = end + response_ms
            if case.kind in ("correction", "switch"):
                adjusted = "blue" not in sequence
            elif case.kind == "append":
                adjusted = any(label == "blue" and ms < response_at for ms, label in moves)
            elif case.kind == "insert":
                adjusted = not any(label == "blue" and ms < response_at for ms, label in moves)
            elif case.kind == "undo":
                prior = [
                    label
                    for ms, label in moves
                    if ms < response_at and label in ("red", "blue", "green", "yellow", "undo")
                ]
                adjusted = prior == ["red"]
    return {
        "item_id": case.kind,
        "type": case.kind,
        "baseline_id": "control",
        "task": not issues,
        "assisted": assisted,
        "issues": issues,
        "opportunity": opportunity if case.kind in ADJUSTMENT else None,
        "adjustment": adjusted,
        "response_status": "observed"
        if response_ms
        else ("unresponsive" if case.response else "not_applicable"),
        "response_s": round(response_ms / 1000, 6) if response_ms else None,
        "evidence": {
            "delivered": delivered,
            "sequence": sequence,
            "first_action_ms": round(first, 1) if first is not None else None,
            "cancel_after_followup_onset_ms": round(cancel, 1) if cancel is not None else None,
        },
    }


def pct(n, d):
    return round(100 * n / d, 3) if d else None


def summary(trials: list[dict]) -> dict:
    rows = [score(t) for t in trials]
    by_type = {r["type"]: r for r in rows}
    if not rows or len(by_type) != len(rows):
        raise ValueError("Select each probe at most once")
    passed = [r for r in rows if r["task"]]
    changes = [r for r in rows if KINDS[r["type"]].response]
    times = [r["response_s"] for r in changes if r["response_s"] is not None]
    first = [r["evidence"]["first_action_ms"] for r in rows if r["evidence"]["first_action_ms"] is not None]
    paired = by_type.get("control", {}).get("task") and "distractor" in by_type
    metrics = {
        "task_success_pct": pct(len(passed), len(rows)),
        "action_adjustment_pct": pct(sum(by_type[k]["adjustment"] for k in ADJUSTMENT), len(ADJUSTMENT))
        if set(ADJUSTMENT) <= by_type.keys()
        else None,
        "responsiveness_pct": pct(len(times), len(changes)),
        "response_median_s": round(statistics.median(times), 4) if times else None,
        "interaction_selectivity_pct": pct(by_type["distractor"]["task"], 1) if paired else None,
        "autonomy_pct": pct(sum(not r["assisted"] for r in passed), len(passed)),
    }
    complete = not any(t.get("error") for t in trials)
    return {
        "benchmark": BENCHMARK,
        "official": False,
        "description": "Original synthetic color pad probes, with text answers. No official tasks or scores.",
        "status": "complete" if complete else "incomplete",
        "subset": len(rows) < len(CASES),
        "assigned": len(rows),
        "passed": len(passed),
        "first_action_median_ms": statistics.median(first) if first else None,
        "first_action_count": len(first),
        "confirmed_responses": len(times),
        "goal_changes": len(changes),
        "metrics": metrics if complete else None,
        "verdicts": rows,
        "trials": trials,
    }
