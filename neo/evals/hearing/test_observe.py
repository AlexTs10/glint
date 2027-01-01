from .observe import FirstTurn


def test_gate_waits_for_a_real_opening_then_stops_before_later_prompts():
    t = FirstTurn()
    for i, (kind, probability) in enumerate(
        [("end", 1), ("hold", 1), ("background", 0.5), ("hold", 0.6), ("end", 1), ("hold", 0.9)], 1
    ):
        t.observe({"label": kind, "end": probability, "index": i}, 240 * i + 180)
    assert t.report(1070, samples=16000) == {
        "opened": 2,
        "learned": {"index": 5, "sample_delay_ms": 290, "arrival_ms": 310},
        "binary": {"index": 4, "sample_delay_ms": 50, "arrival_ms": 70},
    }


def test_gate_later_than_a_real_end_would_see_a_different_session():
    t = FirstTurn()
    for i, label in enumerate(["interrupt", "end", "background"], 1):
        t.observe({"index": i, "label": label, "end": float(i == 3)}, i * 240)
    assert t.report(1400)["binary"] is None
    assert t.report(1400)["learned"]["sample_delay_ms"] < 0
