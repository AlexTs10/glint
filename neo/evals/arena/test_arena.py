"""Network-independent tests. The opt-in end-to-end checks use a synthetic engine."""

import asyncio
import base64
import json
import os
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
from PIL import Image

from neo_drive.protocol import VERSION, Decision, Invalid, Signal
from neo_drive.session import Session

from . import DEFAULT_ARENA, TASKS
from .drive import Drive, health_url, wait_ready
from .inputs import Inputs, point
from .media import PACKET, Sound, jpeg


def test_endpoint_is_worker_local():
    url = "http://127.0.0.1:18710/v1/drive"
    assert health_url(url) == "http://127.0.0.1:18710/health"
    for other in ("http://example.org/v1/drive", url + "?foo", url + "/extra"):
        with pytest.raises(ValueError):
            health_url(other)


def test_audio_clock_clipping_and_silence():
    audio = Sound()
    audio.prompt = np.array([30000, -30000], dtype="<i2").tobytes()
    audio.append(base64.b64encode(audio.prompt))
    data = np.frombuffer(audio.packet(0), dtype="<i2")
    assert len(data) == PACKET
    assert list(data[:2]) == [32767, -32768]
    assert not data[2:].any()
    assert not any(audio.packet(1))
    assert audio.nonzero == 2


def test_late_silence_only_replaces_existing_padding():
    sound = Sound()
    sound.append(base64.b64encode(bytes(PACKET * 2)))
    sound.packet(0)
    sound.packet(1)
    tone = np.arange(1, PACKET + 1, dtype="<i2").tobytes()
    sound.append(base64.b64encode(bytes(PACKET * 2) + tone))
    assert sound.packet(2) == tone
    assert sound.padded == sound.reconciled == PACKET
    sound.packet(3)
    sound.append(base64.b64encode(tone * 2))
    assert sound.packet(4) == sound.packet(5) == tone


def test_prompt_only_counts_game_sounds_and_preserves_every_prompt_sample():
    sound = Sound(monitor_only=True)
    tone = np.arange(1, PACKET + 1, dtype="<i2").tobytes()
    sound.prompt = tone + tone
    sound.append(base64.b64encode(tone * 3))
    assert sound.nonzero == 3 * PACKET and not sound.buffer
    assert [sound.packet(i) for i in range(3)] == [tone, tone, bytes(2 * PACKET)]


def test_capture_and_native_pointer_coordinates():
    buf = BytesIO()
    Image.new("RGB", (1280, 800), "white").save(buf, "PNG")
    assert point([1000, 1000]) == (1279, 799)
    with Image.open(BytesIO(jpeg(buf.getvalue(), (0, 0)))) as frame:
        assert frame.size == (1280, 800) and frame.format == "JPEG"


@pytest.mark.asyncio
async def test_controls_and_release():
    keyboard, mouse = AsyncMock(), AsyncMock()
    actions = Inputs(SimpleNamespace(keyboard=keyboard, mouse=mouse))
    await actions.execute({"action": "key", "keys": ["v", "cmd"]})
    assert [c.args for c in keyboard.down.await_args_list] == [("Meta",), ("v",)]
    await actions.execute({"action": "key_down", "keys": ["shift"]})
    await actions.execute({"action": "left_mouse_down", "coordinate": [0, 0]})
    with pytest.raises(Invalid):
        await actions.execute({"action": "left_mouse_down"})
    await actions.release()
    assert not actions.left and not actions.held
    mouse.up.assert_awaited_once()
    await actions.execute({"action": "scroll", "pixels": 50})
    mouse.wheel.assert_awaited_once_with(0, -50)
    await actions.execute({"action": "left_click_drag", "coordinate": [1000, 1000]})
    assert actions.cursor == (1279, 799)
    with pytest.raises(Invalid):
        await actions.execute({"action": "run_code", "text": "exit()"})


def test_ladder_validation():
    pytest.importorskip("playwright")
    from .environment import score

    rows = [
        {
            "id": "stop",
            "edition": "classic",
            "lang": "en",
            "role": "agent",
            "mode": "ladder",
            "seed": "live-01",
            "voided": False,
            "level": i,
            "score": i * 100,
        }
        for i in range(1, 6)
    ]
    report = {"average": 300, "complete": True, "valid": 5, "rounds": rows}
    assert score("stop", None, report) == {"score": 300, "maximum": 1000, "rounds": 5}
    rows[0]["voided"] = True
    with pytest.raises(ValueError):
        score("stop", None, report)


def test_no_inflated_score_on_incomplete_attempts():
    pytest.importorskip("playwright")
    from .run import summarize

    data = {task: {"score": 500, "status": "completed"} for task in TASKS}
    config = {"mode": "model", "level": None}
    assert summarize(data, config)["official_ladder_mean"] == 500
    assert summarize(data, {**config, "mode": "operator_fallback"})["official_ladder_mean"] is None
    data["cups"] = {"status": "not_started", "score": None}
    assert summarize(data, config)["official_ladder_mean"] is None


class Stub:
    """Fixed synthetic engine that exercises the actual Session state machine."""

    def __init__(self):
        self.features = 0
        self.labels = {1: 0, 2: 1}
        self.actions = [
            {"action": "screenshot"},
            {"action": "hold_key", "keys": ["a"], "time": 9},
        ]
        self.observed = []

    def hear(self, packets):
        result = []
        for _ in packets:
            self.features += 1
            index = self.labels.get(self.features, 2)
            result.append(Signal(tuple(float(index == i) for i in range(4)), 0, 0, object()))
        return result

    def prepare(self, frame):
        pass

    def decode(self, frame, job, rollback):
        self.observed.append((frame.number, job.outcome, rollback, frame.image().size))
        if self.actions:
            action = self.actions.pop(0)
            if action["action"] == "hold_key":
                # Interrupt the deliberate hold, never the setup click on a slow host.
                self.labels.update({self.features + 3: 3, self.features + 4: 1})
            return Decision("action", action=action)
        return Decision("done")

    def close(self):
        pass


def service(engine):
    async def health(_request):
        return web.json_response({"protocol": VERSION, "busy": False})

    async def socket(request):
        ws = web.WebSocketResponse(compress=False)
        await ws.prepare(request)
        await Session(ws, engine).run()
        return ws

    app = web.Application()
    app.router.add_get("/health", health)
    app.router.add_get("/v1/drive", socket)
    return TestServer(app, host="127.0.0.1")


@pytest.mark.asyncio
async def test_stream_acknowledgement_interrupt_and_cleanup():
    engine = Stub()
    page = AsyncMock()
    png = BytesIO()
    Image.new("RGB", (1280, 800), "white").save(png, "PNG")
    monitor = AsyncMock()
    monitor.send.return_value = {"data": base64.b64encode(png.getvalue()).decode()}
    drive = Drive(page, Sound(), monitor)

    async def watch():
        while not any(r["type"] == "done" for r in drive.trace):
            await asyncio.sleep(0.01)

    async with service(engine) as server, ClientSession() as client:
        url = str(server.make_url("/v1/drive"))
        await wait_ready(client, url)
        async with client.ws_connect(url) as ws:
            await asyncio.wait_for(drive.run(ws, watch), timeout=7)
    assert len(engine.observed) == 3
    assert engine.observed[1][0] > engine.observed[0][0]
    assert engine.observed[1][1] == "observed"
    assert engine.observed[2][2]
    assert drive.epoch == 1 and drive.observed == 1
    page.keyboard.down.assert_awaited_once_with("a")
    page.keyboard.up.assert_awaited_once_with("a")
    assert not drive.inputs.held


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("ARENA_OFFLINE_TEST") != "1", reason="Needs staged assets and Chromium")
async def test_real_benchmark_stop_and_stub(tmp_path):
    """Only this stub reads the public Start button's bounds to test input routing."""
    from .environment import chromium, export, finished, isolated_page, score, setup, started

    engine = Stub()
    sound = Sound()
    async with (
        chromium() as browser,
        isolated_page(browser, DEFAULT_ARENA, sound.append) as (page, errors),
    ):
        await setup(page, DEFAULT_ARENA, "stop", 1)
        box = await page.locator("#start").bounding_box()
        xy = [
            round((box[k] + box[edge] / 2) * 1000 / n)
            for k, edge, n in (("x", "width", 1279), ("y", "height", 799))
        ]
        engine.actions = [{"action": "left_click", "coordinate": xy}]
        drive = Drive(page, sound)

        async def watch():
            await started(page, "stop")
            await finished(page, "stop")

        async with (
            service(engine) as server,
            ClientSession() as client,
            client.ws_connect(str(server.make_url("/v1/drive"))) as ws,
        ):
            await asyncio.wait_for(drive.run(ws, watch), timeout=45)
        report = await export(page, "stop")
        (tmp_path / "report.json").write_text(json.dumps(report))
        assert not errors
        assert score("stop", 1, report)["rounds"] == 1
        assert drive.metrics()["acknowledgements"] == {"posted": 1}
        assert sound.nonzero > 16000 and drive.frame > 15 and drive.audio > 300
