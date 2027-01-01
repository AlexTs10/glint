"""Run public and synthetic audio through the Mac inference path, entirely offline."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

import numpy as np

from evals.hearing.endpoint import MEDIA, OFFSETS, unique_recordings
from evals.identity import controller_digest
from neo_drive.fixtures import read_wave

from .assets import ENCODER_SHA, ROOT, inference_identity, sha, verify
from .background import noise
from .data import human_test, human_train, synthetic
from .measure import Measure, classify, counts, words
from .probe import probe
from .replay import BASE, replay


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


def require(rows, n):
    if len(rows) != n or len({r["id"] for r in rows}) != n:
        raise ValueError(f"Expected {n} distinct clips")
    return rows


def screens(meter, *, paired_only=False):
    folder = Path("artifacts/screenspot/input")
    ids = [r["id"] for r in json.loads((folder / "tasks.json").read_bytes())["tasks"]]
    if len(ids) != 1581 or any(Path(uid).name != uid for uid in ids):
        raise ValueError("Wrong screen prompt manifest")
    with (BASE / "detectors.csv").open() as f:
        old = {
            r["id"]: r["outcome"]
            for r in csv.DictReader(f)
            if r["worker"] == "hybrid" and r["detector"] == "glint"
        }
    rows = []
    for uid in ids:
        if paired_only and uid not in old:
            continue
        rows.append(meter.clip(np.fromfile(folder / (uid + ".pcm"), dtype="<i2"), uid, "request"))
        if len(rows) % 250 == 0:
            print("Screen prompts", len(rows), flush=True)
    require(rows, 256 if paired_only else 1581)
    paired = require([r for r in rows if r["id"] in old], 256)
    improved = sum(r["timely"] and old[r["id"]] != "timely" for r in paired)
    regressed = sum(not r["timely"] and old[r["id"]] == "timely" for r in paired)
    return rows, {
        **({} if paired_only else {"all": counts(rows)}),
        "paired": counts(paired),
        "paired_improved": improved,
        "paired_regressed": regressed,
        "previous": dict(Counter(old.values())),
    }


def alignment(meter):
    rows = []
    for ids, data, key in unique_recordings(MEDIA):
        for offset in OFFSETS:
            row = meter.clip(
                np.frombuffer(data, dtype="<i2"), key + "-" + str(offset), "request", lead=offset
            )
            rows.append({**row, "ids": ids, "offset": offset, "hash": key})
    require(rows, 48)
    paired = [
        sum(r["single"] and not r["early"] for r in rows if r["hash"] == k)
        for k in {r["hash"] for r in rows}
    ]
    return rows, {
        "all": counts(rows),
        "always_complete": paired.count(4),
        "never_complete": paired.count(0),
        "per_offset": {str(t): counts([r for r in rows if r["offset"] == t]) for t in OFFSETS},
    }


def longer(meter):
    folder = Path("artifacts/osworld")
    office = [
        meter.clip(read_wave(p), p.parent.name, "request")
        for bundle in ("bundle", "extra/bundle", "apps/bundle")
        for p in sorted((folder / bundle).glob("*/prompt.wav"))
    ]
    arena = []
    for p in sorted(Path("artifacts/arena/prompts").glob("*.pcm")):
        verify(p, json.loads(p.with_suffix(".json").read_bytes())["pcm_sha256"])
        arena.append(meter.clip(np.fromfile(p, dtype="<i2"), p.stem, "request"))
    return {"osworld": require(office, 102), "arena": require(arena, 26)}


def stress(meter, dev, details):
    """Unseen recordings, standalone and mixed into whole utterances including the surrounding gaps."""
    ambient = noise("dev" if dev else "test")
    voices = list(synthetic("extended" if dev else "challenge"))
    n = 80 if dev else 120
    details["environment"] = require(
        [
            meter.clip((v * 800).clip(-32768, 32767).astype("<i2"), str(i), "_silence_")
            for i, v in enumerate(ambient)
        ],
        32,
    )
    background = words(details["environment"])["_silence_"]
    # These are full scenes of varying length. The one-second word metric does not apply.
    del background["held_within_recording"]
    background["seconds"] = round(sum(map(len, ambient)) / 16_000, 2)
    background["onsets"] = sum(row["onsets"] for row in details["environment"])
    result = {"environment": background}
    for mixed, key in ((False, "extended"), (True, "mixed")):
        rows = [
            meter.clip(
                pcm, row["id"], row["label"], background=ambient[i % len(ambient)] if mixed else None
            )
            for i, (row, pcm) in enumerate(voices)
        ]
        details[key] = require(rows, n)
        result[key] = classify(rows)
        result[key]["opened_before_voice"] = sum(r["start"] is not None and r["start"] < 0 for r in rows)
    return result


def test_gate(out):
    """These gates can reject promotion. Offline speech results cannot establish desktop safety."""
    pair = out["screen_prompts"]["paired"]
    groups = [out[k] for k in ("speech", "noise", "extended", "mixed")]
    return {
        "hold_all_superseded": out["replay"]["verified_holds"] == 13,
        "openings": out["replay"]["primary"]["opening"]["eligible"] == 42,
        "timely": pair["timely"] >= pair["n"] * 0.90,
        "premature": pair["premature"] < pair["n"] * 0.02,
        "median": pair["end_ms"].get("p50", float("inf")) < 300,
        "packet": out["profile"]["packet_ms"]["p95"] < 4,
        "no_local_resume": all(
            s["unwanted_resume"] == 0 and s["policy"]["matrix"][2][2] == 0 for s in groups
        ),
        "resume_reaches_review": all(
            s["policy"]["matrix"][2][s["labels"].index("context")] >= 0.90 * s["by_class"]["resume"]
            for s in groups
        ),
        "no_direct_stop_release": all(s["stop_released"] == 0 for s in groups)
        and out["natural"]["stop"]["any_release"] == 0,
        "no_direct_background_release": out["natural"]["_silence_"]["any_release"]
        == out["environment"]["any_release"]
        == 0,
        "neo_resolution_verified": False,
        "warning_verified": False,
    }


def evaluate(directory, *, dev=False, paired_only=False):
    verify(directory / "encoder_model_int8.onnx", ENCODER_SHA)
    partition = "dev" if dev else "paired" if paired_only else "test"
    details = {}
    result = {
        "scope": "Mac audio and recorded proposals. No desktop execution or live desktop model.",
        "split": partition,
        "drive_sha256": controller_digest(),
        **inference_identity(directory),
        "input_sha256": {
            name: sha(BASE / name)
            for name in ("decision-clock.csv", "controller-windows.csv", "detectors.csv")
        },
    }
    with probe(directory) as process:
        m = Measure(process)
        for noisy, label in ((False, "speech"), (True, "noise")):
            rows = [
                m.clip(data, r["id"], r["label"], noisy=noisy)
                for r, data in synthetic("dev" if dev else "test")
            ]
            details[label] = require(rows, 112 if dev else 200)
            result[label] = classify(rows)
        print(
            partition,
            "speech",
            result["speech"]["raw"]["correct"],
            result["speech"]["policy"]["correct"],
            flush=True,
        )
        result["short_profile"] = m.profile()
        result.update(stress(m, dev, details))
        if not dev:
            details["screens"], result["screen_prompts"] = screens(m, paired_only=paired_only)
            details["alignment"], result["alignment"] = alignment(m)
            result["replay"], details["windows"], details["continuous"] = replay(m.evaluate)
            print("Recorded openings and follow-ups", result["replay"]["primary"], flush=True)
            for name, rows in ({} if paired_only else longer(m)).items():
                details[name] = rows
                result[name] = counts(rows)
                print(name, result[name]["timely"], len(rows), flush=True)
        if dev:
            samples = ((r["word"], pcm) for r, pcm in human_train(validation=True))
        else:
            samples = human_test()
        rows = []
        for i, (word, pcm) in enumerate(samples):
            label = word if word in ("stop", "_silence_") else "other"
            if paired_only and label == "other":
                continue
            rows.append(m.clip(pcm, str(i), label))
            if len(rows) % 1000 == 0:
                print("Speech Commands", len(rows), flush=True)
        details["words"] = rows
        result["natural"] = words(rows)
        if not dev and (
            len(rows) != (819 if paired_only else 4890) or result["natural"]["stop"]["n"] != 411
        ):
            raise ValueError("Incomplete Speech Commands test set")
        result["profile"] = m.profile()
    if not dev:
        jev = ROOT / "jev-test.json"
        if not paired_only and jev.exists():
            result["jev"] = json.loads(jev.read_bytes())
        result["gates"] = test_gate(result)
    save(ROOT / (partition + "-details.json"), details)
    save(ROOT / (partition + "-summary.json"), result)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--models", type=Path, default=ROOT / "release")
    modes = p.add_mutually_exclusive_group()
    modes.add_argument(
        "--paired",
        action="store_true",
        help="Speech and replay checks on the matched prompt set, stops and background. No desktop inference.",
    )
    modes.add_argument(
        "--dev", action="store_true", help="Only development voices. No held-out or benchmark clips."
    )
    args = p.parse_args()
    measured = evaluate(args.models, dev=args.dev, paired_only=args.paired)
    print("Saved", ROOT / (measured["split"] + "-summary.json"))
    print("Gates", measured.get("gates", {}))
