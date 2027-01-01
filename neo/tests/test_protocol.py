from pathlib import Path

import numpy as np
import pytest

from neo_drive import training
from neo_drive.fixtures import tool_body
from neo_drive.install import integrate
from neo_drive.protocol import HEADER, Invalid, parse_output, unpack, validate_action


def test_native_shortcut():
    output = parse_output(tool_body(["cmd", "space"]), (1280, 720))
    assert output.action == {"action": "key", "keys": ["cmd", "space"]}
    assert parse_output("Hello", (100, 100)).text == "Hello"
    assert parse_output(
        "<tool_call><function=reply><parameter=text>Hi</parameter>"
        "<parameter=continue_previous_task>true</parameter></function></tool_call>",
        (1280, 720),
    ).resume


@pytest.mark.parametrize(
    "output",
    [
        tool_body(["cmd"]),
        tool_body(["['cmd", "space']"]),
        tool_body(["cmd+space"]),
        tool_body(["cmd", " "]),
        tool_body(["cmd", "x"]) * 2,
        tool_body(["cmd", "x"]).replace("computer_use", "shell"),
        "<think>" + tool_body(["x"]) + "</think>OK",
        tool_body(["x"]).replace('["x"]', "['cmd', 'x']"),
        tool_body(["x"])[:-5],
        tool_body(["x"]).replace("</function>", "<parameter=keys>[]</parameter></function>"),
    ],
)
def test_bad_calls(output):
    with pytest.raises(Invalid):
        parse_output(output, (100, 100))


@pytest.mark.parametrize(
    "args",
    [
        {"action": "type", "text": ""},
        {"action": "scroll", "pixels": True},
        {"action": "wait", "time": float("inf")},
        {"action": "wait", "time": float("nan")},
        {"action": "key", "keys": "ctrl+enter"},
        {"action": "hold_key", "keys": ["shift"]},
        {"action": "left_click", "coordinate": [10, 1001]},
        {"action": "screenshot", "command": "ignored"},
        {"action": "run_script"},
    ],
)
def test_bad_action(args):
    with pytest.raises(Invalid):
        validate_action(args, (100, 100))


def test_ultrawide():
    assert validate_action({"action": "left_click", "coordinate": [0, 500]}, (1920, 810))["coordinate"] == [
        0,
        500,
    ]
    with pytest.raises(Invalid):
        validate_action({"action": "left_click", "coordinate": [500, 5]}, (1920, 810))


def test_sequences():
    counters = {}
    unpack(HEADER.pack(b"A", 1) + bytes(8), counters)
    for packet in [
        HEADER.pack(b"A", 1) + bytes(8),
        HEADER.pack(b"A", 2) + bytes(3),
        HEADER.pack(b"A", 3) + bytes(8),
        HEADER.pack(b"F", 1) + bytes(40),
    ]:
        with pytest.raises(Invalid):
            unpack(packet, counters)


def test_train_and_restore_native_head(tmp_path):
    z = np.eye(512, dtype=np.float32)[:3]
    x = np.tile(z, (16, 1))
    w = np.zeros((4, 512), np.float32)
    b = np.zeros(4, np.float32)
    h = training.fit_duplex(x, [0, 1, 2] * 16, [3, 1, 2] * 16, (w, b))
    path = tmp_path / "test.npz"
    training.save(path, h)
    fitted = training.load(path)
    assert np.argmax(training.logits(z, fitted), 1).tolist() == [0, 1, 2]
    assert np.argmax(training.logits(z, fitted, True), 1).tolist() == [3, 1, 2]
    for wrong in [np.zeros((4, 513)), np.full((4, 512), np.nan)]:
        training.save(path, {**h, "weight": wrong})
        with pytest.raises(ValueError):
            training.load(path)


def test_pinned_server():
    path = Path(__file__).resolve().parents[3] / "skydive-neo-upstream/oss/server/live_server.py"
    if not path.exists():
        pytest.skip("No pinned upstream checkout next to glint")
    integrated = integrate(path.read_text())
    assert "class DriveHarness" in integrated
    with pytest.raises(ValueError):
        integrate(integrated)
