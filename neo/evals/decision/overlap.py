"""Isolate the continuation model on speech from additional, unused speakers."""

import hashlib
import json
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .__main__ import save
from .assets import ROOT, SPEECH, TRAIN_SHA, inference_identity, sha, verify
from .corpus import render
from .corrections import digest, mixed, word_results
from .data import wav
from .interleave import Interleaved
from .measure import counts
from .probe import probe
from .replay import BASE

REPORT = BASE / "decision-overlap.json"
N = 64
FOLDER = ROOT / "new-speakers"
VOICES = ("Aman (English (India))", "Grandma (English (UK))")
PROMPTS = (
    (
        "Display the monthly report from the shared drive, scroll to the row for March and highlight the "
        "total under travel expenses for the team working in the northern region this year."
    ),
    (
        "Switch to the calendar, move to the last week of this month and show the details of the appointment "
        "on Wednesday morning with the design team in the conference room."
    ),
)


def speaker(name):
    return Path(name).stem.split("_nohash_")[0]


def select(candidates, used, valid, test):
    """Take one recording per unused speaker, prioritizing the validation split."""
    if not valid or not test or valid & test:
        raise ValueError("Missing or overlapping corpus partitions")
    clips = {}
    for _, name, samples in sorted(candidates, key=lambda row: (row[1] not in valid, row[0])):
        if name not in used and name not in test:
            clips.setdefault(name, samples)
        if len(clips) == N:
            break
    if len(clips) != N:
        raise ValueError("Missing additional speakers")
    return list(clips.values()), len(valid.intersection(clips))


def new_words():
    used = {
        r["speaker"]
        for name in ("manifest", "validation")
        for r in json.loads((ROOT / "human" / (name + ".json")).read_bytes())
    }
    groups = {"validation_list.txt": set(), "testing_list.txt": set()}
    candidates = []
    with tarfile.open(verify(SPEECH, TRAIN_SHA), "r|gz") as archive:
        for member in archive:
            p = Path(member.name)
            if not member.isfile():
                continue
            if p.name in groups:
                lines = archive.extractfile(member).read().decode().splitlines()
                groups[p.name].update(speaker(q) for q in lines)
            elif p.parent.name == "stop" and p.suffix == ".wav" and speaker(p) not in used:
                key = hashlib.sha256(p.as_posix().encode()).digest()
                candidates.append((key, speaker(p), wav(archive.extractfile(member))))
    return select(candidates, used, groups["validation_list.txt"], groups["testing_list.txt"])


def new_prefixes():
    FOLDER.mkdir(exist_ok=True, parents=True)
    for voice in VOICES:
        for prompt in PROMPTS:
            uid = hashlib.sha256(f"{voice}/151/{prompt}".encode()).hexdigest()[:16]
            row = render({"id": uid, "speaker": voice, "text": prompt, "speed": 151}, directory=FOLDER)
            x = np.fromfile(verify(FOLDER / (uid + ".pcm"), row["sha256"]), dtype="<i2")
            if not 6.72 < len(x) / 16000 < 16.8:
                raise ValueError("Prefix outside long, single-window interval")
            yield x


def compare(meter, prefixes, words):
    sides = ("ending_only", "current")
    for x in prefixes:
        meter.clip(x, digest(x), "request")
    result = {"requests": {k: counts([r[i] for r in meter.rows]) for i, k in enumerate(sides)}}
    for mode in ("aligned", "original"):
        rows = []
        for j, word in enumerate(words):
            wave, onset = mixed(prefixes[j % len(prefixes)], word, aligned=mode == "aligned")
            meter.clip(wave, digest(wave), "stop")
            rows.append((meter.rows[-1], onset))
        result[mode] = {
            k: word_results([(pair[i], onset) for pair, onset in rows]) for i, k in enumerate(sides)
        }
    result["input_sha256"] = hashlib.sha256("".join(a["id"] for a, _ in meter.rows).encode()).hexdigest()
    return result


def run():
    release = ROOT / "release"
    words, valid = new_words()
    prefixes = list(new_prefixes())
    # One binary, identical speech model and audio, no change to the installed app.
    # A constant negative logit makes the new hold impossible on the control arm.
    with TemporaryDirectory() as tmp:
        control = shutil.copytree(release, Path(tmp) / "control")
        weights = {"current": [0] * 48, "boundary": [0] * 48, "intercept": 0, "threshold": 1}
        (control / "continuation.json").write_text(json.dumps(weights) + "\n")
        with probe(control) as old, probe(release) as new:
            meter = Interleaved(old, new)
            results = compare(meter, prefixes, words)
        report = {
            "scope": "64 unused speakers after four new instructions. One binary, with and without learned continuation.",
            **inference_identity(release),
            "control_sha256": sha(control / "continuation.json"),
            "speech_commands_sha256": TRAIN_SHA,
            "validation_speakers": valid,
            "unused_training_partition_speakers": len(words) - valid,
            **results,
        }
    save(ROOT / "overlap-details.json", meter.rows)
    save(REPORT, report)
    print("Completed", len(meter.rows), "paired replays")


if __name__ == "__main__":
    run()
