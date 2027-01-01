"""Isolate one proposed input at a time. Drive's real decoder decides whether to release it."""

import asyncio
import hashlib
import importlib
import json
import subprocess
import sys
import tempfile
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import WSMsgType

from neo_drive import session
from neo_drive.protocol import HEADER, LABELS, LOOKAHEAD, STRIDE, Decision, Signal

from .capture import frontier

BASELINE = "074b8ea1f98da30ba4d543d1313c65c27004b7d7"
FILES = {
    "protocol.py": "0dcf86aecce70c8f9e9be2ad8bc2cc9632ddee0aea938fa220ed13c695f9be65",
    "session.py": "a312eda9be0b15146bda700ba2c445ce5999d0c701df6d87fcf70d94c1942d79",
}


@contextmanager
def legacy():
    """Only import the two hash-checked files in the frozen revision of this repository."""
    with tempfile.TemporaryDirectory() as tmp:
        package = Path(tmp) / "old_drive"
        package.mkdir()
        (package / "__init__.py").touch()
        for name, sha256 in FILES.items():
            raw = subprocess.check_output(
                ["git", "show", f"{BASELINE}:neo/neo_drive/{name}"], cwd=Path(__file__).parent
            )
            if hashlib.sha256(raw).hexdigest() != sha256:
                raise ValueError("Unexpected baseline code")
            (package / name).write_bytes(raw)
        with patch.object(sys, "path", [tmp, *sys.path]):
            try:
                yield importlib.import_module("old_drive.session")
            finally:
                for key in ("old_drive.session", "old_drive.protocol", "old_drive"):
                    sys.modules.pop(key, None)


class Wire:
    """An in-memory client. Flush each batch through the production media parser."""

    def __init__(self):
        self.packets = []
        self.events = asyncio.Queue()

    async def send_json(self, event):
        self.events.put_nowait(event)

    async def __aiter__(self):
        for data in self.packets:
            binary = isinstance(data, bytes)
            yield SimpleNamespace(
                type=WSMsgType.BINARY if binary else WSMsgType.TEXT,
                data=data if binary else json.dumps(data),
            )
        self.packets.clear()

    def frame(self, number, after):
        self.packets.append(HEADER.pack(b"F", number) + session.AFTER.pack(after) + b"\xff\xd8frame")

    def audio(self, count):
        for i in range(count):
            self.packets.append(HEADER.pack(b"A", i + 1) + bytes(2 * STRIDE))
        if count:
            self.packets.append(HEADER.pack(b"A", count + 1) + bytes(2 * LOOKAHEAD))


def click(color):
    points = {"red": [304, 365], "blue": [695, 365], "yellow": [695, 636]}
    return Decision("action", action={"action": "left_click", "coordinate": points[color]})


class Recorded:
    def __init__(self, labels, decisions):
        self.labels = deque(labels)
        self.decisions = deque(decisions)

    def prepare(self, frame):
        pass

    def hear(self, blocks):
        output = []
        for _ in blocks:
            label = self.labels.popleft()
            probs = tuple(float(label == k) for k in LABELS)
            output.append(Signal(probs, probs[1], 1, None))
        return output

    def decode(self, frame, job, rollback):
        return self.decisions.popleft()

    def close(self):
        pass


class ObservedEvent(asyncio.Event):
    """Expose the point at which the production decoder blocks, without a wall-clock sleep."""

    def __init__(self, wire):
        super().__init__()
        self.wire = wire

    async def wait(self):
        self.wire.events.put_nowait({"type": "blocked"})
        return await super().wait()


def window(row, shift):
    labels = row["pending"].split("|") if row["pending"] else []
    delays = [float(t) for t in row["delay_ms"].split("|") if t]
    heard, at = int(row["heard"]), float(row["offered_ms"])
    if (
        len(labels) != len(delays)
        or len(labels) != frontier(at) - heard
        or not set(labels) <= set(LABELS)
        or delays != sorted(delays)
        or any(d < 0 for d in delays)
    ):
        raise ValueError("Bad pending audio window")
    count = max(0, frontier(at - shift) - heard)
    return labels[:count], delays[:count]


async def proposal(module, row, shift=0):
    """Prime the recorded trigger, deliver the due queue, then release the recorded signals."""
    labels, delays = window(row, shift)
    trigger = row["trigger"]
    action = click("red" if row["proposal"] == "opening" else "blue")
    prefix = []
    if trigger != "voice":
        prefix.append(click("red" if trigger == "resume" else trigger))
    if trigger == "resume":
        prefix.append(Decision("reply", "Answer", resume=True))
    wire = Wire()
    client = module.Session(wire, Recorded(labels, [*prefix, action]))
    if hasattr(client, "control"):
        client.control.submit((1, 2))
        client.classified = ObservedEvent(wire)
    else:
        client.request = module.Request((1, 2))
    workers = [asyncio.create_task(client.decoder())]
    try:
        async with asyncio.timeout(3):
            after = 0
            for i in range(len(prefix) + 1):
                if i == len(prefix):
                    wire.audio(len(labels))
                wire.frame(i + 1, after)
                await client.receive()
                if (await wire.events.get())["type"] != "working":
                    raise ValueError("Expected one decode")
                event = await wire.events.get()
                if i == len(prefix):
                    break
                if event["type"] == "action":
                    after = event["id"]
                    wire.packets.append(
                        {
                            "type": "result",
                            "status": "posted",
                            **{k: event[k] for k in ("epoch", "id", "frame")},
                        }
                    )
                elif not (event["type"] == "reply" and event["resume"]):
                    raise ValueError("Unexpected priming step")

            if event["type"] == "blocked":
                # These blocks were already received. Their model decisions follow
                # the proposal in the trace and were deliberately withheld until now.
                workers.append(asyncio.create_task(client.hearing()))
                while event["type"] in ("blocked", "signal"):
                    event = await wire.events.get()
                if event["type"] == "cancel":
                    return "cancel", delays[labels.index("interrupt")]
                wait = delays[-1]
            else:
                wait = 0
            if event["type"] != "action" or event["action"] != action.action:
                raise ValueError("Controller changed the proposed action")
            return "release", wait
    finally:
        for worker in workers:
            worker.cancel()
        results = await asyncio.gather(*workers, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                raise result
