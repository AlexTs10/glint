"""Compare frozen end-of-speech detectors on identical states. No label affects decoding."""

import json
from collections import Counter
from statistics import median

from neo_drive.protocol import LABELS, STRIDE

from .endpoint import describe

TYPES = ("stock", "glint", "stock_gate", "glint_gate")


def snapshot(h):
    """In a disposable worker only, retain two tiny tensors before the Glint update."""
    head = h.bridges.duplex_head.duplex_4way_head
    h._eval_original_readout = (head.weight.detach().clone(), head.bias.detach().clone())


def classify(labels, gate, last):
    if len(labels) != len(gate):
        raise ValueError("Mismatched hearing and gate sequences")
    opened = next((i for i, v in enumerate(labels) if v in ("hold", "interrupt")), None)
    replaced = [
        label if opened is None or i <= opened else "end" if gate[i] else "hold"
        for i, label in enumerate(labels)
    ]
    return describe(labels, last), describe(replaced, last)


def observe(h, cache, signals, last):
    import torch

    x = cache["duplex_ctx"]
    if tuple(x.shape) != (len(signals), 512):
        raise ValueError("Unexpected hearing representation")
    expected = [s.label for s in signals]
    with torch.no_grad():
        head = h.bridges.duplex_head.duplex_4way_head
        glint = head(x).float()
        stock = torch.nn.functional.linear(x, *h._eval_original_readout).float()
        indices = torch.stack([glint, stock]).argmax(dim=-1).tolist()
    if [LABELS[i] for i in indices[0]] != expected:
        raise ValueError("Recomputed labels disagree with original stream")
    baseline = [LABELS[i] for i in indices[1]]
    gate = [s.end_probability > 0.5 for s in signals]
    glint4, glint2 = classify(expected, gate, last)
    stock4, stock2 = classify(baseline, gate, last)
    return {
        "stock": stock4,
        "glint": glint4,
        "stock_gate": stock2,
        "glint_gate": glint2,
    }


def record(h, state, signals, pcm, path, uid):
    """Nothing from the cached tensor or waveform leaves the inference thread."""
    last = 2 * STRIDE + len(pcm) // 2
    data = observe(h, state["omni_cached_out"], signals, last)
    with path.open("a") as out:
        out.write(json.dumps({"id": uid, **data}, allow_nan=False) + "\n")


def outcome(row):
    if row["status"] != "complete":
        return row["status"]
    return "timely" if row["min_after_speech_ms"] <= 480 else "late"


def summarize(rows):
    if len({r["id"] for r in rows}) != len(rows) or not rows:
        raise ValueError("Incomplete or duplicated readout observations")
    result = {"total": len(rows), "conditions": {}, "relative_to_glint": {}, "sample_delay_ms": {}}
    for key in TYPES:
        counts = Counter(outcome(r[key]) for r in rows)
        result["conditions"][key] = {
            k: counts[k] for k in ("timely", "late", "too_early", "missed_end", "not_opened")
        }
        if sum(result["conditions"][key].values()) != len(rows):
            raise ValueError("Unexpected timing status")
        complete = [row[key]["min_after_speech_ms"] for row in rows if row[key]["status"] == "complete"]
        result["sample_delay_ms"][key] = {
            "n": len(complete),
            "median": round(median(complete), 2) if complete else None,
            "under_300": sum(delay < 300 for delay in complete),
        }
        if key == "glint":
            continue
        changed = Counter()
        for r in rows:
            a = outcome(r["glint"]) == "timely"
            b = outcome(r[key]) == "timely"
            changed[("both" if b else "glint_only") if a else ("other_only" if b else "neither")] += 1
        result["relative_to_glint"][key] = {
            k: changed[k] for k in ("glint_only", "other_only", "both", "neither")
        }
    return result
