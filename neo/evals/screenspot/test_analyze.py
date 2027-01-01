from dataclasses import dataclass

import pytest

from evals.screenspot.analyze import boundary, contrast, detail, miss_category, ordered, pair


def test_distance_keeps_nearby_misses_separate_from_credit():
    box = {"img_size": [2560, 1440], "bbox": [256, 144, 512, 288]}
    assert miss_category(box, [200, 200]) == "hit"
    assert miss_category(box, [201, 200]) == "<=4"
    assert miss_category(box, [210, 200]) == "4-16"
    assert miss_category(box, [250, 200]) == "16-64"
    assert miss_category(box, [250, 201]) == ">64"
    assert miss_category(box, None) == "absent"


@dataclass
class Fixture:
    tasks: list
    voice: list
    known: list


def miniature():
    tasks, voice, known = [], [], []
    for i, size in enumerate((16, 24, 40, 100)):
        tasks.append(
            {
                "id": str(i),
                "bbox": [0, 0, size, size],
                "img_size": [2560, 1440],
                "group": "test",
                "ui_type": "icon",
                "platform": "test",
                "application": "a" if i < 2 else "b",
            }
        )
        v = {
            "id": str(i),
            "variant": "v",
            "status": "no_turn",
            "predicted": None,
            "elapsed_ms": 100.0,
            "signal_counts": {"hold": i, "interrupt": 0},
            "acoustic_ms": 10.0,
        }
        if i >= 2:
            v.update(predicted=[0, 2], status="left_click", point=[0, 0])
        voice.append(v)
        known.append(
            {
                "id": str(i),
                "variant": "k",
                "status": "left_click",
                "point": [0, 0] if i in (0, 1, 2) else [998, 999],
                "elapsed_ms": 80,
            }
        )
    return Fixture(tasks, voice, known)


def test_points_and_boundaries_have_separate_denominators():
    fixture = miniature()
    tasks, v, k = fixture.tasks, fixture.voice, fixture.known
    s = detail(tasks, v, exclude={"2"})
    assert s["timing"]["n"] == 3 and s["attempted"] == 4
    assert s["accuracy_on_attempted"]["percent"] == 50 and s["accuracy_given_point"]["percent"] == 100
    assert s["short_side_at_1280_px"]["<=8"]["n"] == 1
    assert s["short_side_at_1280_px"]["8-16"]["n"] == 1
    assert s["short_side_at_1280_px"][">16"]["n"] == 2
    b = boundary(tasks, v, k)
    assert b["no_start"] == b["started_but_not_ended"] == 1
    assert b["closed"] == b["recovered_missing_turn"] == 2
    assert b["given_closed"]["percent"] == 100


def test_pairs_by_id_and_leaving_out_one_application():
    fixture = miniature()
    tasks, v, k = fixture.tasks, fixture.voice, fixture.known
    s = contrast(tasks, v, k)
    assert s["outcomes"] == {"both": 1, "first_only": 1, "second_only": 2, "neither": 0}
    assert s["difference_pp"] == 25
    assert s["omit_one_application_pp_range"] == [-50, 100]
    assert s["application_resampling"] == {
        "applications": 2,
        "positive": 1,
        "negative": 1,
        "unchanged": 0,
        "draws": 10000,
        "percentile95_pp": [-50, 100],
    }
    assert pair(tasks[::-1], v, k[::-1])["application_resampling"] == s["application_resampling"]
    assert s["median_time_change_pct"] == -20 and s["faster_cases"] == 4
    assert pair(tasks, v, k[2:][::-1])["difference_pp"] == -50
    with pytest.raises(ValueError):
        ordered(v[:-1], tasks)
    with pytest.raises(ValueError):
        ordered(v[::-1], tasks)
    with pytest.raises(ValueError):
        ordered(k, tasks, expected="v")
    with pytest.raises(ValueError):
        pair(tasks, v[2:], k[:2])
