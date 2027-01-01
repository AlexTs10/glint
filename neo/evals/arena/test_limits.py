import pytest

from . import TASKS
from .limits import compare, dropped


def test_log_must_cover_one_full_pass():
    ts = "2027-01-01 03:00:00+02:00 "
    lines = [ts + f"Starting {code} {game}" for game, code in TASKS.items()]
    lines.insert(1, ts + "Dropped unfinished turn at audio context limit (block 500)")
    with pytest.raises(ValueError, match="completion"):
        dropped(lines)
    lines.append(ts + "Completed operator {}")
    assert dropped(lines)["cups"] == [(500, 0)]
    with pytest.raises(ValueError, match="marker"):
        dropped(lines[:1] + lines)


def test_checks_whole_audio_window_and_preceding_minute_separately():
    meta = {
        "prompt": {"seconds": 32},
        "started_ms": 31000,
        "game_s": 200,
        "drive": {"events": {"cancel": 2}},
    }
    trace = [
        {"type": "cancel", "ms": 92_000},
        {"type": "working", "ms": 160_000},
        {"type": "cancel", "ms": 168_500},
    ]
    events = compare(meta, trace, [(381, 92), (700, 169)])
    assert [r["all_audio_after_prompt"] for r in events] == [False, True]
    assert [r["decodes_started_in_prior_minute"] for r in events] == [0, 1]
    with pytest.raises(ValueError, match="clocks"):
        compare(meta, trace, [(700, 175)])
    with pytest.raises(ValueError, match="ambiguous"):
        compare(meta, trace, [(700, 169), (700, 169)])
    trace[0]["ms"] = 168_800
    with pytest.raises(ValueError, match="ambiguous"):
        compare(meta, trace, [(700, 169)])
