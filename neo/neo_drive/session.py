"""A single continuous stream with independent hearing and decoder workers."""

import asyncio
import json
import logging
import struct
from collections import deque
from dataclasses import dataclass, replace

from aiohttp import WSMsgType

from .protocol import LOOKAHEAD, STRIDE, VERSION, Frame, Invalid, unpack

# Each frame identifies the exact action whose result was captured, or zero initially.
AFTER = struct.Struct("!Q")
MAX_TURN_BLOCKS = 256
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Request:
    voice: tuple | None
    outcome: str = ""


class Session:
    def __init__(self, socket, engine):
        self.socket = socket
        self.engine = engine
        self.counters = {}
        self.samples = bytearray()
        self.blocks = asyncio.Queue(maxsize=8)
        self.work = asyncio.Event()
        self.frame = self.last_jpeg = None
        self.epoch = self.serial = self.observed = 0
        self.request = self.pending = self.cancelled_action = None
        self.decoding = self.rollback = False
        self.voice = []
        self.pre = deque(maxlen=2)
        self.interrupted = False

    async def send(self, kind, **fields):
        await self.socket.send_json({"type": kind, "epoch": self.epoch, **fields})

    async def receive(self):
        async for message in self.socket:
            if message.type == WSMsgType.BINARY:
                kind, seq, data = unpack(message.data, self.counters)
                if kind == b"A":
                    self.samples.extend(data)
                    n = 2 * (STRIDE + LOOKAHEAD)
                    while len(self.samples) >= n:
                        # Keep the lookahead as the start of the next stride.
                        self.blocks.put_nowait(bytes(self.samples[:n]))
                        del self.samples[: 2 * STRIDE]
                else:
                    # F is followed by the sequence, an observation ID and a JPEG.
                    (after,) = AFTER.unpack_from(data)
                    if after != self.observed:
                        raise Invalid("Frame does not match acknowledged action")
                    if kind == b"F":
                        self.last_jpeg = data[AFTER.size :]
                    if self.last_jpeg is None:
                        raise Invalid("Missing full frame")
                    self.frame = Frame(seq, self.last_jpeg)
                    self.work.set()
            elif message.type == WSMsgType.TEXT:
                if len(message.data) > 1024:
                    raise Invalid("Oversized acknowledgement")
                self.ack(json.loads(message.data))
            else:
                break

    def ack(self, message):
        if (
            not isinstance(message, dict)
            or message.get("type") != "result"
            or any(type(message.get(k)) is not int for k in ("id", "epoch", "frame"))
        ):
            raise Invalid("Expected action acknowledgement")
        if message.get("status") not in ("posted", "observed", "failed"):
            raise Invalid("Unknown action status")
        if message["epoch"] < self.epoch:
            # Delivery may cross a cancellation. A posted action remains in the history,
            # but a late acknowledgement can never schedule an autonomous continuation.
            if self.cancelled_action == (message["epoch"], message["id"], message["frame"]):
                self.cancelled_action = None
                if message["id"] == self.serial and message["id"] > self.observed:
                    self.observed = message["id"]
                    self.frame = self.last_jpeg = None
                    if message["status"] != "failed":
                        self.rollback = False
            return
        if self.pending != (message["id"], message["frame"]) or message["epoch"] != self.epoch:
            raise Invalid("Stale or duplicate action acknowledgement")
        self.pending = self.frame = self.last_jpeg = None
        self.observed = message["id"]
        self.request = Request(None, message["status"])
        # The decoder will wait for a frame captured after this acknowledgement.

    async def cancel(self):
        if self.pending:
            self.cancelled_action = (self.epoch, *self.pending)
        if self.pending or self.decoding:
            self.rollback = True
        self.pending = self.request = None
        self.epoch += 1
        await self.send("cancel")

    async def hearing(self):
        index = 0
        discarding = False
        while True:
            # Drain only bytes that have already arrived. Never wait to fill a batch.
            blocks = [await self.blocks.get()]
            while not self.blocks.empty() and len(blocks) < 4:
                blocks.append(self.blocks.get_nowait())
            signals = await asyncio.to_thread(self.engine.hear, blocks)
            if len(signals) != len(blocks):
                raise Invalid("Lost a model decision")
            for signal in signals:
                if signal.busy_probabilities and (self.decoding or self.request or self.pending):
                    signal = replace(signal, probabilities=signal.busy_probabilities)
                label = signal.label
                index += 1
                if label == "interrupt" and not self.interrupted and not discarding:
                    self.interrupted = True
                    await self.cancel()
                await self.send(
                    "signal",
                    index=index,
                    label=label,
                    probabilities=signal.probabilities,
                    end=signal.end_probability,
                    speaker=signal.speaker_probability,
                )
                if discarding:
                    # Do not let the tail of an overlong command execute on its own.
                    discarding = label not in ("background", "end")
                    continue
                if not self.voice:
                    if label in ("background", "end"):
                        # An isolated EOT is not an utterance, even if repeated indefinitely.
                        self.pre.append(signal.features)
                        continue
                    self.voice.extend(self.pre)
                    self.pre.clear()
                self.voice.append(signal.features)
                self.work.set()
                if len(self.voice) > MAX_TURN_BLOCKS:
                    # A missed end-of-turn is a model outcome, not a corrupt media stream.
                    logger.warning("Dropped unfinished turn at audio context limit (block %d)", index)
                    self.voice.clear()
                    self.pre.clear()
                    self.interrupted = False
                    discarding = label not in ("background", "end")
                    await self.cancel()
                    continue
                if label != "end":
                    continue
                if self.pending or self.request or (self.decoding and not self.interrupted):
                    await self.cancel()
                self.request = Request(tuple(self.voice))
                self.voice.clear()
                self.interrupted = False
                self.work.set()

    async def decoder(self):
        while True:
            await self.work.wait()
            self.work.clear()
            if not self.frame or self.pending:
                continue
            if not self.request:
                if self.voice and not self.rollback:
                    await asyncio.to_thread(self.engine.prepare, self.frame)
                continue
            epoch, frame, job = self.epoch, self.frame, self.request
            self.request = None
            self.decoding = True
            rollback, self.rollback = self.rollback, False
            await self.send("working", frame=frame.number)
            try:
                decision = await asyncio.to_thread(self.engine.decode, frame, job, rollback)
            except Invalid as exc:
                if epoch == self.epoch:
                    self.rollback = True
                    await self.send("rejected", text=str(exc))
                continue
            finally:
                self.decoding = False
            if epoch != self.epoch:
                continue
            if decision.kind == "action":
                self.serial += 1
                self.pending = (self.serial, frame.number)
                await self.send("action", id=self.serial, frame=frame.number, action=decision.action)
            else:
                await self.send(decision.kind, text=decision.text, resume=decision.resume)
                if decision.resume:
                    self.request = Request(None)
                    self.frame = None

    async def run(self):
        await self.send("ready", protocol=VERSION)
        workers = [asyncio.create_task(fn()) for fn in (self.receive, self.hearing, self.decoder)]
        try:
            done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            # Engine.close drains in-flight native calls before another client is accepted.
            await asyncio.to_thread(self.engine.close)
