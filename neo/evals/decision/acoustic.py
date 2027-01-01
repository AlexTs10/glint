"""Train the causal timing network on 40 ms packets. No transcript or model-generated labels."""

import argparse
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn

from .assets import ROOT
from .background import environment, noise
from .data import human_train, synthetic

PACKET = 640
STATE = 48
LENGTH = 200
RATE = 16000
QUIET, OPEN, CLOSE = range(3)


class Timing(nn.Module):
    """Two 20 ms spectra per packet, a small recurrent state, and three logits."""

    def __init__(self):
        super().__init__()
        t = torch.arange(320) / RATE
        freq = torch.logspace(np.log10(65), np.log10(7640), 96)[:, None]
        angle = 2 * torch.pi * freq * t
        self.register_buffer("basis", torch.cat([angle.cos(), angle.sin()]) * torch.hann_window(320) / 16)
        self.pre = nn.Sequential(nn.Linear(96, 112), nn.GELU(), nn.Linear(112, 64), nn.LayerNorm(64))
        self.gru = nn.GRU(64, STATE, batch_first=True)
        self.output = nn.Linear(STATE, 3)

    def spectrum(self, pcm):
        real, imag = (pcm.reshape(-1, 320) @ self.basis.T).chunk(2, dim=-1)
        power = (real.square() + imag.square()).view(-1, 48, 2).mean(-1)
        return ((torch.log(power + 1e-10) + 12) * 0.18).reshape(pcm.shape[0], -1, 96)

    def predict(self, x, state=None):
        out, state = self.gru(self.pre(x), state)
        return self.output(out), state

    def forward(self, pcm, state):
        scores, state = self.predict(self.spectrum(pcm), state)
        return scores.softmax(-1), state


def session(rng, clips, delay_ms, backgrounds=()):
    """Place complete speech regions, natural gaps, distractor sounds and noise on a causal clock."""
    n = LENGTH * PACKET
    amp = 10 ** rng.uniform(-4.8, -2.25) if rng.random() < 0.78 else 0
    data = rng.standard_normal(n, dtype="f") * amp
    if rng.random() < 0.22:
        hz = rng.choice([50, 60, 120, 240, 480, 1000])
        data += np.sin(np.arange(n, dtype="f") * (2 * np.pi * hz / RATE)) * rng.uniform(0.001, 0.012)
    if rng.random() < 0.25:
        for i in range(rng.integers(1, 7)):
            start = rng.integers(0, n - 280)
            data[start : start + 280] += rng.normal(0, 0.035, 280) * np.exp(-np.arange(280) / 60)
    labels = np.zeros(LENGTH, dtype="int64")
    if backgrounds and rng.random() < 0.62:
        sound = environment(rng, backgrounds, n)
        if rng.random() < 0.36:
            data += sound * 10 ** rng.uniform(-3.2, -0.75)
            return data.clip(-1, 1), labels
        data += sound * 10 ** rng.uniform(-3.6, -1.92)
    if rng.random() < 0.10:
        return data, labels
    i = int(rng.integers(100, 16000))
    while i < n:
        pcm = clips[rng.integers(len(clips))]
        j = min(n, i + len(pcm))
        gain = 10 ** rng.uniform(-1, 0.18)
        data[i:j] += pcm[: j - i] * (gain / 32768)
        # Multiple opportunities for a close. Never force one lucky block to
        # carry an entire turn. Keep a pause inside a command in the same span.
        first = (i + 880) // PACKET
        end = (j + round(delay_ms * RATE / 1000)) // PACKET
        labels[first:end] = OPEN
        labels[end : end + 12] = CLOSE
        i = j + int(rng.integers(7000, 24000))
    return data.clip(-1, 1), labels


def examples(model, clips, count, seed, delay_ms, backgrounds):
    rng = np.random.default_rng(seed)
    xs, ys = [], []
    with torch.no_grad():
        for i in range(0, count, 32):
            data, label = zip(
                *(session(rng, clips, delay_ms, backgrounds) for _ in range(min(count - i, 32)))
            )
            xs.append(model.spectrum(torch.from_numpy(np.stack(data))))
            ys.append(torch.from_numpy(np.stack(label)))
    return torch.cat(xs), torch.cat(ys)


def padded(audio, lead=480, tail=1400):
    lead = lead * 16
    end = lead + len(audio)
    data = np.zeros(((end + tail * 16 + PACKET - 1) // PACKET) * PACKET, dtype="f")
    data[lead:end] = audio.astype("f") / 32768
    return data.reshape(-1, PACKET), end


def edges(scores, onset=0.995, close=0.72):
    begin = None
    for i, (_, hold, finish) in enumerate(scores):
        if begin is None:
            if hold >= onset:
                begin = i + 1
        elif finish >= close:
            yield begin, i + 1
            begin = None
    if begin is not None:
        yield begin, None


def dev(model, clips):
    with torch.no_grad():
        rows = []
        for pcm in clips:
            data, end = padded(pcm)
            y, _ = model(torch.from_numpy(data[None]), torch.zeros(1, 1, STATE))
            windows = list(edges(y[0].numpy()))
            if len(windows) != 1 or windows[0][1] is None:
                rows.append(None)
            else:
                rows.append((windows[0][1] * PACKET - end) / 16)
        return {
            "n": len(rows),
            "valid": sum(v is not None and 0 <= v <= 480 for v in rows),
            "early": sum(v is not None and v < 0 for v in rows),
            "split_or_missing": rows.count(None),
            "p50": float(np.median([v for v in rows if v is not None and v >= 0] or [0])),
        }


def export(model, dest):
    import onnxruntime as rt

    x = torch.randn(1, 11, PACKET) * 0.05
    h = torch.zeros(1, 1, STATE)
    torch.onnx.export(
        model,
        (x, h),
        str(dest),
        opset_version=17,
        dynamo=False,
        input_names=["pcm", "state"],
        output_names=["scores", "next_state"],
        dynamic_axes={"pcm": {1: "packets"}, "scores": {1: "packets"}},
    )
    opts = rt.SessionOptions()
    opts.intra_op_num_threads = 1
    engine = rt.InferenceSession(str(dest), opts, providers=["CPUExecutionProvider"])
    out, state = model(x, h)
    got = []
    hidden = h.numpy()
    for packet in x.unbind(dim=1):
        probs, hidden = engine.run(None, {"pcm": packet[:, None, :].numpy(), "state": hidden})
        got.append(probs)
    np.testing.assert_allclose(np.concatenate(got, axis=1), out.detach().numpy(), atol=2e-5)
    np.testing.assert_allclose(hidden, state.detach().numpy(), atol=2e-5)


def train(out, *, human=True, epochs=36, count=4096, delay_ms=200):
    torch.set_num_threads(2)
    torch.manual_seed(7019)
    model = Timing()
    clips = [a for r, a in synthetic("train")]
    if human:
        clips = clips * 2 + [a for _, a in human_train()]
    val = [a for r, a in synthetic("dev")]
    backgrounds = noise("train") if human else ()
    opt = torch.optim.AdamW(model.parameters(), lr=0.004)
    # The release checkpoint was chosen on development audio along a 48-epoch schedule.
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, 48, eta_min=0.0004)
    criterion = nn.CrossEntropyLoss(weight=torch.tensor([1.0, 1.0, 2.0]))
    results = []
    for epoch in range(epochs):
        if epoch % 6 == 0:
            x, y = examples(model, clips, count, 901 + epoch, delay_ms, backgrounds)
        model.train()
        losses = []
        for idx in torch.randperm(count).split(64):
            opt.zero_grad(set_to_none=True)
            logits, _ = model.predict(x[idx])
            loss = criterion(logits.reshape(-1, 3), y[idx].flatten())
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            losses.append(loss.item())
        schedule.step()
        model.eval()
        report = dev(model, val)
        row = {"epoch": epoch + 1, "train_loss": round(float(np.mean(losses)), 5), **report}
        print(row, flush=True)
        results.append(row)
    out.parent.mkdir(parents=True, exist_ok=True)
    export(model, out)
    (out.with_suffix(".json")).write_text(json.dumps({"selected": epochs, "dev": results}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "timing.onnx")
    parser.add_argument("--synthetic-only", action="store_true")
    parser.add_argument("--epochs", type=int, default=36)
    parser.add_argument("--count", type=int, default=4096)
    parser.add_argument("--delay-ms", type=int, default=200)
    args = parser.parse_args()
    train(
        args.out,
        human=not args.synthetic_only,
        epochs=args.epochs,
        count=args.count,
        delay_ms=args.delay_ms,
    )
