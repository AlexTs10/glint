"""Cross-check full game exports and describe long pauses in the model's Drive trace."""

import argparse
import itertools
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

from . import REVISION, TASKS, VIEWPORT


def summarize(results, settings):
    counts = Counter(row["status"] for row in results.values())
    completed = {k: row["score"] for k, row in results.items() if row["status"] == "completed"}
    summary = {
        "attempted": len(results),
        "status_counts": dict(counts),
        "launcher_counts": dict(Counter(row.get("launcher", "none") for row in results.values())),
        "official_ladder_mean": None,
        "diagnostic_ladder_mean": None,
    }
    # Cups drills have different maxima, and missing starts aren't official zeroes.
    if completed.keys() == TASKS.keys() and settings["level"] is None:
        key = "official_ladder_mean" if settings["mode"] == "model" else "diagnostic_ladder_mean"
        summary[key] = round(mean(completed.values()), 2)
        summary["categories"] = {
            category: round(mean(s for task, s in completed.items() if TASKS[task][0] == category), 2)
            for category in "ABCDE"
        }
    return summary


def activity(meta, trace):
    """Measure gaps from cancel to the next start of a decode, clipped to actual gameplay."""
    start, length = meta["started_ms"], meta["game_s"] * 1000
    end = start + length
    if length <= 0 or any(a["ms"] > b["ms"] for a, b in itertools.pairwise(trace)):
        raise ValueError("Invalid gameplay clock")
    posted = [r for r in trace if r.get("status") == "posted"]
    if len(posted) != meta["drive"]["acknowledgements"].get("posted", 0):
        raise ValueError("Missing or repeated posted inputs")
    posts = sorted(r["ack_ms"] for r in posted if start <= r["ack_ms"] <= end)
    times = [start, *posts, end]
    intervals, waiting = [], None
    work, decode = None, []
    for item in trace:
        t, kind = item["ms"], item["type"]
        if t > end:
            break
        if kind == "working":
            if waiting is not None and t > start:
                intervals.append((max(start, waiting), t))
            waiting = None
            work = t
        elif kind == "cancel":
            # A second cancel during an existing pause cannot add time twice.
            if waiting is None:
                waiting = t
            work = None
        elif kind in ("done", "rejected", "reply", "action"):
            if work is not None and work >= start:
                decode.append(t - work)
            work = None
    if waiting is not None:
        intervals.append((max(start, waiting), end))
    gaps = [b - a for a, b in intervals]
    return {
        "game_s": round(length / 1000, 3),
        "posted_during_play": len(posts),
        "longest_gap_without_input_s": round(max(b - a for a, b in itertools.pairwise(times)) / 1000, 3),
        "final_gap_without_input_s": round((end - times[-2]) / 1000, 3),
        "seconds_after_cancel_until_next_work": round(sum(gaps) / 1000, 3),
        "longest_after_cancel_s": round(max(gaps, default=0) / 1000, 3),
        "completed_decodes": len(decode),
        "median_completed_decode_ms": round(median(decode), 2) if decode else None,
    }


def reports(path, name):
    from .environment import score

    raw = json.loads((path / f"{name}.json").read_bytes())
    settings = raw["settings"]
    if (
        settings["level"] is not None
        or settings["lang"] != "en"
        or settings["revision"] != REVISION
        or settings["viewport"] != VIEWPORT
    ):
        raise ValueError("Expected the pinned full English ladder")
    directory = path / (name + ".reports")
    raw["incomplete_exports"] = {}
    for task, r in raw["tasks"].items():
        if task not in TASKS or r["id"] != TASKS[task]:
            raise ValueError("Unrecognized task")
        report_path = directory / f"{task}.json"
        if r["status"] == "aborted" and task != "cups" and report_path.is_file():
            detail = json.loads(report_path.read_bytes())
            trace = json.loads((directory / f"{task}.trace.json").read_bytes())
            raw["incomplete_exports"][task] = interrupted(task, r, detail, trace)
        if r["status"] != "completed":
            continue
        detail = json.loads(report_path.read_bytes())
        if any(r[k] != v for k, v in score(task, None, detail).items()):
            raise ValueError("Export does not match stored score")
        r["round_scores"] = [row["points"] if task == "cups" else row["score"] for row in detail["rounds"]]
        if name != "idle":
            trace = json.loads((directory / f"{task}.trace.json").read_bytes())
            r["activity"] = activity(r, trace)
    return raw


def interrupted(name, row, detail, trace):
    """Describe stopped runs without giving credit for incomplete exports."""
    rounds = detail["rounds"]
    if (
        row["score"] is not None
        or detail["complete"] is not False
        or detail["id"] != name
        or not 1 <= len(rounds) < 5
        or any(
            r["voided"] or r["level"] != i or r["mode"] != "ladder" or r["seed"] != "live-01"
            for i, r in enumerate(rounds, 1)
        )
    ):
        raise ValueError("Unexpected partial ladder")
    posted = [r for r in trace if r.get("status") == "posted"]
    last = posted[-1] if posted else None
    return {
        "rounds_only": [r["score"] for r in rounds],
        "last_input": last["action"] if last else None,
        "ms_before_stop": (
            round(row["started_ms"] + 1000 * row["game_s"] - last["ack_ms"], 1) if last else None
        ),
    }


def bounds(trials):
    """Best and worst possible full-suite means with every missing game in [0, 1000]."""
    scores = [r["score"] for r in trials.values() if r["status"] == "completed"]
    missing = [k for k in TASKS if trials.get(k, {}).get("status") != "completed"]
    if len(scores) + len(missing) != len(TASKS) or any(not 0 <= v <= 1000 for v in scores):
        raise ValueError("Invalid game count or score")
    return {
        "completed": len(scores),
        "missing": missing,
        "score_sum": sum(scores),
        "min_possible_mean": round(sum(scores) / len(TASKS), 2),
        "max_possible_mean": round((sum(scores) + 1000 * len(missing)) / len(TASKS), 2),
    }


def fill_unscored(first, retry):
    """Preserve every original score, including zero. Accept one retry per unscored game."""
    original, later = first["tasks"], retry["tasks"]
    if first["settings"] != retry["settings"] or first["settings"]["mode"] != "operator_fallback":
        raise ValueError("Different game settings")
    if original.keys() != TASKS.keys() or set(bounds(original)["missing"]) != later.keys():
        raise ValueError("Retry must cover exactly the unscored first attempts")
    for game, row in later.items():
        if not original[game].get("prompt") or row.get("prompt") != original[game]["prompt"]:
            raise ValueError("Changed speech prompt")
    tasks = {**original, **later}
    return {**first, "tasks": tasks, "summary": summarize(tasks, first["settings"])}


def recover_idle(first, recovery):
    """Keep all finished passive games. Only infrastructure errors can be replaced."""
    before, after = first["tasks"], recovery["tasks"]
    if first["settings"] != recovery["settings"] or first["settings"]["mode"] != "idle":
        raise ValueError("Incompatible passive runs")
    missing = {k for k, r in before.items() if r["status"] == "error" and r["score"] is None}
    if before.keys() != TASKS.keys() or not missing or after.keys() != missing:
        raise ValueError("Expected exactly the interrupted passive controls")
    merged = {**before, **after}
    if any(r["status"] != "completed" or r.get("launcher") != "idle_control" for r in merged.values()):
        raise ValueError("Incomplete idle control recovery")
    return {
        **first,
        "tasks": merged,
        "summary": summarize(merged, first["settings"]),
        "recovered_controls": sorted(missing),
    }


def identity(run):
    from evals.identity import settings as drive_settings

    settings = json.loads((run / "run.json").read_bytes())
    worker = json.loads((run / "worker.json").read_bytes())
    return tuple(settings[k] for k in ("checkpoint_sha256", "neo_code", "weights", "quantization")) + (
        worker["hardware"],
        settings.get("hearing", "stock"),
        *drive_settings(settings).values(),
    )


def diagnostic(model, control):
    trials, idle = model["tasks"], control["tasks"]
    if (
        model["settings"]["mode"] not in ("model", "operator_fallback")
        or control["settings"]["mode"] != "idle"
    ):
        raise ValueError("Expected a model arm and a passive control")
    rows = []
    for task in TASKS:
        left, right = (arm.get(task, {}) for arm in (trials, idle))
        if left.get("status") != "completed" or right.get("status") != "completed":
            continue
        rows.append(
            {
                "name": task,
                "code": TASKS[task],
                "launcher": left["launcher"],
                "model": left["score"],
                "idle": right["score"],
                "round_scores": left["round_scores"],
                "idle_round_scores": right["round_scores"],
                **left["activity"],
            }
        )
    if not rows:
        raise ValueError("No matching completed games")
    full = len(rows) == len(TASKS)
    play = sum(r["game_s"] for r in rows)
    after = sum(r["seconds_after_cancel_until_next_work"] for r in rows)
    result = {
        "revision": REVISION,
        "incomplete_exports": model.get("incomplete_exports", {}),
        "model_coverage": bounds(trials),
        "idle_coverage": bounds(idle),
        "full": full,
        "paired_tasks": len(rows),
        "model_starts": sum(r["launcher"] == "model" for r in rows),
        "operator_starts": sum(r["launcher"] == "operator" for r in rows),
        "games_above_idle": sum(r["model"] > r["idle"] for r in rows),
        "games_equal_to_idle": sum(r["model"] == r["idle"] for r in rows),
        "games_below_idle": sum(r["model"] < r["idle"] for r in rows),
        "no_inputs_after_start": sum(r["posted_during_play"] == 0 for r in rows),
        "game_s": round(play, 2),
        "after_cancel_until_next_work_s": round(after, 2),
        "percent_after_cancel_until_next_work": round(100 * after / play, 2),
        "rows": rows,
    }
    if full:
        for name, run in (("model", model), ("idle", control)):
            value = round(mean(r[name] for r in rows), 2)
            key = "official_ladder_mean" if run["settings"]["mode"] == "model" else "diagnostic_ladder_mean"
            if run["summary"][key] != value:
                raise ValueError("Aggregate score mismatch")
            result[f"{name}_mean"] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("control", type=Path)
    parser.add_argument("--retry", type=Path, help="One separate rerun of precisely the missing games")
    parser.add_argument("--idle-recovery", type=Path, help="Replace only failed passive control launches")
    parser.add_argument("--control-out", type=Path, help="Publish the checked idle results separately")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    original, idle = reports(args.run, "operator"), reports(args.control, "idle")
    if args.idle_recovery:
        idle = recover_idle(idle, reports(args.idle_recovery, "idle"))
    if args.retry:
        if identity(args.run) != identity(args.retry):
            raise ValueError("Different checkpoint, inference settings or hardware")
        later = reports(args.retry, "operator")
        data = diagnostic(fill_unscored(original, later), idle)
        data["first_attempt_incomplete_exports"] = original["incomplete_exports"]
        data["incomplete_exports"] = later["incomplete_exports"]
        data["first_attempt_coverage"] = bounds(original["tasks"])
        data["retry"] = {
            game: {
                "first_status": original["tasks"][game]["status"],
                "status": row["status"],
                "score": row["score"],
                "launcher": row.get("launcher"),
            }
            for game, row in later["tasks"].items()
        }
    else:
        data = diagnostic(original, idle)
    if args.idle_recovery:
        data["recovered_controls"] = idle["recovered_controls"]
    if args.control_out:
        from evals.report import arena, save

        if args.control_out.resolve() == args.out.resolve():
            raise ValueError("Control report requires its own path")
        save(args.control_out, {**arena(idle), "recovered_controls": idle.get("recovered_controls", [])})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    print({k: v for k, v in data.items() if k != "rows"})


if __name__ == "__main__":
    main()
