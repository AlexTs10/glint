import pytest

from .agreement import RESULTS, audit, compare, point


def test_agreement_keeps_shared_wrong_points_and_rejects_nonclicks():
    a = {
        "same": ((18, 20), 0, 100),
        "edge": ((20, 50), 0, 100),
        "missing": (None, 0, 100),
        "y": ((10, 12), 1, 100),
    }
    b = {
        "same": ((18, 20), 0, 200),
        "edge": ((30, 60), 1, 200),
        "missing": (None, 0, 200),
        "y": ((10, 23), 0, 200),
    }
    data = compare(a, b)
    exact = data["threshold_per_axis"]["0"]
    assert exact["agreed"] == exact["wrong"] == 1 and exact["decoder_s_per_hit"] is None
    chosen = data["threshold_per_axis"]["10"]
    assert chosen["correct"] == chosen["wrong"] == 1 and chosen["correct_pct_on_all"] == 25
    assert chosen["decoder_s_per_hit"] == 1.2
    assert chosen["extra_decoder_s_per_wrong_click_avoided"] == 0.4
    with pytest.raises(ValueError, match="Unpaired"):
        compare(a, {"y": b["y"]})
    with pytest.raises(ValueError, match="non-click"):
        point({"status": "reply", "x": "", "y": "", "hit": "1"})


def test_published_pairs_partition_every_target():
    for result in audit(RESULTS).values():
        assert sum(result[k] for k in ("both_hit", "both_miss", "small_hit_only", "large_hit_only")) == 256
        for row in result["threshold_per_axis"].values():
            assert row["correct"] + row["wrong"] + row["abstain"] == 256
            assert row["correct"] + row["lost_large_hits"] == result["single_view"]["1920"]["hits"]
