"""Drive's local decisions use exact audio positions. No computer inputs or model jobs."""

import pytest

from neo_drive.protocol import Invalid
from neo_drive.turns import PACKET, LocalTurns, feature_end


def packets(state, through):
    while state.packets < through:
        state.packet(bytes(2 * PACKET))


def test_native_guard_retains_the_last_stride_and_covers_all_packet_offsets():
    for end in range(1, 900, 7):
        last = (end + 200 + 39) // 40
        assert 80 <= feature_end(last) * 240 - end < 360
    assert feature_end(1) == 1 and feature_end(9) == 1 and feature_end(10) == 2


def test_packet_clock_rejects_replayed_delayed_or_partial_commands():
    turns = LocalTurns()
    with pytest.raises(Invalid):
        turns.packet(bytes(PACKET))
    packets(turns, 2)
    for first in [True, 1, 0, 3, 2.0]:
        with pytest.raises(Invalid):
            turns.begin({"first": first})
    turns.begin({"first": 2})
    packets(turns, 4)
    with pytest.raises(Invalid):
        turns.begin({"first": 4})
    msg = {"first": 2, "last": 4, "intent": "stop"}
    for change in (
        {"first": True},
        {"first": 3},
        {"last": 1},
        {"last": 5},
        {"last": 4.0},
        {"intent": "fragment"},
        {"intent": "other"},
    ):
        with pytest.raises(Invalid):
            turns.finish({**msg, **change})
    assert turns.finish(msg) == "stop"
    with pytest.raises(Invalid):
        turns.finish(msg)
    with pytest.raises(Invalid):
        turns.begin({"first": 4})
    assert not turns.turn


@pytest.mark.parametrize("early", [True, False])
def test_features_match_only_the_candidate_even_if_intent_or_native_hearing_finishes_late(early):
    turns = LocalTurns()
    packets(turns, 31)
    for i in range(1, 5):
        turns.add(i)
    turns.begin({"first": 31})
    packets(turns, 57)
    if early:
        for i in range(5, 10):
            turns.add(i)
    # Packet 44 includes the learned trailing hold. Intent finishes on 57.
    turns.finish({"first": 31, "last": 44, "intent": "request"})
    if not early:
        for i in range(5, 7):
            turns.add(i)
        assert not turns.take()
        turns.add(7)
    assert turns.take() == (4, 5, 6, 7)
    assert not turns.take() and turns.turn == 31
    assert len(turns.features) <= 3


@pytest.mark.parametrize("followup", ["pause", "request", "stop"])
def test_new_speech_before_features_keeps_at_most_one_queued_goal(followup):
    turns = LocalTurns()
    packets(turns, 1)
    turns.begin({"first": 1})
    packets(turns, 12)
    turns.finish({"first": 1, "last": 12, "intent": "request"})
    turns.add(1)
    assert not turns.take()
    packets(turns, 13)
    turns.begin({"first": 13})
    assert not turns.turn
    packets(turns, 24)
    turns.finish({"first": 13, "last": 24, "intent": followup})
    for i in range(2, 5):
        turns.add(i)
    assert turns.take_parked() == (None if followup == "stop" else (1, 2))
    assert turns.take() == ((3, 4) if followup == "request" else None)
    assert not turns.take_parked() and not turns.take()


def test_overlong_instruction_never_releases_its_tail():
    turns = LocalTurns()
    packets(turns, 1)
    turns.begin({"first": 1})
    with pytest.raises(Invalid):
        packets(turns, 1600)
    assert not turns.take()


@pytest.mark.parametrize("v2, invalid", [(False, "context"), (True, "resume")])
def test_review_does_not_cross_protocol_versions(v2, invalid):
    turns = LocalTurns(contextual=v2)
    packets(turns, 1)
    turns.begin({"first": 1})
    packets(turns, 12)
    with pytest.raises(Invalid):
        turns.finish({"first": 1, "last": 12, "intent": invalid})


def test_superseded_consultation_never_becomes_a_queued_goal():
    turns = LocalTurns(contextual=True)
    packets(turns, 1)
    turns.begin({"first": 1})
    packets(turns, 12)
    turns.finish({"first": 1, "last": 12, "intent": "context"})
    assert turns.checking and not turns.take()
    packets(turns, 13)
    turns.begin({"first": 13})
    assert not turns.parked and not turns.checking
    packets(turns, 24)
    turns.finish({"first": 13, "last": 24, "intent": "request"})
    for i in range(1, 5):
        turns.add(i)
    assert turns.take() == (3, 4) and not turns.take_parked()
