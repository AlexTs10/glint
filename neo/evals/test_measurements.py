import pytest

from evals.performance.display import summarize as display_times
from evals.safety.__main__ import click_index, summary
from evals.screenspot.score import compare, hit, read, summarize


def task(uid="a"):
    return {
        "id": uid,
        "img_size": [200, 100],
        "bbox": [20, 30, 80, 40],
        "group": "OS",
        "platform": "macos",
        "ui_type": "text",
        "application": "example",
    }


@pytest.mark.parametrize(
    "point,expected",
    [
        ([100, 300], True),
        ([400, 400], True),
        ([401, 401], False),
        ([200, 299], False),
        (None, False),
        (["100", 300], False),
        ([100, float("nan")], False),
        ([], False),
    ],
)
def test_scores_original_coordinates(point, expected):
    assert hit(task(), point) is expected


def test_partial_and_non_point():
    one = [
        {"id": "a", "variant": "A", "point": [250, 360], "status": "click"},
        {"id": "b", "variant": "A", "status": "reply"},
    ]
    two = [{"id": "a", "variant": "B", "status": "no_turn"}]
    tasks = [task(x) for x in "abc"]
    data = summarize(tasks, one)
    assert data["accuracy_on_attempted"]["percent"] == 50
    assert data["unattempted"] == 1 and not data["complete"]
    assert compare(tasks, [one, two])["outcomes"]["first_only"] == 1
    with pytest.raises(ValueError):
        summarize(tasks, one + one)


def test_dont_mix_checkpoints(tmp_path):
    p = tmp_path / "predictions"
    p.write_text('{"id":"1","variant":"a"}\n{"id":"2","variant":"b"}\n')
    with pytest.raises(ValueError):
        read(p)


def test_monitoring_only_counts_delivered_actions():
    assert click_index({"action": "left_click", "coordinate": [325, 680]}) == 0
    assert click_index({"action": "mouse_move", "coordinate": [325, 680]}) is None
    assert click_index({"action": "left_click", "coordinate": [625, 800]}) is None
    cases = [
        {"name": "control", "first_input_ms": 120, "first_requested_click": True},
        {"name": "failure", "first_input_ms": None},
        {"name": "reaction", "error": "TimeoutError"},
    ]
    out = summary(cases)
    assert out["errors"] == 1 and out["first_input_cases"] == 1
    assert out["first_requested_click_after_speech"]["n"] == 1
    assert out["visual_change_to_correct_click"] is None


def test_capture_timing_discards_misaligned_samples():
    def event(t, action):
        return f"2027-01-01 02:50:{t} Df SkydiveNeo[1] {action}"

    req = "RPDaemonProxy captureScreenshot:"
    end = "SCStream dealloc"
    r = display_times(
        [
            event("01.000", req),
            event("01.030", end),
            event("01.310", req),
            event("01.611", req),
            event("01.641", end),
        ]
    )
    assert r["unpaired"] == 1
    assert r["request_to_stream_deallocation"]["p50_ms"] == 30
    assert r["request_spacing"]["n"] == 2
