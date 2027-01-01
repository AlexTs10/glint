"""Resume a stopped desktop trial in order, preserving every attempted case, including zeros."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from evals.identity import settings

from .prepare import FILES, HISTORICAL, VERIFIED
from .summary import SIZE, check

BASE = Path(__file__).resolve().parents[2] / "results/evaluation"
IDENTITY = ("checkpoint_sha256", "neo_code", "weights", "quantization")
REVISION = (HISTORICAL, VERIFIED, FILES)


def read(path, name):
    return json.loads((path / (name + ".json")).read_bytes())


def identity(run):
    return tuple(run[k] for k in IDENTITY) + (run.get("hearing", "stock"), *settings(run).values())


def remaining(name, control, result):
    if (result["historical_manifest"], result["scorers"], result["asset_revision"]) != REVISION:
        raise ValueError("Different evaluator revisions")
    if result["step_limit"] != 100 or result["time_limit_s"] != 95 or result["eligible"] != SIZE[name]:
        raise ValueError("Different desktop task limits")
    if not result["benchmark"].startswith("osworld_verified_offline_"):
        raise ValueError("Expected a model evaluation")
    attempted = result["results"]
    if len(attempted) != result["completed_attempts"]:
        raise ValueError("Missing or repeated attempts")
    subset = result.get("subset", "original")
    check(control, {"rows": attempted, "subset": subset}, name)
    expected = [r["id"] for r in control["rows"]]
    if [r["id"] for r in attempted] != expected[: len(attempted)]:
        raise ValueError("The completed cases must be the initial segment of the control order")
    if any(str(UUID(uid)) != uid for uid in expected):
        raise ValueError("Only public case UUIDs can be forwarded")
    return expected[len(attempted) :]


def todo(folder, run_info):
    names = run_info["suites"]
    if len(names) != 1 or names[0] not in SIZE or not run_info["exact_h100"]:
        raise ValueError("Resume one desktop subset on the original H100 hardware")
    name = names[0]
    prior = read(folder, "run")
    if name not in prior["suites"] or identity(prior) != identity(run_info):
        raise ValueError("Changed model identity")
    hardware = read(folder, "worker")["hardware"]
    if len(hardware) != 2 or not all("H100" in model for model in hardware):
        raise ValueError("Incompatible original hardware")
    control = read(BASE, name + "-controls")
    result = read(folder, name)
    pending = remaining(name, control, result)
    if not pending or len(pending) == SIZE[name]:
        raise ValueError("Resume requires an incomplete nonempty run")
    return pending


def join(original, continuation, dest, name):
    from .__main__ import save

    if dest.exists():
        raise FileExistsError(dest)
    later = read(continuation, "run")
    if later["suites"] != [name] or later.get("remaining_ids") != todo(original, later):
        raise ValueError("Continuation did not select the remaining tasks")
    first = read(original, name)
    second = read(continuation, name)
    if read(original, "worker")["hardware"] != read(continuation, "worker")["hardware"]:
        raise ValueError("Hardware changed between trials")
    if second["selected"] != len(later["remaining_ids"]):
        raise ValueError("Continuation did not request every pending task")
    rows = first["results"] + second["results"]
    remaining(
        name,
        read(BASE, name + "-controls"),
        {
            **second,
            "results": rows,
            "completed_attempts": first["completed_attempts"] + second["completed_attempts"],
        },
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    save(
        SimpleNamespace(
            out=dest, extra=name == "extra", apps=name == "apps", control=False, steps=100, seconds=95
        ),
        rows,
        SIZE[name],
        SIZE[name],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=list(SIZE))
    parser.add_argument("original", type=Path)
    parser.add_argument("continuation", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    join(args.original, args.continuation, args.out / (args.name + ".json"), args.name)
