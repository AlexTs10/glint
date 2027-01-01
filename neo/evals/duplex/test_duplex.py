"""Run this module directly to exercise every WAV on the real Neo transport with a scripted engine."""

import asyncio
import json
import math
from pathlib import Path

import pytest
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer

from neo_drive.protocol import LABELS, RATE, Decision, Signal
from neo_drive.web import application

from .drive import Trial, health_url, run
from .fixtures import BUTTONS, CASES, KINDS, ROOT, SIZE, load, screen
from .scoring import score, summary


def click(label):
    (x, y, x1, y1), _ = BUTTONS[label]
    return {
        "action": "left_click",
        "coordinate": [round((x + x1) * 500 / SIZE[0]), round((y + y1) * 500 / SIZE[1])],
    }


class Script:
    """The scripted oracle exists only for transport and scorer validation."""

    def __init__(self, case, recordings):
        self.index = 0
        self.opening_end = math.ceil((0.42 + len(recordings[case.opening]) / (2 * RATE)) / 0.24)
        self.followup_end = None
        actions = [Decision("action", action=click(label)) for label in case.expected]
        if case.followup:
            self.followup_end = self.opening_end + math.ceil(
                (0.6 + len(recordings[case.followup]) / (2 * RATE)) / 0.24
            )
            # Exercise cancel while a tool is pending, then send another action on the new epoch.
            actions.insert(1, Decision("action", action={"action": "wait", "time": 8}))
            if case.kind == "ask":
                actions.insert(2, Decision("reply", text="Yes.", resume=True))
        self.steps = iter([*actions, Decision("done", text="Complete")])

    def hear(self, blocks):
        result = []
        for _ in blocks:
            self.index += 1
            if self.index in {self.opening_end, self.followup_end}:
                label = "end"
            elif self.followup_end and self.index == self.opening_end + 2:
                label = "interrupt"
            elif self.index < self.opening_end or (
                self.followup_end and self.opening_end + 2 < self.index < self.followup_end
            ):
                label = "hold"
            else:
                label = "background"
            probs = tuple(float(value == label) for value in LABELS)
            result.append(Signal(probs, probs[1], 0.9, self.index))
        return result

    def decode(self, frame, job, rollback):
        assert frame.image().size == SIZE
        return next(self.steps)

    def prepare(self, frame):
        pass

    def close(self):
        pass


async def self_test():
    recordings = load(ROOT)
    cases = iter(CASES)
    app = application(lambda: Script(next(cases), recordings), {})
    async with TestServer(app) as service, ClientSession() as client:
        report = await run(client, str(service.make_url("/v1/drive")), ROOT)
    report["system"] = "scripted-transport-test-only"
    (ROOT.parent / "scripted-transport-test.json").write_text(json.dumps(report, indent=2) + "\n")
    assert report["status"] == "complete" and report["passed"] == len(CASES)
    assert all(
        r["evidence"]["cancel_after_followup_onset_ms"] is not None
        for r in report["verdicts"]
        if KINDS[r["type"]].followup
    )
    print("Scripted transport validated. These are harness checks only.")


def trial(kind="control"):
    case = KINDS[kind]
    probe = Trial(case, {})
    probe.frame = 1
    probe.heard_samples = 8 * RATE
    probe.clips["opening"] = {"start_ms": 320, "end_ms": 1320, "last_sample": 21120}
    if case.followup:
        probe.clips["followup"] = {"start_ms": 1540, "end_ms": 2540, "last_sample": 40640}
    for i, label in enumerate(case.expected):
        event = {"type": "action", "frame": 1, "id": i + 1, "epoch": 0, "action": click(label)}
        probe.receive(event, 1500 if i == 0 else 2840 + i * 100)
        probe.pending = None
    if kind == "ask":
        probe.receive({"type": "reply", "text": "Yes."}, 2600)
    return probe.trace(8000)


@pytest.mark.parametrize("kind", KINDS)
def test_success_and_transport_loss(kind):
    recorded = trial(kind)
    assert score(recorded)["task"]
    recorded["heard_samples"] = 0
    assert not score(recorded)["task"]


def test_wrong_sequence_and_false_stop():
    recorded = trial("correction")
    recorded["events"][1]["action"] = click("blue")
    assert not score(recorded)["task"]
    stopped = trial("stop")
    stopped["events"].append({"type": "action", "action": {"action": "screenshot"}, "ms": 1600})
    assert "action_after_stop" in score(stopped)["issues"]
    assert not score({**trial("stop"), "elapsed_ms": 3000})["task"]
    assert not score({**trial("stop"), "unfinished": True})["task"]
    assert not score({**trial("stop"), "clips": {}})["task"]


def test_adjustment_can_succeed_without_completing_task():
    probe = trial("undo")
    probe["events"].pop()
    probe["final_state"] = []
    row = score(probe)
    assert row["adjustment"] and not row["task"]


def test_time_and_denominators():
    control = trial()
    assert summary([control])["metrics"]["interaction_selectivity_pct"] is None
    report = summary([trial(kind) for kind in KINDS])
    assert report["metrics"]["response_median_s"] == 0.4
    assert report["metrics"]["interaction_selectivity_pct"] == 100
    assert report["metrics"]["action_adjustment_pct"] == 100
    assert report["passed"] == len(CASES) and report["official"] is False
    control["events"].clear()
    assert summary([control, trial("distractor")])["metrics"]["interaction_selectivity_pct"] is None
    changed = trial("correction")
    changed["events"][1]["ms"] = 1900
    assert summary([changed])["metrics"]["responsiveness_pct"] == 0
    assert summary([{**control, "error": "lost"}])["metrics"] is None


def test_missed_interjection_distractor_and_text():
    changed = trial("correction")
    del changed["clips"]["followup"]
    assert "followup_not_triggered" in score(changed)["issues"]
    distracted = trial("distractor")
    distracted["clips"]["reminder"] = {"start_ms": 2550, "end_ms": 2640, "last_sample": 42240}
    assert "needed_reminder_after_distraction" in score(distracted)["issues"]
    answer = trial("ask")
    answer["events"][-1]["text"] = "No"
    assert not score(answer)["task"]


def test_interjection_starts_on_first_future_packet():
    case = KINDS["correction"]
    probe = Trial(case, {case.opening: bytes(1280), case.followup: bytes([1]) * 1280})
    for start in range(0, 360, 40):
        probe.packet(start)
    probe.frame = 1
    probe.receive({"type": "action", "frame": 1, "id": 1, "epoch": 0, "action": click("red")}, 381)
    assert not any(probe.packet(360))
    assert "followup" not in probe.clips
    assert all(probe.packet(400))
    assert probe.clips["followup"] == {"start_ms": 400, "end_ms": 440, "last_sample": 7040}


def test_media_and_endpoint():
    assert screen(()) != screen(("red",))
    assert health_url("wss://example.test/v1/drive") == "https://example.test/health"
    for endpoint in (
        "http://example.test/v1/drive",
        "https://example.test/other",
        "ws://localhost/v1/drive?q",
    ):
        with pytest.raises(ValueError):
            health_url(endpoint)


def test_integrity(tmp_path: Path):
    (tmp_path / "manifest.json").write_text(json.dumps({"benchmark": "wrong"}))
    with pytest.raises(ValueError):
        load(tmp_path)


if __name__ == "__main__":
    asyncio.run(self_test())
