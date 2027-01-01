"""State transitions and the native adapter. No network or desktop."""

from types import SimpleNamespace

import pytest

from neo_drive.backend import Request, Task
from neo_drive.controller import Controller
from neo_drive.native import Engine
from neo_drive.protocol import LABELS, Decision, Invalid, Signal, idle_stream, parse_output

CLICK = Decision("action", action={"action": "left_click", "coordinate": [400, 200]})
DONE = Decision("done", "Stopped")
RESUME = Decision("reply", "Answer", resume=True)


def ack(controller, issued, status="posted"):
    return controller.ack(
        {
            "type": "result",
            "id": issued.serial,
            "epoch": issued.epoch,
            "frame": issued.frame,
            "status": status,
        }
    )


def start():
    state = Controller()
    state.submit((1, 2))
    job, rollback = state.begin()
    assert job.task is None and not rollback
    return state


@pytest.mark.parametrize("stage", ["queued", "decoding", "sent", "acknowledged", "continuing"])
def test_resume_preserves_the_original_goal_without_reissuing_a_pending_action(stage):
    state = Controller()
    state.submit((1, 2))
    if stage != "queued":
        state.begin()
    if stage in ("sent", "acknowledged", "continuing"):
        state.finish(CLICK, 1)
    if stage in ("acknowledged", "continuing"):
        ack(state, state.pending)
    if stage == "continuing":
        state.begin()
    state.interrupt()
    assert not state.busy
    state.submit((3, 4))
    correction, rollback = state.begin()
    assert correction.voice == (3, 4) and correction.task.goal == (1, 2)
    assert rollback == (stage in ("sent", "decoding", "continuing"))
    assert correction.interrupted == {
        "queued": "queued",
        "sent": "unconfirmed",
        "decoding": "withheld",
        "continuing": "withheld",
    }.get(stage, "")
    if stage in ("acknowledged", "continuing"):
        assert correction.outcome == "posted"
        assert correction.task.last_action == CLICK.action
    state.finish(RESUME, 2)
    assert not state.pending
    resumed, rollback = state.begin()
    assert not rollback and not resumed.voice and not resumed.outcome
    assert resumed.task == correction.task
    state.finish(DONE, 3)
    assert not state.busy and state.task is None


@pytest.mark.parametrize("decision", [DONE, Decision("reply", "All right")])
def test_final_turn_and_idle_continuation_do_not_restart_a_task(decision):
    state = start()
    state.interrupt()
    state.submit((3, 4))
    state.begin()
    state.finish(decision, 2)
    assert not state.busy and state.task is None
    state.submit((5, 6))
    assert state.begin()[0].task is None
    state.finish(RESUME, 3)
    assert not state.busy and state.task is None


def test_explicit_question_waits_for_a_real_answer():
    state = start()
    question = parse_output(
        "<tool_call><function=computer_use><parameter=action>call_user</parameter>"
        "<parameter=text>Which file?</parameter></function></tool_call>",
        (1280, 720),
    )
    state.finish(question, 1)
    assert question.awaiting_user and not state.busy
    state.submit((3, 4))
    assert state.begin()[0].task.goal == (1, 2)
    state.finish(CLICK, 2)
    ack(state, state.pending)
    followup, _ = state.begin()
    assert followup.task.instruction == (3, 4)
    assert followup.task.goal == (1, 2)
    assert followup.task.steps == 1
    state.finish(DONE, 3)
    assert state.task is None


def test_reply_cannot_resume_itself_forever():
    state = start()
    state.finish(CLICK, 1)
    ack(state, state.pending)
    state.begin()
    state.finish(RESUME, 2)
    assert state.request is not None
    state.begin()
    state.finish(RESUME, 3)
    assert not state.busy


@pytest.mark.parametrize("status", ["posted", "observed", "failed"])
def test_receipt_crosses_interruption_without_resuming_the_cancelled_action(status):
    state = start()
    state.finish(CLICK, 1)
    earlier = state.pending
    state.interrupt()
    assert ack(state, earlier, status)
    assert not ack(state, earlier, status)
    assert state.observed == 1 and not state.busy
    state.submit((3, 4))
    job, rollback = state.begin()
    assert job.outcome == job.task.status == status and not rollback
    state.finish(DONE, 2)
    assert not state.busy


def test_late_receipt_invalidates_an_unissued_correction_not_the_original_goal():
    state = start()
    state.finish(CLICK, 1)
    earlier = state.pending
    state.interrupt()
    state.submit((3, 4))
    current = state.begin()[0]
    assert current.interrupted == "unconfirmed"
    assert ack(state, earlier)
    assert state.epoch == 2 and state.decoding is None and not state.pending
    updated, rollback = state.begin()
    assert updated.voice == current.voice and updated.outcome == "posted" and rollback
    assert updated.task.steps == 1 and state.serial == 1
    state.finish(DONE, 3)


@pytest.mark.parametrize("next_step", [CLICK, DONE])
def test_older_receipt_updates_frame_clock_without_overwriting_newer_work(next_step):
    state = start()
    state.finish(CLICK, 1)
    earlier = state.pending
    state.interrupt()
    state.submit((3, 4))
    state.begin()
    state.finish(next_step, 2)
    newer = state.pending
    assert ack(state, earlier)
    assert not ack(state, earlier)
    assert state.observed == 1 and not state.outcome and state.request is None
    if next_step == CLICK:
        assert state.pending == newer and ack(state, newer)
        assert state.observed == 2 and state.begin()[0].outcome == "posted"
    else:
        assert not state.busy and state.task is None
        state.submit((5, 6))
        assert state.begin()[0] == Request((5, 6))


def test_rejection_ends_the_turn_and_stale_ack_cannot_restart_it():
    state = start()
    state.finish(CLICK, 1)
    issued = state.pending
    assert ack(state, issued)
    with pytest.raises(Invalid):
        ack(state, issued)
    state.begin()
    state.reject()
    assert not state.busy and state.task is None
    state.submit((3, 4))
    job, rollback = state.begin()
    assert job.task is None and rollback and not job.outcome


@pytest.mark.parametrize(
    "decision",
    [
        Decision("action"),
        Decision("action", action={"action": "shell"}),
        Decision("reply", action={"action": "screenshot"}),
        Decision("done", resume=True),
        Decision("reply", resume=True, awaiting_user=True),
        Decision("unknown"),
    ],
)
def test_external_backend_decisions_have_the_same_wire_limits(decision):
    with pytest.raises(Invalid):
        decision.validate()


@pytest.mark.parametrize("delivery", ["withheld", "unconfirmed"])
def test_neo_preserves_cancelled_first_turn_as_context_and_marks_delivery(delivery):
    # The pinned engine cannot roll back step one without dropping the original voice.
    calls = []

    def step(**kwargs):
        calls.append((kwargs["audio_wav"].chunks, h.outcome))
        return {
            "raw_output": "<tool_call><function=computer_use><parameter=action>screenshot</parameter></function></tool_call>"
        }

    h = SimpleNamespace(
        active_session=SimpleNamespace(step_count=1),
        step_live=step,
        flush_pending_session_commit=lambda _: None,
    )
    frame = SimpleNamespace(image=lambda: SimpleNamespace(size=(100, 100)), number=1, jpeg=b"pixels")
    backend = Engine(h, None)
    backend._decode(frame, Request((1, 2)), False)
    backend._decode(frame, Request((3, 4), task=Task((1, 2)), interrupted=delivery), True)
    assert calls[0] == ((1, 2), "")
    assert calls[1][0] == (3, 4)
    assert ("unknown" if delivery == "unconfirmed" else "not executed") in calls[1][1]


def test_neo_hears_a_queued_goal_and_correction_together_exactly_once():
    state = Controller()
    state.submit((1, 2))
    state.interrupt()
    state.submit((3, 4))
    calls = []

    def step(**kwargs):
        voice = kwargs["audio_wav"]
        calls.append(voice.chunks if voice else None)
        return {
            "raw_output": "<tool_call><function=computer_use><parameter=action>screenshot</parameter></function></tool_call>"
        }

    h = SimpleNamespace(
        active_session=SimpleNamespace(step_count=0),
        step_live=step,
        flush_pending_session_commit=lambda _: None,
    )
    frame = SimpleNamespace(image=lambda: SimpleNamespace(size=(100, 100)), number=1, jpeg=b"pixels")
    engine = Engine(h, None)
    state.finish(engine._decode(frame, *state.begin()), 1)
    assert ack(state, state.pending, "observed")
    engine._decode(frame, *state.begin())
    assert calls == [(1, 2, 3, 4), None]


def probabilities(label):
    return tuple(float(k == label) for k in LABELS)


def signal(main, original, busy=None):
    return Signal(
        probabilities(main), 0.99, 1, None, probabilities(busy) if busy else None, probabilities(original)
    )


def test_optional_second_readout_only_closes_an_open_turn_and_respects_interruptions():
    stream = [
        signal("background", "hold"),
        signal("background", "end"),
        signal("hold", "end"),
        signal("background", "end"),
        signal("hold", "background"),
        signal("end", "hold"),
        signal("background", "interrupt"),
    ]
    assert [s.label for s in idle_stream(stream)] == [
        "background",
        "background",
        "hold",
        "end",
        "hold",
        "end",
        "background",
    ]
    assert signal("hold", "end", "interrupt").select(opened=True, busy=True).label == "interrupt"
    assert signal("interrupt", "end").select(opened=True).label == "interrupt"


def test_stopped_goal_cannot_add_an_old_receipt_to_a_new_task():
    state = start()
    state.finish(CLICK, 1)
    old = state.pending
    state.interrupt()
    state.stop()
    state.submit((42,))
    job, rollback = state.begin()
    assert job.reset and not job.task and not rollback
    assert ack(state, old)
    assert state.observed == old.serial and state.task.steps == 0 and state.decoding == job
    state.finish(CLICK, 3)
    ack(state, state.pending)
    assert not state.begin()[0].reset


def test_native_reset_drops_the_prepared_screen_and_previous_history():
    calls = []
    image = SimpleNamespace(width=100, height=100, size=(100, 100))
    frame = SimpleNamespace(image=lambda: image, number=2, jpeg=b"same")

    def create(**kwargs):
        assert h.active_session is None
        h.active_session = SimpleNamespace(step_count=0)
        calls.append("fresh")

    def step(**kwargs):
        calls.append((kwargs["screenshot"], kwargs["audio_wav"].chunks))
        return {
            "raw_output": "<tool_call><function=computer_use><parameter=action>screenshot</parameter></function></tool_call>"
        }

    h = SimpleNamespace(
        active_session=SimpleNamespace(step_count=7),
        create_session=create,
        step_live=step,
        flush_pending_session_commit=lambda _: None,
    )
    engine = Engine(h, None)
    engine.previous_kind = "action"
    engine.prepared = frame
    engine._decode(frame, Request((9,), reset=True), False)
    assert calls == ["fresh", (image, (9,))]
