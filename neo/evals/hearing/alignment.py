"""Audit timing on published single-pass voice prompts, without fitting a detector."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from evals.report import save
from neo_drive.protocol import LOOKAHEAD, RATE, STRIDE

RESULTS = Path(__file__).resolve().parents[2] / "results/evaluation"
DURATIONS = ("<3 s", "3 to <5 s", ">=5 s")
LABELS = ("0 to <60", "60 to <120", "120 to <180", "180 to <240")


def timing(samples, close):
    if samples <= 0:
        raise ValueError("Empty PCM")
    offset = (-samples) % STRIDE
    slot = 4 * offset // STRIDE
    elapsed = None if close is None else 1000 * ((close - 2) * STRIDE + LOOKAHEAD - samples) / RATE
    duration = 0 if samples < 3 * RATE else 1 if samples < 5 * RATE else 2
    return LABELS[slot], DURATIONS[duration], elapsed


def collect(run, base):
    from evals.screenspot.prepare import INPUT, annotations

    from .endpoint import MEDIA, unique_recordings

    data = [json.loads(line) for line in run.read_text().splitlines()]
    tasks = annotations()
    if [r["id"] for r in data] != [t["id"] for t in tasks]:
        raise ValueError("Different speech inputs")
    with (base / "alignment.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["id", "application", "samples", "end_block"])
        for task, r in zip(tasks, data, strict=True):
            length = (INPUT / (task["id"] + ".pcm")).stat().st_size
            n = length // 2
            if length % 2 or r["reference"] != [0, 3 + (n + STRIDE - 1) // STRIDE]:
                raise ValueError("Different reference boundary")
            writer.writerow(
                [r["id"], task["application"], n, r["predicted"][1] if r["predicted"] else None]
            )

    sizes = {digest: len(data) // 2 for _, data, digest in unique_recordings(MEDIA)}
    save(base / "replay-samples.json", sizes)


def stats(rows):
    waits = [r["wait"] for r in rows if r["wait"] is not None]
    missed = len(rows) - len(waits)
    return {
        "n": len(rows),
        "closed": len(waits),
        "missing": missed,
        "missing_pct": round(100 * missed / len(rows), 2) if rows else None,
        "hits": sum(r["voice"] for r in rows),
        "recovered_on_missing": sum(r["fixed"] for r in rows if r["wait"] is None),
        "required_audio_min_ms": min(waits, default=None),
        "required_audio_median_ms": round(median(waits), 2) if waits else None,
        "before_last_sample": sum(t < 0 for t in waits),
        "within_300_ms": sum(0 <= t < 300 for t in waits),
    }


def bins(rows):
    return {k: stats([r for r in rows if r["offset"] == k]) for k in LABELS}


def contrast(rows):
    ends = [[r for r in rows if r["offset"] == k] for k in (LABELS[0], LABELS[-1])]
    if not all(ends):
        raise ValueError("Empty extreme timing group")
    first, last = [sum(r["wait"] is None for r in group) / len(group) for group in ends]
    return round(100 * (first - last), 2)


def edge_check(rows):
    near = [r for r in rows if r["offset"] in (LABELS[0], LABELS[3])]
    middle = [r for r in rows if r["offset"] in (LABELS[1], LABELS[2])]
    if not near or not middle:
        raise ValueError("Both outer and inner groups are required")
    miss1 = sum(r["wait"] is None for r in near)
    miss2 = sum(r["wait"] is None for r in middle)
    return {
        "near_missing": miss1,
        "near_n": len(near),
        "middle_missing": miss2,
        "middle_n": len(middle),
        "difference_pp": round(100 * (miss1 / len(near) - miss2 / len(middle)), 2),
    }


def stream_check(trials, sizes):
    by_audio = defaultdict(dict)
    for r in trials:
        uid = r["sha256"]
        end = sizes[uid] + r["offset_ms"] * RATE // 1000
        slot, _, _ = timing(end, None)
        if slot in by_audio[uid] or r["status"] not in ("missed_end", "complete"):
            raise ValueError("Invalid streamed probe")
        wait = r["min_after_speech_ms"]
        if (wait is None) != (r["status"] == "missed_end"):
            raise ValueError("Inconsistent end status")
        if wait is not None:
            expected = 1000 * ((r["close_index"] + 1) * STRIDE + LOOKAHEAD - end) / RATE
            if abs(wait - expected) > 0.001:
                raise ValueError("Streaming and clip clocks disagree")
        by_audio[uid][slot] = {"wait": wait, "offset": slot}
    if (
        len(by_audio) != 12
        or by_audio.keys() != sizes.keys()
        or any(set(g) != set(LABELS) for g in by_audio.values())
    ):
        raise ValueError("Expected the same 12 clips in all four timing bins")
    differences = [edge_check(g.values())["difference_pp"] for g in by_audio.values()]
    pooled = [r for g in by_audio.values() for r in g.values()]
    return {
        **edge_check(pooled),
        "missed_by_bin": {k: sum(g[k]["wait"] is None for g in by_audio.values()) for k in LABELS},
        "clips_with_more_misses_near_boundary": sum(v > 0 for v in differences),
        "clips_with_fewer_misses_near_boundary": sum(v < 0 for v in differences),
        "ties": differences.count(0),
    }


def measure(base):
    def load(stem):
        with (base / (stem + ".csv")).open() as source:
            return list(csv.DictReader(source))

    clicks = defaultdict(dict)
    for r in load("screenspot"):
        if r["id"] in clicks[r["variant"]]:
            raise ValueError("Duplicate click")
        clicks[r["variant"]][r["id"]] = r
    records = {}
    for t in load("alignment"):
        uid = t["id"]
        close = int(t["end_block"]) if t["end_block"] else None
        offset, duration, wait = timing(int(t["samples"]), close)
        voice = clicks["neo-voice"][uid]
        if (voice["status"] == "no_turn") != (close is None) or uid in records:
            raise ValueError("Speech selection mismatch")
        records[uid] = {
            "offset": offset,
            "duration": duration,
            "wait": wait,
            "app": t["application"],
            "voice": int(voice["hit"]),
            "fixed": int(clicks["neo-voice-boundary"][uid]["hit"]),
        }
    if len(records) != 1581 or any(records.keys() != v.keys() for v in clicks.values()):
        raise ValueError("Incomplete paired set")
    rows = list(records.values())
    applications = {r["app"] for r in rows}
    omitted = [contrast([r for r in rows if r["app"] != app]) for app in applications]
    leave_out = [edge_check([r for r in rows if r["app"] != app])["difference_pp"] for app in applications]
    checks = defaultdict(dict)
    for trial in load("detectors"):
        if trial["detector"] not in ("stock", "glint"):
            continue
        uid = trial["id"]
        arm = trial["worker"] + "-" + trial["detector"]
        if uid in checks[arm] or uid not in records:
            raise ValueError("Unmatched readout")
        checks[arm][uid] = trial["outcome"]
    if len(checks) != 4 or any(
        len(r) != 256 or r.keys() != checks["hybrid-glint"].keys() for r in checks.values()
    ):
        raise ValueError("Missing readouts")
    return {
        "scope": "End of the trimmed synthetic clip to next 240 ms boundary. One recorded position per prompt.",
        "overall": stats(rows),
        "by_offset_ms": bins(rows),
        "by_duration": {k: bins([r for r in rows if r["duration"] == k]) for k in DURATIONS},
        "first_minus_last_missing_pp": contrast(rows),
        "omit_one_application_range_pp": [min(omitted), max(omitted)],
        "applications": len(omitted),
        "exploratory_boundary_comparison": {
            "overall": edge_check(rows),
            "by_application": {
                a: edge_check([r for r in rows if r["app"] == a]) for a in sorted(applications)
            },
            "by_duration": {
                label: edge_check([r for r in rows if r["duration"] == label]) for label in DURATIONS
            },
            "omit_one_application_range_pp": [min(leave_out), max(leave_out)],
            "separate_streaming_replay": stream_check(
                json.loads((base / "endpoints.json").read_bytes())["rows"],
                json.loads((base / "replay-samples.json").read_bytes()),
            ),
        },
        "overlapping_256": {
            name: {
                label: dict(
                    Counter(outcome for uid, outcome in arm.items() if records[uid]["offset"] == label)
                )
                for label in LABELS
            }
            for name, arm in checks.items()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=RESULTS)
    parser.add_argument(
        "--source",
        type=Path,
        help="Rebuild the timing table from the original voice.jsonl and staged PCM files",
    )
    args = parser.parse_args()
    if args.source:
        collect(args.source, args.base)
    save(args.base / "alignment.json", measure(args.base))
