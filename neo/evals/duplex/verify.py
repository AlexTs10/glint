"""Recompute local verdicts and cross-check aggregates using DuplexCUA v1.1.1."""

import argparse
import json
from pathlib import Path

from .fixtures import BENCHMARK
from .scoring import summary


def verify(report):
    from duplexcua import __version__
    from duplexcua.scoring.metrics import HEADLINE, compute

    if __version__ != "1.1.1":
        raise ValueError("Expected the pinned upstream DuplexCUA v1.1.1 checkout")
    if report["benchmark"] != BENCHMARK or report["official"] or report["status"] != "complete":
        raise ValueError("Expected a complete local probe report")
    replayed = summary(report["trials"])
    for key in ("metrics", "verdicts", "assigned", "passed", "status"):
        if json.dumps(replayed[key], sort_keys=True) != json.dumps(report[key], sort_keys=True):
            raise ValueError(f"{key} does not match the recorded probe traces")
    metrics, _ = compute(replayed["verdicts"])
    for key in HEADLINE:
        if metrics[key] != report["metrics"][key]:
            raise ValueError(f"Upstream aggregation disagrees on {key}")
    return len(HEADLINE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    count = verify(json.loads(args.report.read_text()))
    print(f"Verified {count} aggregates on local synthetic probes. No official benchmark result.")
