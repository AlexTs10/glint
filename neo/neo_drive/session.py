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
from .turns import MAX_TURN_BLOCKS, LocalTurns

# Each frame identifies the exact action whose result was captured, or zero initially.
AFTER = struct.Struct("!Q")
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
        self.local: LocalTurns | None = None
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
                    if self.local:
                        self.local.packet(data)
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
                msg = json.loads(message.data)
                if isinstance(msg, dict) and msg.get("type") in ("local", "begin", "turn"):
                    await self.local_message(msg)
                    continue
                epoch = self.control.epoch
                if self.control.ack(msg):
                    self.frame = self.last_jpeg = None
                if epoch != self.control.epoch:
                    self.classified.set()
                    await self.send("cancel")
            else:
                break

    async def local_message(self, msg):
        if msg["type"] == "local":
            if (
                self.local
                or b"A" in self.counters
                or type(msg.get("version")) is not int
                or msg["version"] not in (1, 2)
            ):
                raise Invalid("Cannot change decision mode")
            self.local = LocalTurns(contextual=msg["version"] == 2)
            return
        if not self.local:
            raise Invalid("Local decisions not negotiated")
        if msg["type"] == "begin":
            self.local.begin(msg)
            await self.cancel()
            self.work.set()
            return
        intent = self.local.finish(msg)
        if intent == "stop":
            self.control.stop()
        elif intent == "context":
            # Do not let a frame captured before the correction stand in for
            # the user's current screen, even if audio features arrive late.
            self.frame = None
        elif intent == "resume":
            if not self.control.task and not self.local.parked:
                self.local.clear()
                return
            # A resume only requests a fresh decision from the desktop model.
            self.frame = None
        self.submit_local()

    def submit_local(self):
        if parked := self.local.take_parked():
            self.control.park(parked)
        if voice := self.local.take():
            self.control.submit(voice, contextual=self.local.checking)
            self.work.set()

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
                if not self.local and label == "interrupt" and not self.interrupted and not discarding:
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
                if self.local:
                    self.local.add(signal.features)
                    self.submit_local()
                    continue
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
                speaking = self.voice or (self.local and self.local.first and not self.local.checking)
                if speaking and not control.rollback and not control.outcome and not control.reset:
                    await asyncio.to_thread(self.engine.prepare, self.frame)
                continue
            epoch, frame = control.epoch, self.frame
            job, rollback = control.begin()
            tag = {"turn": self.local.turn} if self.local else {}
            await self.send("working", frame=frame.number, **tag)
            try:
                decision = await asyncio.to_thread(self.engine.decode, frame, job, rollback)
                decision.validate(contextual=job.mode == "context")
            except Invalid as exc:
                if epoch == control.epoch:
                    control.reject()
                    text = "Unclear instruction. Drive is paused." if job.mode == "context" else str(exc)
                    await self.send("rejected", text=text, **tag)
                continue

            if epoch != control.epoch:
                continue
            if job.mode == "context":
                intent = control.resolve(decision)
                proceed = control.request is not None
                if proceed:
                    self.frame = None
                text = {
                    "stop": "Task stopped",
                    "pause": "Waiting for your next instruction",
                    "aside": "Listening",
                    "resume": "Continuing your task",
                    "request": "Following your latest instruction",
                }[intent]
                await self.send("resolved", intent=intent, resume=proceed, text=text, **tag)
                continue

            # Freeze the audio frontier once. Hearing runs concurrently, and may
            # invalidate this proposal while draining already received audio.
            target = self.received
            if (
                decision.kind == "action"
                and not self.local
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
                    **tag,
                )
            else:
                resume = control.request is not None
                if resume:
                    self.frame = None
                await self.send(decision.kind, text=decision.text, resume=resume, **tag)

    async def run(self):
        await self.send("ready", protocol=VERSION, local_decisions=1, contextual_turns=1)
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
