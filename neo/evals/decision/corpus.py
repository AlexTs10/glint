"""Generate command audio separately from published fixtures. Never open a microphone."""

import hashlib
import json
import random
import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .assets import ROOT

RATE = 16000
GROUPS = ("stop", "pause", "resume", "aside", "request")
VOICES = {
    "train": ("Daniel", "Karen", "Tara", "Rishi", "Flo (English (US))"),
    "dev": ("Samantha", "Reed (English (US))"),
    "test": ("Moira", "Tessa"),
    "challenge": ("Eddy (English (UK))", "Sandy (English (US))"),
}


def phrases():
    rows = []
    used = set()
    for line in Path(__file__).with_name("phrases.txt").read_text().splitlines():
        if line.startswith("["):
            split, label = line[1:-1].split()
            if (split not in VOICES and split not in ("contrast", "extended")) or label not in GROUPS:
                raise ValueError("Malformed group")
        elif line and not line.startswith("#"):
            key = re.sub(r"[^a-z]", "", line.lower())
            if key in used:
                raise ValueError("Duplicated phrase " + line)
            used.add(key)
            rows.append((split, label, line))
    return rows


def inventory():
    rows = []
    for split, label, text in phrases():
        voices = {"contrast": "train", "extended": "dev"}.get(split, split)
        for speaker in VOICES[voices]:
            uid = hashlib.sha256((speaker + "/" + text).encode()).hexdigest()[:16]
            rng = random.Random(uid)
            rows.append(
                {
                    "id": uid,
                    "split": split,
                    "label": label,
                    "text": text,
                    "speaker": speaker,
                    "speed": rng.randint(152, 211),
                    "pause": rng.choice([200, 320, 480, 640, 880]),
                }
            )
    return rows


def render(row):
    from neo_drive.fixtures import read_wave

    directory = ROOT / "voices"
    output = directory / (row["id"] + ".pcm")
    if not output.exists():
        audio = []
        path = output.with_suffix(".wav")
        for piece in row["text"].split("|"):
            if audio:
                audio.append(np.zeros(RATE * row["pause"] // 1000, dtype="<i2"))
            args = [
                "say",
                "-v",
                row["speaker"],
                "-r",
                str(row["speed"]),
                "-o",
                str(path),
                "--data-format=LEI16@16000",
                piece,
            ]
            for attempt in range(4):
                path.unlink(missing_ok=True)
                try:
                    subprocess.run(args, check=True, timeout=30)
                    samples = read_wave(path)
                    active = np.flatnonzero(abs(samples.astype("i")) > 100)
                    if len(active):
                        break
                except (subprocess.SubprocessError, EOFError):
                    if attempt == 3:
                        raise
            else:
                raise ValueError("Empty speech")
            audio.append(samples[max(0, active[0] - 160) : active[-1] + 320])
            path.unlink()
        part = output.with_suffix(".part")
        part.write_bytes(np.concatenate(audio).astype("<i2").tobytes())
        part.replace(output)
    return dict(row, sha256=hashlib.sha256(output.read_bytes()).hexdigest())


def main():
    directory = ROOT / "voices"
    directory.mkdir(exist_ok=True, parents=True)
    jobs = inventory()
    print(Counter(r["split"] for r in jobs), flush=True)
    # Interleave voices and requests to make a partial build useful for development.
    random.Random(731).shuffle(jobs)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, _ in enumerate(pool.map(render, jobs), 1):
            if i % 100 == 0:
                print("Rendered", i, flush=True)
    (directory / "manifest.json").write_text(json.dumps(list(map(render, inventory())), indent=2) + "\n")
    print("Complete", len(jobs), flush=True)


if __name__ == "__main__":
    main()
