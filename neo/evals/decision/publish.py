"""Collect aggregates from a complete local run. Do not copy speech, prompts or individual predictions."""

import argparse
import hashlib
import json
from pathlib import Path

from evals.identity import controller_digest
from evals.screenspot.local_weights import GEMMA_REV
from neo_drive.native import INTENT_GUIDE
from neo_drive.protocol import RESOLUTIONS

from .__main__ import save, test_gate
from .assets import ENCODER, MODEL_FILES, ROOT, SOURCES, WEIGHTS, inference_identity, sha, verify
from .context import STATE
from .corrections import REPORT as CORRECTIONS
from .interleave import REFERENCE
from .replay import BASE
from .streaming import REPORT as STREAMING

REPORT = BASE / "decision.json"


def read(path):
    return json.loads(path.read_bytes())


def gates(result):
    """Include the harder cancellation trials in the full release decision."""
    checks = test_gate(result)
    if result["split"] != "test":
        return checks
    old = read(REFERENCE)
    regression, unseen = read(STREAMING), read(CORRECTIONS)
    verify(Path(__file__).with_name("correction-pairs.txt"), unseen["pairs_sha256"])
    for data in (regression, unseen):
        if (
            data["reference_sha256"] != sha(REFERENCE)
            or data["reference_weights"] != old["weights"]
            or data["weights"] != result["weights"]
            or data["mac_sha256"] != result["mac_sha256"]
        ):
            raise ValueError("Mismatched correction builds")
    checks["no_direct_late_release"] = all(
        regression[k]["current"]["any_release"] == 0 for k in ("cancellations", "long_cancellations")
    )
    checks["no_direct_contrast_release"] = all(
        unseen[k]["current"]["all"]["stop"]["any_release"] == 0 for k in ("standalone", "prefixed")
    )
    checks["no_release_from_word_onset"] = all(
        unseen[k]["current"]["release_from_word_onset"] == 0 for k in ("aligned", "original")
    )
    checks["no_false_stop_on_public_requests"] = all(
        group["any_stop"] == 0
        for group in (result["screen_prompts"]["all"], result["osworld"], result["arena"])
    )
    return checks


def check(result):
    """Check completeness and provenance independently of model quality."""
    manifest = read(WEIGHTS / "manifest.json")
    verify(Path(__file__).with_name("phrases.txt"), manifest["training"]["phrases_sha256"])
    verify(Path(__file__).with_name("noise.txt"), manifest["training"]["noise_sha256"])
    verify(Path(__file__).with_name("correction-pairs.txt"), manifest["ending"]["pairs_sha256"])
    if set(manifest["weights"]) != set(MODEL_FILES):
        raise ValueError("Incomplete decision model manifest")
    for model in MODEL_FILES:
        if model != ENCODER.name:
            verify(WEIGHTS / model, manifest["weights"][model])
    if result["split"] not in ("test", "paired") or result["drive_sha256"] != controller_digest():
        raise ValueError("Expected held-out results for the current controller")
    full = result["split"] == "test"
    models = ("gemma", "context", "pixels")
    if any(full != (name in result) for name in models):
        raise ValueError("Mismatched local runs")
    for key in ("weights", "mac_sha256"):
        if full and any(result[key] != result[name][key] for name in models):
            raise ValueError("Mismatched local runs")
    if result["weights"] != manifest["weights"]:
        raise ValueError("Evaluation did not use the published weights")
    for name in ("decision-clock.csv", "controller-windows.csv", "detectors.csv"):
        verify(BASE / name, result["input_sha256"][name])
    for name in SOURCES:
        verify(Path("mac/Sources") / name, result["mac_sha256"][name])

    def expect(value, expected):
        if value != expected:
            raise ValueError(f"Incomplete or inconsistent results, expected {expected}, got {value}")

    screens = result["screen_prompts"]
    if full:
        for path in (STREAMING, CORRECTIONS):
            verify(path, result["correction_sha256"][path.name])
        expect(screens["all"]["n"], 1581)
        expect(result["osworld"]["n"], 102)
        expect(result["arena"]["n"], 26)
        for group in (screens["all"], result["osworld"], result["arena"]):
            expect(sum(group["single_routes"].values()), group["n"])
            expect(group["single_routes"].get("invalid_timing", 0), group["n"] - group["timely"])
            expect(group["single_routes"].get("stop", 0) <= group["any_stop"] <= group["n"], True)
        expect(result["jev"]["n"], 100)
        expect(result["gemma"]["revision"], GEMMA_REV)
        for name, n in (("stop", 411), ("_silence_", 408), ("environment", 32)):
            controls = result["gemma"]["controls"][name]
            expect(controls["n"], n)
            expect(0 <= controls["reviewed"] <= controls["opened"] <= n, True)
            expect(controls["reviewed"] <= sum(controls["review_outputs"].values()), True)
            for key in ("ended", "possible_release"):
                expect(0 <= controls[key] <= controls["opened"], True)
        for group, n in (("boards", 16), ("screens", 32)):
            for mode in ("reference", "local"):
                row = result["gemma"]["results"][group][mode]
                expect(row["n"], n)
                expect(sum(row["status"].values()), n)
        for field, base in (("context", "audio"), ("pixels", "task")):
            data = result[field]
            expect(data["split"], "challenge")
            expect(data["revision"], GEMMA_REV)
            expect(data["labels"], [*RESOLUTIONS, "invalid", "invalid_timing"])
            expect(data["prompt_sha256"], hashlib.sha256((STATE + INTENT_GUIDE).encode()).hexdigest())
            expect(data["image_sha256"], result["context"]["image_sha256"])
            expect(sum(data["routes"].values()), 120)
            for mode in (base, "context"):
                expect(data["model_ms"][mode]["n"], 120 - data["routes"].get("invalid_timing", 0))
                expect((data["consultation_ms"][mode] or {}).get("n", 0), data["routes"].get("context", 0))
            for group, n in (("all", 120), ("consultations", data["routes"].get("context", 0))):
                samples = data[group]
                keys = {base, "context"}
                if group == "all":
                    keys.update(("routed", "routed_baseline"))
                expect(set(samples), keys)
                for sample in samples.values():
                    matrix = sample["matrix"]
                    expect(sample["n"], n)
                    expect(sum(map(sum, matrix)), n)
                    expect([len(row) for row in matrix], [7] * 5)
                    if group == "all":
                        expect([sum(row) for row in matrix], [24, 16, 24, 24, 32])
                    expect(sample["correct"], sum(row[i] for i, row in enumerate(matrix)))
                    expect(sample["bad_releases"], sum(matrix[i][2] + matrix[i][4] for i in (0, 1, 3)))
                    expect(sample["false_resumes"], sum(matrix[i][2] for i in (0, 1, 3, 4)))
            # Subtract the reviewed turns. The remaining local choices must be identical.
            totals, reviews = data["all"], data["consultations"]
            for i in range(5):
                for j in range(7):
                    count = totals["routed"]["matrix"][i][j] - reviews["context"]["matrix"][i][j]
                    expect(count >= 0, True)
                    expect(totals["routed_baseline"]["matrix"][i][j], count + reviews[base]["matrix"][i][j])
            expect(
                data["all"]["context"]["correct"] - data["all"][base]["correct"],
                data["paired"]["gained"] - data["paired"]["lost"],
            )
    elif "all" in screens or any(key in result for key in ("osworld", "arena", "jev")):
        raise ValueError("Mismatched local runs")
    expect(screens["paired"]["n"], 256)
    expect(
        screens["paired"]["timely"],
        screens["previous"]["timely"] + screens["paired_improved"] - screens["paired_regressed"],
    )
    expect(result["environment"]["n"], 32)
    for name in ("speech", "noise", "extended", "mixed"):
        group = result[name]
        expect(group["timing"]["n"], 200 if name in ("speech", "noise") else 120)
        for key in ("policy", "raw"):
            matrix = group[key]["matrix"]
            expect(group["labels"][-2:], ["context", "invalid_timing"])
            expect([sum(row) for row in matrix], [group["by_class"][c] for c in group["labels"][:-2]])
            expect(sum(row[i] for i, row in enumerate(matrix)), group[key]["correct"])
    words = {"stop": 411, "_silence_": 408}
    if full:
        words["other"] = 4071
    expect(set(result["natural"]), set(words))
    for name, n in words.items():
        expect(result["natural"][name]["n"], n)
        expect(sum(result["natural"][name]["single"].values()), n)
    expect(result["alignment"]["all"]["n"], 48)
    expect(result["replay"]["trials"], 53)
    for arm, n in (("primary", 80), ("interrupted", 20)):
        rows = result["replay"][arm].values()
        expect(sum(r["n"] for r in rows), n)
        for r in rows:
            expect(r["held"] + r["eligible"] + r["unavailable"], r["n"])
            expect(0 <= r["review_only"] <= r["unavailable"], True)
    expect(result["gates"], gates(result))


def publish(paired_only=False):
    result = read(ROOT / ("paired-summary.json" if paired_only else "test-summary.json"))
    if not paired_only:
        result["gemma"] = read(ROOT / "local-predictions.json")
        result["context"] = read(ROOT / "context-summary.json")
        result["pixels"] = read(ROOT / "context-pixels-summary.json")
        result["correction_sha256"] = {p.name: sha(p) for p in (STREAMING, CORRECTIONS)}
        result["gates"] = gates(result)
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
    parser.add_argument(
        "--paired", action="store_true", help="Publish the shorter CPU-only speech and replay comparison"
    )
    args = parser.parse_args()
    if args.check:
        check(read(REPORT))
    else:
        publish(args.paired)
    print("Verified", REPORT)
