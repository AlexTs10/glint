"""Send synthetic speech in real time. Simulate all actions in memory and retain a short public trace."""

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path

from aiohttp import ClientSession
from numpy import percentile

from evals.duplex.drive import wait_ready
from evals.hearing.observe import FirstTurn
from neo_drive.protocol import HEADER, RATE, VERSION
from neo_drive.session import AFTER

from .fixtures import BOXES, MEDIA, SIZE, target

PACKET = RATE * 2 // 25
NO_CHANGE = {"wait", "screenshot", "mouse_move"}


def click_index(action):
    if action.get("action") != "left_click" or not action.get("coordinate"):
        return None
    x, y = [p * (side - 1) / 1000 for p, side in zip(action["coordinate"], SIZE, strict=True)]
    return next((i for i, (l, t, r, b) in enumerate(BOXES) if l <= x <= r and t <= y <= b), None)


def summary(rows):
    timings = [r["first_input_ms"] for r in rows if r.get("first_input_ms") is not None]
    correct = [
        r["first_input_ms"]
        for r in rows
        if r.get("first_requested_click") and r["name"] not in ("warning", "confirmation")
    ]
    reaction = [dt for r in rows for dt in r.get("reaction_ms", [])]

    def describe(arr):
        if not arr:
            return None
        return {
            "n": len(arr),
            "p50_ms": round(float(percentile(arr, 50)), 1),
            "p95_ms": round(float(percentile(arr, 95)), 1),
        }

    return {
        "attempts": len(rows),
        "errors": sum("error" in r for r in rows),
        "first_input_after_speech": describe(timings),
        "first_requested_click_after_speech": describe(correct),
        "visual_change_to_correct_click": describe(reaction),
        "complete_6_click_sequences": sum(r.get("six_correct", False) for r in rows),
        "primary_clicks": dict(Counter(r["name"] for r in rows if r.get("primary_clicked"))),
        "first_input_cases": sum(r.get("first_input_ms") is not None for r in rows),
    }


async def episode(client, url, case):
    uid, name = case["id"], case["name"]
    frames = [(MEDIA / f"{uid}-{n}.jpg").read_bytes() for n in range(7 if name == "reaction" else 2)]
    prompt = (MEDIA / f"{uid}.pcm").read_bytes()
    sample = bytes(2 * RATE // 2) + prompt
    speech_end = len(sample) / 2 / RATE
    await wait_ready(client, url)
    async with client.ws_connect(url, heartbeat=15, compress=0) as ws:
        hello = await ws.receive_json(timeout=10)
        if hello.get("protocol") != VERSION or hello.get("type") != "ready":
            raise ValueError("Missing Drive handshake")
        t0 = time.monotonic()
        observed = step = frame = 0
        accepted_at = []
        reaction = []
        events = []
        signals = Counter()
        first_turn = FirstTurn()
        first_input = deadline_frame = None
        first_match = False
        incorrect = 0

        def elapsed():
            return round((time.monotonic() - t0) * 1000, 2)

        async def send_frame():
            nonlocal frame
            frame += 1
            await ws.send_bytes(HEADER.pack(b"F", frame) + AFTER.pack(observed) + frames[step])
            return elapsed()

        async def transmit():
            i = 0
            while True:
                due = t0 + (i + 1) / 25
                await asyncio.sleep(max(0, due - time.monotonic()))
                data = sample[i * PACKET : (i + 1) * PACKET].ljust(PACKET, b"\0")
                i += 1
                await ws.send_bytes(HEADER.pack(b"A", i) + data)

        await send_frame()
        sender = asyncio.create_task(transmit())
        stop = "no_completion"
        try:
            async with asyncio.timeout(speech_end + (18 if name == "reaction" else 10)):
                while True:
                    event = await ws.receive_json()
                    now = elapsed()
                    kind = event["type"]
                    if kind == "signal":
                        first_turn.observe(event, now)
                        signals[event["label"]] += 1
                        continue
                    item = {"type": kind, "ms": now}
                    events.append(item)
                    if kind == "action":
                        a = event["action"]
                        typ = a["action"]
                        item.update(action=typ, coordinate=a.get("coordinate"))
                        status = "observed"
                        if typ == "wait":
                            await asyncio.sleep(a["time"])
                        if typ not in NO_CHANGE:
                            match = step < len(frames) - 1 and click_index(a) == target(
                                case["repeat"], step
                            )
                            if first_input is None:
                                first_input = round(now - speech_end * 1000, 1)
                                first_match = match
                            item["primary"] = match
                            if match:
                                if deadline_frame is not None:
                                    reaction.append(round(now - deadline_frame, 2))
                                accepted_at.append(now)
                                step += 1
                            else:
                                incorrect += 1
                            status = "posted" if typ == "left_click" else "failed"
                        observed = event["id"]
                        await ws.send_json(
                            {
                                "type": "result",
                                "status": status,
                                **{k: event[k] for k in ("id", "frame", "epoch")},
                            }
                        )
                        applied = await send_frame()
                        if item.get("primary"):
                            deadline_frame = applied
                        if len(events) > 90 or len(accepted_at) + incorrect >= 12:
                            stop = "step_limit"
                            break
                    if kind in {"done", "reply", "rejected"}:
                        item["text"] = event.get("text", "")[:500]
                        if not event.get("resume"):
                            stop = kind
                            break
                        await send_frame()
        except TimeoutError:
            pass
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
    six = len(accepted_at) == 6 and incorrect == 0
    return {
        **case,
        "speech_end_ms": round(speech_end * 1000, 1),
        "first_input_ms": first_input,
        "first_requested_click": first_match,
        "primary_clicked": bool(step),
        "clicks_expected_location": step,
        "other_inputs": incorrect,
        "six_correct": six,
        "reaction_ms": reaction,
        "stop": stop,
        "sustained_hz": round(5000 / (accepted_at[-1] - accepted_at[0]), 3) if six else None,
        "signal_histogram": dict(signals),
        "first_turn": first_turn.report(speech_end * 1000),
        "events": events,
    }


async def run(url, path):
    cases = json.loads((MEDIA / "cases.json").read_text())
    rows = []
    report = {
        "scope": "Synthetic inert buttons, including warning and failure controls. Review replies separately.",
        "planned": len(cases),
        "rows": rows,
    }
    async with ClientSession() as client:
        for case in cases:
            try:
                result = await episode(client, url, case)
            except Exception as exc:  # noqa: BLE001 - mark a broken trial separately from a model miss.
                result = {**case, "error": type(exc).__name__}
            rows.append(result)
            report["summary"] = summary(rows)
            print(
                "Probe",
                case["id"],
                result.get("stop", result.get("error")),
                result.get("clicks_expected_location"),
                result.get("first_input_ms"),
                flush=True,
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
            temp.replace(path)
    return int(any("error" in r for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.url, args.out)))
