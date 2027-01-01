"""Reconcile Modal's hourly export to local evaluation runs, excluding unrelated apps and identifiers."""

import argparse
import json
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from evals.report import save

DESCRIPTIONS = {"glint-neo-eval-image", "glint-neo-evaluation"}


def reconcile(charges, runs):
    jobs, resources, hours = {}, defaultdict(Decimal), defaultdict(Decimal)
    for run in runs:
        app = run.get("app_id")
        if not app:
            continue
        if app in jobs:
            raise ValueError("Repeated run metadata")
        jobs[app] = {
            "suites": run["suites"],
            "gpu_count": run["gpu_count"],
            "quantization": run["quantization"] if run["gpu_count"] else None,
            "hearing": run.get("hearing", "stock") if run["gpu_count"] else None,
            "client_call_s": run.get("call_s"),
            "client_returncode": run.get("returncode"),
            "charge": Decimal(0),
        }
    auxiliary = defaultdict(Decimal)
    seen = set()
    for entry in charges:
        if entry["description"] not in DESCRIPTIONS:
            continue
        if entry["environment"] != "main":
            continue
        key = tuple(entry[field] for field in ("object_id", "resource", "interval_start"))
        if key in seen:
            raise ValueError("Repeated resource in hourly export")
        seen.add(key)
        app, resource, interval = key
        start = datetime.fromisoformat(interval)
        if start.minute or start.second or start.microsecond:
            raise ValueError("Expected an hourly export")
        value = Decimal(str(entry["cost"]))
        if not value.is_finite() or value < 0:
            raise ValueError("Invalid resource charge")
        resources[resource] += value
        hours[start] += value
        if app in jobs:
            jobs[app]["charge"] += value
        elif entry["description"] == "glint-neo-eval-image":
            auxiliary["builds"] += value
        else:
            auxiliary["unmatched_evaluation_charges"] += value
    if not hours:
        raise ValueError("No matching evaluation charges")
    rows = []
    for job in jobs.values():
        job["usd"] = str(job.pop("charge"))
        rows.append(job)
    rows.sort(key=lambda row: -Decimal(row["usd"]))
    total = sum(resources.values())
    if total != sum(Decimal(r["usd"]) for r in rows) + sum(auxiliary.values()):
        raise ValueError("Charge mismatch")
    return {
        "scope": "Modal hourly evaluation and image build charges. Shared volumes and personal apps excluded.",
        "last_hour_end_utc": (max(hours) + timedelta(hours=1)).isoformat(),
        "total_usd": str(total),
        "resource_usd": {k: str(v) for k, v in sorted(resources.items())},
        "hour_utc_usd": {k.isoformat(): str(v) for k, v in sorted(hours.items())},
        "auxiliary_usd": {k: str(v) for k, v in sorted(auxiliary.items())},
        "jobs": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("artifacts/evaluation"))
    parser.add_argument("--out", type=Path, default=Path("results/evaluation/costs.json"))
    args = parser.parse_args()
    bill = json.loads((args.root / "billing.json").read_bytes())
    summary = reconcile(bill, (json.loads(p.read_bytes()) for p in sorted(args.root.glob("*/run.json"))))
    save(args.out, summary)
    print(summary["last_hour_end_utc"], summary["total_usd"], summary["auxiliary_usd"])


if __name__ == "__main__":
    main()
