"""Rank-zero ScreenSpot-Pro component runs. These are offline tests, never a service endpoint."""

import argparse
import base64
import json
import math
import os
import time
import traceback
from pathlib import Path

import numpy as np

from neo_drive.backend import Request
from neo_drive.fixtures import audio_blocks
from neo_drive.native import Engine, Hearing
from neo_drive.protocol import LOOKAHEAD, STRIDE, Frame, Invalid, idle_stream, parse_output

from .prepare import INPUT


def project(decision):
    if decision.kind != "action":
        return {"status": decision.kind}
    action = decision.action
    if (
        action["action"] in {"left_click", "double_click", "right_click", "triple_click"}
        and "coordinate" in action
    ):
        return {"status": action["action"], "point": action["coordinate"]}
    return {"status": action["action"]}


def written(h, frame, instruction):
    encoded = base64.b64encode(frame.jpeg).decode("ascii")
    payload = {
        "temperature": 0.0,
        "max_tokens": 160,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Instruction: Click the target to "
                        + instruction
                        + "\n\nPrevious actions: None",
                    },
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}},
                ],
            }
        ],
    }
    response = h.chat_completions_voice_only(payload)
    raw = response["choices"][0]["message"]["content"]
    size = frame.image().size
    try:
        decision = project(parse_output(raw, size))
    except Invalid as exc:
        decision = {"status": "invalid", "reason": str(exc)}
    return {**decision, "n_tokens": response.get("usage", {}).get("completion_tokens")}


def first_segment(signals):
    # Same idle, first-turn boundary as Session.hearing. No reference endpoint is used.
    start = None
    for i, signal in enumerate(signals):
        if start is None:
            if signal.label in ("hold", "interrupt"):
                start = max(0, i - 2)
        elif signal.label == "end":
            return start, i + 1
    return None


def extract(h, data, *, observer=None):
    if len(data) % 2:
        raise ValueError("Invalid PCM")
    samples = np.frombuffer(data, dtype="<i2")
    first = 2 * STRIDE
    end = math.ceil((first + len(samples)) / STRIDE)
    padded = np.zeros((end + 6) * STRIDE + LOOKAHEAD, dtype="<i2")
    padded[first : first + len(samples)] = samples
    # One packed acoustic forward pass evaluates the model on the fixed recording.
    # Packed and streaming outputs may differ; no latency or live duplex claims here.
    hearing = Hearing(h)
    signals = hearing.batch(list(audio_blocks(padded)))
    if observer:
        observer(h, hearing.state, signals, data)
    return list(idle_stream(signals)), (0, end + 1)


def decode(h, frame, signals, span):
    if span is None:
        return {"status": "no_turn"}
    h.active_session = None
    engine = Engine(h, None)
    a, b = span
    try:
        request = Request(tuple(s.features for s in signals[a:b]))
        return project(engine._decode(frame, request, False))
    except Invalid as exc:
        return {"status": "invalid", "reason": str(exc)}
    finally:
        h.active_session = None


def spoken(h, frame, raw):
    t0 = time.monotonic()
    signals, reference = extract(h, raw)
    heard = time.monotonic()
    predicted = first_segment(signals)
    info = {
        "acoustic_ms": round(1000 * (heard - t0), 2),
        "predicted": predicted,
        "reference": reference,
        "signal_counts": {
            label: sum(s.label == label for s in signals)
            for label in ("hold", "interrupt", "background", "end")
        },
    }
    native = decode(h, frame, signals, predicted)
    elapsed = time.monotonic() - t0
    before = time.monotonic()
    known = native if predicted == reference else decode(h, frame, signals, reference)
    fixed = elapsed if predicted == reference else (heard - t0) + (time.monotonic() - before)
    return {
        "voice": {**info, **native, "elapsed_ms": round(elapsed * 1000, 1)},
        "voice-boundary": {**info, **known, "elapsed_ms": round(fixed * 1000, 1)},
    }


def write(path, payload):
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def run(h, folder, requested, cutoff):
    if requested == ["paired"]:
        from .paired import run as paired

        return paired(h, folder, cutoff)
    endpoints = "endpoints" in requested
    requested = [mode for mode in requested if mode != "endpoints"]
    doc = (
        json.loads((INPUT / "tasks.json").read_bytes())
        if requested
        else {"tasks": [], "media_sha256": None}
    )
    tasks = doc["tasks"]
    status = {"returncode": 0, "total": len(tasks), "counts": {}, "media_sha256": doc["media_sha256"]}
    print("Offline scoring", requested, "tasks", len(tasks), flush=True)
    if "voice" in requested:
        # Keep the live system slots intact; upstream's written adapter can replace them.
        requested = sorted(requested, key=lambda mode: mode != "voice")
    for mode in requested:
        if mode == "text":
            os.environ["OSWORLD_PURE_TEXT"] = "1"
            os.environ["OSWORLD_REASONING_EFFORT"] = "off"
            h.active_session = None
        streams = {}
        try:
            for index, task in enumerate(tasks):
                if time.monotonic() + 12 >= cutoff:
                    status["returncode"] = 124
                    break
                uid = task["id"]
                frame = Frame(1, (INPUT / (uid + ".jpg")).read_bytes())
                began = time.monotonic()
                if mode == "text":
                    decision = written(h, frame, task["instruction"])
                    cohort = {
                        "text": {**decision, "elapsed_ms": round(1000 * (time.monotonic() - began), 1)}
                    }
                else:
                    cohort = spoken(h, frame, (INPUT / (uid + ".pcm")).read_bytes())
                for name, row in cohort.items():
                    if name not in streams:
                        streams[name] = (folder / (name + ".jsonl")).open("w")
                    stream = streams[name]
                    payload = {"id": uid, "variant": "neo-" + name, **row}
                    stream.write(json.dumps(payload, allow_nan=False) + "\n")
                    stream.flush()
                    status["counts"][name] = index + 1
                if index < 3 or (index + 1) % 50 == 0:
                    write(folder / "progress.json", status)
                    print(
                        "ScreenSpot",
                        mode,
                        index + 1,
                        {k: v["status"] for k, v in cohort.items()},
                        "remaining",
                        int(cutoff - time.monotonic()),
                        flush=True,
                    )
        except Exception as exc:  # noqa: BLE001 - preserve partial measurements and try the other modality.
            traceback.print_exc()
            status[mode + "_error"] = type(exc).__name__
            status["returncode"] = 1
        finally:
            for f in streams.values():
                f.close()
        if time.monotonic() + 12 >= cutoff:
            break
    if requested == ["voice", "text"] and time.monotonic() + 165 < cutoff:
        try:
            from evals.hearing import run as profile

            profile(h, folder, min(cutoff - 8, time.monotonic() + 150))
        except Exception as exc:  # noqa: BLE001 - optional after the scored model run.
            traceback.print_exc()
            status["profile_error"] = type(exc).__name__
    if endpoints:
        from evals.hearing.endpoint import run as replay

        if time.monotonic() + 10 < cutoff:
            try:
                status["endpoints"] = replay(h, folder, min(cutoff - 5, time.monotonic() + 450))["status"]
            except Exception as exc:  # noqa: BLE001 - keep the completed grounding measurements.
                traceback.print_exc()
                status["endpoints"] = type(exc).__name__
        else:
            status["endpoints"] = "skipped"
        if status["endpoints"] != "complete" and not status["returncode"]:
            status["returncode"] = 1
    return status


def start(h, host):
    if host != "127.0.0.1" or os.getenv("NEO_STUDY_DIR"):
        raise ValueError("Offline rank-zero evaluation requires isolated loopback")
    folder = Path(os.environ["EVAL_OUT"])
    try:
        request = os.environ["NEO_EVALUATE_OFFLINE"].split(",")
        result = run(h, folder, request, float(os.environ["EVAL_CUTOFF"]))
    except Exception as exc:  # noqa: BLE001 - report the failure to the isolated supervisor.
        traceback.print_exc()
        result = {"returncode": 1, "error": type(exc).__name__}
    write(folder / "offline-status.json", result)
    # Let the parent tear down both ranks. Do not start a web listener.
    while True:
        time.sleep(1)


def instrument(src):
    old = "    metadata = {k: info[k]"
    checkpoint = '        install(harness, Path(os.environ["NEO_DRIVE_CHECKPOINT"]), heads=heads)'
    if src.count(old) != 1 or src.count(checkpoint) != 1:
        raise ValueError("Unexpected Neo Drive integration")
    src = src.replace(
        checkpoint,
        '        if os.environ.get("NEO_EVALUATE_OFFLINE") == "paired":\n'
        "            from evals.hearing.readouts import snapshot\n"
        "            snapshot(harness)\n" + checkpoint,
    )
    src = src.replace(
        old, "    from evals.screenspot.native import start\n    start(harness, host)\n" + old
    )
    return src


def install(path):
    if path != Path("/opt/neo/neo_drive/web.py"):
        raise ValueError("Only patch the disposable evaluation image")
    src = instrument(path.read_text())
    compile(src, str(path), "exec")
    path.write_text(src)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", required=True, action="store_true")
    parser.parse_args()
    install(Path("/opt/neo/neo_drive/web.py"))
