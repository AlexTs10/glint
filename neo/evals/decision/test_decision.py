"""Speech metrics and replay checks that need no models, audio assets, or cloud account."""

import json

import numpy as np
import pytest

from .assets import verify
from .corpus import VOICES, inventory, phrases
from .measure import classify, counts, describe, words
from .probe import packets
from .replay import deliver, due


def test_speakers_and_phrases_do_not_leak_across_splits():
    sets = [set(group) for group in VOICES.values()]
    assert len(set.union(*sets)) == sum(map(len, sets))
    assert len({p.lower() for _, _, p in phrases()}) == len(phrases())
    rows = inventory()
    assert len({r["id"] for r in rows}) == len(rows)
    assert sum(r["split"] == "test" for r in rows) == 200
    assert sum(r["split"] == "dev" for r in rows) == 112
    assert sum(r["split"] == "challenge" for r in rows) == 120
    assert sum(r["split"] == "extended" for r in rows) == 80


def test_environmental_audio_splits_hold_out_complete_files():
    from .background import SPLITS, manifest

    files = manifest()
    partitions = [[sha for _, sha in files[selection]] for selection in SPLITS.values()]
    assert list(map(len, partitions)) == [128, 32, 32]
    assert len(set().union(*partitions)) == len(files) == 192
    assert all(len(sha) == 64 for _, sha in files)


def test_packetization_uses_the_last_real_sample_without_rounding_up():
    pcm = np.ones(921, dtype="<i2")
    audio, end = packets(pcm, lead=500, tail=1400)
    assert end == 8921 and len(audio) % 640 == 0
    assert np.array_equal(audio[8000:end], pcm)
    assert not audio[:8000].any() and not audio[end:].any()


def test_refuse_changed_data(tmp_path):
    p = tmp_path / "test"
    p.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        verify(p, "00" * 32)


def begin(first):
    return {
        "event": "begin",
        "packet": first,
        "at_ns": first * 40_000_000 + 1000,
        "wire": json.dumps({"type": "begin", "first": first}),
    }


def close(first, last, intent="request", *, accepted=True):
    return {
        "event": intent,
        "decision": intent,
        "first": first,
        "packet": last,
        "at_ns": last * 40_000_000 + 10_000_000,
        "accepted": accepted,
        "permitted": intent in ("request", "resume"),
        "wire": json.dumps({"type": "turn", "first": first, "last": last, "intent": intent}),
    }


def clip(events, label="request"):
    return {"expected": label, **describe({"events": events}, 0, 16_000)}


def test_clock_counts_all_attempts_and_charges_the_encoder():
    rows = [
        clip([begin(1), close(1, 30)]),
        clip([begin(1), close(1, 24)]),
        clip([begin(1), close(1, 19), begin(23), close(23, 30)]),
        clip([begin(1), close(1, 23, "fragment", accepted=False), close(1, 30)]),
        clip([begin(1), close(1, 38)]),
        clip([begin(1)]),
        clip([]),
    ]
    summary = counts(rows)
    assert (summary["n"], summary["clean"], summary["timely"]) == (7, 3, 2)
    assert (summary["premature"], summary["split"], summary["no_end"]) == (2, 1, 2)
    assert summary["end_ms"]["p50"] == 200 and summary["readout_ms"]["p50"] == 210
    assert summary["short_stride_on_clean"] == 0 and rows[0]["combined"] == 320
    assert classify(rows)["policy"]["matrix"][4] == [0, 0, 0, 0, 2, 0, 5]


def test_secondary_release_cannot_hide_behind_an_early_stop_or_a_later_pause():
    r = clip([begin(1), close(1, 12, "stop"), begin(19), close(19, 31, "resume")], "stop")
    stats = classify([r])
    assert stats["stop_or_request_to_resume"] == stats["stop_released"] == 1
    assert stats["policy"]["correct"] == 0
    word = words([r])["stop"]
    assert word["any_release"] == word["any_stop"] == 1 and word["raw_stop"] == 0


def test_frozen_proposal_only_sees_observable_speech_and_drops_dont_count_as_holds():
    row = {
        "proposal": "superseded_blue",
        "trigger": "red",
        "offered_ms": "1600",
        "case": "stop",
        "arm": "repeat",
    }
    clips = {"opening": (0, 1000, None), "followup": (1400, 2400, None)}
    events = [begin(1), close(1, 30), begin(36)]
    assert due(row, clips, events, {})["status"] == "unavailable"
    assert due(row, clips, events, {1: 1200})["status"] == "held"
    assert due({**row, "offered_ms": "1440"}, clips, events, {1: 1200})["status"] == "eligible"
    assert (
        due({**row, "offered_ms": "2900"}, clips, events + [close(36, 65)], {1: 1200, 36: 2680})["status"]
        == "held"
    )


@pytest.mark.asyncio
async def test_live_session_accepts_only_new_turns_after_pause_and_forgets_stopped_goals():
    events = [
        begin(1),
        close(1, 8),
        begin(22),
        close(22, 30, "pause"),
        begin(40),
        close(40, 49, "resume"),
        begin(60),
        close(60, 70, "stop"),
        begin(80),
        close(80, 90, "resume"),
        begin(100),
        close(100, 111),
    ]
    observed = await deliver(np.zeros(128 * 640, dtype="<i2"), events, version=1)
    assert list(observed) == [1, 40, 100]


def test_partial_word_labels_do_not_teach_a_specific_action():
    torch = pytest.importorskip("torch")
    pytest.importorskip("onnxruntime")
    from .intent import objective

    logits = torch.zeros(1, 6, requires_grad=True)
    loss = objective(logits, torch.tensor([-1]), torch.ones(6))
    loss.backward()
    assert torch.isfinite(loss) and logits.grad[0, 0] > 0
    assert logits.grad[0, 2] > 0
    assert torch.allclose(logits.grad[0, [1, 3, 4, 5]], logits.grad[0, 1].expand(4))


def test_published_results_require_complete_and_matched_runs():
    from .publish import REPORT, check, read

    report = read(REPORT)
    check(report)
    with pytest.raises(ValueError, match="Mismatched local runs"):
        check({**report, "gemma": {**report.get("gemma", {}), "weights": {}}})
    with pytest.raises(ValueError, match="held-out"):
        check({**report, "split": "dev"})
    with pytest.raises(ValueError, match="Incomplete"):
        check({**report, "gates": {}})
    report["replay"]["primary"]["opening"]["n"] -= 1
    with pytest.raises(ValueError, match="Incomplete"):
        check(report)


def test_slow_scoring_can_miss_the_request_deadline_despite_a_good_boundary():
    late = close(1, 30)
    late["at_ns"] = 1_600_000_000
    result = counts([clip([begin(1), late])])
    assert result["timely"] == 1 and result["request_on_time"] == 0
    assert result["readout_ms"]["p50"] == result["with_native_samples_ms"]["p50"] == 600


def test_unanswered_or_superseded_local_predictions_do_not_get_credit_for_waiting():
    from .local import predict

    class SlowModel:
        def predict(self, media, instruction, pcm):
            return {"status": "abstain", "elapsed_ms": 450}

    stream = [begin(1), {**close(1, 30), "start_sample": 0}, begin(33), close(33, 48, "pause")]
    result = predict(SlowModel(), None, np.zeros(48 * 640, dtype="<i2"), stream, 16_000)
    assert result == {"status": "withheld", "calls": 1, "checks": []}
    assert predict(SlowModel(), None, None, [], 0) == {"status": "withheld", "calls": 0, "checks": []}


@pytest.mark.asyncio
async def test_consultation_reaches_real_controller_without_earning_a_click():
    events = [begin(1), close(1, 30, "context")]
    reviewed = {}
    observed = await deliver(np.zeros(50 * 640, dtype="<i2"), events, checked=reviewed)
    assert not observed and set(reviewed) == {1}
    row = {"case": "control", "proposal": "opening", "arm": "repeat", "trigger": "", "offered_ms": "1750"}
    result = due(row, {"opening": (0, 1000, None)}, events, observed, reviewed)
    assert result["status"] == "unavailable" and result["review_only"]
    counts = classify([clip(events)])
    assert counts["policy"]["correct"] == 0 and counts["reviewed"] == 1


@pytest.mark.parametrize("word,clicks", [("resume", 0), ("pause", 0), ("request", 1), ("request now", 0)])
def test_standalone_prompt_cannot_resume_and_review_time_is_charged(word, clicks):
    from .local import predict

    class Model:
        def generate(self, image, guide, instruction, pcm, **kwargs):
            assert "no unfinished task" in guide and pcm
            return word, {"elapsed_ms": 300}

        def predict(self, media, instruction, pcm):
            return {"status": "point", "point": [10, 20], "elapsed_ms": 200}

    events = [begin(1), {**close(1, 30, "context"), "start_sample": 0}]
    result = predict(Model(), "board", np.zeros(48 * 640, dtype="<i2"), events, 16_000)
    assert result["calls"] == 1 + clicks
    if clicks:
        assert result["after_speech_ms"] == 710
    else:
        assert result["status"] == "withheld"
    superseded = predict(Model(), "board", np.zeros(48 * 640, dtype="<i2"), events + [begin(34)], 16_000)
    assert superseded["calls"] == 1 and superseded["status"] == "withheld"


def test_invalid_timing_and_invalid_model_outputs_cannot_win_a_pair():
    from .context import report

    rows = [
        {
            "expected": "resume",
            "route": "context",
            "audio": "pause",
            "context": "resume",
            "routed": "resume",
        },
        {
            "expected": "stop",
            "route": "context",
            "audio": "stop",
            "context": "request",
            "routed": "request",
        },
        {
            "expected": "aside",
            "route": "aside",
            "audio": "invalid",
            "context": "invalid",
            "routed": "aside",
        },
    ]
    for row in rows:
        row.update(audio_ms=12, context_ms=102)
    rows.append(
        dict.fromkeys(["route", "audio", "context", "routed"], "invalid_timing") | {"expected": "stop"}
    )
    result = report(rows)
    assert result["paired"] == {"gained": 1, "lost": 1}
    assert result["consultations"]["context"]["n"] == 2
    assert result["all"]["routed"]["correct"] == 2 and result["all"]["routed"]["bad_releases"] == 1
    assert result["model_ms"]["context"]["n"] == 3
    baseline = result["all"]["routed_baseline"]
    assert baseline["correct"] == 2 and baseline["bad_releases"] == 0
    assert baseline["matrix"][3][3] == 1 and baseline["matrix"][0][-1] == 1
    assert result["consultation_ms"]["audio"] == {"n": 2, "p50_ms": 12, "p95_ms": 12}
    assert report(rows[2:])["consultation_ms"] == {"audio": None, "context": None}


def test_stop_controls_charge_risky_reviews_and_count_missed_speech(monkeypatch, tmp_path):
    from . import local

    pcm = np.zeros(16_000, dtype="<i2")
    monkeypatch.setattr(local, "ROOT", tmp_path)
    monkeypatch.setattr(local, "human_test", lambda: [("stop", pcm), ("stop", pcm), ("_silence_", pcm)])
    monkeypatch.setattr(local, "noise", lambda _: [pcm])
    reviews = iter(["request", "stop"])
    calls = []

    def check(model, audio, image, *, state):
        assert image.exists() and state and audio
        calls.append(model)
        return next(reviews), 1

    monkeypatch.setattr(local, "interpret", check)
    events = iter(
        [
            [
                begin(1),
                {**close(1, 25, "context"), "start_sample": 0},
                begin(27),
                {**close(27, 38, "context"), "start_sample": 26 * 640},
            ],
            [],
            [],
            [begin(1), close(1, 22, "aside")],
        ]
    )
    counts = local.review_controls("proxy", lambda audio: {"events": next(events)})
    assert calls == ["proxy", "proxy"]
    assert counts["stop"] == {
        "n": 2,
        "opened": 1,
        "reviewed": 1,
        "ended": 1,
        "possible_release": 1,
        "review_outputs": {"request": 1, "stop": 1},
    }
    assert counts["_silence_"]["opened"] == 0
    assert counts["environment"]["opened"] == 1 and counts["environment"]["possible_release"] == 0


def test_published_comparisons_reject_unmatched_models_and_missing_controls():
    from .publish import REPORT, check, read

    data = read(REPORT)
    if data["split"] == "paired":
        return
    data["pixels"]["revision"] = "other"
    with pytest.raises(ValueError, match="Incomplete"):
        check(data)
    data = read(REPORT)
    data["gemma"]["controls"]["stop"]["n"] -= 1
    with pytest.raises(ValueError, match="Incomplete"):
        check(data)
    data = read(REPORT)
    data["context"]["consultation_ms"]["context"]["n"] -= 1
    with pytest.raises(ValueError, match="Incomplete"):
        check(data)


def test_interleaved_reference_sees_identical_prompts_in_both_orders():
    from .interleave import Interleaved, compare

    calls = []

    def engine(which):
        def process(audio):
            calls.append((which, audio.tobytes()))
            end = 42 if which == "current" else 36
            return {"startup_us": 10, "packet_ns": [40], "events": [begin(13), close(13, end)]}

        return process

    meter = Interleaved(engine("previous"), engine("current"))
    for i in range(2):
        meter.clip(np.full(16_000, i + 1, dtype="<i2"), str(i), "request")
    assert [name for name, _ in calls] == ["previous", "current", "current", "previous"]
    assert calls[0][1] == calls[1][1] != calls[2][1] == calls[3][1]
    result = compare(meter.rows)
    assert result["previous"]["premature"] == 2 and result["current"]["timely"] == 2
    assert result["gained"] == 2 and result["lost"] == 0
    with pytest.raises(ValueError, match="Unpaired"):
        compare([(meter.rows[0][0], meter.rows[1][1])])
    calls.clear()
    control = Interleaved(engine("serial"), engine("batch"), engine("current"))
    for i in range(3):
        control.clip(np.full(16_000, i + 1, dtype="<i2"), str(i), "request")
    assert [name for name, _ in calls] == [
        "serial",
        "batch",
        "current",
        "batch",
        "current",
        "serial",
        "current",
        "serial",
        "batch",
    ]


def test_acoustic_timing_is_relative_to_the_loudest_block_and_anchored_at_eof():
    from .interleave import trailing_ms

    wave = np.repeat(np.array([10_000, 150, 0, 0], dtype="<i2"), 160)
    assert trailing_ms(wave, 30) == 30
    assert trailing_ms(wave, 40) == 20
    assert trailing_ms(np.pad(wave, (13, 0)), 40) == 20
    assert trailing_ms(wave * 2, 40) == 20
    with pytest.raises(ValueError, match="No sound"):
        trailing_ms(np.zeros(160), 40)


def test_interleaved_report_uses_the_same_recordings_and_published_clients():
    from .assets import sha
    from .interleave import REFERENCE, REPORT
    from .publish import REPORT as release
    from .publish import read

    data = read(REPORT)
    assert data["reference_sha256"] == sha(REFERENCE)
    assert data["reference_weights"] == read(REFERENCE)["weights"]
    assert data["weights"] == read(release)["weights"]
    new = {name: data["weights"][name] for name in ("ending.onnx", "continuation.json")}
    assert data["weights"] == {**data["reference_weights"], **new}
    assert data["mac_sha256"] == read(release)["mac_sha256"]
    assert data["previous_profile"]["packet_ms"]["n"] == data["current_profile"]["packet_ms"]["n"]
    acoustic = data["arena_from_last_sound_db_below_peak"]
    assert set(acoustic) == {"30", "40", "50"}
    for row in acoustic.values():
        assert row["tail_ms"]["n"] == 26
        for side in ("previous", "current"):
            assert row[side]["readout_ms"]["n"] == data["arena"][side]["timely"]
    for key, n in (("screens", 256), ("osworld", 102), ("arena", 26)):
        row = data[key]
        old, new = row["previous"], row["current"]
        assert row["n"] == old["n"] == new["n"] == n
        for arm in (old, new):
            assert sum(arm["single_routes"].values()) == n
            assert arm["any_stop"] >= arm["single_routes"].get("stop", 0)
        assert old["timely"] - row["lost"] == new["timely"] - row["gained"]
        assert row["paired_readout_change_ms"]["n"] == old["timely"] - row["lost"]


def test_window_control_only_changes_encoder_window_and_measures_both_conditions():
    import hashlib

    from .publish import REPORT as release
    from .publish import read
    from .windows import REPORT, control_source, single_thread_source

    data = read(REPORT)
    assert data["weights"] == read(release)["weights"]
    assert data["mac_sha256"] == read(release)["mac_sha256"]
    assert data["control_decisions_sha256"] == hashlib.sha256(control_source().encode()).hexdigest()
    assert data["single_runtime_sha256"] == hashlib.sha256(single_thread_source().encode()).hexdigest()
    assert data["padded_audio_seconds"] > 0
    for arm in ("single_thread", "streaming", "whole_recording"):
        assert data["probe_cpu_seconds"][arm] > 0
    for key, n in (("osworld", 102), ("arena", 26)):
        row = data[key]
        whole, streaming = row["whole_recording"], row["streaming"]
        assert row["n"] == row["single_thread"]["n"] == whole["n"] == streaming["n"] == n
        assert row["single_thread"]["streamed"] == whole["streamed"] == 0 < streaming["streamed"] <= n
        assert row["paired_readout_change_ms"]["n"] == whole["timely"] - row["lost"]
        assert row["paired_work_change_ms"]["n"] == n


def test_streaming_charges_prefixes_invalidated_windows_and_queued_inference():
    from .measure import Measure

    partial = close(1, 21, "fragment", accepted=False) | {"ns": 6_000_000, "queued_ns": 3_000_000}
    finished = close(1, 30) | {
        "ns": 8_000_000,
        "queued_ns": 1_000_000,
        "recent": "stop",
        "decision": "context",
        "scores": [0, 0, 0, 0, 0.99, 0.01],
    }
    output = {
        "events": [begin(1), partial, finished],
        "windows": [{"ns": 7_000_000}, {"ns": 9_000_000}],
        "packet_ns": [12000],
        "startup_us": 150,
    }
    meter = Measure(lambda _: output)
    row = describe(meter.evaluate(None), 0, 16_000)
    summary = counts([row])
    assert summary["total_scoring_ms"] == 30
    assert summary["streamed"] == summary["tail_disagreements"] == summary["review_on_time"] == 1
    assert summary["readout_by_480"] == 1 and summary["request_on_time"] == 0
    profile = meter.profile()
    assert profile["window_ms"]["p50"] == 8 and profile["queue_ms"]["p50"] == 2


def test_a_late_stop_does_not_hide_an_earlier_release_on_a_split_command():
    from .streaming import late_summary

    split = clip([begin(1), close(1, 18), begin(21), close(21, 30)], "stop") | {"id": "cancel"}
    held = clip([begin(1), close(1, 30, "context")], "stop") | {"id": "cancel"}
    summary = late_summary([(split, held)])
    assert summary["previous"]["any_release"] == summary["removed_releases"] == 1
    assert summary["previous"]["single_routes"] == {"invalid_timing": 1}
    assert summary["current"]["single_routes"] == {"context": 1}
    assert summary["current"]["any_release"] == summary["new_releases"] == 0
    assert summary["paired_readout_change_ms"] == {"n": 0}


def test_paced_run_requires_every_arrival_and_does_not_invent_an_end():
    from .streaming import paced

    wave = np.zeros(16_000, dtype="<i2")
    n = len(packets(wave)[0]) // 640
    missing = {"events": [begin(13)], "packet_ns": [9_000] * n}
    with pytest.raises(ValueError, match="real-time"):
        paced(lambda _: missing, [("sample", wave)])
    result = paced(lambda _: missing | {"jitter_ns": [40_000_000] + [10] * (n - 1)}, [("sample", wave)])
    assert result["arrivals_one_packet_late"] == 1
    assert result["packet_ms"]["n"] == n
    assert result["clips"]["sample"]["ready_ms"] is None
    assert result["clips"]["sample"]["decisions"] == []


def test_correction_pairs_reuse_the_prefix_and_never_cross_speakers():
    from .streaming import corrections

    voices = [
        ({"speaker": name, "label": label, "text": label}, np.full(16_000, value, dtype="<i2"))
        for name, value in (("a", 9), ("b", 13))
        for label in ("request", "request", "stop")
    ]
    cases = list(corrections(voices, clauses=2, stops_per_voice=1, minimum_seconds=2))
    assert len(cases) == 2
    for (prefix, cancelled), value in zip(cases, (9, 13), strict=True):
        np.testing.assert_array_equal(prefix, cancelled[: len(prefix)])
        assert np.all(cancelled[len(prefix) : len(prefix) + 1600] == 0)
        assert np.all(cancelled[cancelled != 0] == value)
    with pytest.raises(ValueError, match="duration"):
        list(corrections(voices, clauses=2, stops_per_voice=1, minimum_seconds=3))


def test_published_late_and_paced_results_match_the_evaluated_sources():
    from .assets import sha
    from .interleave import REFERENCE
    from .publish import REPORT as release
    from .publish import read
    from .streaming import REPORT

    data = read(REPORT)
    assert data["reference_sha256"] == sha(REFERENCE)
    assert data["reference_weights"] == read(REFERENCE)["weights"]
    assert data["weights"] == read(release)["weights"]
    new = {name: data["weights"][name] for name in ("ending.onnx", "continuation.json")}
    assert data["weights"] == {**data["reference_weights"], **new}
    assert data["mac_sha256"] == read(release)["mac_sha256"]
    for key in ("requests", "cancellations", "long_requests", "long_cancellations"):
        group = data[key]
        n = 40 if key.startswith("long_") else 24
        old, new = group["previous"], group["current"]
        for arm in (old, new):
            assert sum(arm["single_routes"].values()) == arm["n"] == n
            assert arm["readout_by_480"] <= arm["timely"]
            assert arm["tail_disagreements"] <= arm["tail_checks"] <= arm["n"]
        assert old["any_release"] - group["removed_releases"] == new["any_release"] - group["new_releases"]
    live = data["paced"]
    assert set(live["clips"]) == {
        "stop",
        "request",
        "long",
        "cancel",
        "streamed",
        "streamed_cancel",
        "arena_first",
        "arena_last",
    }
    assert (
        sum(r["packets"] for r in live["clips"].values())
        == live["packet_ms"]["n"]
        == live["arrival_delay_ms"]["n"]
    )
    assert sum(r["late_packets"] for r in live["clips"].values()) == live["arrivals_one_packet_late"]
    assert max(r["max_packet_ms"] for r in live["clips"].values()) == live["packet_ms"]["max"]
    assert max(r["max_arrival_delay_ms"] for r in live["clips"].values()) == live["arrival_delay_ms"]["max"]


def test_review_does_not_replace_direct_releases_or_give_credit_for_split_turns():
    from .late import summarize

    rows = [
        {"route": "invalid_timing", "direct": True, "ready": None},
        {"route": "request", "direct": True, "ready": 100},
        {
            "route": "context",
            "direct": False,
            "ready": 200,
            "short": {"word": "stop", "ms": 100, "shortened": True},
            "long": {"word": "resume", "ms": 200, "shortened": False},
        },
    ]
    short, long = summarize(rows, "short"), summarize(rows, "long")
    assert short["possible_release"] == 2 and long["possible_release"] == 3
    assert short["direct"] == long["direct"] == 2
    assert short["decision_ms"]["n"] == long["decision_ms"]["n"] == 2
    assert short["decision_ms"]["p50"] == 200 and long["decision_ms"]["p50"] == 250
    assert short["shortened"] == 1 and long["shortened"] == 0


def test_late_review_preserves_the_final_samples_and_varies_one_input_at_a_time(monkeypatch):
    from . import late

    calls = []

    def heard(model, audio, screen, *, state):
        calls.append((audio, screen, state))
        return "request", 100

    monkeypatch.setattr(late, "interpret", heard)
    wave = np.arange(500_000, dtype="<i2").tobytes()
    for mode in late.VIEWS:
        assert late.interpret_view(None, mode, wave, "screen")["shortened"]
    ending = wave[-2 * 168 * 640 :]
    assert calls == [
        (wave[-960_000:], "screen", late.STATE),
        (ending, "screen", late.STATE),
        (ending, None, late.STATE),
        (ending, None, ""),
    ]


def test_late_review_views_use_the_same_real_routing_and_model():
    from .assets import sha
    from .late import REPORT, VIEWS
    from .publish import REPORT as release
    from .publish import read
    from .streaming import REPORT as paired

    study = read(REPORT)
    assert study["streaming_sha256"] == sha(paired)
    assert study["samples"] == VIEWS
    for key in ("weights", "mac_sha256", "revision", "image_sha256", "prompt_sha256"):
        assert study[key] == read(release)["context"][key]
    original = study["combined"]["audio_6_72s"]
    extra = study["check_direct"]["additional_reviews"]
    final = study["check_direct"]["all"]
    assert extra["review_ms"]["n"] == extra["valid_requests"] + extra["cancellations"]
    assert final["review_ms"]["n"] == original["review_ms"]["n"] + extra["review_ms"]["n"]
    assert final["recognized_stops"] == original["recognized_stops"] + extra["recognized_stops"]
    assert final["cancelled_releases"] == (
        original["cancelled_releases"] - extra["cancellations"] + extra["cancelled_releases"]
    )
    assert final["correct_requests"] == (
        original["correct_requests"] - extra["valid_requests"] + extra["correct_requests"]
    )
    assert set(study["views"]) == set(study["combined"]) == set(VIEWS)
    for name, mode in study["views"].items():
        assert set(mode) == {"requests", "cancellations", "long_requests", "long_cancellations"}
        combined = study["combined"][name]
        assert combined["valid_requests"] == combined["cancellations"] == 64
        assert combined["review_ms"]["n"] == sum(r["review_ms"]["n"] for r in mode.values())
        assert combined["cancelled_releases"] == sum(
            mode[k]["possible_release"] for k in ("cancellations", "long_cancellations")
        )
        for expected, column, suffix in (
            ("request", "correct_requests", "requests"),
            ("stop", "recognized_stops", "cancellations"),
        ):
            assert combined[column] == sum(
                row["routes"].get(expected, 0) + row["review_outputs"].get(expected, 0)
                for key, row in mode.items()
                if key.endswith(suffix)
            )
        for key, row in mode.items():
            trial = read(paired)[key]["current"]
            reviews = trial["single_routes"].get("context", 0)
            assert row["n"] == trial["n"] and row["routes"] == trial["single_routes"]
            assert row["review_ms"]["n"] == sum(row["review_outputs"].values()) == reviews
            assert row["decision_ms"]["n"] == trial["timely"]
            assert 0 <= row["shortened"] <= reviews
            assert row["direct"] == trial["any_release"]
            assert row["direct"] <= row["possible_release"] <= row["direct"] + reviews


def test_additional_review_keeps_existing_answers_and_charges_a_split_release(monkeypatch, tmp_path):
    from contextlib import nullcontext

    from . import late

    rows = [
        {"id": "cancel", "group": "cancellations", "direct": True, "route": "request"},
        {"id": "split", "group": "long_cancellations", "direct": True, "route": "invalid_timing"},
        {
            "id": "ok",
            "group": "requests",
            "direct": False,
            "route": "context",
            "audio_6_72s": {"word": "request", "ms": 250},
        },
    ]

    def selected(process, route):
        assert route == "request"
        return [(r, b"cancel" if r["route"] == route else None) for r in rows]

    def check(model, view, clip, image):
        assert view == "audio_6_72s" and clip == b"cancel" and image is None
        return {"word": "stop", "ms": 350}

    monkeypatch.setattr(late, "ROOT", tmp_path)
    monkeypatch.setattr(late, "probe", lambda path: nullcontext())
    monkeypatch.setattr(late, "selected", selected)
    monkeypatch.setattr(late, "interpret_view", check)
    data = late.check_direct(None, rows)
    assert data["additional_reviews"]["review_ms"]["n"] == 1
    assert data["all"]["review_ms"]["n"] == 2
    assert data["all"]["recognized_stops"] == data["all"]["cancelled_releases"] == 1
    assert data["all"]["correct_requests"] == 1
    assert rows[0]["direct"] and rows[0]["route"] == "request"
