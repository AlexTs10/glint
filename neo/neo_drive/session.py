"""A single continuous stream with independent hearing and decoder workers."""

import asyncio
import json
import logging
import struct
from collections import deque

from aiohttp import WSMsgType

from .backend import Backend
from .controller import Controller
from .protocol import LOOKAHEAD, STRIDE, VERSION, Frame, Invalid, unpack

# Each frame identifies the exact action whose result was captured, or zero initially.
AFTER = struct.Struct("!Q")
MAX_TURN_BLOCKS = 256
logger = logging.getLogger(__name__)


class Session:
    def __init__(self, socket, engine: Backend):
        self.socket = socket
        self.engine = engine
        self.counters = {}
        self.samples = bytearray()
        self.blocks = asyncio.Queue(maxsize=8)
        self.work = asyncio.Event()
        self.frame = self.last_jpeg = None
        self.control = Controller()
        self.received = self.heard = 0
        self.classified = asyncio.Event()
        self.voice = []
        self.pre = deque(maxlen=2)
        self.interrupted = False

    async def send(self, kind, **fields):
        await self.socket.send_json({"type": kind, "epoch": self.control.epoch, **fields})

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
                        self.received += 1
                        del self.samples[: 2 * STRIDE]
                else:
                    # F is followed by the sequence, an observation ID and a JPEG.
                    (after,) = AFTER.unpack_from(data)
                    if after != self.control.observed:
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
                epoch = self.control.epoch
                if self.control.ack(json.loads(message.data)):
                    self.frame = self.last_jpeg = None
                if epoch != self.control.epoch:
                    self.classified.set()
                    await self.send("cancel")
            else:
                break

    async def cancel(self):
        if self.control.pending:
            # There may already be input on the desktop, even without an acknowledgement.
            self.frame = None
        self.control.interrupt()
        self.classified.set()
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
                signal = signal.select(opened=bool(self.voice), busy=self.control.busy)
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
                self.heard = index
                self.classified.set()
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
                if self.control.busy:
                    await self.cancel()
                self.control.submit(tuple(self.voice))
                self.voice.clear()
                self.interrupted = False
                self.work.set()

    async def decoder(self):
        control = self.control
        while True:
            await self.work.wait()
            self.work.clear()
            if not self.frame or control.pending:
                continue
            if not control.request:
                if self.voice and not control.rollback and not control.outcome:
                    await asyncio.to_thread(self.engine.prepare, self.frame)
                continue
            epoch, frame = control.epoch, self.frame
            job, rollback = control.begin()
            await self.send("working", frame=frame.number)
            try:
                decision = await asyncio.to_thread(self.engine.decode, frame, job, rollback)
                decision.validate()
            except Invalid as exc:
                if epoch == control.epoch:
                    control.reject()
                    await self.send("rejected", text=str(exc))
                continue

            # Freeze the audio frontier once. Hearing runs concurrently, and may
            # invalidate this proposal while draining already received audio.
            target = self.received
            if (
                decision.kind == "action"
                and job.voice is None
                and decision.action["action"] not in ("wait", "screenshot", "key_up", "left_mouse_up")
            ):
                while self.heard < target and epoch == control.epoch:
                    self.classified.clear()
                    await self.classified.wait()
            if epoch != control.epoch:
                continue
            control.finish(decision, frame.number)
            if control.pending:
                await self.send(
                    "action",
                    id=control.pending.serial,
                    frame=frame.number,
                    action=decision.action,
                    heard=self.heard,
                    received=target,
                )
            else:
                resume = control.request is not None
                if resume:
                    self.frame = None
                await self.send(decision.kind, text=decision.text, resume=resume)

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
