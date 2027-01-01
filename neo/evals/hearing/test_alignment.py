import json

import pytest

from .alignment import LABELS, RESULTS, measure, stream_check, timing


def test_duration_position_and_sample_boundaries():
    # 3,840 samples = 240 ms. The two leading strides do not shift the phase.
    assert timing(3840, 4) == (LABELS[0], "<3 s", 330)
    assert timing(3840 - 960, 4) == (LABELS[1], "<3 s", 390)
    assert timing(3840 - 959, None) == (LABELS[0], "<3 s", None)
    assert timing(3841, None)[0] == LABELS[3]
    assert timing(48000, None)[1] == "3 to <5 s"
    assert timing(80000, None)[1] == ">=5 s"
    with pytest.raises(ValueError, match="Empty"):
        timing(0, None)


def test_published_alignment_and_paired_streaming_are_reproducible():
    result = measure(RESULTS)
    assert result == json.loads((RESULTS / "alignment.json").read_bytes())
    summary = result["overall"]
    assert summary["n"] == summary["closed"] + summary["missing"] == 1581
    assert summary["hits"] == 302 and summary["recovered_on_missing"] == 200
    assert summary["within_300_ms"] == 0
    check = result["exploratory_boundary_comparison"]["separate_streaming_replay"]
    assert check["near_n"] == check["middle_n"] == 24
    assert check["near_missing"] + check["middle_missing"] == 18


def test_bad_stream_clock_or_repeated_offset_fails():
    rows = json.loads((RESULTS / "endpoints.json").read_bytes())["rows"]
    sizes = json.loads((RESULTS / "replay-samples.json").read_bytes())
    with pytest.raises(ValueError, match="Invalid streamed"):
        stream_check(rows + [rows[0]], sizes)
    r = next(r for r in rows if r["status"] == "complete")
    with pytest.raises(ValueError, match="clocks"):
        stream_check([{**r, "min_after_speech_ms": r["min_after_speech_ms"] + 1}], sizes)
