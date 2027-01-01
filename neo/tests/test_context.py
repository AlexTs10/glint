"""Intent checks see the actual conversation. Even valid tool actions cannot pass a check."""

from types import SimpleNamespace

import pytest

from neo_drive.backend import Request, Task
from neo_drive.controller import Controller
from neo_drive.native import DriveMixin, Engine, directive
from neo_drive.protocol import RESOLUTIONS, Decision, Invalid, parse_output


def reply(text, proceed="false"):
    return (
        f"<tool_call><function=reply><parameter=text>{text}</parameter>"
        f"<parameter=continue_previous_task>{proceed}</parameter></function></tool_call>"
    )


@pytest.mark.parametrize("word", RESOLUTIONS)
def test_intent_is_a_complete_public_reply_and_has_no_authority_in_a_normal_turn(word):
    output = "Action: Reply to the user.\n" + reply(word)
    choice = parse_output(output, (100, 100), contextual=True)
    assert choice == Decision("resolved", word)
    with pytest.raises(Invalid):
        choice.validate()
    assert parse_output(output, (100, 100)) == Decision("reply", word)


@pytest.mark.parametrize(
    "output",
    [
        "request",
        "Action: Click." + reply("request"),
        reply("resume", "true"),
        reply("request") + reply("stop"),
        reply("resume the task"),
        reply("resume").replace("<parameter=continue_previous_task>false</parameter>", ""),
        "<tool_call><function=computer_use><parameter=action>screenshot</parameter></function></tool_call>",
    ],
)
def test_no_free_text_continuations_or_desktop_tools_during_review(output):
    with pytest.raises(Invalid):
        parse_output(output, (100, 100), contextual=True)


class Base:
    def _get_turn0_tail(self, session):
        return ["normal tail"]

    def _build_unchanged_screen_suffix(self, session, pixels):
        return [], ""


class Harness(DriveMixin, Base):
    """Replace tensor operations only. Run the same prompt hooks as the pinned live server."""

    def __init__(self, outputs):
        self.outputs = iter(outputs)
        self.active_session = SimpleNamespace(turn0_ready=False, step_count=0)
        self.seen = []

    def _tok_dt(self, text):
        return [text]

    def step_live(self, **kw):
        session = self.active_session
        if session.turn0_ready:
            tokens, _ = self._build_unchanged_screen_suffix(session, None)
        else:
            tokens = self._get_turn0_tail(session)
        self.seen.append((kw, "".join(tokens)))
        session.step_count += 1
        session.turn0_ready = True
        return {"raw_output": next(self.outputs)}

    def flush_pending_session_commit(self, sid):
        pass


def frame(number):
    return SimpleNamespace(
        image=lambda: SimpleNamespace(size=(100, 100), width=100, height=100), number=number, jpeg=b"pixels"
    )


def test_first_turn_review_sees_voice_and_latest_frame_once_and_does_not_leak():
    h = Harness([reply("request"), "Done", "OK"])
    engine = Engine(h, None)
    engine.prepared = frame(3)
    state = Controller()
    state.submit((1, 2), contextual=True)
    resolution = engine._decode(frame(4), *state.begin())
    assert state.resolve(resolution) == "request"
    assert not state.pending
    assert h.seen[0][0]["audio_wav"].chunks == (1, 2)
    assert h.seen[0][0]["frame_id"] == "4" and h.seen[0][0]["screenshot"] is not None
    assert "no unfinished task" in h.seen[0][1] and "continue_previous_task=false" in h.seen[0][1]
    assert not h.active_session._last_tool_was_reply and not h.drive_directive
    engine.prepared = frame(4)
    state.finish(engine._decode(frame(5), *state.begin()), 5)
    assert h.seen[1][0]["audio_wav"] is None and h.seen[1][0]["frame_id"] == "5"
    assert "latest spoken request" in h.seen[1][1]
    assert "Choose one word" not in h.seen[1][1]
    state.submit((3, 4))
    state.finish(engine._decode(frame(6), *state.begin()), 6)
    assert h.seen[2][1] == "" and not h.drive_directive


def test_receipt_and_task_are_visible_without_echoing_typed_content_or_leaking_controls():
    h = Harness([reply("resume"), "Done", reply("oops")])
    h.active_session.turn0_ready = True
    engine = Engine(h, None)
    task = Task((1, 2), steps=3, last_action={"action": "type", "text": "PRIVATE"}, status="posted")
    job = Request((7, 8), outcome="posted", mode="context", task=task)
    assert engine._decode(frame(8), job, False).text == "resume"
    _, prompt = h.seen[0]
    assert "3 acknowledged" in prompt and "type (posted)" in prompt and "PRIVATE" not in prompt
    assert "macOS input status: posted" in prompt and "Choose one word" in prompt
    engine._decode(frame(9), Request(None, task=task, mode="resume"), False)
    assert "Resume the unfinished task" in h.seen[1][1]
    with pytest.raises(Invalid):
        engine._decode(frame(10), job, False)
    assert not h.drive_directive
    assert directive(Request((9,), task=task)) == ""


def test_receipt_racing_an_intent_check_never_converts_it_into_an_input_request():
    state = Controller()
    state.submit((1, 2))
    state.begin()
    state.finish(Decision("action", action={"action": "screenshot"}), 1)
    state.interrupt()
    state.submit((3, 4), contextual=True)
    state.begin()
    assert state.ack({"type": "result", "id": 1, "frame": 1, "epoch": 0, "status": "posted"})
    assert not state.decoding and not state.pending
    newer, rollback = state.begin()
    assert newer.mode == "context" and newer.voice == (3, 4) and rollback
    assert newer.task.goal == (1, 2) and newer.outcome == "posted"
    state.resolve(Decision("resolved", "pause"))
    assert not state.busy and state.task.steps == 1


def test_an_interrupted_check_never_parks_its_voice_as_a_new_goal():
    state = Controller()
    state.submit((1, 2), contextual=True)
    state.interrupt()
    assert not state.task
    state.submit((3, 4), contextual=True)
    state.begin()
    state.interrupt()
    assert not state.task
    state.submit((5, 6), contextual=True)
    state.begin()
    with pytest.raises(Invalid):
        state.finish(Decision("action", action={"action": "screenshot"}), 7)
    assert state.resolve(Decision("resolved", "resume")) == "pause"
    assert state.reset and not state.busy and state.task is None


def test_first_malformed_check_cannot_destroy_or_restore_unapproved_speech():
    class FirstStep(Harness):
        def _rollback_unexecuted_gui_step(self, session, step):
            return False

        def create_session(self, **kw):
            self.active_session = SimpleNamespace(turn0_ready=False, step_count=0)

    h = FirstStep([reply("invalid"), reply("resume")])
    engine = Engine(h, None)
    state = Controller()
    state.park((1, 2))
    state.submit((3, 4), contextual=True)
    with pytest.raises(Invalid):
        engine._decode(frame(1), *state.begin())
    state.reject()
    state.submit((5, 6), contextual=True)
    assert engine._decode(frame(2), *state.begin()).text == "resume"
    assert h.seen[0][0]["audio_wav"].chunks == (1, 2, 3, 4)
    assert h.seen[1][0]["audio_wav"].chunks == (1, 2, 5, 6)
