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
    from .interleave import Paired, compare

    calls = []

    def engine(which):
        def process(audio):
            calls.append((which, audio.tobytes()))
            end = 42 if which == "current" else 36
            return {"startup_us": 10, "packet_ns": [40], "events": [begin(13), close(13, end)]}

        return process

    meter = Paired(engine("previous"), engine("current"))
    for i in range(2):
        meter.clip(np.full(16_000, i + 1, dtype="<i2"), str(i), "request")
    assert [name for name, _ in calls] == ["previous", "current", "current", "previous"]
    assert calls[0][1] == calls[1][1] != calls[2][1] == calls[3][1]
    result = compare(meter.rows)
    assert result["previous"]["premature"] == 2 and result["current"]["timely"] == 2
    assert result["gained"] == 2 and result["lost"] == 0
    with pytest.raises(ValueError, match="Unpaired"):
        compare([(meter.rows[0][0], meter.rows[1][1])])


def test_interleaved_report_uses_the_same_recordings_and_published_clients():
    from .assets import sha
    from .interleave import REFERENCE, REPORT
    from .publish import REPORT as release
    from .publish import read

    data = read(REPORT)
    assert data["reference_sha256"] == sha(REFERENCE)
    assert data["weights"] == read(REFERENCE)["weights"] == read(release)["weights"]
    assert data["mac_sha256"] == read(release)["mac_sha256"]
    assert data["previous_profile"]["packet_ms"]["n"] == data["current_profile"]["packet_ms"]["n"]
    for key, n in (("screens", 256), ("osworld", 102), ("arena", 26)):
        row = data[key]
        old, new = row["previous"], row["current"]
        assert row["n"] == old["n"] == new["n"] == n
        assert old["timely"] - row["lost"] == new["timely"] - row["gained"]
        assert row["paired_readout_change_ms"]["n"] == old["timely"] - row["lost"]
