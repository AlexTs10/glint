"""Train an attention readout on frozen speech features, without decoding text."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import onnxruntime as rt
import torch
from torch import nn
from torch.nn import functional as F

from .assets import ENCODER, ENCODER_SHA, ROOT, verify
from .corpus import GROUPS
from .data import human_train, synthetic

CATEGORIES = GROUPS + ("fragment",)


def session(model):
    options = rt.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    return rt.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])


def fragments(row, data):
    if "|" not in row["text"]:
        return []
    # The generator inserted this exact gap. Its leading clip is an incomplete
    # thought. Only create these extra examples from the fitting partition.
    hits = np.flatnonzero(data)
    if not len(hits):
        return []
    gaps = np.diff(hits)
    i = np.argmax(gaps)
    if gaps[i] < 16 * row["pause"]:
        raise ValueError("Missing labelled pause")
    return [data[: hits[i] + 1]]


def examples(split, human):
    for row, data in synthetic(split):
        yield row["label"], data
        if split == "train":
            for piece in fragments(row, data):
                yield "fragment", piece
    if split == "train" and human:
        for row, data in synthetic("contrast"):
            yield row["label"], data
        for row, data in human_train():
            yield row["label"], data


def embed(split, human, views=1):
    """Randomize capture alignment, speech volume and noise independently of intent."""
    encoder = session(verify(ENCODER, ENCODER_SHA))
    cache = ROOT / "features"
    cache.mkdir(exist_ok=True)
    records = []
    for label, pcm in examples(split, human):
        for view in range(views):
            uid = hashlib.sha256(pcm.tobytes() + bytes([view]) + ENCODER_SHA.encode()).hexdigest()
            path = cache / (uid + ".npy")
            if not path.exists():
                rng = np.random.default_rng(int(uid[:8], 16))
                start = int(rng.integers(30, 200)) * 16
                tail = int(rng.integers(110, 280)) * 16
                wave = np.pad(pcm.astype("f") / 32768, (start, tail))
                if view:
                    gain = rng.uniform(0.14, 0.95)
                    wave *= gain
                    wave += rng.standard_normal(len(wave), dtype="f") * rng.uniform(0.0002, 0.005)
                x = encoder.run(None, {"input_values": wave[None]})[0][0]
                np.save(path, x, allow_pickle=False)
            x = np.load(path, allow_pickle=False)
            records.append((-1 if label == "other" else CATEGORIES.index(label), x))
            if len(records) % 500 == 0:
                print("Embedded", split, len(records), flush=True)
    return records


class Intent(nn.Module):
    """Learned attention covers the entire request, its start, its end and its middle."""

    def __init__(self):
        super().__init__()
        self.proj = nn.Sequential(nn.LayerNorm(288), nn.Dropout(0.18), nn.Linear(288, 96), nn.GELU())
        self.attend = nn.Linear(96, 4)
        self.head = nn.Sequential(nn.Dropout(0.25), nn.Linear(4 * 96, len(CATEGORIES)))

    def forward(self, features, mask=None):
        h = self.proj(features)
        if mask is None:
            mask = torch.ones_like(h[:, :, 0], dtype=torch.bool)
        pos = mask.float().cumsum(dim=1) / mask.float().sum(dim=1, keepdim=True)
        bias = torch.stack([pos * 0, -5 * pos, 5 * pos, -12 * (pos - 0.5) ** 2], dim=2)
        score = (self.attend(h) + bias).masked_fill(~mask[:, :, None], -1.0e5)
        attn = score.transpose(1, 2).softmax(-1)
        return self.head((attn @ h).flatten(1))


def batch(rows):
    y, x = zip(*rows)
    lengths = torch.tensor([len(v) for v in x])
    mask = torch.arange(lengths.max())[None, :] < lengths[:, None]
    return (
        nn.utils.rnn.pad_sequence([torch.from_numpy(v) for v in x], batch_first=True),
        mask,
        torch.tensor(y),
    )


def objective(logits, target, weight):
    """Isolated negative words cannot establish a stop or explicit resumption."""
    known = target >= 0
    loss = logits.sum() * 0
    if known.any():
        loss = F.cross_entropy(logits[known], target[known], weight=weight, label_smoothing=0.01)
    if not known.all():
        other = logits[~known]
        loss = loss + 0.4 * (other.logsumexp(1) - other[:, [1, 3, 4, 5]].logsumexp(1)).mean()
    return loss


def export(model, dest):
    import onnx

    # Only the small fitted head is published. The encoder has its own pinned distribution.
    class Scorer(nn.Module):
        def __init__(self, head):
            super().__init__()
            self.net = head

        def forward(self, features):
            return self.net(features).softmax(-1)

    scorer = Scorer(model.eval()).eval()
    x = torch.randn(1, 32, 288)
    torch.onnx.export(
        scorer,
        x,
        str(dest),
        input_names=["features"],
        output_names=["probabilities"],
        opset_version=14,
        dynamo=False,
        dynamic_axes={"features": {1: "length"}},
    )
    onnx.checker.check_model(str(dest))
    inference = session(dest)
    for count in (5, 40, 120):
        x = torch.randn(1, count, 288)
        np.testing.assert_allclose(
            scorer(x).detach().numpy(), inference.run(None, {"features": x.numpy()})[0], atol=2e-5
        )


def train(out, *, human=True, epochs=15, views=2):
    torch.manual_seed(485)
    torch.set_num_threads(2)
    training = embed("train", human, views)
    validation = embed("dev", False, 2)
    x, mask, labels = batch(validation)
    model = Intent()
    opt = torch.optim.AdamW(model.parameters(), lr=0.002, weight_decay=0.03)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs, eta_min=0.0002)
    counts = np.bincount([v for v, _ in training if v >= 0], minlength=len(CATEGORIES))
    weight = torch.tensor((counts.mean() / counts) ** 0.65, dtype=torch.float)
    print("Training", len(training), "dev", len(validation), counts, flush=True)
    candidates = []
    results = []
    for epoch in range(epochs):
        model.train()
        for ids in torch.randperm(len(training)).split(64):
            data, valid, target = batch([training[i] for i in ids])
            opt.zero_grad(set_to_none=True)
            out_logits = model(data, valid)
            loss = objective(out_logits, target, weight)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
        schedule.step()
        model.eval()
        with torch.no_grad():
            scores = model(x, mask)
            loss = F.cross_entropy(scores, labels).item()
            matrix = np.zeros((len(CATEGORIES), len(CATEGORIES)), int)
            np.add.at(matrix, (labels.numpy(), scores.argmax(-1).numpy()), 1)
            results.append({"epoch": epoch + 1, "loss": round(loss, 5), "matrix": matrix.tolist()})
            # Average the second half of training into one head. No inference ensemble.
            if epoch >= epochs // 2:
                candidates.append({k: v.clone() for k, v in model.state_dict().items()})
            if epoch % 4 == 0:
                print("Epoch", epoch + 1, "correct", matrix.trace(), "loss", round(loss, 4), flush=True)
    selected = list(range(epochs // 2 + 1, epochs + 1))
    print("Averaging epochs", selected, flush=True)
    model.load_state_dict({k: torch.stack([x[k] for x in candidates]).mean(0) for k in candidates[0]})
    out.parent.mkdir(parents=True, exist_ok=True)
    export(model, out)
    (out.with_suffix(".json")).write_text(
        json.dumps({"selected": selected, "dev": results}, indent=2) + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "intent.onnx")
    parser.add_argument("--synthetic-only", action="store_true")
    parser.add_argument("--epochs", type=int, default=15)
    parser.add_argument("--views", type=int, default=2)
    args = parser.parse_args()
    train(args.out, human=not args.synthetic_only, epochs=args.epochs, views=args.views)
