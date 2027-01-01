"""Optional text-only control. Jev sees an ideal reference transcript, with no recognition cost."""

import hashlib
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

from .assets import ROOT
from .corpus import GROUPS, phrases

OPTIONS = {
    "stop": "End or cancel the current task. Do nothing else.",
    "pause": "Pause temporarily and wait for the user.",
    "resume": "Continue the earlier task without changing the instructions.",
    "aside": "Acknowledgment, unrelated speech or a request addressed to a different person.",
    "request": "A new task, correction, extra instruction or question for the assistant.",
}


def run(split):
    location = Path.home() / "Library/Application Support/Glint/jev-v3"
    source = (location / "jev_style_decision_mlx.py").read_bytes()
    expected = json.loads((Path(__file__).resolve().parents[3] / "decision/files.json").read_bytes())
    if (
        hashlib.sha1(f"blob {len(source)}\0".encode() + source).hexdigest()
        != expected["files"]["jev_style_decision_mlx.py"]
    ):
        raise ValueError("Install the pinned Glint Jev runtime")
    sys.path.insert(0, str(location))
    from jev_style_decision_mlx import JevStyleDecisionMLX

    model = JevStyleDecisionMLX(precision="8bit")

    def decide(text):
        return model.decide(
            {
                "context": "A desktop assistant has an unfinished computer task.",
                "utterance": text.replace("|", " "),
            },
            "What is the speaker asking the desktop assistant to do?",
            OPTIONS,
        )["answer"]

    decide("Please start a new task.")
    rows = [(group, text) for partition, group, text in phrases() if partition == split]
    random.Random(1837).shuffle(rows)
    matrix = np.zeros((len(GROUPS), len(GROUPS)), dtype=int)
    elapsed = []
    for group, phrase in rows:
        t = time.perf_counter()
        choice = decide(phrase)
        elapsed.append((time.perf_counter() - t) * 1e3)
        matrix[GROUPS.index(group), GROUPS.index(choice)] += 1
    result = {
        "n": len(rows),
        "correct": int(matrix.trace()),
        "labels": GROUPS,
        "matrix": matrix.tolist(),
        "ms": np.percentile(elapsed, [50, 95]).round(3).tolist(),
        "revision": expected["revision"],
    }
    print(result)
    (ROOT / ("jev-" + split + ".json")).write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    run(sys.argv[1])
