import json
import subprocess
from types import SimpleNamespace

from evals.screenspot import native
from evals.screenspot.gemma import board_choice
from evals.screenspot.gemma import parse as gemma_point
from evals.screenspot.local import parse
from neo_drive.fixtures import _render_audio
from neo_drive.protocol import Decision


def segment(*labels):
    return native.first_segment(SimpleNamespace(label=label) for label in labels)


def test_native_ear_uses_two_prior_blocks_and_the_first_end():
    assert segment("end", "background", "background", "hold", "background", "end", "hold", "end") == (1, 6)
    assert segment("interrupt", "end") == (0, 2)
    assert segment("end", "background") is None
    assert segment("hold", "hold", "background") is None


def test_native_points_require_a_click():
    click = {"action": "left_click", "coordinate": [440, 235]}
    assert native.project(Decision("action", action=click))["point"] == [440, 235]
    move = dict(click, action="mouse_move")
    assert "point" not in native.project(Decision("action", action=move))
    assert native.project(Decision("reply", text="Click [100, 200]")) == {"status": "reply"}


def test_spoken_missed_endpoint_remains_a_miss(monkeypatch):
    signals = [SimpleNamespace(label=v) for v in ("background", "hold", "background", "background")]
    monkeypatch.setattr(native, "extract", lambda *_: (signals, (0, 3)))
    decode = native.decode

    def fake(h, f, s, span):
        if span is None:
            return decode(h, f, s, span)
        assert span == (0, 3)
        return {"status": "left_click", "point": [10, 20]}

    monkeypatch.setattr(native, "decode", fake)
    result = native.spoken(None, None, b"")
    assert result["voice"]["status"] == "no_turn"
    assert result["voice-boundary"]["point"] == [10, 20]


def test_paired_uses_one_recording_per_pair_and_alternates_edges(tmp_path, monkeypatch):
    from evals.screenspot import paired
    from evals.screenspot.score import read

    calls = []
    heard = []
    tasks = [{"id": uid, "instruction": uid.upper()} for uid in ("a", "b")]
    (tmp_path / "tasks.json").write_text(json.dumps({"tasks": tasks, "media_sha256": "abc"}))
    for task in tasks:
        uid = task["id"]
        (tmp_path / (uid + ".pcm")).write_bytes(uid.encode())
        for edge in paired.EDGES:
            path = tmp_path / f"{uid}-{edge}.jpg"
            path.write_bytes(path.stem.encode())

    def extract(h, buf, *, observer):
        heard.append(buf)
        observer(h, {}, [], buf)
        return buf, (0, 3)

    def decode(h, frame, signals, span):
        assert span == (0, 3)
        assert frame.jpeg.startswith(signals)
        calls.append(frame.jpeg)
        return {"status": "reply"}

    def written(h, frame, instruction):
        assert frame.jpeg.startswith(instruction.lower().encode())
        calls.append(frame.jpeg)
        return {"status": "wait"}

    for key, value in {
        "N": 2,
        "INPUT": tmp_path,
        "extract": extract,
        "decode": decode,
        "written": written,
        "memory": lambda: [1, 2],
        "record": lambda *args, path, uid: path.open("a").write(uid),
    }.items():
        monkeypatch.setattr(paired, key, value)
    monkeypatch.setenv("NEO_EVALUATE_QUANT", "int4")
    monkeypatch.setenv("OSWORLD_PURE_TEXT", "0")
    monkeypatch.setenv("OSWORLD_REASONING_EFFORT", "high")
    status = paired.run(SimpleNamespace(), tmp_path, paired.time.monotonic() + 60)
    assert (tmp_path / "readouts.jsonl").read_text() == "ab"
    assert heard == [b"a", b"b"]
    assert calls == [b"a-1280", b"a-1920", b"b-1920", b"b-1280"] * 2
    assert status["counts"] == {"fixed": 2, "text": 2}
    for mode in ("fixed", "text"):
        for edge in paired.EDGES:
            rows = read(tmp_path / f"{mode}-{edge}.jsonl")
            assert [r["second"] for r in rows] == [edge == 1920, edge == 1280]
            assert all(r["variant"] == f"int4-{mode}-{edge}" for r in rows)


def test_parse_mlx_only_accepts_one_valid_action():
    def tool(point):
        data = {"name": "computer_use", "arguments": {"action": "left_click", "coordinate": point}}
        return "<tool_call>" + json.dumps(data) + "</tool_call>"

    valid = tool([0, 1000])
    assert parse(valid)["point"] == [0, 1000]
    for line in (valid + valid, "[50, 50]", tool([True, 123]), tool([10, -1]), tool([1001, 0])):
        assert "point" not in parse(line)


def test_gemma_board_distinguishes_abstention_from_invalid_location():
    case = {"name": "control", "repeat": 0}
    pred = gemma_point("[670,295]")
    assert pred["point"] == [295, 670]
    assert board_choice(pred, case)["match"]
    assert not board_choice(pred, dict(case, repeat=1))["match"]
    wait = dict(case, name="warning")
    assert board_choice(gemma_point("null"), wait)["match"]
    for text in ("[500,499]", "[1,2,3]", "no", "[6, false]", "[9,4] [0,1]"):
        assert not board_choice(gemma_point(text), wait)["match"]


def test_fixture_timeout_cleans_up_only_unfinished_output(tmp_path, monkeypatch):
    path = tmp_path / "fake"
    attempts = []

    def delayed(cmd, **kwargs):
        assert not path.exists()
        attempts.append(cmd)
        if len(attempts) == 1:
            path.write_bytes(b"partial")
            raise subprocess.TimeoutExpired(cmd, 30)
        path.write_bytes(b"complete")

    monkeypatch.setattr(subprocess, "run", delayed)
    _render_audio(["fake-say"], path)
    assert len(attempts) == 2 and path.read_bytes() == b"complete"


def test_volume_snapshot_skips_incomplete_records(tmp_path, monkeypatch):
    from evals import cloud

    inputs = {
        "/abc/broken.json": b'{"a":1' + bytes(3),
        "/abc/predictions.jsonl": b'{"a": 1}\n{',
        "/abc/scores.json": b'{"score": 1}',
        "/abc/media.png": b"image",
        "/abc/../bad.json": b'{"score": 99}',
    }

    class FakeVolume:
        def listdir(self, *_a, **_kw):
            return [SimpleNamespace(path=p) for p in inputs]

        def read_file(self, path):
            yield inputs[path]

    monkeypatch.setattr(cloud, "HERE", tmp_path)
    cloud.collect("abc", FakeVolume())
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["scores.json"]
