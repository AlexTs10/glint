"""Exercise the dispatch path without a running model or a desktop session."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from neo_drive import training
from neo_drive.backend import Request
from neo_drive.fixtures import CASES
from neo_drive.native import Engine
from neo_drive.study import matches, timing


def test_checked_in_heads_have_identical_hearing_and_scoped_delta():
    folder = Path(__file__).resolve().parents[1] / "checkpoints"
    hearing = training.load(folder / "duplex.npz")
    joint = training.load(folder / "joint.npz")
    assert set(hearing) == {"weight", "bias", "busy"}
    assert all(np.array_equal(hearing[k], joint[k]) for k in hearing)
    assert np.count_nonzero(hearing["busy"])
    assert joint["delta"].shape == (12, 2048)
    assert np.linalg.norm(joint["delta"]) > 0


@pytest.mark.parametrize("name", ["hybrid-baseline", "hybrid-overlap", "hybrid-keys"])
def test_published_results_match_individual_examples(name):
    results = Path(__file__).resolve().parents[1] / "results"
    report = json.loads((results / f"{name}.json").read_text())
    expected = {key: keys for key, _, keys in CASES}
    cases = report["cases"]
    assert len({c["fixture"] for c in cases}) == len(cases) == 24
    for case in cases:
        command = Path(case["fixture"]).stem.split("-", 1)[1]
        row = {"name": command, "keys": expected[command]}
        assert case["correct"] == matches(row, case["result"])
        assert case["is_key"] == bool(row["keys"])
    assert report["keys"] == sum(c["correct"] for c in cases if c["is_key"])
    assert report["controls"] == sum(c["correct"] for c in cases if not c["is_key"])
    assert report["rejected"] == sum(c["result"]["action"] == "rejected" for c in cases)
    for field in ("p50", "p95"):
        assert timing([c["ms"] for c in cases])[field] == pytest.approx(
            report["decision_ms"][field], abs=0.11
        )


@pytest.mark.parametrize(
    ("same_image", "outcome", "rollback", "reuses"),
    [
        (True, "", False, True),
        (False, "", False, False),
        (True, "posted", False, False),
        (True, "", True, False),
    ],
)
def test_screen_cache_bound_to_pixels_and_history(same_image, outcome, rollback, reuses):
    calls = []

    def step(**kwargs):
        calls.append(kwargs)
        return {"raw_output": "OK"}

    def begin(**kwargs):
        assert kwargs["lang"] == "en"
        harness.active_session = SimpleNamespace(step_count=1)

    harness = SimpleNamespace(
        active_session=None,
        create_session=begin,
        pre_encode_screen_any_turn=lambda **kwargs: None,
        _rollback_unexecuted_gui_step=lambda *_: False,
        step_live=step,
        flush_pending_session_commit=lambda _: None,
    )
    engine = Engine(harness, None)
    img = SimpleNamespace(width=1280, height=720, size=(1280, 720))
    engine._prepare(SimpleNamespace(image=lambda: img, number=1, jpeg=b"pixels"))
    latest = SimpleNamespace(image=lambda: img, number=2, jpeg=b"pixels" if same_image else b"new")
    decision = engine._decode(latest, Request((1,), outcome), rollback)
    assert decision.text == "OK"
    assert (calls[0]["screenshot"] is None) is reuses
    assert calls[0]["frame_id"] == ("1" if reuses else "2")
    assert engine.prepared is None


@pytest.mark.parametrize("devices", [(0, 0), (0, 1)])
def test_hearing_reuses_execution_streams_but_no_session_data(devices):
    from neo_drive.native import Hearing

    created = []
    cuda = SimpleNamespace(Stream=lambda device: created.append(device) or object())
    harness = SimpleNamespace(device=devices[0], hearing_device=devices[1])
    first = Hearing(harness)
    streams = first._streams(cuda)
    first.pcm.extend(b"old input")
    first.state = {"kv": object()}
    for _ in range(64):
        new = Hearing(harness)
        assert new._streams(cuda) is streams
        assert not new.pcm and new.state is None
    assert created == list(dict.fromkeys(devices))
