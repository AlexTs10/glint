from pathlib import Path
from types import SimpleNamespace

import pytest

from evals.screenspot.native import instrument
from neo_drive.protocol import LOOKAHEAD, STRIDE

from . import readouts


def test_snapshot_is_taken_before_the_tuned_head_and_only_for_its_test():
    src = instrument((Path(__file__).parents[2] / "neo_drive" / "web.py").read_text())
    compile(src, "test-web.py", "exec")
    assert 'os.environ.get("NEO_EVALUATE_OFFLINE") == "paired"' in src
    assert (
        src.index("snapshot(harness)") < src.index("install(harness,") < src.index("start(harness, host)")
    )
    with pytest.raises(ValueError):
        instrument(src.replace("install(harness,", "install(other,"))


def test_binary_gate_cannot_open_an_utterance_or_end_it_before_open():
    last = 4 * STRIDE + LOOKAHEAD
    a, b = readouts.classify(["background", "hold", "background", "hold"], [True] * 4, last)
    assert a["status"] == "missed_end" and b["status"] == "too_early"
    a, b = readouts.classify(["end", "background"], [True, True], last)
    assert a["status"] == b["status"] == "not_opened"
    a, b = readouts.classify(["hold", "end", "end", "end"], [False, False, False, True], last)
    assert readouts.outcome(a) == "too_early" and readouts.outcome(b) == "timely"


def test_identical_features_score_both_readouts_without_modifying_prediction():
    torch = pytest.importorskip("torch")
    head = torch.nn.Linear(512, 4)
    h = SimpleNamespace(bridges=SimpleNamespace(duplex_head=SimpleNamespace(duplex_4way_head=head)))
    with torch.no_grad():
        head.weight.zero_()
        head.bias.zero_()
        head.weight[:, :4].copy_(torch.eye(4))
        readouts.snapshot(h)
        head.weight[1, 1] = -1
    x = torch.eye(4, 512)[[2, 0, 0, 1]]
    signals = [
        SimpleNamespace(label=v, end_probability=float(i == 3))
        for i, v in enumerate(("background", "hold", "hold", "hold"))
    ]
    row = readouts.observe(h, {"duplex_ctx": x}, signals, 4 * STRIDE)
    assert row["glint"]["status"] == "missed_end"
    assert head.weight[1, 1].item() == -1
    assert row["stock"] == row["glint_gate"] == row["stock_gate"]
    summary = readouts.summarize([dict(id="sample", **row)])
    assert summary["relative_to_glint"]["stock"]["other_only"] == 1
    assert summary["conditions"]["stock"]["timely"] == 1
    assert summary["conditions"]["glint"]["missed_end"] == 1
    assert summary["sample_delay_ms"]["glint"]["median"] is None
    assert summary["sample_delay_ms"]["stock"]["n"] == 1
