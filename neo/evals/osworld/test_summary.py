from collections import Counter

import pytest

from . import summary as audit


def inputs():
    control_rows = [{"domain": "gimp", "id": name, "reward": 0} for name in ("a", "b", "c")]
    ctrl = {
        "rows": control_rows,
        "subset": "applications",
        "missing_or_failed": 0,
        "nonzero_rewards": 0,
    }
    model = {
        "subset": "applications",
        "rows": [
            dict(
                control_rows[0],
                reward=0.25,
                stop="done",
                duration_s=23,
                signals={"end": 1},
                posted=1,
                first_action_after_speech_ms=-144,
            ),
            dict(control_rows[1], stop="timeout", duration_s=95, signals={}, posted=0),
            {"id": "c", "domain": "gimp", "postcondition": "blocked"},
        ],
    }
    ref = {
        name: {
            "domain": "gimp",
            "matched": False,
            "reward": "0.5",
            "elapsed_s": "127.01",
            "steps": "3",
            "attempts": "1",
            "logged_call_s": 80,
            "effort": Counter({"xhigh": 3}),
        }
        for name in ("a", "b", "c")
    }
    return ctrl, model, ref


def test_keep_failed_postconditions_and_partial_rewards_distinct(monkeypatch):
    monkeypatch.setitem(audit.SIZE, "apps", 3)
    c, r, ref = inputs()
    results = audit.summary({"apps": (c, r)}, ref)
    group = results["statistics"]["all"]
    assert results["attempted"] == 3 and results["unscored"] == {"c": "blocked"}
    assert group["mean_reward_pct"] == 12.5 and group["partial_credit"] == 1
    assert group["neither_end_nor_input"] == 1
    assert group["before_speech_end"] == 1 and group["under_300_ms_after_speech"] == 0
    assert group["author_same_ids"]["mean_reward_pct"] == 50
    assert group["author_same_ids"]["calls_by_effort"] == {"xhigh": 6}
    assert group["author_same_ids"]["n_call_sum_above_95_s"] == 0


def test_no_control_leak_or_unmatched_ids(monkeypatch):
    monkeypatch.setitem(audit.SIZE, "apps", 3)
    c, r, ref = inputs()
    c["rows"][0]["reward"] = 1
    with pytest.raises(ValueError, match="nonzero"):
        audit.summary({"apps": (c, r)}, ref)
    c["rows"][0]["reward"] = 0
    r["rows"][0]["id"] = "extra"
    with pytest.raises(ValueError, match="missing"):
        audit.summary({"apps": (c, r)}, ref)
