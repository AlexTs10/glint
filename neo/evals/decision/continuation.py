"""Learn when a quiet interruption is beginning from states of the frozen speech clock."""

import argparse
import json
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as rt
from sklearn.linear_model import LogisticRegression

from evals.decision.assets import ROOT, WEIGHTS, verify
from evals.decision.background import environment, noise
from evals.decision.data import human_train, synthetic

PACKET = 640
SESSIONS = 5200
SEED = 41109


def clock():
    """Expose the GRU's existing state sequence only for batched training."""
    manifest = json.loads((WEIGHTS / "manifest.json").read_bytes())
    graph = onnx.load(verify(WEIGHTS / "timing.onnx", manifest["weights"]["timing.onnx"]))
    states = "/gru/Transpose_1_output_0"
    graph.graph.output.append(
        onnx.helper.make_tensor_value_info(states, onnx.TensorProto.FLOAT, [1, "packets", 48])
    )
    options = rt.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    return rt.InferenceSession(graph.SerializeToString(), options, providers=["CPUExecutionProvider"])


def compose(i, rng, texts, words, backgrounds):
    """Put the end of one clause at a random sample, then add quiet or another speaker."""
    size = 68 * PACKET
    cut = 40 * PACKET + rng.integers(PACKET)
    audio = np.zeros(size, dtype="f")
    lead = texts[rng.integers(len(texts))][-cut:]
    audio[cut - len(lead) : cut] = lead * (rng.uniform(0.24, 1.4) / 32768)
    kind = i % 8
    if kind in (1, 2, 4, 7):
        audio += rng.standard_normal(size, dtype="f") * 10 ** rng.uniform(-5, -2.14)
    if kind in (3, 4, 5, 7):
        audio += environment(rng, backgrounds, size) * 10 ** rng.uniform(-4, -2.1)
    if i % 7 == 3:
        at = rng.integers(cut, cut + 8192)
        audio[at : at + 250] += rng.normal(0, 0.04, 250) * np.exp(-np.arange(250) / 60)
    start = cut + rng.integers(0, 8400)
    end = start
    if rng.random() < 0.78:
        group = words if rng.random() < 0.82 else texts
        more = group[rng.integers(len(group))][: size - start]
        audio[start : start + len(more)] += more * (rng.uniform(0.24, 1.3) / 32768)
        end += len(more)
    return audio.clip(-1, 1), start, end


def examples(scores, states, start, end):
    """Only sample the interval after a detected end and before confident speech."""
    first = next((i for i in range(38, 51) if scores[i, 2] >= 0.72), None)
    if first is None:
        return
    for i in range(first + 1, min(first + 15, len(scores))):
        if scores[i, 1] >= 0.7:
            break
        pos = (i + 1) * PACKET
        if start == end or pos <= start:
            label = 0
        elif start + 960 <= pos < end:
            label = 1
        else:
            # Exclude ambiguous packets around the onset and after the second word.
            continue
        yield np.concatenate((states[i], states[first])), label


def train(out):
    rng = np.random.default_rng(SEED)
    words = [wav for _, wav in human_train()]
    texts = [wav for _, wav in synthetic("train") + synthetic("contrast")]
    backgrounds = noise("train")
    net = clock()
    data = []
    for i in range(SESSIONS):
        pcm, start, end = compose(i, rng, texts, words, backgrounds)
        scores, _, states = net.run(
            None, {"pcm": pcm.reshape(1, -1, PACKET), "state": np.zeros((1, 1, 48), "f")}
        )
        data.extend(examples(scores[0], states[0], start, end))
    x, y = zip(*data)
    model = LogisticRegression(class_weight="balanced", max_iter=400, tol=1e-6).fit(np.stack(x), y)
    weights = model.coef_[0]
    params = {
        "boundary": weights[48:].tolist(),
        "current": weights[:48].tolist(),
        "intercept": float(model.intercept_[0]),
        "threshold": 3.0,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(params, indent=2) + "\n")
    print("Training packets", len(data), "with renewed speech", sum(y))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "fit/continuation.json")
    train(parser.parse_args().out)
