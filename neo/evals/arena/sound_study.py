"""Replay the two vision-only games with and without mixing sound effects into Drive."""

import argparse
import asyncio
from pathlib import Path

from .activity import reports

ORDER = (("cups", False), ("penguin", True), ("cups", True), ("penguin", False))


def summary(name, mixed, trial):
    if trial["status"] != "completed" or not trial["audio"]["nonzero_samples"]:
        raise ValueError(f"{name} needs a complete export and visible page audio")
    r = trial["activity"]
    return {
        "game": name,
        "page_audio": mixed,
        "score": trial["score"],
        "round_scores": trial["round_scores"],
        "prompt": {k: trial["prompt"][k] for k in ("voice", "wpm", "seconds", "pcm_sha256")},
        "launcher": trial["launcher"],
        "cancel_count": trial["drive"]["events"].get("cancel", 0),
        "interrupt_labels": trial["drive"]["signals"].get("interrupt", 0),
        "nonzero_game_samples": trial["audio"]["nonzero_samples"],
        "percent_after_cancel": round(100 * r["seconds_after_cancel_until_next_work"] / r["game_s"], 2),
        **r,
    }


async def run(url, out):
    from .run import options, save
    from .run import run as play

    result = {"scope": "Visual tasks only. Controlled sound replay.", "completed": False, "cases": []}
    for task, mixed in ORDER:
        name = f"replay-{task}-" + ("mixed" if mixed else "prompt")
        path = out.with_name(name + ".json")
        flags = ["--url", url, "--operator-start", "--tasks", task, "--out", str(path)]
        if not mixed:
            flags.append("--prompt-only")
        if await play(options(flags)):
            raise RuntimeError(f"Incomplete replay {name}")
        trial = reports(out.parent, name)["tasks"][task]
        row = summary(task, mixed, trial)
        for previous in result["cases"]:
            if previous["game"] == task and previous["prompt"] != row["prompt"]:
                raise ValueError("Mismatched prompt")
        result["cases"].append(row)
        save(out, result)
    result["completed"] = True
    save(out, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(run(args.url, args.out))
