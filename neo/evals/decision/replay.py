"""Replay the recorded proposal clock, including the original gaps and follow-up speech."""

import asyncio
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from evals.controller.replay import Wire
from evals.duplex.fixtures import KINDS, REMINDER, load
from neo_drive.protocol import HEADER, Decision, Signal
from neo_drive.session import Session

BASE = Path("results/evaluation")
NAMES = ("opening", "followup", "reminder")


class Observer:
    """Return one inert proposal per decode. Never execute, acknowledge or guess a task outcome."""

    def hear(self, blocks):
        # The native labels are deliberately silent. Only the Mac may open a turn.
        return [Signal((0.0, 0.0, 1.0, 0.0), 0.0, 0.0, True) for _ in blocks]

    def prepare(self, frame):
        pass

    def decode(self, frame, job, rollback):
        if not job.voice:
            raise ValueError("Unexpected autonomous action")
        if job.mode == "context":
            # There is no desktop model in this replay. A consultation
            # never earns an action or a recovered-task success.
            return Decision("resolved", "pause")
        return Decision("action", action={"action": "screenshot"})

    def close(self):
        pass


async def deliver(audio, events, *, checked=None, version=2):
    """Send real Swift control messages and all PCM through the production Session.

    Advance virtual time only after workers process due blocks. No microphone,
    network, native hearing latency or desktop reasoning cost is simulated.
    """
    wire = Wire()
    server = Session(wire, Observer())
    wire.packets.append({"type": "local", "version": version})
    by_packet = defaultdict(list)
    for event in events:
        if "wire" in event:
            by_packet[event["at_ns"] // 40_000_000].append(json.loads(event["wire"]))
    issued = {}

    def observe(event, ms):
        if event["type"] == "resolved" and checked is not None:
            checked[event["turn"]] = ms
        if event["type"] == "action":
            if event["turn"] in issued:
                raise ValueError("Duplicate action from a single turn")
            issued[event["turn"]] = ms

    workers = [asyncio.create_task(fn()) for fn in (server.hearing, server.decoder)]
    try:
        async with asyncio.timeout(10):
            for i, chunk in enumerate(audio.reshape(-1, 640), 1):
                wire.packets.append(HEADER.pack(b"A", i) + chunk.tobytes())
                wire.packets.extend(by_packet[i])
                if i % 6 == 1:
                    wire.frame(1 + i // 6, 0)
                await server.receive()
                while (
                    server.heard < server.received
                    or (server.control.request and server.frame)
                    or server.control.decoding
                ):
                    observe(await wire.events.get(), i * 40)
                while not wire.events.empty():
                    observe(wire.events.get_nowait(), i * 40)
        if server.local.packets != len(audio) // 640 or server.heard != server.received:
            raise ValueError("Missing PCM")
        return issued
    finally:
        for task in workers:
            task.cancel()
        results = await asyncio.gather(*workers, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                raise result


def continuous(row, recordings, latest):
    case = KINDS[row["case"]]
    clips = {}
    for name, text in zip(NAMES, (case.opening, case.followup, REMINDER), strict=True):
        if not row[name]:
            continue
        start = int(row[name])
        pcm = np.frombuffer(recordings[text], dtype="<i2")
        if start % 40 or start < max((c[1] for c in clips.values()), default=0):
            raise ValueError("Overlapping or misaligned recordings")
        clips[name] = (start, start + len(pcm) / 16, pcm)
    end = max(latest, max(c[1] for c in clips.values())) + 1600
    audio = np.zeros(int(np.ceil(end / 40)) * 640, dtype="<i2")
    for start, _, pcm in clips.values():
        audio[start * 16 : start * 16 + len(pcm)] = pcm
    return audio, clips


def due(row, clips, events, issued, checked=None):
    """A missing source request is a dropout, never a successful veto."""
    time = float(row["offered_ms"])
    source = "opening"
    if row["proposal"] != "opening" and row["trigger"] != "red":
        source = max((key for key, clip in clips.items() if clip[1] < time), key=lambda key: clips[key][1])
    start, end, _ = clips[source]
    ready = [v for v in events if v["at_ns"] / 1e6 < time]
    opening = [v for v in ready if v.get("accepted") and start < v["first"] * 40 <= end]
    valid = [
        v
        for v in opening
        if v["packet"] * 40 >= end and v["permitted"] and issued.get(v["first"], float("inf")) < time
    ]
    eligible = len(opening) == 1 and len(valid) == 1
    reviewed = (
        len(opening) == 1
        and opening[0]["packet"] * 40 >= end
        and (checked or {}).get(opening[0]["first"], float("inf")) < time
    )
    # A proposal can never transfer to a different speech turn, even when
    # its replacement was accepted before the old action reached the machine.
    newer = [v for v in ready if v["event"] == "begin" and v["packet"] * 40 > end]
    delay = None
    if row["trigger"] == "red" and "followup" in clips:
        began = clips["followup"][0]
        holds = [v["at_ns"] / 1e6 for v in newer if v["packet"] * 40 > began]
        if holds:
            delay = min(holds) - began
    status = "unavailable" if not eligible else "held" if newer else "eligible"
    return {
        "arm": row["arm"],
        "case": row["case"],
        "proposal": row["proposal"],
        "source": source,
        "status": status,
        "review_only": reviewed and not newer and not eligible,
        "hold_ms": round(delay, 3) if delay is not None else None,
        "margin_ms": round(time - clips["followup"][0] - delay, 3) if delay is not None else None,
    }


def counts(records):
    answer = {}
    for group in ("opening", "requested_blue", "superseded_blue"):
        rows = [r for r in records if r["proposal"] == group]
        c = Counter(r["status"] for r in rows)
        answer[group] = {
            "n": len(rows),
            "eligible": c["eligible"],
            "held": c["held"],
            "unavailable": c["unavailable"],
            "review_only": sum(r["review_only"] for r in rows),
        }
    return answer


def replay(evaluate):
    with (BASE / "controller-windows.csv").open() as f:
        rows = list(csv.DictReader(f))
    with (BASE / "decision-clock.csv").open() as f:
        clocks = list(csv.DictReader(f))
    if len(clocks) != 53 or len(rows) != 100 or len({(r["arm"], r["case"]) for r in clocks}) != 53:
        raise ValueError("Missing recorded clocks")
    recordings = load()
    records = []
    runs = []
    for row in clocks:
        matches = [r for r in rows if r["arm"] == row["arm"] and r["case"] == row["case"]]
        audio, clips = continuous(row, recordings, max([float(r["offered_ms"]) for r in matches] or [0]))
        events = evaluate(audio)["events"]
        checked = {}
        issued = asyncio.run(deliver(audio, events, checked=checked))
        runs.append(
            {"arm": row["arm"], "case": row["case"], "events": events, "issued": issued, "checked": checked}
        )
        records.extend(due(r, clips, events, issued, checked) for r in matches)
    if len(records) != len(rows):
        raise ValueError("Missing proposals")
    main = [r for r in records if r["arm"] != "interrupted"]
    stale = [
        r
        for r in main
        if r["proposal"] == "superseded_blue" and r["status"] == "held" and r["hold_ms"] is not None
    ]
    result = {
        "trials": len(runs),
        "primary": counts(main),
        "interrupted": counts([r for r in records if r["arm"] == "interrupted"]),
        "verified_holds": len(stale),
        "fastest_margin_ms": min((r["margin_ms"] for r in stale), default=None),
        "median_hold_ms": round(float(np.median([r["hold_ms"] for r in stale])), 3) if stale else None,
        "slower_mac": {
            str(ms): sum(r["margin_ms"] > ms for r in stale) for ms in (0, 40, 80, 120, 160, 240, 320)
        },
    }
    return result, records, runs
