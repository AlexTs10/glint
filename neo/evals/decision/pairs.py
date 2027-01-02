"""Matched cancellations and requests, with independent development and test voices."""

import hashlib
import json
import random
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np

from .assets import ROOT, verify
from .corpus import VOICES, phrases, render

PAIRS = Path(__file__).with_name("correction-pairs.txt")
AUDIO = ROOT / "pairs"
SPEAKERS = {k: VOICES[k] for k in ("train", "dev")}
SPEAKERS["holdout"] = ("Rocko (English (US))", "Shelley (English (UK))")
PREFIXES = (
    (
        "Bring the window with the project summary to the front, zoom in one level and "
        "move the pointer to the center of the page."
    ),
    (
        "Open the project folder on my desktop, sort the documents by name and "
        "then show the contents of the first file in a new window."
    ),
)


def key(line):
    return re.sub("[^a-z]", "", line.lower())


def inventory():
    used = {key(line) for _, _, line in phrases()}
    pairs = []
    for line in PAIRS.read_text().splitlines():
        if line.startswith("["):
            split, family = line[1:-1].split()
        elif line and not line.startswith("#"):
            stop, request = line.split("|")
            for text in (stop, request):
                if not key(text) or key(text) in used:
                    raise ValueError(f"Duplicated phrase {text}")
                used.add(key(text))
            for speaker in SPEAKERS[split]:
                # One speed per pair so phrasing is the principal difference.
                pair = hashlib.sha256(f"{speaker}/{stop}/{request}".encode()).hexdigest()[:16]
                speed = random.Random(pair).randint(150, 207)
                for label, text in (("stop", stop), ("request", request)):
                    pairs.append(
                        {
                            "id": pair + "-" + label,
                            "pair": pair,
                            "label": label,
                            "family": family,
                            "split": split,
                            "speaker": speaker,
                            "text": text,
                            "speed": speed,
                        }
                    )
    return pairs


def read(split):
    rows = json.loads((AUDIO / "manifest.json").read_bytes())
    if [{k: v for k, v in r.items() if k != "sha256"} for r in rows] != inventory():
        raise ValueError("Regenerate correction pairs")
    return [
        (r, np.fromfile(verify(AUDIO / (r["id"] + ".pcm"), r["sha256"]), dtype="<i2"))
        for r in rows
        if r["split"] == split
    ]


def prefixes():
    """Neutral initial requests. Each pair gets the same speaker, audio and gap."""
    for speaker in SPEAKERS["holdout"]:
        for i, text in enumerate(PREFIXES):
            uid = hashlib.sha256(f"{speaker}/165/{text}".encode()).hexdigest()[:16]
            row = render({"id": uid, "speaker": speaker, "text": text, "speed": 165}, directory=AUDIO)
            path = verify(AUDIO / (uid + ".pcm"), row["sha256"])
            yield (speaker, i), np.fromfile(path, dtype="<i2")


def main():
    AUDIO.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(partial(render, directory=AUDIO), inventory()))
    (AUDIO / "manifest.json").write_text(json.dumps(rows, indent=2) + "\n")
    initial = dict(prefixes())
    print("Rendered", len(rows), "recordings and", len(initial), "prefixes")


if __name__ == "__main__":
    main()
