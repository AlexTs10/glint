"""CPU-only tests. The optional PyTorch install is independent of Drive's Mac client."""

import json
import time
from types import SimpleNamespace

import numpy as np
import pytest

from . import experiment as study
from .routing import destinations, expand, offsets, pack_projection, projection, variant, verify

torch = pytest.importorskip("torch")


def weights():
    seed = torch.Generator(device="cpu").manual_seed(7)

    def rand(*shape):
        return torch.randn(*shape, generator=seed, dtype=torch.float32)

    def fp8(k, n):
        raw = rand(128, k, n)
        scale = raw.abs().amax(dim=1, keepdim=True).clamp_min(1e-8) / 448
        return (raw / scale).clamp(-448, 448).to(torch.float8_e4m3fn), scale.bfloat16()

    gu, gs = fp8(32, 32)
    dn, ds = fp8(16, 32)
    return SimpleNamespace(
        gu_fp8=gu, gu_scale=gs, dn_fp8=dn, dn_scale=ds, router_w=rand(128, 32).bfloat16()
    )


class Thinker(torch.nn.Module):
    fp8_infer = True
    shard_world = 1
    num_experts = 128
    top_k = 8
    moe_inter = 16
    dtype = torch.bfloat16

    def __init__(self):
        super().__init__()
        self.layer_weights = [weights()]

    def _run_moe(self, layer, x):
        return projection(self, layer, x, torch.arange(1, 129), None)


def test_fused_listener_only_exists_in_a_dedicated_worker(monkeypatch):
    from pathlib import Path

    from .live import instrument, prepare

    original = (Path(__file__).parents[2] / "neo_drive/web.py").read_text()
    updated = instrument(original)
    compile(updated, "web.py", "exec")
    insert = updated.index("prepare_fused(harness")
    assert updated.index("install(harness") < insert < updated.index("app = application(")
    with pytest.raises(ValueError):
        instrument(updated)
    monkeypatch.delenv("EVAL_OUT", raising=False)
    with pytest.raises(ValueError):
        prepare(None, "127.0.0.1")
    with pytest.raises(ValueError):
        prepare(None, "0.0.0.0")


def test_one_layout_per_layer_in_the_interactive_worker():
    from .routing import pack_layer

    layer = weights()
    original = layer.gu_fp8
    expected = pack_layer(layer)
    assert layer.gu_fp8 is original
    data = pack_layer(layer, replace=True)
    assert layer.gu_fp8 is data[0] and layer.dn_fp8 is data[2]
    assert layer.gu_scale is data[1] and layer.dn_scale is data[3]
    assert all(
        torch.equal(a.flatten().view(torch.uint8), b.flatten().view(torch.uint8))
        for a, b in zip(expected, data, strict=True)
    )


def test_fused_kernel_transpose_roundtrip():
    w = weights()
    for data, scales in ((w.gu_fp8, w.gu_scale), (w.dn_fp8, w.dn_scale)):
        packed, scale = pack_projection(data, scales)
        assert packed.is_contiguous() and scale.is_contiguous()
        assert scale.dtype == torch.float32 and packed.dtype == torch.float8_e4m3fn
        assert torch.equal(packed.view(torch.uint8).transpose(1, 2), data.view(torch.uint8))
        assert torch.equal(scale.transpose(1, 2), scales.float())
    with pytest.raises(ValueError):
        pack_projection(w.gu_fp8, w.dn_scale[:, :, :1])


@pytest.mark.parametrize("tokens", [3, 7, 12, 55])
def test_offsets_and_repeated_destinations(tokens):
    ids = (torch.arange(tokens * 8) * 7 % 31).sort().values
    ref = torch.bincount(ids, minlength=128).cumsum(0).to(torch.int32)
    assert torch.equal(offsets(ids, torch.arange(1, 129)), ref)
    dest = destinations(ids, torch.arange(128, 128 + len(ids)))
    assert len(dest.unique()) == len(ids)
    assert torch.equal(dest[dest < 128], ids.unique())
    packed = weights()
    for param, scale in [(packed.gu_fp8, packed.gu_scale), (packed.dn_fp8, packed.dn_scale)]:
        dense = expand(param, scale, torch.bfloat16, ids, None)
        routed = expand(param, scale, torch.bfloat16, ids, dest)
        assert dense.shape == routed.shape and dense.stride() == routed.stride()
        assert torch.equal(dense[ids].view(torch.int16), routed[ids].view(torch.int16))


@pytest.mark.parametrize("tokens", [3, 7, 12])
def test_grouped_and_restored(tokens, monkeypatch):
    # Older PyTorch builds do not ship the CPU backend for torch._grouped_mm.
    # A test-local grouped implementation also checks empty and repeated IDs.
    def grouped(x, w, offs):
        groups = []
        start = 0
        for i, end in enumerate(offs.tolist()):
            if end > start:
                groups.append(x[start:end] @ w[i])
            start = end
        return torch.cat(groups)

    monkeypatch.setattr(torch, "_grouped_mm", grouped, raising=False)
    thinker = Thinker()
    layer = thinker.layer_weights[0]
    inp = torch.arange(32, dtype=torch.bfloat16).repeat(tokens, 1)
    original = thinker._run_moe
    expected = original(layer, inp)
    for mode in study.ARMS:
        with variant(thinker, mode):
            assert torch.equal(thinker._run_moe(layer, inp), expected)
        assert thinker._run_moe == original
    with pytest.raises(RuntimeError), variant(thinker, "routed"):
        raise RuntimeError("simulated failure")
    assert thinker._run_moe == original and "_run_moe" not in vars(thinker)
    with pytest.raises(ValueError, match="Unexpected hearing"):
        verify(thinker)


def test_complete_clip_and_skip_bad_files(tmp_path):
    uid = "alpha"
    (tmp_path / "tasks.json").write_text(json.dumps({"speaker": "Moira", "tasks": [{"id": uid}]}))
    (tmp_path / "alpha.pcm").write_bytes(np.ones(study.STRIDE, dtype="<i2").tobytes())
    got = study.clips(tmp_path)
    assert got[0][0] == uid and len(got[0][1]) == 9
    assert len(got[0][1][0]) == 2 * (study.STRIDE + study.LOOKAHEAD)
    (tmp_path / "alpha.pcm").write_bytes(bytes(study.STRIDE * 30))
    with pytest.raises(ValueError, match="short prompts"):
        study.clips(tmp_path)


def test_probability_and_feature_drift():
    scores = np.array([[0.25, 0.25, 0.25, 0.25, 0.1, 0.2, 0.3, 0.4, 0.7, 0.5]])
    second = scores.copy()
    second[0, :2] += [-0.11, 0.11]
    a = ([10.0], scores, torch.ones(1, 3))
    b = ([250.0], second, torch.zeros(1, 3))
    result = study.describe(b, a)
    assert result["idle_label_changes"] == 1 and result["busy_label_changes"] == 0
    assert result["changed_decoder_input_frames"] == 1
    assert result["max_probability_error"] == pytest.approx(0.11)
    assert result["mean_probability_error"] == pytest.approx(0.22 / 8)
    assert study.summarize([{"arms": {"routed": result}}])["routed"]["ticks_over_stride"] == 1


def test_experiment_writes_and_restores(monkeypatch, tmp_path):
    thinker = Thinker()
    original = thinker._run_moe
    prior = (
        torch.are_deterministic_algorithms_enabled(),
        torch.is_deterministic_algorithms_warn_only_enabled(),
    )
    monkeypatch.setattr(study, "verify", lambda _: None)
    monkeypatch.setattr(study, "clips", lambda _: [("one", [None] * 6)])
    monkeypatch.setattr(
        study, "measure", lambda *_: ([10.0] * 6, np.full((6, 10), 0.25), torch.zeros(6, 1))
    )
    harness = SimpleNamespace(q3_thinker24=thinker)
    report = study.run(harness, tmp_path, time.monotonic() + 120)
    assert report["status"] == "complete"
    assert report["groups"]["runtime"]["summary"]["offsets"]["n"] == 6
    assert json.loads((tmp_path / "hearing.json").read_bytes()) == report
    assert thinker._run_moe == original
    assert prior == (
        torch.are_deterministic_algorithms_enabled(),
        torch.is_deterministic_algorithms_warn_only_enabled(),
    )
    timed = study.run(harness, tmp_path, time.monotonic())
    assert timed["status"] == "time_limit" and thinker._run_moe == original


def test_determinism_restored_on_exception():
    prior = (
        torch.are_deterministic_algorithms_enabled(),
        torch.is_deterministic_algorithms_warn_only_enabled(),
    )
    with pytest.raises(RuntimeError), study.determinism(True):
        assert torch.are_deterministic_algorithms_enabled()
        raise RuntimeError("synthetic failure")
    assert prior == (
        torch.are_deterministic_algorithms_enabled(),
        torch.is_deterministic_algorithms_warn_only_enabled(),
    )
