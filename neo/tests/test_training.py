"""Optional CPU tensor tests. Run with uv run --with torch python -m pytest."""

import sys
import threading
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from neo_drive.heads import Heads
from neo_drive.native import Hearing, cache_hearing_experts
from neo_drive.protocol import LOOKAHEAD, STRIDE
from neo_drive.training import apply_keys, fit_keys, install, load, save

torch = pytest.importorskip("torch")


@pytest.mark.parametrize("speech", ["stock", "glint", "combined"])
@pytest.mark.parametrize("keyboard", ["stock", "glint"])
def test_release_checkpoint_loads_the_native_rows_in_place(speech, keyboard):
    checkpoint = Path(__file__).resolve().parents[1] / "checkpoints" / "joint.npz"
    values = load(checkpoint)
    head = torch.nn.Linear(512, 4)
    readout = torch.zeros((int(values["ids"].max()) + 1, 2048), dtype=torch.bfloat16)
    harness = SimpleNamespace(
        bridges=SimpleNamespace(duplex_head=SimpleNamespace(duplex_4way_head=head)),
        engine=SimpleNamespace(vocab_offset=0, lm_head_local=readout),
    )
    original = head.weight.detach().clone(), head.bias.detach().clone()
    install(harness, checkpoint, heads=Heads(speech, keyboard))
    if speech == "combined":
        assert all(torch.equal(a, b) for a, b in zip(harness.drive_endpoint, original, strict=True))
    else:
        assert not hasattr(harness, "drive_endpoint")
    if speech != "stock":
        assert torch.equal(head.weight, torch.from_numpy(values["weight"]))
        assert torch.equal(head.bias, torch.from_numpy(values["bias"]))
        assert torch.equal(harness.drive_busy_bias, torch.from_numpy(values["busy"]))
    else:
        assert torch.equal(head.weight, original[0]) and torch.equal(head.bias, original[1])
        assert not hasattr(harness, "drive_busy_bias")
    if keyboard == "glint":
        assert torch.equal(readout[values["ids"]], torch.from_numpy(values["delta"]).bfloat16())
    else:
        assert readout.count_nonzero() == 0
    assert (readout != 0).any(dim=1).sum() <= len(values["ids"])


def test_cache_exact_products_and_memory_reserve(monkeypatch):
    def layer():
        return SimpleNamespace(
            gu_fp8=torch.randn(4, 4, 8).to(torch.float8_e4m3fn),
            gu_scale=torch.randn(4, 1, 8).bfloat16(),
            dn_fp8=torch.randn(4, 4, 4).to(torch.float8_e4m3fn),
            dn_scale=torch.randn(4, 1, 4).bfloat16(),
        )

    t = SimpleNamespace(
        layer_weights=[layer(), layer()], dtype=torch.bfloat16, shard_world=1, fp8_infer=True
    )
    h = SimpleNamespace(q3_thinker24=t)
    monkeypatch.setattr(torch.cuda, "synchronize", lambda _: None)
    monkeypatch.setattr(torch.cuda, "mem_get_info", lambda _: (1024, 2048))
    assert not cache_hearing_experts(h)
    assert t.fp8_infer
    original = [
        (l.gu_fp8.bfloat16().mul_(l.gu_scale), l.dn_fp8.bfloat16().mul_(l.dn_scale))
        for l in t.layer_weights
    ]
    monkeypatch.setattr(torch.cuda, "mem_get_info", lambda _: (12 * 1024**3, 80 * 1024**3))
    assert cache_hearing_experts(h)
    for layer, tensors in zip(t.layer_weights, original, strict=True):
        assert torch.equal(tensors[0], layer.gu_t) and torch.equal(tensors[1], layer.dn_t)
    assert not t.fp8_infer
    assert not cache_hearing_experts(h)


def test_native_shortcut_update_is_sparse_and_finite(tmp_path):
    w = torch.zeros(16, 2048, dtype=torch.bfloat16)
    states = [torch.nn.functional.one_hot(torch.tensor(i), 2048).bfloat16() for i in [3, 4, 5]]
    targets = [2, 1, 1]
    params = fit_keys(states, targets, w)
    path = tmp_path / "test.npz"
    save(path, {"weight": np.zeros((4, 512)), "bias": np.zeros(4), "busy": np.zeros(4), **params})
    harness = SimpleNamespace(engine=SimpleNamespace(vocab_offset=0, lm_head_local=w))
    ids, original = apply_keys(harness, load(path))
    assert (torch.stack(states) @ w.T).argmax(1).tolist() == targets
    assert w[3:].count_nonzero() == 0
    w.index_copy_(0, ids, original)
    assert w.count_nonzero() == 0


@pytest.mark.parametrize("combined", [False, True])
def test_microbatch_preserves_all_frames_and_both_labels(monkeypatch, combined):
    class Stations(list):
        pass

    monkeypatch.setitem(sys.modules, "qwen4_model", SimpleNamespace(AudioStationFeatsList=Stations))
    monkeypatch.setattr(torch.cuda, "device", lambda _: nullcontext())
    monkeypatch.setattr(torch.cuda, "stream", lambda _: nullcontext())
    monkeypatch.setattr(torch.cuda, "Stream", lambda **kwargs: None)

    def evaluate(wav, n, state):
        assert len(wav) == STRIDE * n + LOOKAHEAD
        data = torch.from_numpy(wav[::STRIDE][:n].copy()).reshape(n, 1)
        features = Stations([(data, data, data, data)])
        features.ac_bypass = data
        return {
            "duplex_logits": torch.tensor([[2.0, 0, 0, 0]]).repeat(n, 1),
            "duplex_ctx": torch.ones(n, 512),
            "gate_probs": torch.zeros(n),
            "target_prob": torch.ones(n),
            "a_station_feats": features,
        }

    h = SimpleNamespace(
        _hear_lock=threading.Lock(),
        device=0,
        hearing_device=1,
        _new_hear_stream_state=lambda *args: {},
        _advance_omni_hearing_hear_stream=evaluate,
        drive_busy_bias=torch.tensor([0.0, 0.0, 0.0, 4.0]),
    )
    if combined:
        h.drive_endpoint = torch.zeros(4, 512), torch.tensor([0.0, 3.0, 0.0, 0.0])
    audio = np.repeat(np.arange(1, 74, dtype="<i2"), STRIDE)
    blocks = [
        audio[start : start + STRIDE + LOOKAHEAD].tobytes() for start in range(0, STRIDE * 72, STRIDE)
    ]
    stream = Hearing(h)
    signals = [s for index in range(0, len(blocks), 4) for s in stream.batch(blocks[index : index + 4])]
    assert [int(s.features.ac_bypass.item() * 32768) for s in signals] == list(range(1, 73))
    assert all(s.label == "hold" and np.argmax(s.busy_probabilities) == 3 for s in signals)
    assert all(s.select(opened=False).label == "hold" for s in signals)
    assert all(s.select(opened=True, busy=True).label == "interrupt" for s in signals)
    assert all(s.select(opened=True).label == ("end" if combined else "hold") for s in signals)
    assert len(stream.pcm) < 64 * STRIDE * 2
