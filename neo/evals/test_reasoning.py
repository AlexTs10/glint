from decimal import Decimal

import pytest

from evals.reasoning import compare, horizons, union


def test_call_budget_includes_exact_boundary_and_retains_fractional_credit():
    rows = [{"ms": 95000, "reward": Decimal("0.5")}, {"ms": 95001, "reward": Decimal(1)}]
    record = next(r for r in horizons(rows) if r["call_budget_s"] == 95)
    assert record["recorded_sequences_within_budget"] == record["longer_sequences"] == 1
    assert record["share_of_total_recorded_credit_pct"] == 33.33
    assert horizons([{"ms": 1000, "reward": 0}])[0]["share_of_total_recorded_credit_pct"] is None


def test_paired_ceilings_keep_fractional_rewards_and_ties():
    def row(reward, seconds):
        return {"reward": Decimal(reward), "ms": Decimal(1000 * seconds), "steps": 1}

    records = [
        {"domain": "calc", "a": row(0, 4), "b": row(0, 1)},
        {"domain": "writer", "a": row(1, 1), "b": row(0, 2)},
        {"domain": "impress", "a": row(0, 1), "b": row("0.5", 4)},
        {"domain": "calc", "a": row(1, 1), "b": row(1, 5)},
    ]
    d = compare(records, "a", "b")
    assert (d["second_higher"], d["first_higher"], d["equal"]) == (1, 1, 2)
    assert d["both_zero"] == d["both_full"] == 1
    assert d["second_minus_first_pp"] == -12.5
    assert d["second_recorded_s"] == {"higher": 4, "equal": 6, "lower": 2}
    assert d["best_recorded"]["mean_reward_pct"] == 62.5
    assert d["best_recorded"]["sum_call_s"] == 7
    assert d["best_recorded"]["call_s_on_zero_reward"] == 1
    assert d["second_only_for_strict_wins"]["sum_call_s"] == 10
    assert d["run_both_s"] == 19


def test_any_hit_matches_by_id_without_counting_duplicates(tmp_path):
    p = tmp_path / "predictions.csv"
    data = "id,variant,hit\n1,a,1\n2,a,0\n2,b,1\n1,b,0\n"
    p.write_text(data)
    assert union(p, 2, {"both": ["a", "b"]})["both"]["percent"] == 100
    with pytest.raises(ValueError, match="coverage"):
        union(p, 3, {"both": ["a", "b"]})
    p.write_text(data + "2,b,0\n")
    with pytest.raises(ValueError, match="duplicate"):
        union(p, 2, {"both": ["a", "b"]})
