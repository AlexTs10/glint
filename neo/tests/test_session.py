import asyncio
import threading
from contextlib import asynccontextmanager

import pytest
from aiohttp import ClientSession, WSServerHandshakeError, web

from neo_drive.protocol import HEADER, LABELS, LOOKAHEAD, STRIDE, Decision, Signal
from neo_drive.session import AFTER
from neo_drive.web import application


class Fake:
    def __init__(self, labels, *, block=False):
        self.labels = iter(labels)
        self.calls = []
        self.prepared = []
        self.blocks = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.closed = False
        if not block:
            self.release.set()

    def hear(self, blocks):
        return [self._hear(b) for b in blocks]

    def _hear(self, block):
        label = next(self.labels)
        self.blocks.append((block, self.entered.is_set()))
        probs = tuple(float(x == label) for x in LABELS)
        return Signal(probs, probs[1], 0.9, len(self.blocks))

    def prepare(self, frame):
        self.prepared.append(frame.number)

    def decode(self, frame, job, rollback):
        self.calls.append((frame.number, job, rollback))
        self.entered.set()
        if not self.release.wait(timeout=5):
            raise TimeoutError("decode test")
        if len(self.calls) == 1:
            return Decision("action", action={"action": "screenshot"})
        return Decision("done", "Complete")

    def close(self):
        self.closed = True


@asynccontextmanager
async def server(engine):
    runner = web.AppRunner(application(lambda: engine, {}))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        async with ClientSession() as client:
            yield client, f"http://127.0.0.1:{runner.addresses[0][1]}/v1/drive"
    finally:
        await runner.cleanup()


async def until(ws, kind):
    async with asyncio.timeout(4):
        while True:
            msg = await ws.receive_json()
            if msg["type"] == kind:
                return msg


async def frame(ws, seq=1, after=0):
    await ws.send_bytes(HEADER.pack(b"F", seq) + AFTER.pack(after) + b"\xff\xd8frame")


async def samples(ws, number, first=1):
    for seq in range(first, first + number):
        await ws.send_bytes(HEADER.pack(b"A", seq) + bytes([seq % 256]) * (STRIDE * 2))


@pytest.mark.asyncio
@pytest.mark.parametrize("overrun", ["hold", "background"])
async def test_missed_end_of_speech_does_not_disconnect_or_execute_a_fragment(overrun):
    labels = ["hold"] + [overrun] * 256 + ["hold", "end", "background", "hold", "end"]
    # A model-labelled background at the limit is already a fresh boundary.
    if overrun == "background":
        labels[257:259] = ["background", "background"]
    engine = Fake(labels)
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await until(ws, "ready")
        await frame(ws)
        await samples(ws, 1)
        for index in range(1, len(labels) + 1):
            await samples(ws, 1, index + 1)
            assert (await until(ws, "signal"))["index"] == index
        await until(ws, "action")
        assert len(engine.calls) == 1
        assert engine.calls[0][1].voice[-2:] == (261, 262)
        assert min(engine.calls[0][1].voice) >= 258


@pytest.mark.asyncio
async def test_one_session_and_fresh_observations():
    engine = Fake(["background", "hold", "background", "end", "background"])
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await until(ws, "ready")
        with pytest.raises(WSServerHandshakeError) as err:
            await client.ws_connect(url)
        assert err.value.status == 409
        await frame(ws)
        await samples(ws, 5)
        msg = await until(ws, "action")
        assert msg["frame"] == 1
        assert engine.calls[0][1].voice == (1, 2, 3, 4)
        assert engine.blocks[0][0] == bytes([1]) * (2 * STRIDE) + bytes([2]) * (2 * LOOKAHEAD)
        await frame(ws, 2)
        await ws.send_json({"type": "result", "id": 1, "epoch": 0, "frame": 1, "status": "posted"})
        await samples(ws, 1, 6)
        await until(ws, "signal")
        assert len(engine.calls) == 1
        await frame(ws, 3, 1)
        assert (await until(ws, "done"))["text"] == "Complete"
        assert engine.calls[1][0] == 3 and engine.calls[1][1].outcome == "posted"
    assert engine.closed


@pytest.mark.asyncio
async def test_interruption_during_decode():
    engine = Fake(["hold", "end", "interrupt", "hold", "end"], block=True)
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await frame(ws)
        await samples(ws, 3)
        await until(ws, "working")
        assert await asyncio.to_thread(engine.entered.wait, 1)
        await samples(ws, 3, 4)
        cancel = await until(ws, "cancel")
        assert cancel["epoch"] == 1
        assert engine.blocks[2][1]
        engine.release.set()
        seen = []
        while "done" not in seen:
            seen.append((await ws.receive_json(timeout=3))["type"])
        assert "action" not in seen
        assert engine.calls[-1][2]
        assert engine.calls[-1][1].voice == (3, 4, 5)


@pytest.mark.asyncio
async def test_interrupt_in_flight_action_and_late_ack():
    engine = Fake(["hold", "end", "interrupt", "end"])
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await frame(ws)
        await samples(ws, 3)
        await until(ws, "action")
        await samples(ws, 1, 4)
        await until(ws, "cancel")
        await ws.send_json({"type": "result", "id": 1, "epoch": 0, "frame": 1, "status": "posted"})
        await frame(ws, 2, 1)
        await samples(ws, 1, 5)
        await until(ws, "done")
        assert engine.calls[-1][0] == 2
        assert engine.calls[-1][2] is False


@pytest.mark.asyncio
async def test_silence_and_bad_packets():
    engine = Fake(["background", "end", "end", "background"])
    async with server(engine) as (client, url):
        with pytest.raises(WSServerHandshakeError):
            await client.ws_connect(url, origin="https://invalid.test")
        async with client.ws_connect(url) as ws:
            await frame(ws)
            await samples(ws, 5)
            for _ in range(4):
                await until(ws, "signal")
            assert not engine.calls
            await samples(ws, 1, 9)
            await ws.receive(timeout=2)
            assert ws.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["0", "1", "context", "resume"])
async def test_swift_wire(mode):
    import os
    import sys

    if sys.platform != "darwin":
        pytest.skip("Swift client needs macOS")
    from neo_drive.fixtures import tool_body
    from neo_drive.protocol import parse_output

    class Inputs(Fake):
        def decode(self, frame, job, rollback):
            self.calls.append((frame.number, job, rollback))
            if job.mode == "context":
                return Decision("resolved", "resume" if mode == "resume" else "request")
            step = sum(j.mode != "context" for _, j, _ in self.calls)
            if step == 1:
                return parse_output(tool_body(["cmd", "space"]), (1280, 720))
            if step == 2:
                return parse_output(
                    "<tool_call><function=computer_use><parameter=action>left_click</parameter>"
                    "<parameter=coordinate>[486,500]</parameter></function></tool_call>",
                    (1280, 720),
                )
            return Decision("done", "Complete")

    engine = Inputs(["background"] * 4 if mode != "0" else ["hold", "end"])
    async with server(engine) as (_, url):
        env = dict(os.environ, NEO_TEST_URL=url.replace("http://", "ws://"), NEO_TEST_LOCAL=mode)
        task = await asyncio.create_subprocess_exec(
            "swift",
            "test",
            "--package-path",
            "mac",
            "--filter",
            "testLoopback",
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            stdout, _ = await asyncio.wait_for(task.communicate(), 120)
            assert task.returncode == 0, stdout.decode()[-1500:]
            expected = [(1, ""), (2, "posted"), (3, "posted")]
            if mode == "context":
                expected = [(2, ""), (3, ""), (4, "posted"), (5, "posted")]
                assert [job.mode for _, job, _ in engine.calls] == ["context", "request", "drive", "drive"]
            if mode == "resume":
                expected = [(1, ""), (2, "posted"), (3, ""), (4, "posted")]
                assert [job.mode for _, job, _ in engine.calls] == ["drive", "context", "resume", "drive"]
                assert engine.calls[2][1].task.goal == (1, 2) and engine.calls[2][1].task.steps == 1
            assert [(f, job.outcome) for f, job, _ in engine.calls] == expected, stdout.decode()[-1000:]
        finally:
            if task.returncode is None:
                task.kill()
                await task.wait()


@pytest.mark.asyncio
async def test_exact_repeat_can_never_substitute_for_post_action_capture():
    engine = Fake(["hold", "end"])
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await frame(ws)
        await ws.send_bytes(HEADER.pack(b"R", 2) + AFTER.pack(0))
        await samples(ws, 3)
        msg = await until(ws, "action")
        assert msg["frame"] == 2
        await ws.send_json({"type": "result", "id": 1, "epoch": 0, "frame": 2, "status": "posted"})
        await ws.send_bytes(HEADER.pack(b"R", 3) + AFTER.pack(1))
        await ws.receive(timeout=2)
        assert ws.closed
        assert len(engine.calls) == 1


def result(event, status="posted"):
    return {"type": "result", "status": status, **{k: event[k] for k in ("epoch", "id", "frame")}}


@pytest.mark.asyncio
@pytest.mark.parametrize("resume", [False, True])
async def test_interruption_has_priority_over_an_autonomous_click_and_only_the_model_resumes(resume):
    class Overlap(Fake):
        def __init__(self):
            super().__init__(["hold", "end", "interrupt", "end", "background", "background"], block=True)
            self.late_audio = threading.Event()
            self.proposal = threading.Event()

        def _hear(self, block):
            if len(self.blocks) == 2:
                self.late_audio.set()
                if not self.release.wait(timeout=4):
                    raise TimeoutError("audio fixture")
            return super()._hear(block)

        def decode(self, frame, job, rollback):
            self.calls.append((frame.number, job, rollback))
            n = len(self.calls)
            if n == 1:
                return Decision("action", action={"action": "left_click", "coordinate": [200, 300]})
            if n == 2:
                self.proposal.set()
                return Decision("action", action={"action": "left_click", "coordinate": [700, 300]})
            if n == 3:
                return Decision("reply", "Answer" if resume else "Stopped", resume=resume)
            return Decision("done", "Complete")

    engine = Overlap()
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await frame(ws)
        await samples(ws, 3)
        opening = await until(ws, "action")
        await samples(ws, 1, 4)
        assert await asyncio.to_thread(engine.late_audio.wait, 1)
        await ws.send_json(result(opening))
        await frame(ws, 2, opening["id"])
        await until(ws, "working")
        assert await asyncio.to_thread(engine.proposal.wait, 1)
        engine.release.set()
        assert (await ws.receive_json(timeout=3))["type"] == "cancel"
        await until(ws, "signal")
        await samples(ws, 1, 5)
        reply = await until(ws, "reply")
        assert reply["resume"] == resume and reply["epoch"] == 1
        assert engine.calls[2][1].outcome == "posted"
        assert engine.calls[2][1].task.goal == (1, 2) and engine.calls[2][2]
        await samples(ws, 1, 6)
        assert (await ws.receive_json(timeout=3))["type"] == "signal"
        assert len(engine.calls) == 3
        await frame(ws, 3, opening["id"])
        if resume:
            await until(ws, "done")
            number, job, rollback = engine.calls[-1]
            assert number == 3 and not job.voice and not rollback
            assert job.task.last_action == opening["action"] and job.task.steps == 1
        await samples(ws, 1, 7)
        assert (await ws.receive_json(timeout=3))["type"] == "signal"
        assert len(engine.calls) == (4 if resume else 3)


@pytest.mark.asyncio
async def test_receipt_crossing_new_decode_reobserves_without_replaying_input():
    class Crossed(Fake):
        def decode(self, frame, job, rollback):
            self.calls.append((frame.number, job, rollback))
            if len(self.calls) == 2:
                self.entered.set()
                assert self.release.wait(timeout=5)
            if len(self.calls) == 3:
                return Decision("done", "Corrected")
            return Decision("action", action={"action": "screenshot"})

    engine = Crossed(["hold", "end", "interrupt", "end"], block=True)
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await frame(ws)
        await samples(ws, 3)
        action = await until(ws, "action")
        await samples(ws, 2, 4)
        assert (await until(ws, "cancel"))["epoch"] == 1
        await frame(ws, 2)
        await until(ws, "working")
        assert await asyncio.to_thread(engine.entered.wait, 1)
        await ws.send_json(result(action))
        assert (await until(ws, "cancel"))["epoch"] == 2
        engine.release.set()
        await frame(ws, 3, 1)
        assert (await ws.receive_json(timeout=3))["type"] == "working"
        assert (await ws.receive_json(timeout=3))["type"] == "done"
        assert [idx for idx, _, _ in engine.calls] == [1, 2, 3]
        assert engine.calls[-1][1].voice == engine.calls[1][1].voice == (3, 4)
        assert engine.calls[-1][1].outcome == "posted" and engine.calls[-1][2]


@pytest.mark.asyncio
async def test_alternate_backend_invalid_step_is_rejected_before_it_crosses_the_wire():
    class Foreign(Fake):
        def decode(self, *_):
            return Decision("action", action={"action": "key", "keys": ["cmd"]})

    engine = Foreign(["hold", "end"])
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await frame(ws)
        await samples(ws, 3)
        await until(ws, "working")
        assert (await ws.receive_json(timeout=3))["type"] == "rejected"


@pytest.mark.asyncio
async def test_missed_interruption_end_drops_only_the_fragment_and_keeps_a_paused_task():
    labels = ["hold", "end", "interrupt"] + ["hold"] * 256 + ["end", "hold", "end"]
    engine = Fake(labels)
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await frame(ws)
        await samples(ws, 3)
        opening = await until(ws, "action")
        await samples(ws, 1, 4)
        await until(ws, "cancel")
        await until(ws, "signal")
        await ws.send_json(result(opening))
        await frame(ws, 2, 1)
        for index in range(4, len(labels) + 1):
            await samples(ws, 1, index + 1)
            assert (await until(ws, "signal"))["index"] == index
        done = await until(ws, "done")
        assert done["epoch"] == 2 and len(engine.calls) == 2
        newer = engine.calls[-1][1]
        assert newer.voice == (261, 262)
        assert newer.task.goal == (1, 2) and newer.task.status == "posted"


async def start_local(ws, *, version=1):
    ready = await until(ws, "ready")
    assert ready["local_decisions"] == ready["contextual_turns"] == 1
    await ws.send_json({"type": "local", "version": version})
    await frame(ws)


async def local_turn(ws, first, intent, *, last=None):
    last = last or first + 11
    for i in range(first, last + 1):
        await ws.send_bytes(HEADER.pack(b"A", i) + bytes(1280))
        if i == first:
            await ws.send_json({"type": "begin", "first": first})
            await until(ws, "cancel")
    await ws.send_json({"type": "turn", "first": first, "last": last, "intent": intent})
    # Include the 90 ms native lookahead, like the continuous microphone.
    for i in range(last + 1, last + 4):
        await ws.send_bytes(HEADER.pack(b"A", i) + bytes(1280))


@pytest.mark.asyncio
@pytest.mark.parametrize("hold", ["pause", "aside"])
async def test_local_pause_cancels_pending_and_explicit_resume_requires_a_fresh_screen(hold):
    engine = Fake(["interrupt"] * 12)
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await start_local(ws)
        await local_turn(ws, 1, "request")
        assert (await until(ws, "working"))["turn"] == 1
        old = await until(ws, "action")
        assert old["turn"] == 1 and old["epoch"] == 1
        await local_turn(ws, 16, hold)
        await frame(ws, 2)
        await local_turn(ws, 31, "resume")
        # A heartbeat for audio after the resume proves the peer processed the turn.
        for seq in range(46, 52):
            await ws.send_bytes(HEADER.pack(b"A", seq) + bytes(1280))
        while (await until(ws, "signal"))["index"] < 8:
            pass
        assert len(engine.calls) == 1
        await frame(ws, 3)
        done = await until(ws, "done")
        assert done["turn"] == 31 and done["epoch"] == 3
        assert len(engine.calls) == 2
        number, job, rollback = engine.calls[-1]
        assert number == 3 and job.task.goal == (1, 2) and rollback
        assert job.voice == (5, 6, 7) and job.interrupted == "unconfirmed"


@pytest.mark.asyncio
async def test_local_stop_drops_old_context_and_cannot_restart_a_task():
    engine = Fake(["end"] * 12, block=True)
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await start_local(ws)
        await local_turn(ws, 1, "request")
        await until(ws, "working")
        assert await asyncio.to_thread(engine.entered.wait, 2)
        await local_turn(ws, 16, "stop")
        await local_turn(ws, 31, "resume")
        engine.release.set()
        await local_turn(ws, 46, "request")
        for i in range(61, 64):
            await ws.send_bytes(HEADER.pack(b"A", i) + bytes(1280))
        response = await until(ws, "done")
        assert response["turn"] == 46 and response["epoch"] == 4
        assert len(engine.calls) == 2
        _, job, rollback = engine.calls[-1]
        assert job.reset and not job.task and not rollback and job.voice == (8, 9)


@pytest.mark.asyncio
async def test_local_onset_cancels_before_remote_feature_extraction_finishes():
    class SlowHearing(Fake):
        def hear(self, blocks):
            if self.calls:
                self.waiting.set()
                if not self.release.wait(timeout=5):
                    raise TimeoutError("hearing stalled")
            return super().hear(blocks)

    engine = SlowHearing(["background"] * 10)
    engine.waiting = threading.Event()
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await start_local(ws)
        await local_turn(ws, 1, "request")
        await until(ws, "action")
        engine.release.clear()
        for seq in range(16, 22):
            await ws.send_bytes(HEADER.pack(b"A", seq) + bytes(1280))
        try:
            assert await asyncio.to_thread(engine.waiting.wait, 2)
            await ws.send_json({"type": "begin", "first": 21})
            assert (await until(ws, "cancel"))["epoch"] == 2
        finally:
            engine.release.set()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing", "repeated", "version", "late", "partial"])
async def test_local_capability_is_strictly_opt_in_before_pcm(case):
    engine = Fake(["end"])
    message = {"type": "local", "version": 1}
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await until(ws, "ready")
        if case in ("partial", "repeated"):
            await ws.send_json(message)
        if case == "late":
            await ws.send_bytes(HEADER.pack(b"A", 1) + bytes(1280))
        if case == "partial":
            await ws.send_bytes(HEADER.pack(b"A", 1) + bytes(640))
        elif case == "missing":
            await ws.send_json({"type": "begin", "first": 1})
        else:
            await ws.send_json({**message, "version": True if case == "version" else 1})
        assert (await ws.receive(timeout=2)).data == 1008
        assert not engine.calls


class Interpret(Fake):
    """Script the public model response. Only the server chooses whether to issue another job."""

    def __init__(self, *answers):
        super().__init__(["background"] * 48)
        self.answers = iter(answers)

    def decode(self, frame, job, rollback):
        self.calls.append((frame.number, job, rollback))
        if job.mode == "context":
            self.entered.set()
            if not self.release.wait(timeout=5):
                raise TimeoutError("Intent check stalled")
            answer = next(self.answers)
            if isinstance(answer, Decision):
                return answer
            return Decision("resolved", answer)
        return Decision("action", action={"action": "screenshot"})


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", ["request", "resume"])
async def test_context_needs_fresh_observations_and_a_separate_input_decision(intent):
    engine = Interpret(intent)
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await start_local(ws, version=2)
        await local_turn(ws, 1, "request")
        old = await until(ws, "action")
        await local_turn(ws, 16, "pause")
        await frame(ws, 2)
        await local_turn(ws, 31, "context")
        # No inference on a screen from before the end of the new instruction.
        for i in range(46, 52):
            await ws.send_bytes(HEADER.pack(b"A", i) + bytes(1280))
        while (await until(ws, "signal"))["index"] < 8:
            pass
        assert len(engine.calls) == 1
        await frame(ws, 3)
        check = await until(ws, "resolved")
        assert check["resume"] and check["intent"] == intent and check["turn"] == 31
        assert len(engine.calls) == 2
        n, job, rollback = engine.calls[-1]
        assert n == 3 and job.mode == "context" and job.voice == (5, 6, 7)
        assert rollback and job.task.goal == (1, 2) and job.interrupted == "unconfirmed"
        # Even identical pixels must be observed again. Never replay the old input.
        await ws.send_bytes(HEADER.pack(b"R", 4) + AFTER.pack(0))
        action = await until(ws, "action")
        assert action["id"] == old["id"] + 1 and action["turn"] == 31 and action["frame"] == 4
        _, next_job, rollback = engine.calls[-1]
        assert not rollback and next_job.mode == intent and next_job.voice is None
        assert next_job.task.goal == (1, 2)
        assert next_job.task.instruction == (job.voice if intent == "request" else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("first", ["stop", "pause", "aside", "resume"])
async def test_ambiguous_standalone_speech_does_not_invent_a_task(first):
    engine = Interpret(first, "resume", "request")
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await start_local(ws, version=2)
        for i in range(3):
            await local_turn(ws, 1 + 15 * i, "context")
            await frame(ws, i + 2)
            result = await until(ws, "resolved")
            assert result["resume"] == (i == 2)
            assert engine.calls[i][1].task is None
        await frame(ws, 5)
        assert (await until(ws, "action"))["turn"] == 31
        assert engine.calls[-1][1].task.goal == engine.calls[2][1].voice


@pytest.mark.asyncio
@pytest.mark.parametrize("hold", ["pause", "aside", "stop"])
async def test_held_context_maintains_only_resumable_goals(hold):
    engine = Interpret(hold, "resume")
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await start_local(ws, version=2)
        await local_turn(ws, 1, "request")
        await until(ws, "action")
        await local_turn(ws, 16, "context")
        await frame(ws, 2)
        assert not (await until(ws, "resolved"))["resume"]
        await local_turn(ws, 31, "context")
        await frame(ws, 3)
        checked = await until(ws, "resolved")
        assert checked["resume"] == (hold != "stop")
        job = engine.calls[-1][1]
        assert job.reset == (hold == "stop")
        assert (job.task is None) == (hold == "stop")
        if job.task:
            assert job.task.goal == (1, 2) and job.task.instruction is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad",
    [
        Decision("action", action={"action": "screenshot"}),
        Decision("reply", "request", resume=True),
        Decision("resolved", "invalid"),
        Decision("resolved", "resume", action={"action": "screenshot"}),
    ],
)
async def test_untrusted_checks_cannot_dispatch_or_erase_prior_goal(bad):
    engine = Interpret(bad, "resume")
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await start_local(ws, version=2)
        await local_turn(ws, 1, "request")
        await until(ws, "action")
        await local_turn(ws, 16, "context")
        await frame(ws, 2)
        assert (await until(ws, "rejected"))["turn"] == 16
        await local_turn(ws, 31, "context")
        await frame(ws, 3)
        assert (await until(ws, "resolved"))["resume"]
        assert engine.calls[-1][1].task.goal == (1, 2) and engine.calls[-1][2]
        await frame(ws, 4)
        assert (await until(ws, "action"))["id"] == 2


@pytest.mark.asyncio
async def test_new_speech_invalidates_inflight_interpretation():
    engine = Interpret("request")
    engine.release.clear()
    async with server(engine) as (client, url), client.ws_connect(url) as ws:
        await start_local(ws, version=2)
        await local_turn(ws, 1, "context")
        await frame(ws, 2)
        assert (await until(ws, "working"))["turn"] == 1
        assert await asyncio.to_thread(engine.entered.wait, 2)
        try:
            await local_turn(ws, 16, "stop")
            await frame(ws, 3)
        finally:
            engine.release.set()
        await local_turn(ws, 31, "request")
        while True:
            result = await ws.receive_json(timeout=4)
            assert result["type"] != "resolved"
            if result["type"] == "action":
                assert result["turn"] == 31 and result["id"] == 1
                break
        assert len(engine.calls) == 2 and engine.calls[-1][1].reset
