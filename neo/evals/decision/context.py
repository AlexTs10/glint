"""Paired, offline speech interpretation on an unfinished synthetic desktop task."""

import argparse
import hashlib
import json
from collections import Counter

from evals.duplex.fixtures import OPENING, screen
from evals.screenspot.gemma import LocalGemma
from evals.screenspot.local_weights import GEMMA_REV
from evals.screenspot.score import timing
from neo_drive.native import INTENT_GUIDE
from neo_drive.protocol import RESOLUTIONS

from .assets import ROOT, inference_identity, sha
from .data import synthetic
from .measure import describe
from .probe import packets, probe

STATE = f"Unfinished task: {OPENING} The red click was posted. The task is now on hold. "
MODES = ("audio", "context")


def interpret(model, pcm, image=None, *, state=""):
    guide = state + INTENT_GUIDE
    answer, profile = model.generate(image, guide, None, pcm, max_tokens=8)
    word = answer.strip().lower()
    return word if word in RESOLUTIONS else "invalid", profile["elapsed_ms"]


def summarize(rows, key):
    labels = [*RESOLUTIONS, "invalid", "invalid_timing"]
    matrix = [[0] * len(labels) for _ in RESOLUTIONS]
    for row in rows:
        matrix[RESOLUTIONS.index(row["expected"])][labels.index(row[key])] += 1
    return {
        "n": len(rows),
        "correct": sum(row[i] for i, row in enumerate(matrix)),
        "matrix": matrix,
        "bad_releases": sum(
            r["expected"] in ("aside", "pause", "stop") and r[key] in ("request", "resume") for r in rows
        ),
        "false_resumes": sum(r["expected"] != "resume" and r[key] == "resume" for r in rows),
    }


def report(rows, modes=MODES):
    baseline, _ = modes
    checked = [r for r in rows if r["route"] == "context"]
    scored = [r for r in rows if r["route"] != "invalid_timing"]
    # Change only the model input on the turns selected by the real client.
    # Do not let a better prediction override a local decision or a missed turn.
    comparison = [
        {"expected": r["expected"], "choice": r[baseline] if r["route"] == "context" else r["route"]}
        for r in rows
    ]
    return {
        "labels": [*RESOLUTIONS, "invalid", "invalid_timing"],
        "routes": dict(Counter(r["route"] for r in rows)),
        "all": {
            **{k: summarize(rows, k) for k in (*modes, "routed")},
            "routed_baseline": summarize(comparison, "choice"),
        },
        "consultations": {k: summarize(checked, k) for k in modes},
        "consultation_ms": {k: timing([r[k + "_ms"] for r in checked]) for k in modes},
        "paired": {
            "gained": sum(r["context"] == r["expected"] != r[baseline] for r in scored),
            "lost": sum(r["context"] != r["expected"] == r[baseline] for r in scored),
        },
        "model_ms": {k: timing([r[k + "_ms"] for r in scored]) for k in modes},
    }


def capture_event(process, pcm):
    """Keep the original classifier scores when diagnosing an accepted decision."""
    audio, end = packets(pcm)
    output = process(audio)
    info = describe(output, 480, end)
    if not info["timely"]:
        return None, None
    event = next(v for v in output["events"] if v.get("accepted"))
    clip = audio[event["start_sample"] : event["packet"] * 640].tobytes()
    return event, clip


def capture(process, pcm):
    event, clip = capture_event(process, pcm)
    return (event["decision"] if event else "invalid_timing"), clip


def run(dev=False, ablate=False):
    image = ROOT / "pad-after-red.jpg"
    image.write_bytes(screen(("red",)))
    inputs = synthetic("dev" if dev else "challenge")
    if dev:
        inputs = [next(pair for pair in inputs if pair[0]["label"] == label) for label in RESOLUTIONS]
    if len(inputs) != (5 if dev else 120):
        raise ValueError("Missing voice recordings")
    # Keep the audio workload separate from the much larger vision model.
    with probe(ROOT / "release") as process:
        clips = [(r, *capture(process, pcm)) for r, pcm in inputs]
    identity = inference_identity(ROOT / "release")
    model = LocalGemma()
    prefix = "context-dev" if dev else "context"
    modes = ("task", "context") if ablate else MODES
    if ablate:
        prefix += "-pixels"
    rows = []
    with (ROOT / f"{prefix}-details.jsonl").open("w") as stream:
        for i, (row, route, pcm) in enumerate(clips):
            sample = {"id": row["id"], "expected": row["label"], "route": route}
            for mode in modes if i % 2 == 0 else reversed(modes):
                if pcm is None:
                    sample[mode] = "invalid_timing"
                else:
                    sample[mode], sample[mode + "_ms"] = interpret(
                        model,
                        pcm,
                        image if mode == "context" else None,
                        state="" if mode == "audio" else STATE,
                    )
            sample["routed"] = sample["context"] if route == "context" else route
            rows.append(sample)
            print(json.dumps(sample), file=stream, flush=True)
            if dev or (i + 1) % 10 == 0:
                print(
                    i + 1,
                    {k: sum(r[k] == r["expected"] for r in rows) for k in (*modes, "routed")},
                    flush=True,
                )
    results = {
        "scope": (
            "Local Gemma 4 E2B Q4. Same captured audio and task with and without generated screen. No Neo or desktop execution."
            if ablate
            else "Local Gemma 4 E2B Q4. Same captured audio with and without task state and generated screen. No Neo or desktop execution."
        ),
        "split": "dev" if dev else "challenge",
        "revision": GEMMA_REV,
        **identity,
        "image_sha256": sha(image),
        "prompt_sha256": hashlib.sha256((STATE + INTENT_GUIDE).encode()).hexdigest(),
        **report(rows, modes),
    }
    (ROOT / f"{prefix}-summary.json").write_text(json.dumps(results, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev", action="store_true", help="Smoke test with five development clips")
    parser.add_argument(
        "--ablate", action="store_true", help="Hold task state fixed and vary only the image"
    )
    args = parser.parse_args()
    run(args.dev, args.ablate)
