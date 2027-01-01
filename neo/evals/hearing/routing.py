"""Evaluation-only MoE variants. Do not patch the deployed process."""

import hashlib
import inspect
from contextlib import contextmanager
from types import MethodType
from unittest.mock import patch

# Skydive-Neo aabcd1e, oss/engine/omni_hearing.py, FrozenQwen3OmniThinker24L._run_moe.
REFERENCE_SHA = "5e1aa400e4ddca11f5dc7318177f41d95de08127435841ddf28ee04e46538727"


def verify(thinker):
    source = inspect.getsource(thinker._run_moe).strip().encode()
    if hashlib.sha256(source).hexdigest() != REFERENCE_SHA:
        raise ValueError("Unexpected hearing implementation")
    if not thinker.fp8_infer or thinker.shard_world != 1 or thinker.num_experts != 128:
        raise ValueError("Expected the pinned unsharded FP8 hearing experts")


def offsets(ids, boundaries):
    """For sorted integer IDs the count through expert i equals lower_bound(i + 1)."""
    import torch

    return torch.searchsorted(ids, boundaries, out_int32=True)


def destinations(ids, spill):
    """Scatter the first occurrence to its expert and every repeat to a distinct scratch row."""
    import torch

    first = torch.ones_like(ids, dtype=torch.bool)
    first[1:] = ids[1:] != ids[:-1]
    return torch.where(first, ids, spill[: len(ids)])


def expand(packed, scale, dtype, ids, destinations_):
    import torch

    if destinations_ is None:
        return packed.to(dtype).mul_(scale)
    # Keep the original [E,K,N] grouped GEMM layout and offsets. Use a byte view so
    # indexing never relies on CUDA supporting a gather directly on float8_e4m3fn.
    experts, k, n = packed.shape
    selected = packed.view(torch.uint8).index_select(0, ids).view(packed.dtype)
    products = selected.to(dtype).mul_(scale.index_select(0, ids))
    del selected
    # Zero-length groups consume no weights. Duplicate destinations would race during
    # index_copy_. A bounded tail avoids that race and a synchronizing unique/nonzero.
    scratch = torch.empty((experts + len(ids), k, n), dtype=dtype, device=packed.device)
    scratch.index_copy_(0, destinations_, products)
    return scratch[:experts]


def projection(thinker, layer, x, boundaries, spill):
    """Same sorted token order, grouped BF16 matmuls, activation and output reduction."""
    import torch
    import torch.nn.functional as F

    probs = F.softmax(F.linear(x, layer.router_w), dim=-1, dtype=torch.float32)
    weights, choices = torch.topk(probs, thinker.top_k, dim=-1)
    weights = (weights / weights.sum(dim=-1, keepdim=True)).to(thinker.dtype)
    ids = choices.reshape(-1)
    order = torch.argsort(ids, stable=False)
    ids = ids.index_select(0, order)
    tokens = torch.div(order, thinker.top_k, rounding_mode="floor")
    weights = weights.reshape(-1).index_select(0, order)
    ends = offsets(ids, boundaries)
    # The first block includes the four prefix tokens. The next ones have three
    # tokens. Fall back to the original dense expansion for large catch-up batches.
    dest = destinations(ids, spill) if spill is not None and len(ids) <= len(spill) else None
    values = x.index_select(0, tokens).contiguous()
    gate_up = expand(layer.gu_fp8, layer.gu_scale, thinker.dtype, ids, dest)
    both = torch._grouped_mm(values, gate_up, offs=ends)
    del gate_up, values
    gate, up = both.split(thinker.moe_inter, dim=-1)
    hidden = (F.silu(gate) * up).contiguous()
    del both, gate, up
    down = expand(layer.dn_fp8, layer.dn_scale, thinker.dtype, ids, dest)
    values = torch._grouped_mm(hidden, down, offs=ends)
    del down, hidden
    weighted = (values * weights.unsqueeze(-1)).to(thinker.dtype)
    return torch.zeros_like(x).index_add_(0, tokens, weighted)


@contextmanager
def variant(thinker, name):
    import torch

    if name in {"stock", "repeat"}:
        yield
        return
    if name not in {"offsets", "routed"}:
        raise ValueError("Unknown hearing comparison")
    devices = {l.gu_fp8.device for l in thinker.layer_weights}
    tables = {}
    for device in devices:
        n = thinker.num_experts
        tables[device] = (
            torch.arange(1, n + 1, device=device),
            torch.arange(n, n + 64, device=device) if name == "routed" else None,
        )
        if device.type == "cuda":
            # Hearing creates private streams after these static tensors.
            torch.cuda.synchronize(device)

    def replacement(self, layer, x):
        return projection(self, layer, x, *tables[x.device])

    # Instance-only override. patch.object restores the old binding even on timeout,
    # OOM, exception or interruption. No weight attributes are ever overwritten.
    with patch.object(thinker, "_run_moe", MethodType(replacement, thinker)):
        yield
