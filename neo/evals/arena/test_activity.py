from .activity import activity, diagnostic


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
