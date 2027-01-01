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


def pack_projection(weight, scale):
    """Make a second view in the pinned fused kernel's [E,N,K] layout."""
    import torch

    e, _, n = weight.shape
    if weight.dtype != torch.float8_e4m3fn or scale.shape != (e, 1, n):
        raise ValueError("Unexpected hearing expert format")
    packed = weight.view(torch.uint8).transpose(1, 2).contiguous().view(weight.dtype)
    return packed, scale.transpose(1, 2).float().contiguous()


def pack_layer(layer, *, replace=False):
    """Keep A/A weights intact, or release them one layer at a time in a dedicated worker."""
    data = (
        *pack_projection(layer.gu_fp8, layer.gu_scale),
        *pack_projection(layer.dn_fp8, layer.dn_scale),
    )
    if replace:
        layer.gu_fp8, layer.gu_scale, layer.dn_fp8, layer.dn_scale = data
    return data


def fused_projection(thinker, *, replace=False):
    """Exercise the upstream CUDA extension. Round-off and reduction order differ."""
    import torch
    import torch.nn.functional as F
    from fast_qwen4_kernels import get_qwen4_fast_ext

    ext = get_qwen4_fast_ext()
    fused = getattr(ext, "q3_thinker_moe_top8_fp8_bf16", None)
    if not fused or thinker.dtype != torch.bfloat16 or thinker.top_k != 8:
        raise ValueError("Expected the pinned BF16/FP8 top-8 CUDA extension")
    sizes = {}
    for layer in thinker.layer_weights:
        device = layer.gu_fp8.device
        if (
            device.type != "cuda"
            or layer.gu_fp8.shape != (128, 2048, 1536)
            or layer.dn_fp8.shape != (128, 768, 2048)
            or layer.router_w.shape != (128, 2048)
            or any(
                t.device != device for t in (layer.dn_fp8, layer.dn_scale, layer.gu_scale, layer.router_w)
            )
        ):
            raise ValueError("Unexpected shape or device for the fixed-size fused kernel")
        sizes[device] = sizes.get(device, 0) + layer.gu_fp8.numel() + layer.dn_fp8.numel()
    # No concurrent clients. The interactive trial has no need for two copies of FP8.
    for device in sizes:
        torch.cuda.synchronize(device)
    torch.cuda.empty_cache()
    if any(torch.cuda.mem_get_info(d)[0] < (2**30 if replace else n) + 3 * 2**30 for d, n in sizes.items()):
        raise MemoryError("Insufficient room for the packed FP8 layout")
    packed = {id(layer): pack_layer(layer, replace=replace) for layer in thinker.layer_weights}
    for device in sizes:
        torch.cuda.synchronize(device)
    if replace:
        torch.cuda.empty_cache()

    def replacement(self, layer, x):
        if (
            x.ndim != 2
            or x.shape[1] != 2048
            or x.dtype != torch.bfloat16
            or x.device != layer.gu_fp8.device
        ):
            raise ValueError("Unexpected fixed-size kernel input")
        probs = F.softmax(F.linear(x, layer.router_w), dim=-1, dtype=torch.float32)
        weights, choices = torch.topk(probs, self.top_k, dim=-1)
        weights = (weights / weights.sum(dim=-1, keepdim=True)).to(self.dtype)
        return fused(
            x.contiguous(), choices.int().contiguous(), weights.float().contiguous(), *packed[id(layer)]
        )

    return replacement


@contextmanager
def variant(thinker, name):
    import torch

    if name in {"stock", "repeat"}:
        yield
        return
    if name == "fused":
        replacement = fused_projection(thinker)
        with patch.object(thinker, "_run_moe", MethodType(replacement, thinker)):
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
