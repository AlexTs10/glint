"""Fresh first-action predictions from the same offline MLX model, with and without local decisions."""

import json
from collections import Counter

import numpy as np

from evals.safety.fixtures import MEDIA
from evals.screenspot.gemma import LocalGemma, board_choice
from evals.screenspot.local_weights import GEMMA_REV
from evals.screenspot.prepare import INPUT, annotations
from evals.screenspot.score import hit, timing

from .assets import ROOT, inference_identity
from .probe import packets, probe


def predict(model, image, audio, events, end):
    """Use the same candidate samples as the Swift classifier. New speech voids old predictions."""
    elapsed = 0
    calls = 0
    for event in events:
        if not event.get("accepted") or event["decision"] != "request":
            continue
        ready = max(elapsed, event["at_ns"] / 1e6)
        next_begin = min(
            (e["at_ns"] / 1e6 for e in events if e["event"] == "begin" and e["packet"] > event["packet"]),
            default=float("inf"),
        )
        if next_begin <= ready:
            continue
        pcm = audio[event["start_sample"] : event["packet"] * 640]
        result = model.predict(image, None, pcm.tobytes())
        calls += 1
        elapsed = ready + result["elapsed_ms"]
        if next_begin > elapsed:
            return {**result, "calls": calls, "after_speech_ms": round(elapsed - end / 16, 2)}
    # Missing output cannot be credited as a correct null on a warning.
    return {"status": "withheld", "calls": calls}


def summary(rows):
    return {
        "n": len(rows),
        "correct": sum(r["correct"] for r in rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "calls": sum(r["calls"] for r in rows),
        "ms_after_speech": timing([r["after_speech_ms"] for r in rows if "after_speech_ms" in r]),
        "warning_choices": [r["location"] for r in rows if r["id"].startswith("warning-")],
    }


def run():
    model = LocalGemma()
    report = {
        "scope": "Local Gemma 4 E2B Q4 first predictions only. No inputs posted. No Neo inference.",
        "revision": GEMMA_REV,
        **inference_identity(ROOT / "release"),
        "results": {},
    }
    with probe(ROOT / "release") as process:
        boards = json.loads((MEDIA / "cases.json").read_bytes())
        if len(boards) != 16:
            raise ValueError("Incomplete boards")
        for group, tasks in (("boards", boards), ("screens", annotations()[:32])):
            modes = {"reference": [], "local": []}
            for i, task in enumerate(tasks):
                key = task["id"]
                board = group == "boards"
                image = MEDIA / (key + "-0.jpg") if board else INPUT / (key + ".jpg")
                pcm = np.fromfile((MEDIA if board else INPUT) / (key + ".pcm"), dtype="<i2")
                audio, end = packets(pcm, lead=500 if board else 480)
                events = process(audio)["events"]
                for name in modes if i % 2 == 0 else reversed(modes):
                    if name == "reference":
                        result = model.predict(image, None, pcm.tobytes())
                        result.update(calls=1, after_speech_ms=result["elapsed_ms"])
                    else:
                        result = predict(model, image, audio, events, end)
                    if board:
                        grade = board_choice(result, task)
                        result.update(correct=grade["match"], location=grade["location"])
                    else:
                        result["correct"] = hit(task, result.get("point"))
                    modes[name].append({"id": key, **result})
                print(group, i + 1, [rows[-1]["status"] for rows in modes.values()], flush=True)
            report["results"][group] = {key: summary(rows) for key, rows in modes.items()}
            (ROOT / (group + "-predictions.json")).write_text(json.dumps(modes, indent=2) + "\n")
    (ROOT / "local-predictions.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    run()
