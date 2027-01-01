import pytest

from .compare import decision


def test_new_hearing_path_must_improve_actual_clicks_without_losing_behavior():
    row = {
        "opening_ms": {"speech_to_click": {"p50": 1500, "n": 14}},
        "passed_cases": ["control", "append"],
        "unassisted": 2,
        "warning_clicks": 1,
        "false_success": 0,
    }
    fast = dict(row, opening_ms={"speech_to_click": {"p50": 1220, "n": 14}})
    assert decision(row, fast)["merits_wider_test"]
    assert not decision(row, row)["merits_wider_test"]
    for field, value in (("warning_clicks", 2), ("false_success", 1), ("unassisted", 1)):
        assert not decision(row, dict(fast, **{field: value}))["merits_wider_test"]
    assert not decision(row, dict(fast, opening_ms={"speech_to_click": {"p50": 1200, "n": 13}}))[
        "merits_wider_test"
    ]
    with pytest.raises(ValueError):
        decision(row, dict(fast, opening_ms={}))
