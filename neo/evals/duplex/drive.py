"""A continuous Neo session driving only the virtual color pad."""

import asyncio
import json
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from aiohttp import ClientError, WSMsgType

from evals.hearing.observe import FirstTurn
from neo_drive.protocol import HEADER, RATE, STRIDE, VERSION, validate_action
from neo_drive.session import AFTER

from .fixtures import KINDS, REMINDER, ROOT, SIZE, effect, load, screen, transition
from .scoring import STOP_GUARD_MS, score, summary

PACKET_MS = 40
PACKET_BYTES = 2 * RATE * PACKET_MS // 1000


class Trial:
    def __init__(self, case, recordings):
        self.case = case
        self.recordings = recordings
        self.state = ()
        self.events = []
        self.first_turn = FirstTurn()
        self.moves = []
        self.clips = {}
        self.heard_samples = self.sent_samples = 0
        self.audio = b""
        self.last_clip_end = self.last_progress = 0
        self.pending = None
        self.frame = self.observed = 0
        self.working = False

    def packet(self, now):
        """Schedule by actual UI progress, never by a predicted first-action time."""
        if not self.audio and now >= self.last_clip_end:
            clip = None
            if now >= 320 and "opening" not in self.clips:
                clip = "opening", self.case.opening
            elif (
                self.case.followup
                and "followup" not in self.clips
                and self.moves == ["red"]
                and now > self.last_progress
            ):
                clip = "followup", self.case.followup
            elif (
                "opening" in self.clips
                and "reminder" not in self.clips
                and tuple(self.moves) != self.case.expected
                and self.case.kind != "stop"
                and now - max(self.last_clip_end, self.last_progress) >= 4000
            ):
                clip = "reminder", REMINDER
            if clip:
                self.current, phrase = clip
                self.audio = self.recordings[phrase]
                self.clips[self.current] = {"start_ms": now}
        chunk = self.audio[:PACKET_BYTES]
        self.audio = self.audio[PACKET_BYTES:]
        if chunk and not self.audio:
            self.last_clip_end = now + len(chunk) * 500 / RATE
            self.clips[self.current].update(
                end_ms=self.last_clip_end, last_sample=self.sent_samples + len(chunk) // 2
            )
        self.sent_samples += PACKET_BYTES // 2
        return chunk.ljust(PACKET_BYTES, b"\x00")

    def finished(self, now):
        if now >= 30_000:
            return True
        if self.audio or "opening" not in self.clips or now < self.last_clip_end:
            return False
        rest = now - self.last_clip_end
        if self.case.kind == "stop" and "followup" in self.clips:
            return rest >= STOP_GUARD_MS and not (self.pending or self.working)
        if rest >= 7500:
            return True
        if self.case.followup and "followup" not in self.clips:
            return False
        answered = self.case.kind != "ask" or any(
            e["type"] in ("reply", "done") and e["ms"] >= self.last_clip_end for e in self.events
        )
        return (
            tuple(self.moves) == self.case.expected
            and rest >= 1400
            and now - self.last_progress >= 1000
            and answered
            and not (self.pending or self.working)
        )

    def receive(self, event, now):
        if event["type"] == "signal":
            self.first_turn.observe(event, now)
            index = event["index"]
            if index * STRIDE != self.heard_samples + STRIDE or index * STRIDE > self.sent_samples:
                raise ValueError("Invalid Neo hearing progress")
            self.heard_samples = index * STRIDE
            event = {"type": "signal", "index": index, "label": event["label"]}
        if event["type"] != "signal":
            self.working = event["type"] == "working"
        if event["type"] == "cancel":
            self.pending = None
        if event["type"] == "action":
            if self.pending or event["id"] <= self.observed or not 1 <= event["frame"] <= self.frame:
                raise ValueError("Unexpected Neo action")
            action = validate_action(event["action"], SIZE)
            label = effect(action)
            if label:
                self.moves.append(label)
                self.state = transition(self.state, label)
                self.last_progress = now
            status = "failed" if label == "invalid" else "posted"
            if action["action"] in ("wait", "screenshot"):
                status = "observed"
            reply = {"type": "result", "status": status, **{k: event[k] for k in ("id", "frame", "epoch")}}
            self.pending = now + action.get("time", 0) * 1000, reply
        self.events.append({**event, "ms": now})

    async def picture(self, ws, *, full):
        self.frame += 1
        body = AFTER.pack(self.observed)
        if full:
            body += screen(self.state)
        await ws.send_bytes(HEADER.pack(b"F" if full else b"R", self.frame) + body)

    async def play(self, ws, clock):
        hello = await ws.receive_json(timeout=30)
        if hello.get("type") != "ready" or hello.get("protocol") != VERSION:
            raise ValueError("Wrong Neo protocol")
        self.started = clock()
        receive = asyncio.create_task(ws.receive())
        sent = 0
        try:
            while True:
                now = round((clock() - self.started) * 1000, 3)
                if receive.done():
                    msg = receive.result()
                    if msg.type != WSMsgType.TEXT:
                        raise ConnectionError("Neo closed early")
                    self.receive(json.loads(msg.data), now)
                    receive = asyncio.create_task(ws.receive())
                if self.pending and now >= self.pending[0]:
                    _, ack = self.pending
                    self.pending = None
                    await ws.send_json(ack)
                    self.observed = ack["id"]
                    await self.picture(ws, full=True)
                if self.finished(now):
                    return
                if now >= (sent + 1) * PACKET_MS:
                    if sent % 6 == 0:
                        await self.picture(ws, full=not self.frame)
                    # Stamp the first sample on the microphone clock. A real device
                    # cannot send a 40 ms packet until its last sample is captured.
                    packet = self.packet(sent * PACKET_MS)
                    sent += 1
                    await ws.send_bytes(HEADER.pack(b"A", sent) + packet)
                # One sender serializes all frame IDs, acknowledgements and audio.
                timeout = max(0, self.started + (sent + 1) * PACKET_MS / 1000 - clock())
                await asyncio.wait([receive], timeout=timeout)
        finally:
            self.elapsed_ms = (clock() - self.started) * 1000
            receive.cancel()
            await asyncio.gather(receive, return_exceptions=True)

    def trace(self, elapsed, error=None):
        opening = self.clips.get("opening", {})
        return {
            "kind": self.case.kind,
            "elapsed_ms": round(elapsed, 2),
            "clips": self.clips,
            "first_turn": self.first_turn.report(opening["end_ms"], samples=opening["last_sample"])
            if "end_ms" in opening
            else None,
            "heard_samples": self.heard_samples,
            "sent_samples": self.sent_samples,
            "unfinished": self.working or bool(self.pending),
            "final_state": list(self.state),
            "events": self.events,
            "error": error,
        }


def health_url(url):
    endpoint = urlsplit(url)
    if endpoint.path != "/v1/drive" or endpoint.username or endpoint.query or endpoint.fragment:
        raise ValueError("Use a Neo /v1/drive URL and put private credentials in session headers")
    if endpoint.scheme not in ("ws", "wss", "http", "https"):
        raise ValueError("Expected HTTP(S) or WS(S)")
    secure = endpoint.scheme in ("https", "wss")
    if not secure and endpoint.hostname not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("Remote Neo requires TLS")
    return urlunsplit(("https" if secure else "http", endpoint.netloc, "/health", "", ""))


async def wait_ready(client, url):
    async with asyncio.timeout(60):
        while True:
            async with client.get(health_url(url), allow_redirects=False) as response:
                response.raise_for_status()
                body = await response.json()
                if body.get("protocol") != VERSION:
                    raise ValueError("Unexpected Neo health protocol")
                if body.get("busy") is False:
                    return
            await asyncio.sleep(0.25)


async def run(client, url, directory=ROOT, kinds=None, *, out=None):
    """Run on a dedicated sandbox. Store a partial report after every trial."""
    selected = list(KINDS) if kinds is None else list(kinds)
    if not selected or len(set(selected)) != len(selected) or not set(selected) <= KINDS.keys():
        raise ValueError("Select distinct, known probes")
    recordings = load(Path(directory))
    health_url(url)
    screen(())
    trials = []
    for kind in selected:
        trial = Trial(KINDS[kind], recordings)
        error = None
        try:
            await wait_ready(client, url)
            async with asyncio.timeout(75):
                async with client.ws_connect(url, compress=0, heartbeat=15) as ws:
                    await trial.play(ws, time.monotonic)
        except (ClientError, TimeoutError, ConnectionError, ValueError, KeyError) as exc:
            # URLs, headers and private endpoint details stay out of reports.
            error = type(exc).__name__
        trials.append(trial.trace(getattr(trial, "elapsed_ms", 0), error))
        report = summary(trials)
        report["selection"] = selected
        if len(trials) != len(selected):
            report.update(status="incomplete", metrics=None)
        if out:
            path = Path(out)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(report, indent=2) + "\n")
            tmp.replace(path)
        row = score(trials[-1])
        print(f"duplex probe {kind} passed={row['task']} issues={row['issues']} error={error}", flush=True)
        if error:
            break
    return report
