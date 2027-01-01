import pytest

from . import TASKS
from .activity import activity, bounds, diagnostic, fill_unscored, interrupted, recover_idle
from .sound_study import ORDER, summary


def test_recover_idle_preserves_zeros_and_blocks_replacement_of_completed_controls():
    settings = {"mode": "idle", "level": None}
    finished = {"status": "completed", "score": 0, "launcher": "idle_control"}
    tasks = {k: finished for k in TASKS}
    tasks["desk"] = {"status": "error", "score": None}
    first = {"settings": settings, "tasks": tasks}
    later = {"settings": settings, "tasks": {"desk": dict(finished, score=39)}}
    merged = recover_idle(first, later)
    assert merged["recovered_controls"] == ["desk"]
    assert merged["summary"]["diagnostic_ladder_mean"] == 3
    assert first["tasks"]["desk"]["status"] == "error"
    with pytest.raises(ValueError, match="exactly"):
        recover_idle(first, dict(later, tasks={"cups": finished}))
    with pytest.raises(ValueError, match="Incomplete"):
        recover_idle(first, dict(later, tasks={"desk": dict(finished, launcher="model")}))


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


def test_zero_is_a_score_and_only_unscored_replays_can_fill_gaps():
    pytest.importorskip("playwright")
    row = {"status": "completed", "score": 0, "prompt": {"pcm_sha256": "same"}, "launcher": "model"}
    tasks = dict.fromkeys(TASKS, row)
    tasks["courier"] = dict(row, status="aborted", score=None)
    origin = {"tasks": tasks, "settings": {"mode": "operator_fallback", "level": None}}
    later = dict(origin, tasks={"courier": dict(row, score=130)})
    assert bounds(tasks)["max_possible_mean"] == 76.92
    result = fill_unscored(origin, later)
    assert result["summary"]["diagnostic_ladder_mean"] == 10
    assert result["summary"]["official_ladder_mean"] is None
    assert tasks["courier"]["score"] is None
    with pytest.raises(ValueError, match="exactly"):
        fill_unscored(origin, dict(later, tasks={**later["tasks"], "cups": row}))
    with pytest.raises(ValueError, match="prompt"):
        fill_unscored(origin, dict(later, tasks={"courier": dict(row, prompt={"pcm_sha256": "changed"})}))


def test_stopped_export_keeps_rounds_out_of_ladder_score():
    row = {"score": None, "started_ms": 1000, "game_s": 24}
    one = {"level": 1, "mode": "ladder", "seed": "live-01", "voided": False, "score": 733}
    detail = {"complete": False, "id": "courier", "rounds": [one]}
    trace = [{"status": "posted", "action": "left_click", "ack_ms": 24600}]
    r = interrupted("courier", row, detail, trace)
    assert r == {"rounds_only": [733], "last_input": "left_click", "ms_before_stop": 400}
    with pytest.raises(ValueError):
        interrupted("courier", dict(row, score=733), detail, trace)
