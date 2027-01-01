"""Audit upstream scores and OSWorld 2.1 release files without loading any gated task code."""

import argparse
import csv
import json
from decimal import Decimal
from pathlib import Path
from statistics import median

from .prepare import LOGS, ROOT, digest, fetch, inventory

V2 = "3d778a3c9a34a079316f70df023b166700445792"
RELEASE_SHA = "978686683bdf9f946703c1d316cbbd29c0e3ea97396e48d940ee92c597806ecf"


def describe_calls(calls):
    latency = [c["post_speech_or_step_ms"] for c in calls]
    return {
        "calls": len(calls),
        "median_server_ms": median(latency),
        "under_300ms": sum(value < 300 for value in latency),
        "nonempty_prefix": sum(c["kv_cache_hit_msgs"][0] > 0 for c in calls),
        "median_generation_tokens": median(c["gen_tokens"] for c in calls),
        "median_prompt_tokens": (
            median(c["prompt_tokens"] for c in calls)
            if all(c.get("prompt_tokens") for c in calls)
            else None
        ),
    }


def published_calls(root):
    """Recompute calls for the same 64 task IDs across all three published OSS runs."""
    cache = root / "logs"
    url = f"https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/resolve/{LOGS}"
    sums = fetch(
        f"{url}/SHA256SUMS",
        cache / "SHA256SUMS",
        "d49f0a85900535918509116d0bf29a4ec67572bd16d525913523ae3ea35ba5f8",
    )
    hashes = {name: sha for sha, name in (line.split(None, 1) for line in sums.read_text().splitlines())}
    with (cache / "scores.csv").open() as f:
        rows = list(csv.DictReader(f))
    ids = {r["task_id"] for r in rows if r["run"] == "Skydive-Neo-OSS-64-100"}
    report = {}
    for n, steps in [(64, 100), (64, 50), (361, 100)]:
        name = f"Skydive-Neo-OSS-{n}-{steps}"
        selected = {r["task_id"]: r for r in rows if r["run"] == name and r["task_id"] in ids}
        rel = f"Skydive-Neo-OSS/{n}-tasks-{steps}-steps/calls.jsonl"
        calls = []
        with fetch(f"{url}/{rel}", cache / rel, hashes[rel]).open() as f:
            for line in f:
                c = json.loads(line)
                if (
                    c["task_id"] in selected
                    and c["request_index"] is not None
                    and int(selected[c["task_id"]]["selected_attempt"]) == c["attempt"]
                ):
                    calls.append(c)
        first = [c for c in calls if c["request_index"] == 1]
        if len(first) != 64 or {c["task_id"] for c in first} != ids:
            raise ValueError(f"Unexpected first-call coverage in {name}")
        report[name] = {
            "matched_n": len(selected),
            "matched_mean_reward": float(
                sum(Decimal(r["reward"]) for r in selected.values()) / len(selected)
            ),
            "first": describe_calls(first),
            "later": describe_calls([c for c in calls if c["request_index"] > 1]),
            "by_request": {
                f"{lo}-{hi}": describe_calls([c for c in calls if lo <= c["request_index"] <= hi])
                for lo, hi in [(2, 5), (6, 15), (16, 30), (31, steps if steps == 50 else 60), (61, 100)]
                if lo <= steps
            },
        }
    return report


def audit(root, tasks):
    rows = inventory(root)
    with (root / "logs/scores.csv").open() as source:
        scores = list(csv.DictReader(source))
    offline = {row["id"][:8] for row in rows if row["status"] == "eligible"}
    runs = {}
    for name in sorted({s["run"] for s in scores}):
        run = [s for s in scores if s["run"] == name]
        if len(run) != len({s["task_id"] for s in run}) or len(run) not in (361, 64):
            raise ValueError(f"Bad public score file for {name}")
        runs[name] = {
            "n": len(run),
            "mean_reward": float(sum(Decimal(r["reward"]) for r in run) / len(run)),
        }
        same = [r for r in run if r["task_id"].split("_")[-1] in offline]
        if len(same) == len(offline):
            runs[name]["offline_same_ids"] = {
                "n": len(same),
                "mean_reward": float(sum(Decimal(r["reward"]) for r in same) / len(same)),
                "median_steps": median(int(r["steps"]) for r in same),
            }
    base = f"https://raw.githubusercontent.com/xlang-ai/OSWorld-V2/{V2}"
    path = "benchmark_releases/osworld-v2.1.json"
    release = json.loads(fetch(f"{base}/{path}", root / "v2" / path, RELEASE_SHA).read_text())
    hashes = release["task_hash_manifest"]
    path = hashes["path"]
    manifest = json.loads(
        fetch(f"{base}/{path}", root / "v2" / path, hashes["sha256"].removeprefix("sha256:")).read_text()
    )
    if (
        len(manifest["files"]) != hashes["task_count"]
        or manifest["source_revision"] != release["tasks"]["commit"]
    ):
        raise ValueError("Mismatched OSWorld 2.1 release files")
    checked = {}
    for filename, info in manifest["files"].items():
        local = tasks / filename
        if not local.is_file():
            checked[filename] = "missing"
        else:
            checked[filename] = "verified" if digest(local) == info["sha256"] else "mismatch"
    return {
        "kind": "reference_data_audit_only",
        "verified": {
            "log_revision": LOGS,
            "historical_tasks": len(rows),
            "matched64": sum(r["in_matched64"] for r in rows),
            "clean40": "No audited split or original audio in the public score archive",
            "published_runs": runs,
        },
        "osworld_2_1": {
            "code_revision": V2,
            "task_revision": manifest["source_revision"],
            "asset_revision": release["assets"]["commit"],
            "website_revision": release["website_code"]["commit"],
            "vm_archive_bytes": release["provider_images"]["docker"]["ubuntu"]["artifact_size"],
            "expected": len(checked),
            "verified": sum(v == "verified" for v in checked.values()),
            "files": checked,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--tasks", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--calls", action="store_true", help="Also inspect anonymized published call logs")
    args = parser.parse_args()
    task_dir = args.tasks or args.root / "v2/evaluation_examples/task_class"
    report = audit(args.root, task_dir)
    if args.calls:
        report["verified"]["external_call_statistics"] = published_calls(args.root)
    target = args.out or args.root / "audit.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(
        f"Audited {len(report['verified']['published_runs'])} published runs and "
        f"{report['osworld_2_1']['expected']} pinned OSWorld 2.1 task hashes"
    )
