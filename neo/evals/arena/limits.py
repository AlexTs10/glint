"""Cross-check dropped audio windows against the independent client event stream."""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from evals.report import save
from neo_drive.protocol import LOOKAHEAD, RATE, STRIDE
from neo_drive.session import MAX_TURN_BLOCKS

from . import REVISION, TASKS

DROP = re.compile(r"Dropped unfinished turn at audio context limit \(block (\d+)\)")
STRIDE_MS = STRIDE * 1000 / RATE


def dropped(lines):
    marks = {}
    finished = False
    for line in lines:
        msg = line[26:].strip()
        if m := re.fullmatch(r"Starting ([A-E]\d) (\w+)", msg):
            code, game = m.groups()
            if TASKS.get(game) != code or game in marks or finished:
                raise ValueError("Invalid game marker")
            start = datetime.fromisoformat(line[:25])
            marks[game] = []
        elif msg.startswith("Dropped unfinished turn"):
            if not marks or finished or not (m := DROP.fullmatch(msg)):
                raise ValueError("Unattributed drop")
            elapsed = (datetime.fromisoformat(line[:25]) - start).total_seconds()
            marks[game].append((int(m[1]), elapsed))
        elif msg.startswith("Completed operator "):
            if finished or list(marks) != list(TASKS):
                raise ValueError("Unexpected game order")
            finished = True
    if not finished:
        raise ValueError("Missing completion marker")
    return marks


def compare(meta, trace, marks):
    prompt = meta["prompt"]["seconds"] * 1000
    start = meta["started_ms"]
    end = start + meta["game_s"] * 1000
    cancels = [r["ms"] for r in trace if r["type"] == "cancel"]
    work = [r["ms"] for r in trace if r["type"] == "working"]
    if len(cancels) != meta["drive"]["events"].get("cancel", 0):
        raise ValueError("Incomplete cancellation trace")
    events = []
    previous = -60_000
    for block, logged_s in marks:
        # Audio has a fixed origin on the client clock. The worker must receive the
        # lookahead before it can drop a turn. Require a unique nearby cancellation.
        edge = block * STRIDE_MS
        candidates = [t for t in cancels if LOOKAHEAD * 1000 / RATE <= t - edge <= 1500]
        if len(candidates) != 1 or candidates[0] - previous < 60_000:
            raise ValueError("Missing, ambiguous or overlapping cancellation")
        when = previous = candidates[0]
        # Second-resolution logs start at browser setup, just before the Drive clock.
        if not -1 <= logged_s - when / 1000 <= 3:
            raise ValueError("Worker and client clocks disagree")
        block_start = (block - MAX_TURN_BLOCKS - 1) * STRIDE_MS
        events.append(
            {
                "block": block,
                "cancel_ms": when,
                "after_block_ms": round(when - edge, 1),
                "all_audio_after_prompt": block_start >= prompt,
                "preceding_minute_in_play": when - 60_000 >= start and when <= end,
                "decodes_started_in_prior_minute": sum(when - 60_000 <= t < when for t in work),
            }
        )
    return events


def audit(run, lines):
    raw = json.loads((run / "operator.json").read_bytes())
    if raw["settings"]["revision"] != REVISION or raw["settings"]["mode"] != "operator_fallback":
        raise ValueError("Wrong suite")
    rows = []
    completed_seconds = 0
    for game, marks in dropped(lines).items():
        meta = raw["tasks"][game]
        trace = json.loads((run / "operator.reports" / f"{game}.trace.json").read_bytes())
        completed = meta["status"] == "completed"
        if completed:
            completed_seconds += meta["game_s"]
        for event in compare(meta, trace, marks):
            rows.append({"task": game, "game_completed": completed, **event})
    after = [e for e in rows if e["all_audio_after_prompt"]]
    quiet = [e for e in after if e["preceding_minute_in_play"] and not e["decodes_started_in_prior_minute"]]
    n = sum(e["game_completed"] for e in quiet)
    return {
        "drops": len(rows),
        "after_prompt": len(after),
        "after_prompt_with_no_new_decode_in_preceding_game_minute": len(quiet),
        "such_minutes_in_completed_games": n,
        "completed_game_seconds": round(completed_seconds, 2),
        "share_of_completed_game_time_pct": round(6000 * n / completed_seconds, 2),
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.run, args.log.read_text().splitlines())
    save(args.out, result)
    print({k: v for k, v in result.items() if k != "rows"})
