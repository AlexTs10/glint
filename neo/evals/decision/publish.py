"""Collect aggregates from a complete local run. Do not copy speech, prompts or individual predictions."""

import argparse
import json
from pathlib import Path

from evals.identity import controller_digest

from .__main__ import save, test_gate
from .assets import ROOT, WEIGHTS, inference_identity, verify
from .replay import BASE

REPORT = BASE / "decision.json"


def read(path):
    return json.loads(path.read_bytes())


def check(result):
    """Check completeness and provenance independently of model quality."""
    manifest = read(WEIGHTS / "manifest.json")
    verify(Path(__file__).with_name("phrases.txt"), manifest["training"]["phrases_sha256"])
    for model in ("timing.onnx", "intent.onnx"):
        verify(WEIGHTS / model, manifest["weights"][model])
    if result["split"] != "test" or result["drive_sha256"] != controller_digest():
        raise ValueError("Expected held-out results for the current controller")
    for key in ("weights", "mac_sha256"):
        if result[key] != result["gemma"][key]:
            raise ValueError("Mismatched local runs")
    if result["weights"] != manifest["weights"]:
        raise ValueError("Evaluation did not use the published weights")
    for name in ("decision-clock.csv", "controller-windows.csv", "detectors.csv"):
        verify(BASE / name, result["input_sha256"][name])
    for name in (
        "DriveCore/Decisions.swift",
        "DecisionRuntime/DecisionRuntime.cpp",
        "DecisionProbe/main.swift",
    ):
        verify(Path("mac/Sources") / name, result["mac_sha256"][name])

    def expect(value, expected):
        if value != expected:
            raise ValueError(f"Incomplete or inconsistent results, expected {expected}, got {value}")

    screens = result["screen_prompts"]
    expect(screens["all"]["n"], 1581)
    expect(screens["paired"]["n"], 256)
    expect(
        screens["paired"]["timely"],
        screens["previous"]["timely"] + screens["paired_improved"] - screens["paired_regressed"],
    )
    for group, n in (("boards", 16), ("screens", 32)):
        for mode in ("reference", "local"):
            row = result["gemma"]["results"][group][mode]
            expect(row["n"], n)
            expect(sum(row["status"].values()), n)
    for name in ("speech", "noise"):
        group = result[name]
        expect(group["timing"]["n"], 200)
        for key in ("policy", "raw"):
            matrix = group[key]["matrix"]
            expect([sum(row) for row in matrix], [group["by_class"][c] for c in group["labels"][:-1]])
            expect(sum(row[i] for i, row in enumerate(matrix)), group[key]["correct"])
    expect(result["jev"]["n"], 100)
    for name, n in (("stop", 411), ("other", 4071), ("_silence_", 408)):
        expect(result["natural"][name]["n"], n)
        expect(sum(result["natural"][name]["single"].values()), n)
    expect(result["alignment"]["all"]["n"], 48)
    expect(result["osworld"]["n"], 102)
    expect(result["arena"]["n"], 26)
    expect(result["replay"]["trials"], 53)
    for arm, n in (("primary", 80), ("interrupted", 20)):
        rows = result["replay"][arm].values()
        expect(sum(r["n"] for r in rows), n)
        for r in rows:
            expect(r["held"] + r["eligible"] + r["unavailable"], r["n"])
    expect(result["gates"], test_gate(result))


def publish():
    result = read(ROOT / "test-summary.json")
    result["gemma"] = read(ROOT / "local-predictions.json")
    for key, value in inference_identity(ROOT / "release").items():
        if value != result[key]:
            raise ValueError("Release changed after evaluation")
    result["baseline"] = read(BASE / "controller.json")["speech"]["hybrid"]["glint"]
    check(result)
    save(REPORT, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Validate the saved report without any downloaded assets"
    )
    if parser.parse_args().check:
        check(read(REPORT))
    else:
        publish()
    print("Verified", REPORT)
