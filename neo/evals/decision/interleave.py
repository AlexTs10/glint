"""Alternate two compiled speech clients on identical prompts, without a desktop model."""

import argparse
import json
from pathlib import Path

from .__main__ import longer, save, screens
from .assets import ROOT, inference_identity, sha, verify
from .measure import Measure, counts, percentile
from .probe import probe
from .replay import BASE

REFERENCE = BASE / "decision-reference.json"
REPORT = BASE / "decision-interleaved.json"


def compare(rows):
    if not rows or any(a["id"] != b["id"] for a, b in rows):
        raise ValueError("Unpaired recordings")
    gains = sum(b["timely"] and not a["timely"] for a, b in rows)
    losses = sum(a["timely"] and not b["timely"] for a, b in rows)
    both = [(a, b) for a, b in rows if a["timely"] and b["timely"]]
    return {
        "n": len(rows),
        "previous": counts([a for a, _ in rows]),
        "current": counts([b for _, b in rows]),
        "gained": gains,
        "lost": losses,
        "paired_readout_change_ms": percentile([b["ready"] - a["ready"] for a, b in both]),
    }


class Paired:
    def __init__(self, previous, current):
        self.meters = [Measure(previous), Measure(current)]
        self.rows = []

    def clip(self, pcm, uid, expected):
        pair = [None, None]
        for i in (0, 1) if len(self.rows) % 2 == 0 else (1, 0):
            pair[i] = self.meters[i].clip(pcm, uid, expected)
        self.rows.append(pair)
        if len(self.rows) % 25 == 0:
            print("Matched", len(self.rows), flush=True)
        return pair[1]


def run(reference):
    data = json.loads(REFERENCE.read_bytes())
    for name, digest in data["mac_sha256"].items():
        verify(reference / "mac/Sources" / name, digest)
    release = ROOT / "release"
    identity = inference_identity(release)
    if identity["weights"] != data["weights"]:
        raise ValueError("The test requires identical model files")
    old = reference / "artifacts/decision/swift/release/DecisionProbe"
    new = ROOT / "swift/release/DecisionProbe"
    if sha(old) == sha(new):
        raise ValueError("Expected two different clients")
    with probe(release, old) as previous, probe(release, new) as current:
        meter = Paired(previous, current)
        screens(meter, paired_only=True)
        longer(meter)
    if len(meter.rows) != 256 + 102 + 26:
        raise ValueError("Incomplete paired run")
    report = {
        "scope": "Interleaved on one Mac using the same weights and audio. No desktop inference.",
        "reference_sha256": sha(REFERENCE),
        **identity,
        "previous_profile": meter.meters[0].profile(),
        "current_profile": meter.meters[1].profile(),
        "screens": compare(meter.rows[:256]),
        "osworld": compare(meter.rows[256:358]),
        "arena": compare(meter.rows[358:]),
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
