"""Build a reproducible synthetic English set with no microphone or screen access."""

import argparse
import hashlib
import json
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .protocol import LOOKAHEAD, RATE, STRIDE

# Training and held-out examples are disjoint by speaker.
SPEAKERS = {"train": ("Samantha", "Daniel", "Karen"), "test": ("Moira", "Tessa")}
CASES = (
    ("spotlight", "Press Command Space on my keyboard.", ["cmd", "space"]),
    ("paste", "Press Command V.", ["cmd", "v"]),
    ("copy", "Press Command C.", ["cmd", "c"]),
    ("undo", "Press Command Z.", ["cmd", "z"]),
    ("tab", "Press Command T.", ["cmd", "t"]),
    ("search", "Press Command F.", ["cmd", "f"]),
    ("save", "Press Command S.", ["cmd", "s"]),
    ("plain", "Press the space bar.", ["space"]),
    ("click", "Click the blue button.", []),
    ("question", "What color is the button?", []),
    ("cancel", "Stop. Cancel that.", []),
    ("correct", "Wait, click the blue button instead.", []),
    ("pause", "Press Command|and Space together.", ["cmd", "space"]),
    ("silence", "", []),
    ("noise", "", []),
)


def screen(path, pressed=False):
    image = Image.new("RGB", (1280, 720), "#f6f7fa")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1280, 32), fill="#e1e4eb")
    draw.text(
        (22, 6),
        "Finder     File     Edit     View     Go     Window     Help",
        font=ImageFont.load_default(size=17),
        fill="#191f29",
    )
    draw.rounded_rectangle((500, 306, 780, 414), radius=20, fill="#149354" if pressed else "#1167ea")
    draw.text(
        (640, 360),
        "Done" if pressed else "Continue",
        anchor="mm",
        font=ImageFont.load_default(size=28),
        fill="white",
    )
    image.save(path, quality=91)


def _render_audio(command, output):
    # macOS occasionally stalls one speech process during long fixture builds.
    for attempt in range(4):
        try:
            subprocess.run(command, check=True, timeout=30)
            return
        except subprocess.TimeoutExpired:
            output.unlink(missing_ok=True)
            if attempt == 3:
                raise


def synthesize(text, speaker, speed):
    with tempfile.TemporaryDirectory() as temp:
        raw = Path(temp) / "generated.aiff"
        wav = raw.with_suffix(".wav")
        _render_audio(["say", "-v", speaker, "-r", str(speed), "-o", raw, text], raw)
        _render_audio(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", raw, wav], wav)
        samples = read_wave(wav)
        # Align the known synthetic utterance in the training fixture only.
        active = np.flatnonzero(np.abs(samples.astype(np.int32)) > 100)
        if not active.size:
            raise ValueError(f"No synthetic speech for {speaker}")
        return samples[max(0, active[0] - 160) : active[-1] + 320]


def read_wave(path):
    with wave.open(str(path), "rb") as source:
        if (source.getnchannels(), source.getframerate(), source.getsampwidth()) != (1, RATE, 2):
            raise ValueError("Expected mono, 16 kHz, s16le")
        return np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")


def audio_blocks(samples):
    for start in range(0, len(samples) - STRIDE - LOOKAHEAD + 1, STRIDE):
        yield samples[start : start + STRIDE + LOOKAHEAD].tobytes()


def tool_body(keys):
    return (
        "Action: Press the requested keys.\n<tool_call>\n<function=computer_use>\n"
        "<parameter=action>\nkey\n</parameter>\n<parameter=keys>\n"
        + json.dumps(keys)
        + "\n</parameter>\n</function>\n</tool_call>"
    )


def fixture(path, case, speaker, speed, rng):
    name, text, keys = case
    audio = np.zeros(0)
    if text:
        for i, part in enumerate(text.split("|")):
            if i:
                audio = np.concatenate((audio, np.zeros(8000)))
            audio = np.concatenate((audio, synthesize(part, speaker, speed)))
    lead = int(rng.integers(STRIDE * 2, STRIDE * 6))
    first = lead // STRIDE
    end = (lead + len(audio) + STRIDE - 1) // STRIDE
    count = end + 6 if text else 24
    n = count * STRIDE + LOOKAHEAD
    noise = 0 if name == "silence" else (160 if name == "noise" else int(rng.choice([0, 5, 20, 45])))
    samples = rng.normal(0, noise, n)
    samples[lead : lead + len(audio)] += audio * rng.uniform(0.55, 1.15)
    data = np.clip(samples, -32768, 32767).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as target:
        target.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        target.writeframes(data)
    labels = [2] * count
    if text:
        labels[first:end] = [0] * (end - first)
        labels[end] = 1
    # In a busy session the onset is a positive interruption example. The exact
    # same sound while idle is ordinary speech. No lexical rules run at inference.
    busy_labels = labels.copy()
    if text:
        busy_labels[first] = 3
    return {
        "name": name,
        "speaker": speaker,
        "text": text.replace("|", " "),
        "keys": keys,
        "wav": path.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "labels": labels,
        "busy_labels": busy_labels,
    }


def load(directory):
    rows = json.loads((directory / "manifest.json").read_text())
    for row in rows:
        path = (directory / row["wav"]).resolve()
        if path.parent != directory.resolve():
            raise ValueError("Unexpected media location")
        samples = read_wave(path)
        if (
            len(samples) != len(row["labels"]) * STRIDE + LOOKAHEAD
            or len(row["labels"]) != len(row["busy_labels"])
            or not set(row["labels"] + row["busy_labels"]) <= {0, 1, 2, 3}
            or hashlib.sha256(samples.tobytes()).hexdigest() != row["sha256"]
        ):
            raise ValueError("Invalid aligned training row")
    for key in ("speaker", "sha256"):
        groups = [
            {r[key] for r in rows if r["split"] == split and r["name"] != "silence"}
            for split in ("train", "test")
        ]
        if not all(groups) or groups[0] & groups[1]:
            raise ValueError(f"Overlapping or empty split for {key}")
    return rows


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    screen(directory / "screen.jpg")
    screen(directory / "result.jpg", True)
    rows = []
    rng = np.random.default_rng(42)
    for split, voices in SPEAKERS.items():
        episodes = []
        for voice in voices:
            for case in CASES:
                path = directory / f"{voice}-{case[0]}.wav"
                row = fixture(path, case, voice, int(rng.integers(155, 201)), rng)
                row["split"] = split
                rows.append(row)
                if row["keys"]:
                    episodes.append(
                        {
                            "system": "You control a macOS desktop.",
                            "loss_mode": "ce",
                            "turns": [
                                {
                                    "role": "user",
                                    "wav": path.name,
                                    "lang": "en",
                                    "images": ["screen.jpg"],
                                    "audio_text": row["text"],
                                    "is_speech": True,
                                },
                                {"role": "assistant", "body": tool_body(row["keys"])},
                            ],
                        }
                    )
            print(f"Generated {voice}", flush=True)
        (directory / f"{split}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in episodes))
    (directory / "manifest.json").write_text(json.dumps(rows, indent=2))
    load(directory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    generate(parser.parse_args().directory)
