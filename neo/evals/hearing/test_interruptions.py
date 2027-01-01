import pytest

from .interruptions import checkpoint, describe, proposals, replay, timeline


def example():
    return {
        "kind": "stop",
        "error": None,
        "clips": {"followup": {"start_ms": 480}},
        "events": [
            {"type": "signal", "index": 1, "label": "end", "ms": 367},
            {"type": "action", "ms": 425, "action": {"action": "left_click", "coordinate": [304, 365]}},
            {"type": "signal", "index": 2, "label": "background", "ms": 664},
            {"type": "action", "ms": 891, "action": {"action": "left_click", "coordinate": [694, 365]}},
            {"type": "cancel", "ms": 955},
            {"type": "signal", "index": 3, "label": "interrupt", "ms": 956},
        ],
    }


def test_replay_waits_only_for_a_block_due_on_the_proposal_clock():
    trial = example()
    data = timeline(trial)
    assert data["cancel_ms"] == 475 and data["packet_ms"] == 360
    assert data["blue_before_cancel"] == {
        "click_ms": 411,
        "last_stride_end_ms": 0,
        "last_lookahead_end_ms": 90,
        "packet_lead_ms": 51,
        "click_lead_over_cancel_ms": 64,
    }
    result = replay(list(proposals(trial)))
    assert result["latest"]["opening"]["wait_ms"]["p50"] == 0
    assert result["latest"]["superseded_blue"]["cancel"] == 1
    assert result["lag_one"]["superseded_blue"]["cancel"] == 0
    assert result["cap_50"]["superseded_blue"]["cancel"] == 0
    assert result["cap_50"]["superseded_blue"]["wait_ms"]["p50"] == 50
    assert result["cap_150"]["superseded_blue"]["cancel"] == 1
    seq = trial["events"]
    seq[3]["ms"] = 839
    assert checkpoint(seq, 3) == ("release", 0)
    seq[3]["ms"] = 840
    assert checkpoint(seq, 3) == ("cancel", 115)


def test_no_cancel_and_censored_are_counted():
    trial = example()
    trial["events"] = trial["events"][:4]
    summary = describe([timeline(trial)])
    assert summary["missing_cancel"] == 1 and summary["superseded_clicks"] == 1
    assert summary["packet_lead_ms"] == {"n": 0}
    assert checkpoint(trial["events"], 3) == ("censored", None)
    assert replay(list(proposals(trial)))["latest"]["superseded_blue"]["censored"] == 1


def test_reject_invalid_clocks_or_wrong_goal():
    trial = example()
    with pytest.raises(ValueError, match="change of next"):
        timeline(dict(trial, kind="append"))
    trial["events"][-1]["index"] = 5
    with pytest.raises(ValueError, match="Incomplete audio"):
        timeline(trial)
    trial["events"][0]["ms"] = 480
    with pytest.raises(ValueError, match="Out-of-order"):
        timeline(trial)
