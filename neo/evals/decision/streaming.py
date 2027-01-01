"""Check long corrections and replay a fixed sample at real 40 ms intervals."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np

from .__main__ import save
from .assets import ROOT, sha, verify
from .data import synthetic
from .interleave import REFERENCE, clients, compare
from .measure import describe, percentile
from .probe import packets, probe
from .replay import BASE

REPORT = BASE / "decision-streaming.json"


def join(parts):
    # A short pause joins clauses of one request. Never insert an oracle end.
    silence = np.zeros(1600, dtype="<i2")
    samples = [parts[0]]
    for part in parts[1:]:
        samples.extend((silence, part))
    return np.concatenate(samples)


def corrections(voices, *, clauses, stops_per_voice, minimum_seconds):
    """Same speaker and prefix, with and without a final cancellation."""
    for speaker in sorted({r["speaker"] for r, _ in voices}):
        rows = [(r, x) for r, x in voices if r["speaker"] == speaker]
        requests = [x for r, x in rows if r["label"] == "request" and "|" not in r["text"]]
        stops = [x for r, x in rows if r["label"] == "stop"]
        if len(requests) < clauses or len(stops) != stops_per_voice:
            raise ValueError("Incomplete correction voice")
        for i, stop in enumerate(stops):
            prefix = join([requests[j % len(requests)] for j in range(i, i + clauses)])
            cancelled = join((prefix, stop))
            if not minimum_seconds < len(prefix) / 16_000 < len(cancelled) / 16_000 < 59:
                raise ValueError("Correction outside the target duration")
            yield prefix, cancelled


def late_summary(rows):
    # Include any direct release, even if a later decision cancels the goal.
    def released(row):
        return bool({"request", "resume"}.intersection(row["decisions"]))

    result = compare(rows)
    for i, side in enumerate(("previous", "current")):
        clips = [pair[i] for pair in rows]
        result[side]["any_release"] = sum(map(released, clips))
        result[side]["single_routes"] = dict(
            Counter(r["decisions"][0] if r["timely"] else "invalid_timing" for r in clips)
        )
    result["new_releases"] = sum(not released(a) and released(b) for a, b in rows)
    result["removed_releases"] = sum(released(a) and not released(b) for a, b in rows)
    return result


def paced_clips(voices, pairs, longer):
    for label in ("stop", "request"):
        yield label, next(x for r, x in voices if r["label"] == label)
    yield "long", pairs[0][0]
    yield "cancel", pairs[0][1]
    yield "streamed", longer[0][0]
    yield "streamed_cancel", longer[0][1]
    paths = sorted(Path("artifacts/arena/prompts").glob("*.pcm"))
    if len(paths) != 26:
        raise ValueError("Incomplete Arena prompts")
    for name, path in (("arena_first", paths[0]), ("arena_last", paths[-1])):
        verify(path, json.loads(path.with_suffix(".json").read_bytes())["pcm_sha256"])
        yield name, np.fromfile(path, dtype="<i2")


def paced(process, clips):
    rows = {}
    costs, delays = [], []
    for name, wave in clips:
        audio, end = packets(wave)
        output = process(audio)
        if (
            len(output.get("jitter_ns", ())) != len(audio) // 640
            or len(output["packet_ns"]) != len(audio) // 640
        ):
            raise ValueError("Missing real-time arrivals")
        costs.extend(t / 1e6 for t in output["packet_ns"])
        delays.extend(t / 1e6 for t in output["jitter_ns"])
        info = describe(output, 480, end)
        rows[name] = {
            "pcm_sha256": hashlib.sha256(wave.tobytes()).hexdigest(),
            "seconds": round(len(wave) / 16_000, 3),
            "timely": info["timely"],
            "decisions": info["decisions"],
            "ready_ms": round(info["ready"], 3) if info["timely"] else None,
            "packets": len(output["packet_ns"]),
        }
        print("Paced", name, rows[name]["ready_ms"], info["decisions"], flush=True)
    return {
        "clips": rows,
        "packet_ms": {**percentile(costs), "max": round(max(costs), 4)},
        "arrival_delay_ms": {**percentile(delays), "max": round(max(delays), 4)},
        "arrivals_one_packet_late": sum(t >= 40 for t in delays),
    }


def correction_sets():
    voices = synthetic("challenge")
    pairs = list(corrections(voices, clauses=3, stops_per_voice=12, minimum_seconds=6.72))
    # Every second-set prefix outlasts the first encoder window. Keep this
    # replication separate from the shorter pairs used during development.
    longer = list(corrections(synthetic("test"), clauses=10, stops_per_voice=20, minimum_seconds=16.8))
    if len(pairs) != 24 or len(longer) != 40:
        raise ValueError("Incomplete correction sets")
    return voices, pairs, longer


def trials(pairs, longer):
    for prefix, cases in (("", pairs), ("long_", longer)):
        for column, (key, label) in enumerate((("requests", "request"), ("cancellations", "stop"))):
            yield prefix + key, label, [pair[column] for pair in cases]


def run(reference):
    voices, pairs, longer = correction_sets()
    results = {}
    with clients(reference) as (meter, identity):
        for key, label, waves in trials(pairs, longer):
            start = len(meter.rows)
            for wave in waves:
                meter.clip(wave, hashlib.sha256(wave.tobytes()).hexdigest(), label)
            summary = late_summary(meter.rows[start:])
            results[key] = summary
            print(key, [summary[side]["single_routes"] for side in ("previous", "current")], flush=True)
    save(ROOT / "late-details.json", meter.rows)
    result = {
        "scope": "Synthetic concatenated instructions and real-time fixture playback. No live model or input.",
        "reference_sha256": sha(REFERENCE),
        **identity,
        **results,
    }
    with probe(ROOT / "release", paced=True) as process:
        result["paced"] = paced(process, paced_clips(voices, pairs, longer))
    save(REPORT, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Archived reference neo/ with a built release probe")
    run(parser.parse_args().reference)
