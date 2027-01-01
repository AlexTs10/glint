import csv
import json
from collections import defaultdict
from decimal import Decimal
from statistics import median

import pytest

from .dashboard import RESULTS, breakdown, read, render


def test_embedded_data_follow_measured_counts_and_speeds():
    html = render(RESULTS)
    packed = html.split("const facts=", 1)[1].split(";\n", 1)[0]
    facts = json.loads(packed)
    assert facts["clicks"]["All targets"] == [[302, 1581], [502, 1581], [452, 1581]]
    assert facts["speed"]["Original"]["n"] == 14 and facts["rescued"] == 200
    assert facts["corrections"] == [13, 15]
    replay = facts["controller"]
    assert replay["current"]["superseded_blue"]["proposed"] == facts["corrections"][0]
    assert replay["timing"][0]["requested_cancelled"] == replay["current"]["requested_blue"]["cancelled"]
    assert replay["speech"]["glint"]["closed"] == 155 and replay["speech"]["stock"]["closed"] == 254
    outcomes = list(zip(*(arm["verdicts"] for arm in facts["speed"].values()), strict=True))
    assert len(outcomes) == 14
    assert sum(set(row) == {"Pass"} for row in outcomes) == 2
    assert sum(set(row) == {"Fail"} for row in outcomes) == 4
    assert facts["replay"] == [12, 24, 6, 24]
    assert (RESULTS / "dashboard.html").read_text() == html
    assert "__FACTS__" not in html and "https://" not in html


def test_published_charges_reconcile_by_resource_hour_and_job():
    ledger = read(RESULTS, "costs")
    total = Decimal(ledger["total_usd"])
    assert sum(map(Decimal, ledger["hour_utc_usd"].values())) == total
    assert sum(map(Decimal, ledger["resource_usd"].values())) == total
    assert (
        sum(Decimal(r["usd"]) for r in ledger["jobs"]) + sum(map(Decimal, ledger["auxiliary_usd"].values()))
        == total
    )
    assert all(Decimal(r["usd"]) > 0 for r in ledger["jobs"] if r["gpu_count"])


@pytest.mark.parametrize(("study", "size"), [("screenspot", 1581), ("precision", 256)])
def test_published_clicks_totals_and_times_match_predictions(study, size):
    conditions = read(RESULTS, study)["conditions"]
    groups = defaultdict(list)
    with (RESULTS / f"{study}.csv").open() as source:
        for row in csv.DictReader(source):
            groups[row["variant"].removeprefix("neo-")].append(row)
    assert groups.keys() == conditions.keys()
    targets = {r["id"] for r in next(iter(groups.values()))}
    for label, rows in groups.items():
        assert len(rows) == len(targets) == size
        assert {r["id"] for r in rows} == targets
        stats = conditions[label]["accuracy_on_attempted"]
        assert stats["n"] == size
        assert stats["correct"] == sum(int(r["hit"]) for r in rows)
        assert conditions[label]["timing"]["p50_ms"] == pytest.approx(
            median(float(r["elapsed_ms"]) for r in rows), abs=0.01
        )


def test_game_scores_controls_and_waits_use_the_same_games():
    original = read(RESULTS, "operator")["rows"]
    idle = read(RESULTS, "idle")["rows"]
    score = read(RESULTS, "arena")
    audit = read(RESULTS, "arena-limits")
    assert len({r["task"] for r in original}) == len(original) == len(idle) == 13
    completed = {r["task"]: r["score"] for r in original if r["status"] == "completed"}
    assert completed == {r["name"]: r["model"] for r in score["rows"]}
    assert all(r["posted_inputs"] == 0 and r["status"] == "completed" for r in idle)
    assert all(r["status"] == "completed" or r["score"] is None for r in original)
    assert audit["completed_game_seconds"] == score["game_s"]
    assert audit["drops"] == len(audit["rows"])
    assert all(r["game_completed"] == (r["task"] in completed) for r in audit["rows"])
    assert sum(completed.values()) == score["model_coverage"]["score_sum"]


def test_document_control_coverage_is_distinct_from_scored_subset():
    tested = set()
    for name in ("office", "extra", "apps"):
        idle = read(RESULTS, name + "-controls")["rows"]
        controls = read(RESULTS, name + "-scorer-controls")
        n = len(idle)
        assert controls["cases"] == controls["positive_one"] == n
        assert controls.get("negative_zero", controls.get("unchanged_zero")) == n
        ids = {r["id"] for r in idle}
        assert len(ids) == n and ids.isdisjoint(tested)
        assert all(r["reward"] == 0 for r in idle)
        tested.update(ids)
    assert len(tested) == 102
    rows = read(RESULTS, "office")["rows"]
    stats = read(RESULTS, "desktop")["statistics"]["office"]
    assert len(rows) == stats["n"]
    assert {r["id"] for r in rows} <= tested
    assert sum(r["reward"] == 1 for r in rows) == stats["full_credit"]
    assert sum(r["posted"] for r in rows) == stats["posted_inputs"]


def test_reject_misleading_stacked_time():
    rows = [
        {
            "timing_ms": {
                "speech_to_required_packet": 200,
                "required_packet_to_end_signal": 300,
                "end_signal_to_click": 150,
                "speech_to_click": 500,
            }
        }
    ]
    with pytest.raises(ValueError, match="add up"):
        breakdown({"rows": rows})
