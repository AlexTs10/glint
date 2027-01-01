"""One real-time Neo session per disposable office desktop."""

import asyncio
import json
import time
from collections import Counter
from statistics import median

from aiohttp import WSMsgType

from evals.hearing.observe import FirstTurn
from neo_drive.protocol import HEADER, LIMIT, RATE, VERSION, validate_action
from neo_drive.session import AFTER


async def run(client, url, desktop, pcm, *, steps=100, seconds=180):
    if not pcm or len(pcm) % 2:
        raise ValueError("Expected speech as mono PCM16")
    if min(steps, seconds) <= 0:
        raise ValueError("Use a positive step and time budget")
    timings = []

    async def observe():
        start = time.monotonic()
        jpeg = await asyncio.to_thread(desktop.observe)
        timings.append((time.monotonic() - start) * 1000)
        return jpeg

    first = await observe()
    seq = observed = 0
    full_frames = frame_bytes = 0
    last = None
    signals = Counter()
    first_turn = FirstTurn()
    events = []
    lock = asyncio.Lock()
    async with client.ws_connect(url, compress=0, heartbeat=15) as ws:
        greeting = await ws.receive_json(timeout=30)
        if greeting.get("type") != "ready" or greeting.get("protocol") != VERSION:
            raise ConnectionError("Server did not start a fresh Drive v1 session")
        started = time.monotonic()

        async def frame(jpeg):
            nonlocal seq, last, full_frames, frame_bytes
            seq += 1
            if jpeg == last:
                packet = HEADER.pack(b"R", seq) + AFTER.pack(observed)
            else:
                packet = HEADER.pack(b"F", seq) + AFTER.pack(observed) + jpeg
                full_frames += 1
            if len(packet) > LIMIT:
                raise ValueError("Frame too large")
            await ws.send_bytes(packet)
            frame_bytes += len(packet)
            last = jpeg

        async def microphone():
            samples = RATE // 25
            i = 0
            while True:
                offset = 2 * samples * i
                part = pcm[offset : offset + samples * 2]
                i += 1
                await asyncio.sleep(max(0, started + i / 25 - time.monotonic()))
                await ws.send_bytes(HEADER.pack(b"A", i) + part.ljust(2 * samples, b"\0"))

        async def screen():
            while True:
                await asyncio.sleep(0.24)
                async with lock:
                    await frame(await observe())

        async def receive():
            nonlocal observed, last
            previous_post = None
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    raise ConnectionError("Unexpected Drive transport event")
                event = json.loads(msg.data)
                kind = event["type"]
                if kind == "signal":
                    first_turn.observe(event, (time.monotonic() - started) * 1000)
                    signals[event["label"]] += 1
                    continue
                if kind == "working":
                    continue
                entry = {"type": kind, "ms": round((time.monotonic() - started) * 1000, 1)}
                events.append(entry)
                if kind == "cancel":
                    continue
                if kind == "reply" and event.get("resume"):
                    async with lock:
                        await frame(await observe())
                    continue
                if kind in ("done", "reply", "rejected"):
                    return kind
                if kind != "action" or event["id"] <= observed or not 1 <= event["frame"] <= seq:
                    raise ValueError("Malformed Drive event")
                action = validate_action(event["action"], desktop.size)
                entry["action"] = action["action"]
                async with lock:
                    # A timed-out driver event must finish before the desktop is scored and destroyed.
                    applying = asyncio.create_task(asyncio.to_thread(desktop.apply, action))
                    try:
                        status = await asyncio.shield(applying)
                    except asyncio.CancelledError:
                        await applying
                        raise
                    entry["status"] = status
                    entry["applied_ms"] = round((time.monotonic() - started) * 1000, 1)
                    if status == "posted":
                        if previous_post is not None:
                            entry["same_input"] = action == previous_post
                        previous_post = action
                    observed = event["id"]
                    await ws.send_json(
                        {
                            "type": "result",
                            "id": observed,
                            "frame": event["frame"],
                            "epoch": event["epoch"],
                            "status": status,
                        }
                    )
                    after = await observe()
                    if status == "posted":
                        # Compare adjacent captures locally. Never log text, keys, coordinates or pixels.
                        entry["unchanged_capture"] = after == last
                    last = None  # The server clears the image on every acknowledgement.
                    await frame(after)
                if status == "failed":
                    return "unsupported_action"
                if sum("action" in item for item in events) >= steps:
                    return "step_limit"
            raise ConnectionError("Drive disconnected")

        await frame(first)
        tasks = [asyncio.create_task(fn()) for fn in (microphone, screen, receive)]
        try:
            finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED, timeout=seconds)
            reason = "timeout"
            for task in finished:
                reason = task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        elapsed = time.monotonic() - started

    posted = [e for e in events if e.get("status") == "posted"]
    speech_ms = 500 * len(pcm) / RATE
    return {
        "stop": reason,
        "duration_s": round(elapsed, 3),
        "first_action_after_speech_ms": round(posted[0]["ms"] - speech_ms, 1) if posted else None,
        "first_applied_after_speech_ms": round(posted[0]["applied_ms"] - speech_ms, 1) if posted else None,
        "posted": len(posted),
        "xvfb_capture_and_jpeg_median_ms": round(median(timings), 1),
        "full_frames": full_frames,
        "reference_frames": seq - full_frames,
        "frame_bytes": frame_bytes,
        "steps": sum("action" in e for e in events),
        "signals": dict(signals),
        "first_turn": first_turn.report(speech_ms),
        "events": events,
    }
