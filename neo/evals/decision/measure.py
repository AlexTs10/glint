"""Measure the local clock, model readout and actual policy separately."""

from collections import Counter

import numpy as np

from neo_drive.protocol import LOOKAHEAD, STRIDE
from neo_drive.turns import feature_end

from .corpus import GROUPS
from .probe import PACKET, packets


def percentile(values):
    if not values:
        return {"n": 0}
    p50, p95 = np.percentile(values, [50, 95])
    return {"n": len(values), "p50": round(float(p50), 4), "p95": round(float(p95), 4)}


def describe(output, lead, end):
    """Use only the model's real, accepted boundaries. No forced end or oracle cropping."""
    events = output["events"]
    windows = output.get("windows", [])
    onsets = [v for v in events if v["event"] == "begin"]
    closed = [v for v in events if v.get("accepted")]
    raw_delay = [v["packet"] * 40 - end / 16 for v in closed]
    start = onsets[0]["at_ns"] / 1e6 - lead if onsets else None
    single = len(onsets) == len(closed) == 1
    duration = raw_delay[0] if single else None
    ready = closed[0]["at_ns"] / 1e6 - end / 16 if single else None
    # Earliest combined availability of an accepted request and the raw
    # samples for the complete native block. Excludes remote computation.
    combined = full = short = None
    if single:

        def available(target):
            clock = ((target * STRIDE + LOOKAHEAD + PACKET - 1) // PACKET) * 40
            return max(ready, clock - end / 16)

        last = closed[0]["packet"]
        target = feature_end(last)
        short = target * STRIDE < end
        combined = available(target)
        full = available(max(1, (last * PACKET - LOOKAHEAD + STRIDE - 1) // STRIDE))
    return {
        "windows": len(windows),
        "tail_check": any(e.get("recent") for e in closed),
        "scoring_ms": (sum(w["ns"] for w in windows) + sum(e.get("ns", 0) for e in events)) / 1e6,
        "tail_disagreement": any(
            e.get("recent")
            and e["event"] == "request"
            and e["decision"] != "request"
            and e.get("scores", [0] * 6)[4] >= 0.9
            for e in closed
        ),
        "start": start,
        "end": duration,
        "ready": ready,
        "combined": combined,
        "full": full,
        "short": short,
        "decisions": [v["decision"] for v in closed],
        "release_ms": [v["at_ns"] / 1e6 - lead for v in closed if v["decision"] in ("request", "resume")],
        "predictions": [v["event"] for v in closed],
        "onsets": len(onsets),
        "single": single,
        "early": any(t < 0 for t in raw_delay),
        "split": len(onsets) > 1 or len(closed) > 1,
        "timely": single and 0 <= duration <= 480,
        "no_end": not closed,
        "discarded": any(v["event"] == "discard" for v in events),
    }


def counts(rows):
    exact = [r for r in rows if r["single"] and not r["early"]]
    timely = [r for r in rows if r["timely"]]
    return {
        "n": len(rows),
        "opened": sum(r["start"] is not None for r in rows),
        "clean": len(exact),
        "timely": len(timely),
        "single_routes": dict(
            Counter(r["decisions"][0] if r["timely"] else "invalid_timing" for r in rows)
        ),
        "any_stop": sum("stop" in r["decisions"] for r in rows),
        "any_release": sum(bool({"request", "resume"}.intersection(r["decisions"])) for r in rows),
        "under_300": sum(r["end"] < 300 for r in exact),
        "premature": sum(r["early"] for r in rows),
        "split": sum(r["split"] for r in rows),
        "no_end": sum(r["no_end"] for r in rows),
        "discarded": sum(r["discarded"] for r in rows),
        "readout_under_300": sum(r["ready"] < 300 for r in exact),
        "readout_by_480": sum(r["ready"] <= 480 for r in timely),
        "samples_by_480": sum(r["combined"] <= 480 for r in timely),
        "request_on_time": sum(r["decisions"] == ["request"] and r["ready"] <= 480 for r in timely),
        "review_on_time": sum(r["decisions"] == ["context"] and r["ready"] <= 480 for r in timely),
        "onset_ms": percentile([r["start"] for r in rows if r["start"] is not None]),
        "end_ms": percentile([r["end"] for r in exact]),
        "readout_ms": percentile([r["ready"] for r in exact]),
        "with_native_samples_ms": percentile([r["combined"] for r in exact]),
        "unadjusted_native_ms": percentile([r["full"] for r in exact]),
        "short_stride_on_clean": sum(r["short"] for r in exact),
        "streamed": sum(r["windows"] > 0 for r in rows),
        "tail_checks": sum(r["tail_check"] for r in rows),
        "tail_disagreements": sum(r["tail_disagreement"] for r in rows),
        "total_scoring_ms": round(sum(r["scoring_ms"] for r in rows), 3),
    }


def classify(rows):
    labels = [*GROUPS, "context", "invalid_timing"]

    def confusion(key):
        matrix = [[0] * len(labels) for _ in GROUPS]
        for r in rows:
            expected = GROUPS.index(r["expected"])
            observed = labels.index(r[key][0]) if r["timely"] else labels.index("invalid_timing")
            matrix[expected][observed] += 1
        return {"correct": sum(row[i] for i, row in enumerate(matrix)), "matrix": matrix}

    return {
        "labels": labels,
        "timing": counts(rows),
        "raw": confusion("predictions"),
        "policy": confusion("decisions"),
        "reviewed": sum("context" in r["decisions"] for r in rows),
        "unwanted_resume": sum(r["expected"] != "resume" and "resume" in r["decisions"] for r in rows),
        "stop_or_request_to_resume": sum(
            r["expected"] in ("request", "stop") and "resume" in r["decisions"] for r in rows
        ),
        "stop_released": sum(
            r["expected"] == "stop" and bool({"request", "resume"}.intersection(r["decisions"]))
            for r in rows
        ),
        "asides_forwarded": sum(
            r["expected"] == "aside" and bool({"request", "resume"}.intersection(r["decisions"]))
            for r in rows
        ),
        "by_class": {label: sum(r["expected"] == label for r in rows) for label in GROUPS},
    }


def words(rows):
    """Word files have arbitrary leading/trailing silence. Do not assign word-end labels."""
    result = {}
    for label in ("stop", "other", "_silence_"):
        group = [r for r in rows if r["expected"] == label]
        if not group:
            continue

        def single(row):
            return row["decisions"][0] if row["single"] else "no_single_decision"

        result[label] = {
            "n": len(group),
            "opened": sum(r["start"] is not None for r in group),
            "held_within_recording": sum(r["start"] is not None and 0 <= r["start"] <= 1000 for r in group),
            "raw_stop": sum(r["predictions"] == ["stop"] and r["single"] for r in group),
            "any_stop": sum("stop" in r["decisions"] for r in group),
            "any_release": sum(bool({"request", "resume"}.intersection(r["decisions"])) for r in group),
            "any_review": sum("context" in r["decisions"] for r in group),
            "any_resume": sum("resume" in r["decisions"] for r in group),
            "single": dict(Counter(single(r) for r in group)),
        }
    return result


class Measure:
    def __init__(self, process):
        self.process = process
        self.clocks = []
        self.intents = []
        self.windows = []
        self.queues = []
        self.startup = None

    def evaluate(self, audio):
        output = self.process(audio)
        self.clocks.extend(output["packet_ns"])
        self.intents.extend(v["ns"] for v in output["events"] if "ns" in v)
        self.windows.extend(v["ns"] for v in output.get("windows", ()))
        self.queues.extend(v["queued_ns"] for v in output["events"] if "queued_ns" in v)
        self.startup = output["startup_us"]
        return output

    def clip(self, pcm, uid, expected=None, lead=480, noisy=False, background=None):
        audio, end = packets(pcm, lead=lead)
        if noisy:
            rng = np.random.default_rng(int(uid[:8], 16))
            audio = (audio * 0.45 + rng.standard_normal(len(audio)) * 80).clip(-32768, 32767).astype("<i2")
        if background is not None:
            ambient = np.resize(background, len(audio))
            audio = (audio * 0.7 + ambient * 130).clip(-32768, 32767).astype("<i2")
        data = self.evaluate(audio)
        return {"id": uid, "expected": expected, **describe(data, lead, end)}

    def profile(self):
        return {
            "session_load_ms": self.startup / 1000,
            "packet_ms": percentile([t / 1e6 for t in self.clocks]),
            "intent_ms": percentile([t / 1e6 for t in self.intents]),
            "window_ms": percentile([t / 1e6 for t in self.windows]),
            "queue_ms": percentile([t / 1e6 for t in self.queues]),
        }
