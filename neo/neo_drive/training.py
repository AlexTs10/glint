"""Small, isolated updates to the existing native readouts. No runtime trainer."""

from pathlib import Path

import numpy as np

FORMAT = "neo-0e0263f01c-drive-1"


def fit_duplex(features, idle, busy, base, steps=220):
    """Refit the existing 4 x 512 affine readout with one extra bit of session context.

    The encoder, adapter stack, speaker head and language model are frozen. An identical
    utterance can be a new request or an interruption, depending on current activity.
    """
    x = np.asarray(features, dtype=np.float32)
    y = np.asarray([*idle, *busy], dtype=np.int64)
    w0, b0 = base
    if (
        x.shape != (len(idle), 512)
        or len(busy) != len(idle)
        or set(y) != set(range(4))
        or not np.isfinite(x).all()
    ):
        raise ValueError("Invalid training labels or features")
    center = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 0.02)
    n = len(x)
    z = np.column_stack(
        (np.tile((x - center) / scale, (2, 1)), np.ones(2 * n), np.repeat([-1, 1], n))
    ).astype(np.float32)
    # Start from the deployed rows and fold normalization back into the final weights.
    weights = np.vstack((w0.T * scale[:, None], b0 + w0 @ center, np.zeros(4))).astype(np.float32)
    prior = weights.copy()
    counts = np.bincount(y, minlength=4)
    importance = counts[y].astype(np.float32) ** -0.5
    importance /= importance.sum()
    first = np.zeros_like(weights)
    second = np.zeros_like(weights)
    targets = np.eye(4, dtype=np.float32)[y]
    for i in range(1, steps + 1):
        logits = z @ weights
        p = np.exp(logits - logits.max(axis=1, keepdims=True))
        error = p / p.sum(axis=1, keepdims=True) - targets
        grad = z.T @ (importance[:, None] * error)
        grad[:-2] += 0.002 * (weights[:-2] - prior[:-2])
        first = 0.9 * first + 0.1 * grad
        second = 0.999 * second + 0.001 * grad * grad
        rate = 0.012 * np.sqrt(1 - 0.999**i) / (1 - 0.9**i)
        weights -= rate * first / (np.sqrt(second) + 1e-8)
    w = weights[:-2].T / scale
    return {"weight": w, "bias": weights[-2] - w @ center - weights[-1], "busy": weights[-1] * 2}


def logits(features, head, busy=False):
    return features @ head["weight"].T + head["bias"] + int(busy) * head["busy"]


def score(labels, predictions):
    confusion = np.zeros((4, 4), dtype=int)
    np.add.at(confusion, (np.asarray(labels), np.asarray(predictions)), 1)
    true = confusion.diagonal()
    return {
        "correct": int(true.sum()),
        "total": len(labels),
        "matrix": confusion.tolist(),
        "macro_f1": round(float((2 * true / np.maximum(1, confusion.sum(0) + confusion.sum(1))).mean()), 4),
    }


def fit_keys(contexts, token_ids, readout):
    """Teacher-forced adaptation of only the target rows in rank zero's vocabulary shard.

    Fit a regularized minimum-norm update to raise each target logit above competing
    tokens. The result is a sparse delta to the normal decoder, with no inference hook.
    """
    import torch

    if not contexts or len(contexts) != len(token_ids):
        raise ValueError("No matching shortcut training states")
    x = torch.stack(contexts).reshape(len(contexts), -1).to(readout.device)
    y = torch.tensor(token_ids, device=x.device, dtype=torch.long)
    if int(y.min()) < 0 or int(y.max()) >= readout.shape[0]:
        raise ValueError("Shortcut token outside the first vocabulary shard")
    ids, columns = y.unique(sorted=True, return_inverse=True)
    raw = torch.nn.functional.linear(x.to(readout.dtype), readout).float()
    selected = raw.gather(1, y[:, None]).flatten()
    raw.scatter_(1, y[:, None], -torch.inf)
    gap = (raw.amax(1) - selected + 1.5).clamp(0, 12)
    target = torch.zeros((len(y), len(ids)), device=x.device)
    target.scatter_(1, columns[:, None], gap[:, None])
    x = x.float()
    gram = x @ x.T
    gram.diagonal().add_(0.025 * gram.diagonal().mean())
    delta = torch.linalg.solve(gram, target).T @ x
    return {"ids": ids.cpu().numpy(), "delta": delta.cpu().numpy()}


def save(path, values):
    np.savez_compressed(path, format=np.array(FORMAT), **values)


def load(path):
    if Path(path).stat().st_size > 4 * 1024**2:
        raise ValueError("Oversized training artifact")
    with np.load(path, allow_pickle=False) as archive:
        if str(archive["format"]) != FORMAT:
            raise ValueError("Incorrect Neo checkpoint version")
        values = {k: archive[k] for k in archive.files if k != "format"}
    expected = {"weight": (4, 512), "bias": (4,), "busy": (4,)}
    if "delta" in values:
        ids = values.get("ids")
        if (
            ids is None
            or ids.ndim != 1
            or ids.dtype.kind not in "iu"
            or not 1 <= len(ids) <= 128
            or len(np.unique(ids)) != len(ids)
            or ids.min() < 0
            or ids.max() >= 124000
        ):
            raise ValueError("Bad token indices")
        expected.update(ids=(len(ids),), delta=(len(ids), 2048))
    if set(values) != set(expected):
        raise ValueError("Missing or unexpected parameters")
    for name, shape in expected.items():
        value = values[name]
        if (
            value.shape != shape
            or value.dtype.kind not in "fiu"
            or not np.isfinite(value).all()
            or (name != "ids" and np.max(np.abs(value)) > 1000)
        ):
            raise ValueError(f"Bad {name} weights")
    return values


def install(harness, path, *, heads):
    import torch

    if heads.speech == heads.keyboard == "stock":
        return
    params = load(path)
    if heads.keyboard == "glint" and "delta" not in params:
        raise ValueError("Selected checkpoint has no keyboard update")
    with torch.no_grad():
        if heads.speech != "stock":
            head = harness.bridges.duplex_head.duplex_4way_head
            if heads.speech == "combined":
                harness.drive_endpoint = head.weight.detach().clone(), head.bias.detach().clone()
            head.weight.copy_(torch.from_numpy(params["weight"]))
            head.bias.copy_(torch.from_numpy(params["bias"]))
            harness.drive_busy_bias = torch.as_tensor(params["busy"], device=head.weight.device)
        if heads.keyboard == "glint":
            apply_keys(harness, params)


def apply_keys(harness, params):
    import torch

    readout = harness.engine.lm_head_local
    indices = torch.as_tensor(params["ids"], dtype=torch.long, device=readout.device)
    assert harness.engine.vocab_offset == 0
    with torch.no_grad():
        rows = readout.index_select(0, indices)
        changes = torch.as_tensor(params["delta"], device=readout.device)
        readout.index_copy_(0, indices, (rows.float() + changes).to(readout.dtype))
    return indices, rows
