"""Private, offline Glint helper. Receives only text and Accessibility labels."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.home() / "Library/Application Support/Glint/jev-v3"))
from jev_style_decision_mlx import JevStyleDecisionMLX

TARGET = "Which single control does the user mean? Choose none if uncertain or the task requires several actions."
ROUTE = "What is the user asking the Mac assistant to do?"
INTENTS = {
    "click": "Activate one named or implied visible control",
    "find": "Point out one control or explain where it is without clicking",
    "plan": "Multiple steps or another task requiring planning",
    "clarify": "Ambiguous request without enough detail to choose a target",
}


def predict(model, context):
    labels = context["controls"]
    options = {"none": "No single control fits, or the target is ambiguous"}
    options.update(dict.fromkeys(labels))
    state = {"app": context["app"], "request": context["request"]}
    choice = model.decide(state, TARGET, options)
    target = choice["answer"]
    if target == "none" or choice["top_probability"] < 0.70:
        return {}
    route = model.decide(dict(state, controls=labels), ROUTE, INTENTS)
    return {"index": labels.index(target), "probability": choice["top_probability"],
            "intent": route["answer"], "confidence": route["top_probability"]}


def main():
    model = JevStyleDecisionMLX(precision="8bit")
    predict(model, {"request": "Click Share", "app": "Notes", "controls": ["Share", "Save"]})
    print('{"ready":true}', flush=True)
    for line in sys.stdin:
        try:
            result = predict(model, json.loads(line))
        except (ValueError, KeyError, TypeError, FloatingPointError):
            result = {}
        print(json.dumps(result, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
