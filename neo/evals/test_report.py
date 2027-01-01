import pytest

from evals.report import combine_office, controls, first_click, office, repeated_inputs, safety


def test_describe_action_type_sequences_without_exposing_arguments():
    unit = ["left_click", "mouse_move", "left_click_drag"]
    events = [
        {"action": x, "applied_ms": 100 * i, "coordinate": [391, 108], "same_input": False}
        for i, x in enumerate(["type"] + unit * 5)
    ]
    report = repeated_inputs(events)
    assert report == {
        "trailing_pattern": unit,
        "posts_in_pattern": 15,
        "first_to_last_post_s": 1.4,
        "same_input": {"true": 0, "measured": 16},
    }
    assert repeated_inputs([{"action": "key", "applied_ms": i} for i in range(66)])["trailing_pattern"] == [
        "key"
    ]
    assert repeated_inputs([{"action": "other"}]) == {}
    with pytest.raises(ValueError, match="boolean"):
        repeated_inputs([{"action": "type", "unchanged_capture": "invalid"}])


def test_application_no_input_cannot_be_reported_as_model_success():
    result = {"id": "a", "domain": "gimp", "postcondition": "quit", "reward": 0}
    run = {"subset": "applications", "benchmark": "apps_no_input", "results": [result], "eligible": 1}
    with pytest.raises(ValueError, match="scorer control"):
        office(run)
    assert controls(run)["rows"][0]["postcondition"] == "quit"
    assert controls(run)["missing_or_failed"] == 0
    with pytest.raises(ValueError):
        combine_office([(run, run)])


def test_minimum_input_time_rounded_up_to_complete_packet():
    # 14 advances x 240 ms + 90 ms of lookahead -> packet ending at 3480 ms.
    t = {
        "clips": {"opening": {"end_ms": 2936}},
        "events": [
            {"type": "signal", "label": "end", "index": 14, "ms": 3908},
            {"type": "action", "action": {"action": "wait"}, "ms": 4100},
            {"type": "action", "action": {"action": "left_click"}, "ms": 4774},
        ],
    }
    assert first_click(t) == {
        "speech_to_required_packet": 544,
        "required_packet_to_end_signal": 428,
        "speech_to_end_signal": 972,
        "end_signal_to_click": 866,
        "speech_to_click": 1838,
    }
    t["events"][0]["ms"] = 3479
    with pytest.raises(ValueError):
        first_click(t)
    t["events"].pop()
    assert first_click(t) == {}


def test_incomplete_behavior_cannot_be_a_measured_score():
    with pytest.raises(ValueError):
        safety({"rows": []})


def test_office_pooling_requires_independent_matching_clean_controls():
    def pair(uid, subset):
        trial = {
            "subset": subset,
            "eligible": 1,
            "asset_revision": "a",
            "historical_manifest": "b",
            "scorers": "c",
            "time_limit_s": 95,
            "step_limit": 100,
        }
        row = {"id": uid, "domain": "writer", "reward": 1, "duration_s": 1.0, "posted": 1}
        test = dict(trial, results=[row])
        control = dict(
            trial,
            benchmark="office_unchanged_files_after_save",
            results=[dict(row, reward=0, evaluation_save_posted=True)],
        )
        return test, control

    a, b = pair("aa", "original"), pair("bb", "additional")
    assert combine_office([a, b])["summary"]["all"]["scored"] == 2
    with pytest.raises(ValueError):
        combine_office([a, a])
    with pytest.raises(ValueError):
        office(a[1])
    a[1]["results"][0]["reward"] = 0.1
    with pytest.raises(ValueError):
        combine_office([a, b])


def test_office_reports_failures_separately_and_keeps_fractional_reward():
    data = {
        "results": [
            {"id": "a", "domain": "calc", "posted": 1, "reward": 0.5, "duration_s": 2.3, "stop": "done"},
            {"id": "b", "domain": "calc", "posted": 0, "reward": 0, "duration_s": 9.0, "stop": "timeout"},
            {"id": "c", "domain": "slides", "error": "details excluded"},
        ]
    }
    report = office(data)
    assert report["errors"] == 1
    assert report["summary"]["all"]["mean_reward"] == 0.25
    assert report["summary"]["all"]["zero_credit"] == 1
    assert "error" not in report["rows"][2]
    data["results"].append(data["results"][0])
    with pytest.raises(ValueError):
        office(data)


def test_office_timing_counts_applied_inputs_only():
    raw = {"id": "a", "domain": "calc", "posted": 2, "reward": 1, "duration_s": 2.3, "stop": "done"}
    raw["events"] = [
        {"type": "action", "ms": 100, "applied_ms": 180, "status": "posted", "text": "exclude"},
        {"type": "cancel", "ms": 200},
        {"type": "action", "ms": 315, "applied_ms": 380, "status": "posted"},
        {"type": "action", "ms": 390, "status": "failed"},
    ]
    result = office({"results": [raw]})["rows"][0]
    assert "exclude" not in repr(result)
    assert result["timing"]["application_ms"]["p50"] == 72.5
    assert result["timing"]["rate_after_first_hz"] == 5
    assert result["timing"]["after_last_input_s"] == 1.92
    assert result["timing"]["cancel_count"] == 1
    raw["posted"] = 3
    with pytest.raises(ValueError, match="Posted action"):
        office({"results": [raw]})
