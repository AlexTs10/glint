"""A real-time WebSocket client. No platform APIs or event execution."""

import asyncio
import json
import time
from pathlib import Path

from aiohttp import ClientSession, WSMsgType

from .fixtures import load, read_wave
from .protocol import HEADER, RATE, STRIDE, VERSION
from .session import AFTER


async def replay(client, url, directory, row, correction=None):
    """Use only the two pre-rendered JPEGs. Never accept or perform an OS action."""
    before = (directory / "screen.jpg").read_bytes()
    after = (directory / "result.jpg").read_bytes()
    seq = observed = 0
    events, delays, labels = [], [], []
    began = time.monotonic()
    samples = read_wave(directory / row["wav"]).tobytes()
    target = row["labels"].index(1) * STRIDE / RATE
    done = asyncio.Event()
    injected = None
    async with client.ws_connect(url, compress=0, heartbeat=15) as ws:
        hello = await ws.receive_json(timeout=8)
        assert hello["type"] == "ready" and hello["protocol"] == VERSION
        clock = time.monotonic()

        async def send_frame():
            nonlocal seq
            seq += 1
            await ws.send_bytes(
                HEADER.pack(b"F", seq) + AFTER.pack(observed) + (after if observed else before)
            )

        async def send():
            nonlocal injected
            for i in range(1, 251):
                if done.is_set():
                    break
                if i % 6 == 1:
                    await send_frame()
                start = (i - 1) * 1280
                packet = samples[start : start + 1280]
                if correction is not None and any(e["type"] == "action" for e in events):
                    if injected is None:
                        injected = i
                    k = (i - injected) * 1280
                    packet = correction[k : k + 1280]
                await ws.send_bytes(HEADER.pack(b"A", i) + packet.ljust(1280, b"\x00"))
                await asyncio.sleep(max(0, clock + 0.04 * i - time.monotonic()))

        async def receive():
            nonlocal observed
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    break
                event = json.loads(msg.data)
                elapsed = time.monotonic() - clock
                if event["type"] == "signal":
                    labels.append(event["label"])
                    delays.append(round(1000 * (elapsed - event["index"] * 0.24 - 0.09), 1))
                    continue
                events.append(
                    {
                        "type": event["type"],
                        "epoch": event["epoch"],
                        "ms": round(elapsed * 1000, 1),
                        "action": event.get("action"),
                    }
                )
                if event["type"] == "action":
                    if correction is not None:
                        # Keep the action unacknowledged until the model interrupts it.
                        continue
                    if observed or row["name"] != "click":
                        break
                    observed = event["id"]
                    await ws.send_json(
                        {
                            "type": "result",
                            "id": observed,
                            "frame": event["frame"],
                            "status": "posted",
                            "epoch": event["epoch"],
                        }
                    )
                    await send_frame()
                elif event["type"] in ("done", "reply", "rejected") or (
                    event["type"] == "cancel" and correction is not None
                ):
                    break
            done.set()

        outgoing = asyncio.create_task(send())
        incoming = asyncio.create_task(receive())
        try:
            finished, _ = await asyncio.wait(
                (outgoing, incoming), timeout=12, return_when=asyncio.FIRST_COMPLETED
            )
            for task in finished:
                task.result()
        finally:
            outgoing.cancel()
            incoming.cancel()
            await asyncio.gather(outgoing, incoming, return_exceptions=True)
    first = next((e for e in events if e["type"] in ("action", "reply", "done")), None)
    cancel = next((e for e in events if e["type"] == "cancel"), None)
    return {
        "case": row["wav"],
        "elapsed": round(time.monotonic() - began, 2),
        "events": events,
        "labels": labels,
        "max_hearing_lag_ms": max(delays, default=None),
        "first_output_from_labeled_end_ms": round(first["ms"] - target * 1000, 1) if first else None,
        "cancel_from_audio_start_ms": round(cancel["ms"] - (injected - 1) * 40, 1)
        if cancel and injected
        else None,
    }


async def check(directory: Path, url="http://127.0.0.1:18710/v1/drive"):
    rows = {r["name"]: r for r in load(directory) if r["split"] == "test" and r["speaker"] == "Moira"}
    interrupt = read_wave(directory / rows["cancel"]["wav"])[
        rows["cancel"]["labels"].index(0) * STRIDE :
    ].tobytes()
    results = []
    async with ClientSession() as client:
        for name, correction in [
            ("click", None),
            ("spotlight", None),
            ("click", interrupt),
            ("question", None),
        ]:
            # Wait for the previous worker to drain. Never replay an individual command.
            async with asyncio.timeout(12):
                while True:
                    async with client.get(url.removesuffix("/v1/drive") + "/health") as health:
                        if not (await health.json())["busy"]:
                            break
                    await asyncio.sleep(0.1)
            result = await replay(client, url, directory, rows[name], correction)
            results.append(result)
            print("Synthetic WS", name, json.dumps(result)[:800], flush=True)
    return results
