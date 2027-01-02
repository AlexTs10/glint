"""Train an English correction classifier on the frozen local speech encoder."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import onnxruntime as rt
import torch
from torch import nn
from torch.nn import functional as F

from .assets import ENCODER, ENCODER_SHA, ROOT, sha, verify
from .data import human_train, synthetic
from .intent import CATEGORIES, batch, embed, export
from .pairs import PAIRS, read

WINDOW = 120 * 640  # 4.8 seconds
LABELS = ("stop", "other", "request")
FIT_LABELS = (*LABELS, "condition")


def label(name):
    return FIT_LABELS.index(name if name in FIT_LABELS else "other")


def composed(rows, *, seed, prefix=None):
    """Match the voice, vary the gaps and randomize what the left edge cuts through."""
    rng = np.random.default_rng(seed)
    requests = defaultdict(list)
    for row, pcm in prefix or rows:
        if row["label"] == "request" and "|" not in row["text"]:
            requests[row["speaker"]].append(pcm)
    for row, pcm in rows:
        pool = requests[row["speaker"]]
        silence = np.zeros(16 * rng.integers(100, 281), dtype="<i2")
        parts = [pcm, silence]
        n = len(pcm) + len(silence)
        while n < WINDOW:
            prev = pool[rng.integers(len(pool))]
            gap = np.zeros(16 * rng.integers(5, 226), dtype="<i2")
            parts[:0] = [prev, gap]
            n += len(prev) + len(gap)
        wave = np.concatenate(parts)[-WINDOW:].astype("f") / 32768
        wave *= rng.uniform(0.25, 1)
        if rng.random() < 0.5:
            wave += rng.uniform(0.0001, 0.003) * rng.standard_normal(len(wave), dtype="f")
        yield label(row["label"]), wave


def encode(rows):
    options = rt.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    net = rt.InferenceSession(
        str(verify(ENCODER, ENCODER_SHA)), options, providers=["CPUExecutionProvider"]
    )
    cache = ROOT / "endings"
    cache.mkdir(exist_ok=True, parents=True)
    records = []
    for target, wave in rows:
        key = hashlib.sha256(wave.tobytes() + ENCODER_SHA.encode()).hexdigest()
        path = cache / (key + ".npy")
        if not path.exists():
            features = net.run(None, {"input_values": wave[None]})[0][0]
            np.save(path, features, allow_pickle=False)
        records.append((target, np.load(path, allow_pickle=False)))
        if len(records) % 500 == 0:
            print("Encoded", len(records), flush=True)
    return records


def source(fit):
    return synthetic("train") + synthetic("contrast") if fit else synthetic("dev") + synthetic("extended")


def base(fit):
    return encode(composed(source(fit), seed=17531 if fit else 9372))


def isolated(fit):
    return [
        (label("other" if y < 0 else CATEGORIES[y]), x) for y, x in embed("train" if fit else "dev", fit)
    ]


def cases(rows, fit):
    rng = np.random.default_rng(4118 if fit else 2956)
    for r, pcm in rows:
        front, back = 16 * rng.integers([110, 110], [411, 281])
        wave = np.pad(pcm.astype("f") / 32768, (front, back))
        yield label(r["label"]), wave[-WINDOW:]


def paired(fit, pilot):
    rows = read("train" if fit else "dev")
    if pilot:
        rows = [(r, x) for r, x in rows if r["family"] != "condition"]
    elif fit:
        # A future stopping point is part of a request. Teach it separately
        # from a withdrawal, even when both contain the same prohibitions.
        rows = [
            (
                {**r, "label": "condition"}
                if r["family"] == "condition" and r["label"] == "request"
                else r,
                x,
            )
            for r, x in rows
        ]
    return encode(cases(rows, fit)), encode(composed(rows, seed=8013 if fit else 4213, prefix=source(fit)))


def reordered():
    """Same two clauses, speaker and gap. Only the order changes the final intent."""
    rng = np.random.default_rng(95461)
    voices = defaultdict(lambda: defaultdict(list))
    for row, wave in source(True):
        if row["label"] in ("request", "stop") and "|" not in row["text"] and len(wave) <= 36000:
            voices[row["speaker"]][row["label"]].append(wave)
    for group in voices.values():
        for _ in range(90):
            stop, request = (words[rng.integers(len(words))] for words in (group["stop"], group["request"]))
            lead, gap, tail = [
                np.zeros(16 * n, dtype="<i2") for n in rng.integers((50, 20, 110), (380, 180, 270))
            ]
            for kind, a, b in (("stop", request, stop), ("request", stop, request)):
                samples = np.concatenate([lead, a, gap, b, tail])
                yield label(kind), samples[-WINDOW:].astype("f") / 32768


def mixed_words():
    """Append both stop and non-stop words so speaker changes alone cannot signal a stop."""
    rng = np.random.default_rng(18375)
    prefix = source(True)
    names = sorted({r["speaker"] for r, _ in prefix})
    data = []
    for row, wave in human_train():
        divisor = 4 if row["label"] == "stop" else 8
        if int(row["id"][:6], 16) % divisor == 0:
            data.append(({**row, "speaker": names[rng.integers(len(names))]}, wave))
    return composed(data, seed=549301, prefix=prefix)


class Ending(nn.Module):
    """Attention with four time scales measured backwards from the last frame."""

    def __init__(self, *, pilot=False):
        super().__init__()
        self.proj = nn.Sequential(nn.LayerNorm(288), nn.Dropout(0.18), nn.Linear(288, 80), nn.GELU())
        self.attend = nn.Linear(80, 4)
        self.head = nn.Sequential(nn.Dropout(0.26), nn.Linear(4 * 80, len(LABELS)))
        self.pilot = pilot
        if not pilot:
            # Reproduce the seeded pilot initialization before replacing its
            # output layer with the four-way training objective.
            self.head[1] = nn.Linear(4 * 80, len(FIT_LABELS))
        self.register_buffer("rates", torch.tensor([0.0, 0.02, 0.055, 0.115]))

    def logits(self, features, mask=None):
        h = self.proj(features)
        if mask is None:
            mask = torch.ones_like(h[:, :, 0], dtype=torch.bool)
        pos = mask.float().cumsum(1) - mask.float().sum(1, keepdim=True)
        a = (self.attend(h) + pos[:, :, None] * self.rates).masked_fill(~mask[:, :, None], -1e5)
        return self.head((a.transpose(1, 2).softmax(-1) @ h).flatten(1))

    def forward(self, features, mask=None):
        scores = self.logits(features, mask)
        if self.pilot:
            return scores
        # Combine the two request probabilities inside the exported model.
        return torch.cat((scores[:, :2], scores[:, 2:].logsumexp(-1, keepdim=True)), dim=1)


@torch.no_grad()
def confusion(net, rows):
    x, mask, target = batch(rows)
    result = np.zeros((len(LABELS), len(LABELS)), int)
    np.add.at(result, (target.numpy(), net(x, mask).argmax(-1).numpy()), 1)
    return result.tolist()


def samples(fit, pilot=False):
    short, prefixed = paired(fit, pilot)
    groups = {"late": base(fit)}
    if fit:
        groups.update(reordered=encode(reordered()), mixed_words=encode(mixed_words()))
    groups.update(isolated=isolated(fit), pairs=short, prefixed=prefixed)
    return groups


def train(out, *, pilot=False):
    torch.manual_seed(7997)
    torch.set_num_threads(3)
    groups = samples(True, pilot)
    rows = [r for group in groups.values() for r in group]
    dev = samples(False, pilot)
    epochs = 14
    net = Ending(pilot=pilot)
    weight = None if pilot else torch.tensor([1.2, 1.0, 1.0, 2.0])
    opt = torch.optim.AdamW(net.parameters(), lr=0.002, weight_decay=0.03)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs, eta_min=0.0002)
    snapshots = []
    for epoch in range(epochs):
        net.train()
        # Shuffle inside length buckets to keep padding and memory use low.
        order = sorted(torch.randperm(len(rows)).tolist(), key=lambda i: len(rows[i][1]) // 70)
        for start in (torch.randperm((len(order) + 63) // 64) * 64).tolist():
            x, valid, target = batch([rows[j] for j in order[start : start + 64]])
            opt.zero_grad(set_to_none=True)
            loss = F.cross_entropy(
                net.logits(x, valid), target, weight=weight, label_smoothing=0.01 if pilot else 0.005
            )
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
        sched.step()
        if epoch >= epochs // 2:
            snapshots.append({k: v.clone() for k, v in net.state_dict().items()})
        print("Epoch", epoch + 1, flush=True)
    net.load_state_dict({k: torch.stack([x[k] for x in snapshots]).mean(0) for k in snapshots[0]})
    net.eval()
    out.parent.mkdir(parents=True, exist_ok=True)
    export(net, out)
    report = {
        "classes": LABELS,
        "samples": WINDOW,
        "pairs_sha256": (
            hashlib.sha256(PAIRS.read_bytes().split(b"[train condition]")[0]).hexdigest()
            if pilot
            else sha(PAIRS)
        ),
        "fit_classes": LABELS if pilot else FIT_LABELS,
        "mean_epochs": list(range(epochs // 2 + 1, epochs + 1)),
        "training": {k: len(v) for k, v in groups.items()},
        "dev": {k: confusion(net, v) for k, v in dev.items()},
    }
    out.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")
    print(report, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "fit/ending.onnx")
    parser.add_argument(
        "--pilot", action="store_true", help="Reproduce the first fit without future limits"
    )
    args = parser.parse_args()
    train(args.out, pilot=args.pilot)
