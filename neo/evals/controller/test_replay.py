"""Regression checks that also run from a source export without GPU assets or git history."""

import json

import pytest

from neo_drive import session

from .__main__ import BASE, feedback, measure, read_csv, speech
from .capture import trigger
from .replay import window


@pytest.mark.asyncio
async def test_controller_replays_the_complete_public_windows():
    rows = read_csv(BASE / "controller-windows.csv")
    main = [r for r in rows if r["arm"] != "interrupted"]
    assert len(main) == 80
    counts = await measure(session, main)
    assert counts["opening"]["released"] == 42
    assert counts["opening"]["added_wait_on_release_ms"]["max"] == 0
    assert counts["superseded_blue"]["cancelled"] == 13
    assert counts["requested_blue"]["cancelled"] == 9
    assert counts["requested_blue"]["released"] == 16
    assert (await measure(session, main, 240))["superseded_blue"]["cancelled"] == 9
    earlier = await measure(session, [r for r in rows if r["arm"] == "interrupted"])
    assert earlier["superseded_blue"]["cancelled"] == 3
    assert earlier["requested_blue"]["cancelled"] == 1


def test_repeated_isolated_end_is_not_a_new_voice_job():
    prefix = [
        {"type": "signal", "label": "hold"},
        {"type": "signal", "label": "end"},
        {"type": "working"},
        {"type": "signal", "label": "end"},
        {"type": "action", "action": {"action": "left_click", "coordinate": [304, 365]}},
        {"type": "working"},
    ]
    assert trigger(prefix[:3]) == "voice"
    assert trigger(prefix) == "red"
    with pytest.raises(ValueError):
        trigger(prefix[1:])


def test_timing_replay_rejects_missing_signals():
    row = read_csv(BASE / "controller-windows.csv")[0]
    with pytest.raises(ValueError):
        window({**row, "pending": ""}, 0)


def test_paired_coverage_checks_every_sample_and_its_timing():
    rows = read_csv(BASE / "detectors.csv")
    outcome = speech(rows, "hybrid")
    assert outcome["both"] == 153 and outcome["stock_only"] == 101 and outcome["glint_only"] == 2
    assert outcome["earliest_end_projection"]["timely"] == 101
    with pytest.raises(ValueError):
        speech(rows[1:], "hybrid")
    with pytest.raises(ValueError):
        speech(rows + rows, "int4")


def test_feedback_compares_the_same_pinned_pixel_changes():
    old, new = (
        json.loads((BASE / name).read_bytes()) for name in ("feedback.json", "controller-feedback.json")
    )
    assert feedback(old, new) == {"tested": 12, "upstream": 8, "baseline": 0, "current": 8}
    new["rows"][0]["changed_pixels"] = 10
    with pytest.raises(ValueError):
        feedback(old, new)
