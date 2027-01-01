"""One real-time Drive socket per Arena task. Socket failures invalidate the attempt."""

import asyncio
import base64
import json
import time
from collections import Counter
from urllib.parse import urlsplit

import numpy as np
from aiohttp import ClientTimeout, WSMsgType

from neo_drive.protocol import HEADER, LABELS, RATE, VERSION, Invalid
from neo_drive.session import AFTER

from .inputs import Inputs
from .media import PACKET, jpeg


def health_url(url):
    endpoint = urlsplit(url)
    if (
        endpoint.scheme not in {"ws", "http"}
        or endpoint.hostname not in {"127.0.0.1", "::1"}
        or endpoint.username is not None
        or endpoint.path != "/v1/drive"
        or endpoint.query
        or endpoint.fragment
    ):
        raise ValueError("Expected the loopback /v1/drive endpoint on an isolated worker")
    return f"http://{endpoint.netloc}/health"


async def wait_ready(client, url):
    async with asyncio.timeout(30):
        while True:
            async with client.get(
                health_url(url), allow_redirects=False, timeout=ClientTimeout(total=5)
            ) as response:
                response.raise_for_status()
                info = await response.json()
            if info.get("protocol") != VERSION:
                raise ValueError("Wrong Drive health protocol")
            if info.get("busy") is False:
                return
            await asyncio.sleep(0.25)


def percentiles(values):
    if not values:
        return None
    return {f"p{p}": round(float(np.percentile(values, p)), 1) for p in (50, 95, 100)}


class Drive:
    def __init__(self, page, sound, monitor=None):
        self.monitor = monitor
        self.inputs = Inputs(page)
        self.sound = sound
        self.frame = self.audio = self.observed = self.serial = self.epoch = 0
        self.last = self.working = None
        self.capture_ms, self.audio_lag_ms, self.trace = [], [], []
        self.signals = Counter()
        self.refresh = asyncio.Event()
        self.send = asyncio.Lock()
        self.start = self.stop = None

    def ms(self):
        return round((time.monotonic() - self.start) * 1000, 1)

    def metrics(self):
        duration = self.stop - self.start if self.stop and self.start else 0
        posts = [row for row in self.trace if row.get("status") == "posted"]
        prompt_ms = len(self.sound.prompt) * 500 / RATE
        return {
            "duration_s": round(duration, 3),
            "frames": self.frame,
            "fps": round(self.frame / duration, 2) if duration else None,
            "packets": self.audio,
            "capture_ms": percentiles(self.capture_ms),
            "audio_send_lag_ms": percentiles(self.audio_lag_ms),
            "signals": dict(self.signals),
            "events": dict(Counter(row["type"] for row in self.trace)),
            "actions": dict(Counter(row["action"] for row in self.trace if "action" in row)),
            "acknowledgements": dict(Counter(r["status"] for r in self.trace if "status" in r)),
            "first_post_after_prompt_ms": round(posts[0]["ack_ms"] - prompt_ms, 1) if posts else None,
            "posted_inputs_per_s": round(len(posts) / duration, 3) if duration else None,
        }

    async def screen(self, ws):
        after = self.observed
        began = time.monotonic()
        cursor = self.inputs.cursor
        async with asyncio.timeout(10):
            frame = await self.monitor.send(
                "Page.captureScreenshot", {"format": "jpeg", "quality": 95, "optimizeForSpeed": True}
            )
        data = await asyncio.to_thread(jpeg, base64.b64decode(frame["data"]), cursor)
        self.capture_ms.append((time.monotonic() - began) * 1000)
        async with self.send:
            if after != self.observed:
                return  # An action was posted while we captured this image.
            self.frame += 1
            kind, payload = (b"R", b"") if self.last == data else (b"F", data)
            await ws.send_bytes(HEADER.pack(kind, self.frame) + AFTER.pack(after) + payload)
            self.last = data

    async def pictures(self, ws):
        while True:
            try:
                await asyncio.wait_for(self.refresh.wait(), timeout=0.25)
            except TimeoutError:
                pass
            self.refresh.clear()
            await self.screen(ws)

    async def samples(self, ws):
        while True:
            target = self.start + (self.audio + 1) * PACKET / RATE
            await asyncio.sleep(max(0, target - time.monotonic()))
            async with self.send:
                lag = (time.monotonic() - target) * 1000
                if lag > 1000:
                    raise RuntimeError("Audio sender fell behind")
                self.audio_lag_ms.append(lag)
                data = self.sound.packet(self.audio)
                self.audio += 1
                await ws.send_bytes(HEADER.pack(b"A", self.audio) + data)

    async def dispatch(self, ws, event, row):
        try:
            status = await self.inputs.execute(event["action"])
        except Invalid:
            await self.inputs.release()
            status = "failed"
        async with self.send:
            if event["epoch"] != self.epoch:
                return
            await ws.send_json(
                {
                    "type": "result",
                    "id": event["id"],
                    "epoch": self.epoch,
                    "frame": self.working,
                    "status": status,
                }
            )
            self.observed = event["id"]
            self.last = self.working = None
            self.refresh.set()
            row.update(status=status, ack_ms=self.ms())

    async def receive(self, ws):
        pending = None
        reading = asyncio.create_task(ws.receive())
        try:
            while True:
                if pending:
                    completed, _ = await asyncio.wait(
                        {pending, reading}, return_when=asyncio.FIRST_COMPLETED
                    )
                    if pending in completed:
                        pending.result()
                        pending = None
                message = await reading
                if message.type != WSMsgType.TEXT:
                    raise ConnectionError(f"Drive closed before results (code {ws.close_code})")
                event = json.loads(message.data)
                reading = asyncio.create_task(ws.receive())
                kind = event["type"]
                if event["epoch"] != self.epoch + (kind == "cancel"):
                    raise Invalid("Incorrect Drive epoch")
                if kind == "signal":
                    if event["label"] not in LABELS:
                        raise Invalid("Unknown duplex signal")
                    self.signals[event["label"]] += 1
                    continue
                row = {"type": kind, "ms": self.ms(), "epoch": event["epoch"]}
                self.trace.append(row)
                if kind == "cancel":
                    self.epoch += 1
                    self.working = None
                    if pending:
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
                        pending = None
                    await self.inputs.release()
                elif kind == "working":
                    if not 0 < event["frame"] <= self.frame or self.working is not None or pending:
                        raise Invalid("Unexpected working frame")
                    row["frame"] = self.working = event["frame"]
                elif kind == "action":
                    if (
                        pending
                        or self.working is None
                        or event["frame"] != self.working
                        or event["id"] != self.serial + 1
                    ):
                        raise Invalid("Unexpected Drive action")
                    self.serial += 1
                    row.update(action=event["action"]["action"], id=self.serial, frame=self.working)
                    pending = asyncio.create_task(self.dispatch(ws, event, row))
                elif kind in {"done", "reply", "rejected"} and self.working and not pending:
                    self.working = None
                else:
                    raise Invalid("Unexpected Drive response")
        finally:
            jobs = [job for job in (pending, reading) if job]
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            await self.inputs.release()

    async def run(self, ws, watch):
        hello = await ws.receive_json(timeout=10)
        if hello.get("type") != "ready" or hello.get("protocol") != VERSION or hello.get("epoch") != 0:
            raise Invalid("Unsupported Drive handshake")
        if self.monitor is None:
            self.monitor = await self.inputs.page.context.new_cdp_session(self.inputs.page)
        await self.screen(ws)
        self.start = time.monotonic()
        observer = asyncio.create_task(watch())
        jobs = [observer] + [
            asyncio.create_task(fn(ws)) for fn in (self.pictures, self.samples, self.receive)
        ]
        try:
            finished, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for job in finished:
                job.result()
            if observer not in finished:
                raise RuntimeError("Drive stopped before the task ended")
        finally:
            self.stop = time.monotonic()
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
