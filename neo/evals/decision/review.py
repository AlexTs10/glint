"""Apply local Gemma only to complete unfamiliar turns each speech client held."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np

from evals.duplex.fixtures import screen
from evals.screenspot.gemma import LocalGemma
from evals.screenspot.local_weights import GEMMA_REV
from neo_drive.native import INTENT_GUIDE

from .__main__ import save
from .assets import ROOT, sha
from .context import STATE, capture_event
from .corrections import REPORT as CORRECTIONS
from .corrections import SIDES, contrast, digest, examples
from .interleave import clients
from .late import RELEASE, interpret_view
from .pairs import prefixes, read

REPORT = CORRECTIONS.with_name("decision-correction-reviews.json")
VIEWS = ("last_30s", "audio_6_72s")
MODES = ("standalone", "prefixed")


def request_stage(route, event):
    """First condition that prevents the Mac from directly passing a wanted request."""
    if route in ("invalid_timing", "request"):
        return route
    if event["event"] != "request":
        return "primary_label"
    if np.float32(event["scores"][4]) < np.float32(0.90):
        return "primary_confidence"
    return "ending_" + route


def collect(reference):
    data = json.loads(CORRECTIONS.read_bytes())
    recording = json.loads((ROOT / "corrections-details.json").read_bytes())
    if data["input_sha256"] != hashlib.sha256("".join(a["id"] for a, _ in recording).encode()).hexdigest():
        raise ValueError("Wrong set of correction recordings")
    initial, voices = dict(prefixes()), read("holdout")
    result = []
    stages = {mode: Counter() for mode in MODES}
    with clients(reference) as (meter, identity):
        if any(data[k] != v for k, v in identity.items()):
            raise ValueError("Changed correction client")
        for index, mode in enumerate(MODES):
            clips = list(examples(voices, initial, prefixed=mode == "prefixed"))
            batch = recording[index * len(clips) : (index + 1) * len(clips)]
            for i, side in enumerate(SIDES):
                matched = [(r["pair"], row[i]) for (r, _), row in zip(clips, batch, strict=True)]
                if contrast(matched) != data[mode][side]["all"]:
                    raise ValueError("Inconsistent original routes")
                for (r, wave), (_, item) in zip(clips, matched, strict=True):
                    if item["id"] != digest(wave) or item["expected"] != r["label"]:
                        raise ValueError("Changed phrase or recording")
                    route = item["decisions"][0] if item["timely"] else "invalid_timing"
                    wanted = side == "current" and r["label"] == "request"
                    event = audio = None
                    if route == "context" or (wanted and route not in ("invalid_timing", "request")):
                        event, audio = capture_event(meter.meters[i].process, wave)
                        if (
                            event is None
                            or event["decision"] != route
                            or [event["event"]] != item["predictions"]
                        ):
                            raise ValueError("Changed recorded decision")
                    if wanted:
                        stages[mode][request_stage(route, event)] += 1
                    result.append(
                        (mode, side, r["pair"], item, route, audio if route == "context" else None)
                    )
    return result, stages


def score(rows, view):
    """A split can expose a request, but cannot earn a correct decision."""
    scored = []
    additional_releases = 0
    for pair, item, route, answers in rows:
        if route == "context":
            word = answers[view]
            additional_releases += item["expected"] == "stop" and word in RELEASE
            item = {**item, "decisions": [word]}
        scored.append((pair, item))
    counts = contrast(scored)
    return {
        "reviews": sum(route == "context" for _, _, route, _ in rows),
        "both_correct": counts["both_correct"],
        "cancelled_releases": counts["stop"]["any_release"] + additional_releases,
        "recognized_stops": counts["stop"]["routes"].get("stop", 0),
        "correct_requests": counts["request"]["routes"].get("request", 0),
        "false_stops": counts["request"]["routes"].get("stop", 0),
    }


def run(reference):
    clips, stages = collect(reference)
    image = ROOT / "pad-after-red.jpg"
    image.write_bytes(screen(("red",)))
    model = LocalGemma()
    cache = {}
    groups = {(mode, side): [] for mode in MODES for side in SIDES}
    for mode, side, pair, item, route, audio in clips:
        if audio is not None and audio not in cache:
            cache[audio] = {view: interpret_view(model, view, audio, image)["word"] for view in VIEWS}
            if len(cache) % 20 == 0:
                print("Interpreted", len(cache), "unique clips", flush=True)
        groups[mode, side].append((pair, item, route, cache.get(audio)))
    report = {
        "scope": "Local proxy on held, timely speech only. Identical audio shares one answer per view. No actions.",
        "revision": GEMMA_REV,
        "corrections_sha256": sha(CORRECTIONS),
        "image_sha256": sha(image),
        "prompt_sha256": hashlib.sha256((STATE + INTENT_GUIDE).encode()).hexdigest(),
        "unique_clips": len(cache),
        "current_wanted_requests": stages,
        "views": {
            view: {mode: {side: score(groups[mode, side], view) for side in SIDES} for mode in MODES}
            for view in VIEWS
        },
    }
    save(REPORT, report)
    print("Completed", len(cache), "unique clips", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Archived reference neo/ with a built release probe")
    run(parser.parse_args().reference)
