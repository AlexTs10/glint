"""Regression checks that run without microphone access, cached recordings or a server."""

import hashlib
from collections import Counter

import numpy as np
import pytest

from .assets import sha
from .corpus import VOICES
from .corrections import FAMILIES, REPORT, SIDES, contrast, examples, mixed, word_results
from .data import clip
from .interleave import REFERENCE
from .pairs import PAIRS, SPEAKERS, inventory, key
from .publish import REPORT as release
from .publish import read


def test_new_pairs_hold_out_both_voices_and_phrases():
    rows = inventory()
    assert set(SPEAKERS["holdout"]).isdisjoint(v for group in VOICES.values() for v in group)
    assert Counter(r["split"] for r in rows) == {"train": 1020, "dev": 104, "holdout": 128}
    assert len({r["id"] for r in rows}) == len(rows)
    splits = {}
    for stop, ask in zip(rows[::2], rows[1::2], strict=True):
        assert all(stop[k] == ask[k] for k in ("pair", "split", "family", "speaker", "speed"))
        assert stop["family"] in FAMILIES
        assert (stop["label"], ask["label"]) == ("stop", "request")
        for r in (stop, ask):
            assert splits.setdefault(key(r["text"]), r["split"]) == r["split"]


def test_matched_prefix_cannot_depend_on_expected_intent():
    first = np.arange(20, dtype="<i2")
    initial = {("voice", 1): first}
    rows = [
        ({"speaker": "voice", "pair": "b", "label": k}, np.array([v], dtype="<i2"))
        for k, v in (("stop", 0), ("request", 1))
    ]
    (_, a), (_, b) = examples(rows, initial, prefixed=True)
    np.testing.assert_array_equal(a[: len(first)], first)
    np.testing.assert_array_equal(a[:-1], b[:-1])
    assert len(a) == len(first) + 1600 + 1 and a[-1] != b[-1]


def test_both_polarities_require_one_timely_decision_and_retain_split_leaks():
    ask = {
        "expected": "request",
        "timely": True,
        "decisions": ["request"],
        "ready": 120,
        "split": False,
        "release_ms": [120],
    }
    cancel = {
        "expected": "stop",
        "timely": True,
        "decisions": ["stop"],
        "ready": 200,
        "split": False,
        "release_ms": [],
    }
    assert contrast([("a", ask), ("a", cancel)])["both_correct"] == 1
    split = dict(cancel, timely=False, decisions=["request", "stop"], split=True, release_ms=[100])
    data = contrast([("a", ask), ("a", split)])
    assert data["both_correct"] == 0
    assert data["stop"]["any_release"] == data["stop"]["split"] == 1
    with pytest.raises(ValueError, match="Duplicate"):
        contrast([("a", ask), ("a", ask)])
    with pytest.raises(ValueError, match="Unmatched"):
        contrast([("a", ask), ("b", cancel)])


def test_controlled_and_untrimmed_recordings_separate_early_releases():
    prefix = np.ones(1600, dtype="<i2")
    for length in (0, 90, 1600):
        with pytest.raises(ValueError, match="No audible"):
            mixed(prefix, np.zeros(length, dtype="<i2"), aligned=True)
    word = np.pad(prefix * 1000, (6400, 8000))
    original, start = mixed(prefix, word, aligned=False)
    assert start == 500
    np.testing.assert_array_equal(original, np.concatenate((prefix, word)))
    aligned, at = mixed(prefix, word, aligned=True)
    assert at == 200 and aligned[3199] == 0 and aligned[3200] == 1000
    # The pre-existing training corpus kept three blocks at each edge.
    np.testing.assert_array_equal(clip(word), word[5920:8480])
    row = {
        "decisions": ["request", "stop"],
        "release_ms": [210],
        "split": True,
        "single": False,
        "no_end": False,
    }
    scored = word_results([(row, start), (row, at)])
    assert scored["release_before_word"] == scored["release_from_word_onset"] == 1
    assert scored["split_with_release_from_onset"] == 1
    assert scored["one_turn_stop"] == 0 and scored["any_release"] == 2


def test_holdout_uses_frozen_builds_and_every_pair():
    report = read(REPORT)
    assert report["reference_sha256"] == sha(REFERENCE)
    assert report["reference_weights"] == read(REFERENCE)["weights"]
    assert report["pairs_sha256"] == sha(PAIRS)
    assert report["weights"] == read(release)["weights"]
    assert report["mac_sha256"] == read(release)["mac_sha256"]
    for side in SIDES:
        for mode in ("standalone", "prefixed"):
            groups = report[mode][side]
            assert groups["all"]["both_correct"] == sum(groups[f]["both_correct"] for f in FAMILIES)
            for family in ("all", *FAMILIES):
                row = groups[family]
                assert row["pairs"] == (64 if family == "all" else 16)
                for label in ("request", "stop"):
                    scores = row[label]
                    assert row["both_correct"] <= scores["routes"].get(label, 0)
                    assert sum(scores["routes"].values()) == row["pairs"]
                    assert scores["any_release"] >= scores["routes"].get("request", 0)
                    assert (
                        scores["ready_ms"]["n"] + scores["routes"].get("invalid_timing", 0) == row["pairs"]
                    )
        for name in ("aligned", "original"):
            group = report[name][side]
            assert group["n"] == 411
            assert group["split_with_release_from_onset"] <= min(
                group["release_from_word_onset"], group["split"]
            )
            assert group["one_turn_stop"] <= group["any_stop"] <= group["n"]
            assert (
                max(group["release_before_word"], group["release_from_word_onset"]) <= group["any_release"]
            )


def test_reversal_swaps_the_same_audio_without_changing_the_pause(monkeypatch):
    pytest.importorskip("torch")
    pytest.importorskip("onnxruntime")
    from . import ending

    def fixtures(fit):
        assert fit
        return [
            ({"speaker": "one", "label": k, "text": k}, np.full(3200, v, dtype="<i2"))
            for k, v in (("request", 100), ("stop", 200))
        ]

    monkeypatch.setattr(ending, "source", fixtures)
    pairs = ending.reordered()
    (cancel, a), (request, b) = next(pairs), next(pairs)
    assert ending.LABELS[cancel] == "stop" and ending.LABELS[request] == "request"
    np.testing.assert_array_equal(a > 0, b > 0)
    np.testing.assert_array_equal(a[a > 0], b[b > 0][::-1])
    assert a[a > 0][-1] > a[a > 0][0]


def test_relative_attention_ignores_padding_and_matches_a_single_turn():
    torch = pytest.importorskip("torch")
    pytest.importorskip("onnxruntime")
    from .ending import Ending

    net = Ending().eval()
    x = torch.linspace(-1, 1, 288 * 12).reshape(1, 12, 288)
    padded = torch.cat([x, torch.full((1, 5, 288), 4.0)], dim=1)
    mask = torch.arange(17)[None] < 12
    with torch.no_grad():
        torch.testing.assert_close(net(x), net(padded, mask))
        raw = net.logits(x).softmax(-1)
        final = net(x).softmax(-1)
        assert raw.shape == (1, 4) and final.shape == (1, 3)
        torch.testing.assert_close(raw[:, :2], final[:, :2])
        torch.testing.assert_close(raw[:, 2:].sum(-1), final[:, 2])


def test_release_cannot_hide_a_late_or_unseen_cancellation():
    from .publish import check
    from .streaming import REPORT as streaming

    data = read(release)
    for path in (streaming, REPORT):
        assert data["correction_sha256"][path.name] == sha(path)
    flag = "no_direct_contrast_release"
    data["gates"][flag] = not data["gates"][flag]
    with pytest.raises(ValueError, match="Incomplete"):
        check(data)


def test_pilot_and_final_fit_compare_the_same_public_cases():
    from .interleave import REPORT as matched

    pilot = read(REPORT.with_name("decision-pilot.json"))
    final = read(matched)
    original = PAIRS.read_bytes().split(b"[train condition]")[0]
    assert pilot["ending"]["pairs_sha256"] == hashlib.sha256(original).hexdigest()
    # The first fit had different cutoffs and lacked the continuation check.
    changed = {k for k, v in final["mac_sha256"].items() if pilot["mac_sha256"][k] != v}
    assert changed == {"DriveCore/Decisions.swift"}
    assert pilot["reference_sha256"] == final["reference_sha256"]
    assert pilot["weights"]["ending.onnx"] != final["weights"]["ending.onnx"]
    assert pilot["weights"] == {
        **final["reference_weights"],
        "ending.onnx": pilot["weights"]["ending.onnx"],
    }
    for group in ("screens", "osworld", "arena"):
        assert pilot[group]["input_sha256"] == final[group]["input_sha256"]
        for side in SIDES:
            trial = pilot[group][side]
            assert sum(trial["single_routes"].values()) == final[group]["n"]
            assert trial["any_stop"] >= trial["single_routes"].get("stop", 0)


def test_review_changes_only_held_turns_and_never_undoes_a_split_release():
    from .review import score

    def turn(pair, label, route, reply=None):
        split = route == "invalid_timing"
        decisions = ["request", "stop"] if split else [route]
        row = {
            "expected": label,
            "timely": not split,
            "decisions": decisions,
            "split": split,
            "ready": None if split else 220,
            "release_ms": [120] if "request" in decisions else [],
        }
        return pair, row, route, {"answer": reply} if reply else None

    rows = [
        turn("a", "stop", "invalid_timing"),
        turn("a", "request", "request"),
        turn("b", "stop", "context", "resume"),
        turn("b", "request", "context", "stop"),
        turn("c", "stop", "context", "stop"),
        turn("c", "request", "context", "request"),
    ]
    assert score(rows, "answer") == {
        "reviews": 4,
        "both_correct": 1,
        "cancelled_releases": 2,
        "recognized_stops": 1,
        "correct_requests": 2,
        "false_stops": 1,
    }
    assert rows[-1][1]["decisions"] == ["context"]


def test_wanted_request_attribution_does_not_blame_ending_for_upstream_errors():
    from .review import request_stage

    event = {"event": "request", "scores": [0.1, 0, 0, 0, 0.90, 0]}
    assert request_stage("invalid_timing", None) == "invalid_timing"
    assert request_stage("request", None) == "request"
    assert request_stage("stop", {"event": "stop"}) == "primary_label"
    assert request_stage("context", event) == "ending_context"
    assert request_stage("stop", event) == "ending_stop"
    event["scores"][4] = 0.89
    assert request_stage("context", event) == "primary_confidence"


def test_published_review_only_changes_decisions_deferred_by_that_client():
    from .late import REPORT as late
    from .review import MODES, VIEWS
    from .review import REPORT as reviewed

    report = read(reviewed)
    source = read(REPORT)
    assert report["corrections_sha256"] == sha(REPORT)
    for k in ("revision", "image_sha256", "prompt_sha256"):
        assert report[k] == read(late)[k]
    assert set(report["views"]) == set(VIEWS)
    for mode in MODES:
        stages = report["current_wanted_requests"][mode]
        wanted = source[mode]["current"]["all"]
        assert sum(stages.values()) == wanted["pairs"]
        for route in ("request", "invalid_timing"):
            assert stages.get(route, 0) == wanted["request"]["routes"].get(route, 0)
        for side in SIDES:
            local = source[mode][side]["all"]
            stop, ask = local["stop"], local["request"]
            for view in VIEWS:
                row = report["views"][view][mode][side]
                assert row["reviews"] == sum(r["routes"].get("context", 0) for r in (stop, ask))
                assert (
                    local["both_correct"]
                    <= row["both_correct"]
                    <= min(row["correct_requests"], row["recognized_stops"])
                )
                assert (
                    stop["any_release"]
                    <= row["cancelled_releases"]
                    <= (stop["any_release"] + stop["routes"].get("context", 0))
                )
                assert row["correct_requests"] + row["false_stops"] <= local["pairs"]
                assert row["recognized_stops"] + row["cancelled_releases"] <= local["pairs"]


def test_continuation_training_stops_at_confident_voice_and_omits_uncertain_onset():
    pytest.importorskip("sklearn")
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    from .continuation import PACKET, examples

    scores = np.zeros((68, 3))
    scores[41, 2] = 0.8
    scores[47, 1] = 0.9
    state = np.arange(68 * 48).reshape(-1, 48)
    sample = list(examples(scores, state, 44 * PACKET, 64 * PACKET))
    assert [label for _, label in sample] == [0, 0, 1, 1]
    for (row, _), i in zip(sample, (42, 43, 45, 46), strict=True):
        np.testing.assert_array_equal(row[:48], state[i])
        np.testing.assert_array_equal(row[48:], state[41])
    assert not list(examples(np.zeros_like(scores), state, 0, 0))


def test_unused_speaker_selection_excludes_every_prior_and_test_speaker():
    from .overlap import N, select

    valid = {"a", "b", "used"}
    data = [(i, f"x{i}", f"x{i}") for i in range(N)]
    data += [(0, "test", "test"), (1, "used", "used"), (2, "b", "b"), (3, "a", "a"), (4, "a", "a2")]
    chosen, n = select(list(reversed(data)), {"used"}, valid, {"test"})
    assert n == 2 and len(chosen) == len(set(chosen)) == N
    assert chosen[:2] == ["b", "a"]
    assert {"test", "used", "a2"}.isdisjoint(chosen)
    with pytest.raises(ValueError, match="overlapping"):
        select(data, set(), valid, {"b"})
    with pytest.raises(ValueError, match="Missing additional"):
        select(data[:2], set(), valid, {"test"})


def test_same_binary_overlap_control_changes_only_continuation():
    from .assets import TEST_SHA, TRAIN_SHA
    from .overlap import PROMPTS, VOICES, N
    from .overlap import REPORT as overlap
    from .pairs import PREFIXES

    assert not set(VOICES).intersection(v for group in SPEAKERS.values() for v in group)
    assert not {key(p) for p in PROMPTS}.intersection(key(p) for p in PREFIXES)
    data = read(overlap)
    assert data["speech_commands_sha256"] == TRAIN_SHA != TEST_SHA
    assert data["validation_speakers"] + data["unused_training_partition_speakers"] == N
    for field in ("weights", "mac_sha256"):
        assert data[field] == read(release)[field]
    first = read(REPORT.with_name("decision-pilot.json"))["overlap"]
    assert first["input_sha256"] == read(REPORT)["input_sha256"]
    assert first["confirmation"]["inputs_sha256"] == data["input_sha256"]
    assert data["weights"] == {
        **first["weights"],
        "continuation.json": first["confirmation"]["continuation_sha256"],
    }
    assert data["control_sha256"] != data["weights"]["continuation.json"]
    for side in ("ending_only", "current"):
        assert data["requests"][side]["n"] == len(PROMPTS) * len(VOICES)
        for group in ("aligned", "original"):
            counts = data[group][side]
            assert counts["n"] == N
            assert counts["split_with_release_from_onset"] <= counts["release_from_word_onset"]
            assert counts["release_from_word_onset"] <= counts["any_release"] <= N
            assert counts["one_turn_stop"] <= counts["any_stop"] <= N
