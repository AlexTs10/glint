"""Use separate recordings of environmental noise for training, selection and final checks."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .assets import ROOT, fetch, verify
from .data import wav

BASE = "https://huggingface.co/datasets/FluidInference/musan/resolve/3edcfdf89b56dbe6a395ff29f9c29489e03d1321/noise/free-sound"
SPLITS = {"train": slice(128), "dev": slice(128, 160), "test": slice(160, 192)}


def manifest():
    rows = [line.split() for line in Path(__file__).with_name("noise.txt").read_text().splitlines()]
    if len(rows) != 192 or any(len(set(col)) != len(rows) for col in zip(*rows, strict=True)):
        raise ValueError("Expected distinct MUSAN noise files")
    return [(ROOT / "background" / (uid + ".wav"), sha) for uid, sha in rows]


def noise(split):
    clips = []
    for path, digest in manifest()[SPLITS[split]]:
        with verify(path, digest).open("rb") as f:
            data = wav(f).astype("f")
        data -= data.mean()
        clips.append(data / max(1.0, data.std()))
    return clips


def environment(rng, clips, length):
    """Vary gain and onset. Expose the network to abrupt noise as well as a steady room."""
    if rng.random() < 0.65:
        clip = clips[rng.integers(len(clips))]
        start = rng.integers(max(1, len(clip) - length))
        data = np.resize(clip[start : start + length], length)
    else:
        step = int(rng.choice([1, 2, 4, 8, 16, 32, 64]))
        data = rng.standard_normal((length + step - 1) // step, dtype="f").repeat(step)[:length]
    if rng.random() < 0.65:
        data[: rng.integers(length // 2)] = 0
        data[rng.integers(length // 2, length) :] = 0
    return data


if __name__ == "__main__":

    def download(pair):
        path, digest = pair
        return fetch(f"{BASE}/noise-free-sound-{path.stem}.wav", path, digest)

    with ThreadPoolExecutor(max_workers=5) as pool:
        print("Verified", len(list(pool.map(download, manifest()))), "MUSAN recordings")
