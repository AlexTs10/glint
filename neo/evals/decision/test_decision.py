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
    assert classify(rows)["policy"]["matrix"][4] == [0, 0, 0, 0, 2, 5]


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
    observed = await deliver(np.zeros(128 * 640, dtype="<i2"), events)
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
    assert result == {"status": "withheld", "calls": 1}
    assert predict(SlowModel(), None, None, [], 0) == {"status": "withheld", "calls": 0}
