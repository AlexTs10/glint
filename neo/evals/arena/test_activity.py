import pytest

from .activity import activity, diagnostic
from .sound_study import ORDER, summary


def test_replay_checks_page_audio_and_switches_order():
    assert [a for k, a in ORDER if k == "cups"] == [False, True]
    assert [a for k, a in ORDER if k == "penguin"] == [True, False]
    row = {
        "status": "completed",
        "score": 5,
        "round_scores": [5],
        "launcher": "model",
        "activity": {"game_s": 80, "seconds_after_cancel_until_next_work": 21},
        "audio": {"nonzero_samples": 1},
        "prompt": {"seconds": 2, "wpm": 210, "voice": "mock", "pcm_sha256": "abc"},
        "drive": {"events": {"cancel": 2}, "signals": {"hold": 20}},
    }
    data = summary("cups", False, row)
    assert data["percent_after_cancel"] == 26.25 and data["cancel_count"] == 2
    with pytest.raises(ValueError):
        summary("cups", False, dict(row, audio={"nonzero_samples": 0}))


def test_repeated_cancels_and_pre_start_events_do_not_double_count():
    meta = {"started_ms": 1000, "game_s": 5, "drive": {"acknowledgements": {"posted": 2}}}
    events = [
        {"type": "action", "ms": 750, "ack_ms": 900, "status": "posted"},
        {"type": "cancel", "ms": 980},
        {"type": "working", "ms": 1600},
        {"type": "action", "ms": 2400, "ack_ms": 2500, "status": "posted"},
        {"type": "working", "ms": 2700},
        {"type": "cancel", "ms": 3000},
        {"type": "cancel", "ms": 4000},
        {"type": "working", "ms": 7000},
    ]
    stats = activity(meta, events)
    assert stats["longest_gap_without_input_s"] == 3.5
    assert stats["posted_during_play"] == 1
    assert stats["seconds_after_cancel_until_next_work"] == 3.6
    assert stats["longest_after_cancel_s"] == 3
    assert stats["completed_decodes"] == 1
    assert stats["median_completed_decode_ms"] == 800


def test_diagnostic_can_report_matched_coverage_without_a_partial_mean():
    row = {
        "status": "completed",
        "score": 1,
        "round_scores": [1],
        "launcher": "operator",
        "activity": {"posted_during_play": 0, "game_s": 3, "seconds_after_cancel_until_next_work": 2},
    }
    model = {"settings": {"mode": "operator_fallback"}, "tasks": {"cups": row, "penguin": row}}
    idle = {"settings": {"mode": "idle"}, "tasks": {"cups": dict(row, score=3)}}
    data = diagnostic(model, idle)
    assert data["games_below_idle"] == 1 and data["paired_tasks"] == 1
    assert data["operator_starts"] == 1 and data["model_starts"] == 0
    assert "model_mean" not in data and data["percent_after_cancel_until_next_work"] == 66.67
