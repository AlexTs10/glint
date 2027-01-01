"""Export synthetic decision timing only. Discard prose, action payloads, pixels and audio."""

import argparse
import csv
import json
from pathlib import Path

from evals.duplex.drive import PACKET_MS
from evals.duplex.fixtures import KINDS, effect
from evals.hearing.compare import read
from evals.hearing.interruptions import compare, proposals
from neo_drive.protocol import LOOKAHEAD, RATE, STRIDE

ARMS = ("original", "repeat", "fused", "interrupted")
FIELDS = ("arm", "case", "proposal", "trigger", "offered_ms", "heard", "pending", "delay_ms")


def frontier(ms):
    samples = int(ms // PACKET_MS) * PACKET_MS * RATE // 1000
    return max(0, (samples - LOOKAHEAD) // STRIDE)


def trigger(prefix):
    """Distinguish voice from an autonomous step. Repeated isolated ends submit nothing."""
    opened = ready = False
    source = origin = None
    for event in prefix:
        if event["type"] == "signal":
            if event["label"] in ("hold", "interrupt"):
                opened = True
            if opened and event["label"] == "end":
                opened, ready = False, True
        elif event["type"] == "working":
            if ready:
                origin = "voice"
            elif source and source["type"] == "action":
                origin = effect(source["action"])
            elif source and source["type"] == "reply" and source["resume"]:
                origin = "resume"
            else:
                raise ValueError("Unexplained controller step")
            ready = False
        else:
            origin = None
            source = event
    if origin not in ("voice", "red", "yellow", "resume"):
        raise ValueError("Missing or unsupported trigger")
    return origin


def snapshot(arm, trial, group, events, index):
    time = events[index]["ms"]
    signals = [e for e in events if e["type"] == "signal"]
    if [v["index"] for v in signals] != list(range(1, len(signals) + 1)):
        raise ValueError("Broken audio clock")
    heard = sum(e["type"] == "signal" for e in events[:index])
    due = frontier(time)
    if not heard or not heard <= due <= len(signals):
        raise ValueError("Incomplete decision window")
    labels, delays = [], []
    for pos, event in enumerate(events[index + 1 :], index + 1):
        if event["type"] != "signal" or event["index"] > due:
            continue
        label = event["label"]
        when = event["ms"]
        if label == "interrupt":
            if events[pos - 1]["type"] != "cancel":
                raise ValueError("Expected a timed voice cancellation")
            when = events[pos - 1]["ms"]
        labels.append(label)
        delays.append(str(round(when - time, 3)))
    if len(labels) != due - heard:
        raise ValueError("Missing pending signals")
    return {
        "arm": arm,
        "case": trial["kind"],
        "proposal": group,
        "trigger": trigger(events[:index]),
        "offered_ms": time,
        "heard": heard,
        "pending": "|".join(labels),
        "delay_ms": "|".join(delays),
    }


def capture(folders, out):
    compare(folders[:3])  # Validate the original three matched runs first.
    rows = []
    for arm, folder in zip(ARMS, folders, strict=True):
        trials = read(folder, "duplex")["trials"]
        complete = [t for t in trials if not t["error"]]
        expected = list(KINDS)[:11] if arm == "interrupted" else list(KINDS)
        if [t["kind"] for t in complete] != expected:
            raise ValueError("Missing completed trials")
        for trial in complete:
            rows.extend(snapshot(arm, trial, *case) for case in proposals(trial))
    with out.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def verify_openings(paired, table):
    """Verify that both saved first ends are eligible after the Glint onset."""
    with table.open() as stream:
        expected = {
            (row["worker"], row["id"], row["detector"]): row["min_after_speech_ms"]
            for row in csv.DictReader(stream)
            if row["detector"] in ("stock", "glint")
        }
    if len(expected) != 2 * 2 * 256:
        raise ValueError("Incomplete paired reference")
    for worker, folder in zip(("hybrid", "int4"), paired, strict=True):
        if read(folder, "run")["quantization"] != worker:
            raise ValueError("Wrong detector worker")
        for line in (folder / "readouts.jsonl").read_text().splitlines():
            row = json.loads(line)
            if row["stock"]["open_index"] != 0 or row["glint"]["open_index"] != 2:
                raise ValueError("Unexpected recorded opening")
            for name in ("glint", "stock"):
                delay = expected.pop((worker, row["id"], name))
                close = row[name]["close_index"]
                if close is not None and close <= row["glint"]["open_index"]:
                    raise ValueError("Cannot infer the first eligible end")
                if (float(delay) if delay else None) != row[name]["min_after_speech_ms"]:
                    raise ValueError("Changed detector timing")
    if expected:
        raise ValueError("Missing detector timings")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs=4)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--paired", type=Path, nargs=2, metavar=("HYBRID", "INT4"))
    args = parser.parse_args()
    if args.paired:
        verify_openings(args.paired, Path(__file__).parents[2] / "results/evaluation/detectors.csv")
    capture(args.folders, args.out)
