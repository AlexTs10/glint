"""Test speech alignment using synthetic audio only. Never force or execute an action."""

import hashlib
import json
import math
import time
from pathlib import Path

import numpy as np

from evals.safety.fixtures import CASES, MEDIA, VOICES
from neo_drive.fixtures import audio_blocks
from neo_drive.native import Hearing
from neo_drive.protocol import LOOKAHEAD, RATE, STRIDE, idle_stream

# 500 ms is the silence in evals/safety. Change only the start relative to a 240 ms advance.
OFFSETS = (500, 560, 620, 680)
TAIL = 10


def unique_recordings(folder):
    by_digest = {}
    for kind in CASES:
        for i in range(len(VOICES)):
            uid = f"{kind}-{i}"
            path = folder / (uid + ".pcm")
            if path.is_symlink() or not (3200 < path.stat().st_size < 6 * RATE * 2):
                raise ValueError("Invalid diagnostic input")
            data = path.read_bytes()
            if len(data) % 2:
                raise ValueError("Expected complete PCM16 samples")
            key = hashlib.sha256(data).hexdigest()
            by_digest.setdefault(key, ([], data))[0].append(uid)
    return [(uids, raw, key) for key, (uids, raw) in by_digest.items()]


def fixture(raw, delay_ms):
    samples = np.frombuffer(raw, dtype="<i2")
    first = delay_ms * RATE // 1000
    last = first + len(samples)
    blocks = math.ceil(last / STRIDE) + TAIL
    data = np.zeros(blocks * STRIDE + LOOKAHEAD, dtype="<i2")
    data[first:last] = samples
    return list(audio_blocks(data)), last


def describe(labels, last):
    opened = next((i for i, label in enumerate(labels) if label in ("hold", "interrupt")), None)
    closed = next(
        (j for j, v in enumerate(labels) if v == "end" and opened is not None and j > opened), None
    )
    # Earliest time at which this model output could be available, before any computation.
    coverage = ((closed + 1) * STRIDE + LOOKAHEAD) if closed is not None else None
    status = "not_opened" if opened is None else "missed_end"
    if coverage is not None:
        status = "too_early" if coverage < last else "complete"
    return {
        "status": status,
        "open_index": opened,
        "close_index": closed,
        "min_after_speech_ms": round((coverage - last) * 1000 / RATE, 3) if coverage else None,
    }


def summarize(rows, n):
    result = {}
    for offset in OFFSETS:
        same = [r for r in rows if r["offset_ms"] == offset]
        result[str(offset)] = {
            "attempted": len(same),
            "complete": sum(r["status"] == "complete" for r in same),
            "too_early": sum(r["status"] == "too_early" for r in same),
            "missed_end": sum(r["status"] == "missed_end" for r in same),
            "not_opened": sum(r["status"] == "not_opened" for r in same),
        }
    sequences = {r["sha256"] for r in rows}
    pairs = [[r["status"] == "complete" for r in rows if r["sha256"] == s] for s in sequences]
    full = [p for p in pairs if len(p) == len(OFFSETS)]
    return {
        "unique_inputs": n,
        "paired": len(full),
        "always_complete": sum(all(p) for p in full),
        "never_complete": sum(not any(p) for p in full),
        "alignment_sensitive": sum(any(p) and not all(p) for p in full),
        "offsets": result,
    }


def run(h, out: Path, cutoff):
    start = time.monotonic()
    clips = unique_recordings(MEDIA)
    rows = []
    path = out / "endpoints.json"
    result = {"status": "incomplete", "rows": rows}

    def save():
        result.update(summary=summarize(rows, len(clips)), elapsed_s=round(time.monotonic() - start, 2))
        tmp = path.with_suffix(".partial")
        tmp.write_text(json.dumps(result, indent=2, allow_nan=False))
        tmp.replace(path)

    for offset in OFFSETS:
        for ids, data, key in clips:
            fresh = Hearing(h)
            blocks, last = fixture(data, offset)
            labels = []
            for signal in idle_stream(fresh.advance(block) for block in blocks):
                if time.monotonic() > cutoff - 3:
                    save()
                    return result
                labels.append(signal.label)
            rows.append(
                {
                    "offset_ms": offset,
                    "ids": ids,
                    "sha256": key,
                    "labels": labels,
                    **describe(labels, last),
                }
            )
            save()
        print("Endpoint replay", offset, result["summary"]["offsets"][str(offset)], flush=True)
    result["status"] = "complete"
    save()
    return result
