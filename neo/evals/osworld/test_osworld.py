"""Loopback tests use the real Drive server session with no OS input."""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
from PIL import Image

from neo_drive.protocol import Decision, Signal
from neo_drive.session import Session

from .__main__ import save, select
from .drive import run
from .feedback import HASHES, pinned
from .office import Office, require_isolated, shortcut
from .prepare import CALC, IMPRESS, ROOT, inventory
from .scoring import reward


def test_feedback_probe_rejects_modified_source_before_import(tmp_path):
    server = tmp_path / "oss/server"
    server.mkdir(parents=True)
    for name in HASHES:
        (server / name).write_text("raise AssertionError('must never be imported')")
    with pytest.raises(ValueError, match="must match"):
        pinned(tmp_path)


class Engine:
    def __init__(self):
        self.heard = 0
        self.frames = []
        self.closed = False

    def hear(self, blocks):
        output = []
        for _ in blocks:
            self.heard += 1
            index = min(self.heard - 1, 2)
            output.append(Signal(tuple(float(j == index) for j in range(4)), 0.95, 1, None))
        return output

    def prepare(self, _frame):
        pass

    def decode(self, frame, job, _rollback):
        self.frames.append((frame.image().getpixel((0, 0))[0], job.outcome))
        if job.voice:
            return Decision("action", action={"action": "key", "keys": ["ctrl", "s"]})
        return Decision("done", "Complete")

    def close(self):
        self.closed = True


class DesktopFixture:
    size = (64, 64)

    def __init__(self):
        self.received = []

    def observe(self):
        data = io.BytesIO()
        Image.new("RGB", self.size, "white" if self.received else "black").save(data, format="JPEG")
        return data.getvalue()

    def apply(self, action):
        self.received.append(action)
        return "posted"


@pytest.mark.asyncio
async def test_real_drive_handshake_pcm_action_fresh_frame_and_done():
    desktop, engine = DesktopFixture(), Engine()

    async def drive(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await Session(ws, engine).run()
        return ws

    app = web.Application()
    app.router.add_get("/v1/drive", drive)
    async with TestServer(app) as server, ClientSession() as client:
        value = await run(client, str(server.make_url("/v1/drive")), desktop, bytes(16000), seconds=6)
    assert value["stop"] == "done"
    assert engine.frames == [(0, ""), (255, "posted")]
    assert desktop.received == [{"action": "key", "keys": ["ctrl", "s"]}]
    assert value["steps"] == 1
    assert engine.closed
    assert value["events"][0]["unchanged_capture"] is False
    assert "same_input" not in value["events"][0]


@pytest.mark.asyncio
async def test_same_input_and_unchanged_observation_are_independent():
    class Repeats(Engine):
        def decode(self, frame, job, _rollback):
            self.frames.append(frame.number)
            if len(self.frames) == 4:
                return Decision("done", "Complete")
            return Decision(
                "action", action={"action": "key", "keys": ["ctrl", "s" if len(self.frames) < 3 else "z"]}
            )

    async def drive(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await Session(ws, Repeats()).run()
        return ws

    app = web.Application()
    app.router.add_get("/v1/drive", drive)
    async with TestServer(app) as server, ClientSession() as client:
        value = await run(
            client, str(server.make_url("/v1/drive")), DesktopFixture(), bytes(16000), seconds=6
        )
    posts = [e for e in value["events"] if e.get("status") == "posted"]
    assert [r.get("same_input") for r in posts] == [None, True, False]
    assert [r["unchanged_capture"] for r in posts] == [False, True, True]
    assert "ctrl" not in repr(posts)


def test_reject_inherited_or_mac_desktop(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(RuntimeError, match="headless Linux"):
        require_isolated()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":10")
    with pytest.raises(RuntimeError, match="headless Linux"):
        require_isolated()


def test_key_routing_and_coordinates(monkeypatch):
    assert shortcut(["Command", "s"]) == "ctrl+s"
    assert shortcut(["Alt", "Tab"]) is None
    assert shortcut(["Shift", "Super", "r"]) is None
    assert shortcut(["control", "alt", "t"]) is None
    assert shortcut(["ctrl", "a", "s"]) is None
    calls = []
    office = object.__new__(Office)
    office.held = set()
    monkeypatch.setattr(office, "xdo", lambda *args, **kw: calls.append((args, kw)))
    assert office.apply({"action": "double_click", "coordinate": [0, 1000]}) == "posted"
    assert calls[0] == (("mousemove", 0, 1079), {})
    assert office.apply({"action": "type", "text": "a+b = 2"}) == "posted"
    assert calls[-1][1] == {"stdin": b"a+b = 2"}
    assert office.apply({"action": "key_down", "keys": ["ctrl"]}) == "posted"
    assert office.apply({"action": "key", "keys": ["alt", "t"]}) == "failed"
    assert office.apply({"action": "key", "keys": ["s"]}) == "posted"
    assert office.apply({"action": "key_up", "keys": ["ctrl"]}) == "posted"
    assert office.apply({"action": "key_up", "keys": ["ctrl"]}) == "failed"


def test_skip_denominators_and_task_selection(tmp_path):
    a = {"id": "aa", "metric": "compare_table", "domain": "libreoffice_calc"}
    b = {"id": "bb", "metric": "compare_table", "domain": "libreoffice_calc"}
    c = {"id": "cc", "metric": "compare_pptx_files", "domain": "libreoffice_impress"}
    d = {"id": "dd", "metric": "compare_document", "domain": "libreoffice_writer"}
    assert select([d, a, b, c], [], None) == [a, c, d, b]
    assert select([a, b, c], [], 2) == [a, c]
    assert select([a, b, c], ["bb"], None) == [b]
    with pytest.raises(ValueError):
        select([a, b, c], ["unknown"], 1)
    args = SimpleNamespace(steps=20, seconds=60, out=tmp_path / "report.json")
    save(args, [{"reward": 0.25}, {"error": "setup"}], 54, 2)
    result = json.loads(args.out.read_text())
    assert result["reference_count"] == 361 and result["outside_subset"] == 307
    assert result["scored"] == result["errors"] == 1
    assert result["unscored"] == 360 and result["mean_reward_scored_subset"] == 0.25


def test_independent_scorer_preserves_fractional_rewards():
    row = {"metric": "compare_table", "options": {"rules": ["sheet_data"]}}
    metrics = {"compare_table": lambda result, ref, rules: 0.25 if rules == ["sheet_data"] else 0}
    assert reward(metrics, row, Path("unchanged.xlsx"), Path("reference.xlsx")) == 0.25
    with pytest.raises(ValueError):
        reward({"compare_table": lambda *a, **k: float("nan")}, row, Path("a"), Path("b"))


def test_real_historical_manifest_when_available():
    if not (ROOT / "matched361.json").exists() or not (ROOT / "logs/scores.csv").exists():
        pytest.skip("Offline cache not prepared")
    rows = inventory(ROOT)
    assert len({r["id"] for r in rows}) == 361
    assert sum(r["in_matched64"] for r in rows) == 64
    assert {r["id"][:8] for r in rows if r["status"] == "eligible"} == set(CALC + IMPRESS)


def test_relay_allows_only_explicit_local_drive():
    from .local import model_port

    assert model_port("http://127.0.0.1:18710/v1/drive") == 18710
    for target in (
        "https://example.com:443/v1/drive",
        "http://127.0.0.1:18710/other",
        "http://127.0.0.1:18710/v1/drive?extra=1",
    ):
        with pytest.raises(ValueError):
            model_port(target)


def test_half_close_and_large_packets_on_reused_relay():
    import socket
    from concurrent.futures import ThreadPoolExecutor

    from .relay import CHUNK, pipe

    a, b = socket.socketpair()
    with (
        a,
        b,
        a.makefile("rb") as r1,
        a.makefile("wb") as w1,
        b.makefile("rb") as r2,
        b.makefile("wb") as w2,
    ):
        for i in [3, 5]:
            left, inner_left = socket.socketpair()
            right, inner_right = socket.socketpair()
            with left, right, inner_left, inner_right, ThreadPoolExecutor(max_workers=3) as pool:
                for sock in (left, right, inner_left, inner_right, a, b):
                    sock.settimeout(4)
                tx = pool.submit(pipe, inner_left, r1, w1)
                rx = pool.submit(pipe, inner_right, r2, w2)
                packet = bytes([i]) * (CHUNK + 2000)
                with right.makefile("rb") as stream:
                    result = pool.submit(stream.read)
                    left.sendall(packet)
                    left.shutdown(socket.SHUT_WR)
                    assert result.result(timeout=3) == packet
                right.sendall(b"ack")
                right.shutdown(socket.SHUT_WR)
                with left.makefile("rb") as stream:
                    assert stream.read() == b"ack"
                tx.result(timeout=3)
                rx.result(timeout=3)


def test_audit_fixture_counts_when_available():
    from .audit import audit

    if not all(
        (ROOT / name).is_file()
        for name in (
            "matched361.json",
            "logs/scores.csv",
            "v2/benchmark_releases/osworld-v2.1.json",
            "v2/benchmark_releases/osworld-v2.1.task_hashes.json",
        )
    ):
        pytest.skip("Offline cache not prepared")
    report = audit(ROOT, ROOT / "v2/evaluation_examples/task_class")
    assert report["osworld_2_1"]["expected"] == 108
    assert report["verified"]["matched64"] == 64
    runs = report["verified"]["published_runs"]
    assert len(runs) == 8
    assert runs["Skydive-Neo-OSS-361-100"]["mean_reward"] == pytest.approx(0.48116084)


def test_fixture_bundle_allowlist_when_available():
    from .local import files

    if not (ROOT / "bundle/manifest.json").is_file():
        pytest.skip("Offline cache not prepared")
    staged = list(files())
    assert len(set(staged)) == len(staged)
    assert all(f.is_file() and not f.is_symlink() for f in staged)
    assert all(
        f.suffix in {".json", ".xlsx", ".pptx", ".wav", ".py"} or f.name == "LICENSE" for f in staged
    )
    assert len([f for f in staged if f.suffix == ".wav"]) == 54


@pytest.mark.asyncio
async def test_first_audio_packet_follows_first_40ms():
    import time

    from neo_drive.protocol import HEADER, VERSION

    timings = []

    async def drive(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        before = time.monotonic()
        await ws.send_json({"type": "ready", "protocol": VERSION})
        async for message in ws:
            stream, _ = HEADER.unpack_from(message.data)
            if stream == b"A":
                timings.append(time.monotonic() - before)
                if len(timings) == 2:
                    await ws.send_json({"type": "done"})
                    break
        return ws

    app = web.Application()
    app.router.add_get("/v1/drive", drive)
    async with TestServer(app) as server, ClientSession() as client:
        value = await run(
            client, str(server.make_url("/v1/drive")), DesktopFixture(), bytes(2560), seconds=4
        )
    assert value["stop"] == "done"
    assert value["first_action_after_speech_ms"] is None
    assert timings[0] >= 0.038 and timings[1] >= 0.078


@pytest.mark.parametrize("open_file", [True, False])
def test_evaluator_save_open_only(tmp_path, monkeypatch, open_file):
    import subprocess

    office = object.__new__(Office)
    office.document = tmp_path / "source.xlsx"
    office.held = set()
    office.window = 77
    office.document.write_bytes(b"on disk")
    output = tmp_path / "result.xlsx"
    calls = []

    def xdo(*args):
        calls.append(args)
        if args[0] == "getwindowname" and not open_file:
            raise subprocess.CalledProcessError(1, ["xdotool"])
        return office.document.name if open_file else ""

    monkeypatch.setattr(office, "xdo", xdo)
    monkeypatch.setattr("evals.osworld.office.time.sleep", lambda _: None)
    assert office.finish(output) is open_file
    assert (("key", "--clearmodifiers", "ctrl+s") in calls) is open_file
    assert output.read_bytes() == b"on disk"
