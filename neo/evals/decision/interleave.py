"""Alternate two compiled speech clients on identical prompts, without a desktop model."""

import argparse
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .__main__ import longer, save, screens
from .assets import ROOT, SOURCES, WEIGHTS, inference_identity, sha, verify
from .measure import Measure, counts, percentile
from .probe import probe
from .replay import BASE

REFERENCE = BASE / "decision-reference.json"
REPORT = BASE / "decision-interleaved.json"


def trailing_ms(wave, db_below_peak):
    """Approximate the quiet tail after the last active 10 ms block, aligned to EOF."""
    data = wave[len(wave) % 160 :].astype(np.float64).reshape(-1, 160)
    if not len(data) or not np.any(data):
        raise ValueError("No sound in prompt")
    power = (data * data).mean(axis=1)
    active = np.flatnonzero(power >= power.max() * 10 ** (-db_below_peak / 10))
    return 10 * int(len(power) - 1 - active[-1])


def arena_sound_delays(rows):
    """Sensitivity analysis on unchanged decisions. No trimming or changes to the model's input."""
    paths = sorted(Path("artifacts/arena/prompts").glob("*.pcm"))
    offsets = {30: [], 40: [], 50: []}
    for (old, new), path in zip(rows, paths, strict=True):
        if not old["id"] == new["id"] == path.stem:
            raise ValueError("Mismatched Arena prompt")
        verify(path, json.loads(path.with_suffix(".json").read_bytes())["pcm_sha256"])
        wave = np.fromfile(path, dtype="<i2")
        for db, tails in offsets.items():
            tails.append(trailing_ms(wave, db))
    result = {}
    for db, tails in offsets.items():
        group = {"tail_ms": percentile(tails)}
        for i, side in enumerate(("previous", "current")):
            delays = [
                pair[i]["ready"] + t for pair, t in zip(rows, tails, strict=True) if pair[i]["timely"]
            ]
            group[side] = {"readout_ms": percentile(delays), "under_300": sum(d < 300 for d in delays)}
        result[str(db)] = group
    return result


def compare(rows):
    if not rows or any(a["id"] != b["id"] or a["expected"] != b["expected"] for a, b in rows):
        raise ValueError("Unpaired recordings")
    gains = sum(b["timely"] and not a["timely"] for a, b in rows)
    losses = sum(a["timely"] and not b["timely"] for a, b in rows)
    both = [(a, b) for a, b in rows if a["timely"] and b["timely"]]
    return {
        "n": len(rows),
        "input_sha256": hashlib.sha256("".join(a["id"] for a, _ in rows).encode()).hexdigest(),
        "previous": counts([a for a, _ in rows]),
        "current": counts([b for _, b in rows]),
        "gained": gains,
        "lost": losses,
        "paired_readout_change_ms": percentile([b["ready"] - a["ready"] for a, b in both]),
        "paired_samples_change_ms": percentile([b["combined"] - a["combined"] for a, b in both]),
        "paired_work_change_ms": percentile([b["scoring_ms"] - a["scoring_ms"] for a, b in rows]),
        "request_to_review": sum(
            a["decisions"] == ["request"] and b["decisions"] == ["context"] for a, b in both
        ),
        "review_to_request": sum(
            a["decisions"] == ["context"] and b["decisions"] == ["request"] for a, b in both
        ),
    }


class Interleaved:
    def __init__(self, *clients):
        if len(clients) < 2:
            raise ValueError("A comparison needs at least two clients")
        self.meters = [Measure(client) for client in clients]
        self.rows = []

    def clip(self, pcm, uid, expected):
        # Rotate which client goes first, but always store in the original order.
        n = len(self.meters)
        row = [None] * n
        for offset in range(n):
            i = (len(self.rows) + offset) % n
            row[i] = self.meters[i].clip(pcm, uid, expected)
        self.rows.append(row)
        if len(self.rows) % 25 == 0:
            print("Matched", len(self.rows), flush=True)
        return row[-1]


@contextmanager
def clients(reference):
    data = json.loads(REFERENCE.read_bytes())
    if data != json.loads((reference / "results/evaluation/decision.json").read_bytes()):
        raise ValueError("Wrong reference report")
    for name in SOURCES:
        verify(reference / "mac/Sources" / name, data["mac_sha256"][name])
    previous_release = reference / "artifacts/decision/release"
    for name, digest in data["weights"].items():
        verify(previous_release / name, digest)
    release = ROOT / "release"
    identity = inference_identity(release)
    if identity["weights"] != json.loads((WEIGHTS / "manifest.json").read_bytes())["weights"]:
        raise ValueError("Current release differs from checkpoint")
    additions = {name: identity["weights"][name] for name in ("ending.onnx", "continuation.json")}
    if identity["weights"] != {**data["weights"], **additions}:
        raise ValueError("The clock, encoder and primary classifier must match the reference")
    identity["reference_weights"] = data["weights"]
    old = reference / "artifacts/decision/swift/release/DecisionProbe"
    new = ROOT / "swift/release/DecisionProbe"
    if sha(old) == sha(new):
        raise ValueError("Expected two different clients")
    with probe(previous_release, old) as previous, probe(release, new) as current:
        yield Interleaved(previous, current), identity


def run(reference):
    with clients(reference) as (meter, identity):
        screens(meter, paired_only=True)
        longer(meter)
    if len(meter.rows) != 256 + 102 + 26:
        raise ValueError("Incomplete paired run")
    report = {
        "scope": "Interleaved on one Mac with identical audio and each build's pinned weights. No desktop inference.",
        "reference_sha256": sha(REFERENCE),
        **identity,
        "previous_profile": meter.meters[0].profile(),
        "current_profile": meter.meters[1].profile(),
        "screens": compare(meter.rows[:256]),
        "osworld": compare(meter.rows[256:358]),
        "arena": compare(meter.rows[358:]),
        "arena_from_last_sound_db_below_peak": arena_sound_delays(meter.rows[358:]),
    }
    save(ROOT / "interleaved-details.json", meter.rows)
    save(REPORT, report)
    for group in ("screens", "osworld", "arena"):
        row = report[group]
        print(group, row["previous"]["timely"], row["current"]["timely"], row["paired_readout_change_ms"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Archived reference neo/ with a built release probe")
    run(parser.parse_args().reference)
