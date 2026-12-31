"""GPU study on generated media. Runs on the initialized TP main thread, before binding."""

import json
import os
import time
import traceback
from pathlib import Path
from unittest.mock import patch

import numpy as np

from . import fixtures, training
from .native import Engine, Hearing
from .protocol import Frame, Invalid
from .session import Request

OUTPUT = Path("/tmp/neo-results")


def timing(values):
    if not values:
        return None
    return {f"p{p}": round(float(np.percentile(values, p)), 1) for p in (50, 95)}


def write(name, data):
    (OUTPUT / (name + ".json")).write_text(json.dumps(data, indent=2))
    print("Drive study", name, json.dumps(data)[:700], flush=True)


def endpoints(rows, predictions, busy):
    """Count complete turns and false submissions, including model EOTs during pauses."""
    accepted = wrong = detected = n = offset = interrupt_errors = 0
    for row in rows:
        labels = row["busy_labels" if busy else "labels"]
        pred = predictions[offset : offset + len(labels)]
        offset += len(labels)
        speech = False
        events = []
        for i, label in enumerate(pred):
            if label in (0, 3):
                speech = True
            if label == 1 and speech:
                events.append(i)
                speech = False
        if 1 in labels:
            n += 1
            target = labels.index(1)
            if len(events) == 1 and target - 1 <= events[0] <= target + 2:
                accepted += 1
            else:
                wrong += len(events)
            if busy:
                first = labels.index(3)
                found = [i for i, x in enumerate(pred) if x == 3]
                if found and first <= found[0] <= first + 2:
                    detected += 1
                elif found:
                    interrupt_errors += 1
        else:
            wrong += len(events)
            if busy and 3 in pred:
                interrupt_errors += 1
    return {
        "correct": accepted,
        "speech": n,
        "extra_or_mistimed": wrong,
        "interrupts": detected,
        "false_interrupts": interrupt_errors,
    }


def train_audio(h, directory, rows):
    head = h.bridges.duplex_head.duplex_4way_head
    base = (head.weight.detach().float().cpu().numpy(), head.bias.detach().float().cpu().numpy())
    report = {}
    candidate = None
    for split in ("train", "test"):
        data, initial, times = [], [], []
        part = [r for r in rows if r["split"] == split]
        idle, busy = [], []
        for speaker in dict.fromkeys(r["speaker"] for r in part):
            selected = [r for r in part if r["speaker"] == speaker]
            samples = [fixtures.read_wave(directory / row["wav"]) for row in selected]
            # Replay one uninterrupted stream, including quiet gaps and the window rollover.
            continuous = np.concatenate(
                [s[: -fixtures.LOOKAHEAD] for s in samples] + [samples[-1][-fixtures.LOOKAHEAD :]]
            )
            hearing = Hearing(h)
            for block in fixtures.audio_blocks(continuous):
                t = time.perf_counter()
                context, prob = hearing.advance(block, training=True)
                times.append(1000 * (time.perf_counter() - t))
                data.append(context)
                initial.append(int(np.argmax(prob)))
            for row in selected:
                idle.extend(row["labels"])
                busy.extend(row["busy_labels"])
            print("Extracted", speaker, len(data), "native chunks", flush=True)
        x = np.asarray(data, dtype=np.float32)
        assert len(x) == len(idle)
        if split == "train":
            candidate = training.fit_duplex(x, idle, busy, base)
            training.save(OUTPUT / "duplex.npz", candidate)
        plain = np.argmax(training.logits(x, candidate), 1).tolist()
        active = np.argmax(training.logits(x, candidate, True), 1).tolist()
        report[split] = {
            "hearing_ms": timing(times),
            "baseline": training.score(idle + busy, initial + initial),
            "candidate": training.score(idle + busy, plain + active),
            "baseline_turns": endpoints(part, initial, False),
            "turns": endpoints(part, plain, False),
            "baseline_busy": endpoints(part, initial, True),
            "busy": endpoints(part, active, True),
        }
        write("audio", report)
    return candidate


def voice_for(h, directory, row):
    # For the decoder-only comparison both versions use the identical labeled interval.
    # The websocket smoke test separately exercises model-driven endpointing.
    samples = fixtures.read_wave(directory / row["wav"])
    start = max(0, row["labels"].index(0) - 2)
    end = row["labels"].index(1)
    hearing = Hearing(h)
    features = []
    for i, block in enumerate(fixtures.audio_blocks(samples)):
        signal = hearing.advance(block)
        if start <= i <= end:
            features.append(signal.features)
        if i >= end:
            break
    return Request(tuple(features))


def teach(h, frame, job, keys, states, labels):
    """Teacher force only in this offline study, never on a client connection."""
    from tp_qwen4_mtp_engine import SLOT_LIVE

    body = fixtures.tool_body(keys)
    before, after = body.split(json.dumps(keys))
    prefix = h._encode_asst_body(before)
    targets = h._tok_dt(json.dumps(keys))
    suffix = h._encode_asst_body(after)

    def collect(**kwargs):
        h._rpc_prefill(SLOT_LIVE, prefix)
        for token in targets:
            states.append(h.engine.last_hidden_arena[SLOT_LIVE][0, -1].detach().clone())
            labels.append(token)
            h._rpc_prefill(SLOT_LIVE, [token])
        return prefix + targets + suffix, True, {}, 0.1, False

    h.active_session = None
    # The teacher prefix exists only in this disposable session. It is never committed.
    with (
        patch.object(h, "_decode_action_with_open_tool_call_continuation", collect),
        patch.object(h, "flush_pending_session_commit", lambda *args: None),
    ):
        try:
            Engine(h, None)._decode(frame, job, False)
        except Invalid:
            # The public validator isn't involved in teacher-forced state collection.
            pass
    h.active_session = None


def matches(row, output):
    if row["keys"]:
        return output.get("action") == "key" and output.get("keys") == row["keys"]
    if row["name"] == "question":
        return output["action"] == "reply" and "blue" in output.get("reply", "").lower()
    if row["name"] in ("correct", "click"):
        x, y = output.get("coordinate", (-1, -1))
        return output["action"] == "left_click" and 391 <= x <= 609 and 425 <= y <= 575
    return False


def measure(h, frame, jobs, overlap):
    runs = []
    for row, job in jobs:
        h.active_session = None
        engine = Engine(h, None)
        engine._ensure(frame.image())
        if overlap:
            engine._prepare(frame)
        t = time.perf_counter()
        try:
            decision = engine._decode(frame, job, False)
            result = decision.action or {"action": decision.kind, "reply": decision.text[:80]}
        except Invalid as exc:
            result = {"action": "rejected", "reason": str(exc)}
        elapsed = (time.perf_counter() - t) * 1000
        runs.append(
            {
                "fixture": row["wav"],
                "is_key": bool(row["keys"]),
                "ms": round(elapsed, 1),
                "correct": bool(matches(row, result)),
                "result": result,
            }
        )
    h.active_session = None
    keys = [r for r in runs if r["is_key"]]
    other = [r for r in runs if not r["is_key"]]
    return {
        "keys": sum(r["correct"] for r in keys),
        "n_keys": len(keys),
        "controls": sum(r["correct"] for r in other),
        "n_controls": len(other),
        "rejected": sum(r["result"]["action"] == "rejected" for r in runs),
        "decision_ms": timing([r["ms"] for r in runs]),
        "correct_ms": timing([r["ms"] for r in runs if r["correct"]]),
        "cases": runs,
    }


def prepare(h, directory):
    OUTPUT.mkdir(exist_ok=True)
    rows = fixtures.load(directory)
    frame = Frame(1, (directory / "screen.jpg").read_bytes())
    quant = h.engine.moe_quant
    print("Starting isolated study", quant, flush=True)
    audio = None
    if quant == "hybrid":
        try:
            audio = train_audio(h, directory, rows)
        except Exception:  # noqa: BLE001 - record failure and preserve the independent baseline
            traceback.print_exc()
    selected = [
        r
        for r in rows
        if r["split"] == "test" and (r["keys"] or r["name"] in ("click", "question", "correct"))
    ]
    jobs = [(r, voice_for(h, directory, r)) for r in selected]
    try:
        # A warm-up outside the timed cohort removes first-use prompt setup.
        measure(h, frame, jobs[:1], False)
        base = measure(h, frame, jobs, False)
        write(quant + "-baseline", base)
        fast = measure(h, frame, jobs, True)
        write(quant + "-overlap", fast)
        if audio is not None:
            states, labels = [], []
            for row in rows:
                if row["keys"] and row["split"] == "train":
                    teach(h, frame, voice_for(h, directory, row), row["keys"], states, labels)
            params = training.fit_keys(states, labels, h.engine.lm_head_local)
            training.save(OUTPUT / "joint.npz", {**audio, **params})
            index, original = training.apply_keys(h, params)
            try:
                result = measure(h, frame, jobs, True)
                write("hybrid-keys", result)
            finally:
                import torch

                with torch.no_grad():
                    h.engine.lm_head_local.index_copy_(0, index, original)
            # Test the candidate only in this sandbox. The deployment remains an explicit choice.
            if (
                result["keys"] > fast["keys"]
                and result["controls"] >= fast["controls"]
                and result["rejected"] <= fast["rejected"]
            ):
                training.apply_keys(h, params)
    except Exception:  # noqa: BLE001 - record failure and preserve the independent baseline
        traceback.print_exc()
    finally:
        h.active_session = None
    if audio is not None:
        training.install(h, OUTPUT / "duplex.npz")
    write(
        quant + "-ready",
        {
            "quant": quant,
            "elapsed_s": round(
                time.monotonic() - float(os.environ.get("NEO_STUDY_START", time.monotonic())), 1
            ),
        },
    )
