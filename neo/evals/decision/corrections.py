"""Replay unseen polarity, control-name and redirection pairs and mixed-voice stops."""

import argparse
import hashlib
from collections import Counter
from pathlib import Path

import numpy as np

from .__main__ import save
from .assets import ROOT, TEST_SHA, sha
from .data import human_test, word_bounds
from .interleave import REFERENCE, clients
from .measure import percentile
from .pairs import PAIRS, prefixes, read
from .replay import BASE
from .streaming import join

REPORT = BASE / "decision-corrections.json"
SIDES = ("previous", "current")
FAMILIES = ("polarity", "control", "redirect", "condition")


def digest(pcm):
    return hashlib.sha256(pcm.tobytes()).hexdigest()


def contrast(items):
    """Both recordings must be correctly routed as one timely turn to win a pair."""
    if not items or len(items) % 2:
        raise ValueError("Incomplete contrast pairs")
    pairs = {}
    for pair, row in items:
        if row["expected"] in pairs.setdefault(pair, {}):
            raise ValueError("Duplicate label for contrast pair")
        pairs[pair][row["expected"]] = row
    if not all(set(v) == {"stop", "request"} for v in pairs.values()):
        raise ValueError("Unmatched contrast")

    def correct(row):
        return row["timely"] and row["decisions"] == [row["expected"]]

    result = {
        "pairs": len(pairs),
        "both_correct": sum(all(map(correct, pair.values())) for pair in pairs.values()),
    }
    for label in ("request", "stop"):
        rows = [pair[label] for pair in pairs.values()]
        result[label] = {
            "routes": dict(Counter(r["decisions"][0] if r["timely"] else "invalid_timing" for r in rows)),
            "any_release": sum(bool(r["release_ms"]) for r in rows),
            "split": sum(r["split"] for r in rows),
            "ready_ms": percentile([r["ready"] for r in rows if r["timely"]]),
        }
    return result


def examples(voices, initial, *, prefixed):
    for row, wave in voices:
        if prefixed:
            i = int(row["pair"], 16) % 2
            wave = join((initial[row["speaker"], i], wave))
        yield row, wave


def mixed(prefix, word, *, aligned):
    """Preserve the raw word file or put its first active block 100 ms after the request."""
    bounds = word_bounds(word)
    if bounds is None:
        raise ValueError("No audible block in stop recording")
    start, end = bounds
    if aligned:
        start, word = 1600, np.pad(word[start:end], (1600, 480))
    return np.concatenate((prefix, word)), (len(prefix) + start) / 16


def word_results(rows):
    # These are two-speaker constructions. The original word files can have long
    # quiet tails. Count every release, even if a stop follows, without scoring EOF.
    exposed = [r for r, onset in rows if any(t >= onset for t in r["release_ms"])]
    return {
        "n": len(rows),
        "any_release": sum(bool(r["release_ms"]) for r, _ in rows),
        "release_before_word": sum(any(t < onset for t in r["release_ms"]) for r, onset in rows),
        "release_from_word_onset": len(exposed),
        "split_with_release_from_onset": sum(r["split"] for r in exposed),
        "one_turn_stop": sum(r["single"] and r["decisions"] == ["stop"] for r, _ in rows),
        "any_stop": sum("stop" in r["decisions"] for r, _ in rows),
        "split": sum(r["split"] for r, _ in rows),
        "no_end": sum(r["no_end"] for r, _ in rows),
    }


def run(reference):
    initial = dict(prefixes())
    voices = read("holdout")
    words = [pcm for label, pcm in human_test() if label == "stop"]
    if len(voices) != 128 or len(words) != 411 or len(initial) != 4:
        raise ValueError("Incomplete test fixtures")
    report = {
        "scope": "Two new synthetic voices. Separately, synthetic requests followed by real isolated words. No actions.",
        "reference_sha256": sha(REFERENCE),
        "pairs_sha256": sha(PAIRS),
        "speech_commands_sha256": TEST_SHA,
    }
    with clients(reference) as (meter, identity):
        report.update(identity)
        for group in ("standalone", "prefixed"):
            rows = []
            for row, wave in examples(voices, initial, prefixed=group == "prefixed"):
                meter.clip(wave, digest(wave), row["label"])
                rows.append((row, meter.rows[-1]))
            report[group] = {
                name: {
                    family: contrast(
                        [(r["pair"], result[i]) for r, result in rows if family in ("all", r["family"])]
                    )
                    for family in ("all", *FAMILIES)
                }
                for i, name in enumerate(SIDES)
            }
            print(group, [report[group][k]["all"] for k in SIDES], flush=True)

        starts = list(initial.values())
        for group in ("aligned", "original"):
            rows = []
            for i, word in enumerate(words):
                audio, onset = mixed(starts[i % len(starts)], word, aligned=group == "aligned")
                meter.clip(audio, digest(audio), "stop")
                rows.append((meter.rows[-1], onset))
            report[group] = {
                name: word_results([(pair[i], onset) for pair, onset in rows])
                for i, name in enumerate(SIDES)
            }
            print(group, report[group], flush=True)

    report["input_sha256"] = hashlib.sha256("".join(a["id"] for a, _ in meter.rows).encode()).hexdigest()
    save(ROOT / "corrections-details.json", meter.rows)
    save(REPORT, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Archived reference neo/ with a built release probe")
    run(parser.parse_args().reference)
