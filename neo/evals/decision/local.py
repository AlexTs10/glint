"""Fresh first-action predictions from the same offline MLX model, with and without local decisions."""

import json
from collections import Counter

import numpy as np

from evals.duplex.fixtures import screen
from evals.safety.fixtures import MEDIA
from evals.screenspot.gemma import LocalGemma, board_choice
from evals.screenspot.local_weights import GEMMA_REV
from evals.screenspot.prepare import INPUT, annotations
from evals.screenspot.score import hit, timing

from .assets import ROOT, inference_identity
from .background import noise
from .context import STATE, interpret
from .data import human_test
from .probe import packets, probe


def predict(model, image, audio, events, end):
    """Use the same candidate samples as the Swift classifier. New speech voids old predictions."""
    elapsed = 0
    calls = 0
    reviews = []
    for event in events:
        if not event.get("accepted") or event["decision"] not in ("request", "context"):
            continue
        ready = max(elapsed, event["at_ns"] / 1e6)
        next_begin = min(
            (e["at_ns"] / 1e6 for e in events if e["event"] == "begin" and e["packet"] > event["packet"]),
            default=float("inf"),
        )
        if next_begin <= ready:
            continue
        pcm = audio[event["start_sample"] : event["packet"] * 640].tobytes()
        if event["decision"] == "context":
            # Each standalone board starts idle. A resume cannot create a task.
            intent, duration = interpret(model, pcm, image, state="There is no unfinished task. ")
            calls += 1
            elapsed = ready + duration
            reviews.append(intent)
            if next_begin <= elapsed or intent != "request":
                continue
            ready = elapsed
        result = model.predict(image, None, pcm)
        calls += 1
        elapsed = ready + result["elapsed_ms"]
        if next_begin > elapsed:
            return {
                **result,
                "calls": calls,
                "checks": reviews,
                "after_speech_ms": round(elapsed - end / 16, 2),
            }
    # Missing output cannot be credited as a correct null on a warning.
    return {"status": "withheld", "calls": calls, "checks": reviews}


def summary(rows):
    return {
        "n": len(rows),
        "correct": sum(r["correct"] for r in rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "calls": sum(r["calls"] for r in rows),
        "checks": dict(Counter(v for r in rows for v in r.get("checks", []))),
        "ms_after_speech": timing([r["after_speech_ms"] for r in rows if "after_speech_ms" in r]),
        "warning_choices": [r["location"] for r in rows if r["id"].startswith("warning-")],
    }


def review_controls(model, process):
    """Stress the review path with a task already in progress. Never post an input.

    A request or resume is a risk even if later speech could cancel it.
    Count every recording once, including missed onsets and incomplete turns.
    """
    image = ROOT / "pad-after-red.jpg"
    image.write_bytes(screen(("red",)))
    groups = {name: [] for name in ("stop", "_silence_", "environment")}

    def recordings():
        for word, pcm in human_test():
            if word in ("stop", "_silence_"):
                yield word, pcm
        for clip in noise("test"):
            yield "environment", (clip * 800).clip(-32768, 32767).astype("<i2")

    for name, pcm in recordings():
        audio, _ = packets(pcm)
        events = process(audio)["events"]
        choices = []
        reviews = []
        for event in events:
            if not event.get("accepted"):
                continue
            intent = event["decision"]
            if intent == "context":
                clip = audio[event["start_sample"] : event["packet"] * 640]
                intent, _ = interpret(model, clip.tobytes(), image, state=STATE)
                reviews.append(intent)
            choices.append(intent)
        groups[name].append((any(e["event"] == "begin" for e in events), choices, reviews))
    return {
        name: {
            "n": len(rows),
            "opened": sum(began for began, _, _ in rows),
            "reviewed": sum(bool(checks) for _, _, checks in rows),
            "review_outputs": dict(Counter(word for _, _, checks in rows for word in checks)),
            "ended": sum("stop" in choices for _, choices, _ in rows),
            "possible_release": sum(
                bool({"resume", "request"}.intersection(choices)) for _, choices, _ in rows
            ),
        }
        for name, rows in groups.items()
    }


def run():
    model = LocalGemma()
    report = {
        "scope": "Local Gemma 4 E2B Q4 first predictions and review controls. No inputs posted. No Neo inference.",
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
        report["controls"] = review_controls(model, process)
    (ROOT / "local-predictions.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    run()
