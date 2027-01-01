"""Test held corrections and the effect of also checking direct requests with local Gemma."""

import hashlib
import json
from collections import Counter

from evals.duplex.fixtures import screen
from evals.screenspot.gemma import LocalGemma
from evals.screenspot.local_weights import GEMMA_REV
from neo_drive.native import INTENT_GUIDE

from .__main__ import save
from .assets import ROOT, inference_identity, sha
from .context import STATE, capture, interpret
from .measure import percentile
from .probe import probe
from .replay import BASE
from .streaming import REPORT as STREAMING
from .streaming import correction_sets, late_summary, trials

REPORT = BASE / "decision-late.json"
# The installed feature extractor limits audio to 480,000 samples and would
# otherwise drop the last words. Both views end at the same accepted packet.
ENDING = 168 * 640
VIEWS = {"last_30s": 480_000, "last_6_72s": ENDING, "task_6_72s": ENDING, "audio_6_72s": ENDING}
RELEASE = {"request", "resume"}


def interpret_view(model, view, clip, image):
    audio = clip[-2 * VIEWS[view] :]
    screen_path = image if view in ("last_30s", "last_6_72s") else None
    state = "" if view == "audio_6_72s" else STATE
    word, ms = interpret(model, audio, screen_path, state=state)
    return {"word": word, "ms": ms, "shortened": len(audio) < len(clip)}


def selected(process, capture_route="context"):
    recorded = json.loads((ROOT / "late-details.json").read_bytes())
    summary = json.loads(STREAMING.read_bytes())
    _, pairs, longer = correction_sets()
    offset = 0
    for name, label, waves in trials(pairs, longer):
        batch = recorded[offset : offset + len(waves)]
        offset += len(waves)
        if late_summary(batch) != summary[name]:
            raise ValueError("Mismatched paired run")
        for wave, (_, item) in zip(waves, batch, strict=True):
            if item["id"] != hashlib.sha256(wave.tobytes()).hexdigest() or label != item["expected"]:
                raise ValueError("Wrong audio or label")
            route = item["decisions"][0] if item["timely"] else "invalid_timing"
            clip = None
            if route == capture_route:
                observed, clip = capture(process, wave)
                if observed != route:
                    raise ValueError("Changed routing on a captured clip")
            yield (
                {
                    "group": name,
                    "id": item["id"],
                    "route": route,
                    "direct": bool(RELEASE.intersection(item["decisions"])),
                    "ready": item["ready"],
                },
                clip,
            )
    if offset != len(recorded):
        raise ValueError("Unexpected extra corrections")


def summarize(rows, view):
    # A missing or split turn earns no success. It can still expose a release.
    reviews = [row for row in rows if row["route"] == "context"]
    words = [row[view]["word"] for row in reviews]
    return {
        "n": len(rows),
        "routes": dict(Counter(row["route"] for row in rows)),
        "direct": sum(row["direct"] for row in rows),
        "review_outputs": dict(Counter(words)),
        "possible_release": sum(row["direct"] for row in rows) + sum(word in RELEASE for word in words),
        "review_ms": percentile([row[view]["ms"] for row in reviews]),
        "decision_ms": percentile(
            [
                row["ready"] + (row[view]["ms"] if row["route"] == "context" else 0)
                for row in rows
                if row["route"] != "invalid_timing"
            ]
        ),
        "shortened": sum(row[view]["shortened"] for row in reviews),
    }


def outcomes(rows, view):
    """Pool per-recording times and keep wrong resumes separate from wanted requests."""
    requests = [r for r in rows if r["group"].endswith("requests")]
    stops = [r for r in rows if r["group"].endswith("cancellations")]

    def choice(row):
        return row[view]["word"] if row["route"] == "context" else row["route"]

    return {
        "valid_requests": len(requests),
        "correct_requests": sum(choice(r) == "request" for r in requests),
        "cancellations": len(stops),
        "recognized_stops": sum(choice(r) == "stop" for r in stops),
        "cancelled_releases": sum(r["direct"] or choice(r) in RELEASE for r in stops),
        "review_ms": percentile([r[view]["ms"] for r in rows if r["route"] == "context"]),
    }


def check_direct(model, rows):
    """Keep the original reviews, changing only timely direct requests. Splits still count."""
    with probe(ROOT / "release") as process:
        direct = list(selected(process, "request"))
    view = "audio_6_72s"
    checked = []
    added = []
    for row, (captured, clip) in zip(rows, direct, strict=True):
        if any(captured[k] != row[k] for k in ("group", "id", "route", "direct")):
            raise ValueError("Mismatched direct replay")
        if clip is not None:
            decision = interpret_view(model, view, clip, None)
            row = {**row, "route": "context", "direct": False, view: decision}
            added.append(row)
        checked.append(row)
    save(ROOT / "late-extra-reviews.json", added)
    return {"additional_reviews": outcomes(added, view), "all": outcomes(checked, view)}


def run():
    release = ROOT / "release"
    identity = inference_identity(release)
    paired = json.loads(STREAMING.read_bytes())
    if any(paired[key] != value for key, value in identity.items()):
        raise ValueError("Expected the speech client used for the paired run")
    with probe(release) as process:
        clips = list(selected(process))
    image = ROOT / "pad-after-red.jpg"
    image.write_bytes(screen(("red",)))
    model = LocalGemma()
    order = list(VIEWS)
    done = 0
    with (ROOT / "late-interpretations.jsonl").open("w") as stream:
        for record, clip in clips:
            if clip is not None:
                for view in order:
                    record[view] = interpret_view(model, view, clip, image)
                order.append(order.pop(0))
                done += 1
                if done % 5 == 0:
                    print("Reviewed", done, flush=True)
            print(json.dumps(record), file=stream, flush=True)
    groups = sorted({row["group"] for row, _ in clips})
    result = {
        "scope": "Local Gemma 4 E2B Q4 on held turns and a separate direct replay. No Neo or desktop input.",
        "revision": GEMMA_REV,
        **identity,
        "image_sha256": sha(image),
        "prompt_sha256": hashlib.sha256((STATE + INTENT_GUIDE).encode()).hexdigest(),
        "streaming_sha256": sha(STREAMING),
        "samples": VIEWS,
        "combined": {name: outcomes([r for r, _ in clips], name) for name in VIEWS},
        "views": {
            name: {g: summarize([r for r, _ in clips if r["group"] == g], name) for g in groups}
            for name in VIEWS
        },
        "check_direct": check_direct(model, [r for r, _ in clips]),
    }
    save(REPORT, result)
    print("Completed", done, "matched reviews", flush=True)


if __name__ == "__main__":
    run()
