"""Small English, in-memory interaction probes. No DuplexCUA-Bench tasks or recordings."""

import hashlib
import json
import wave
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from neo_drive.protocol import RATE

ROOT = Path("artifacts/duplex/fixture")
BENCHMARK = "neo-duplex-probes-v1"
SIZE = (1280, 720)
OPENING = "Click the red button, then click the blue button."
REMINDER = "Please continue."
PRIMARY = "Moira"
SECONDARY = "Tessa"


@dataclass(frozen=True)
class Case:
    kind: str
    expected: tuple[str, ...] = ("red", "blue")
    opening: str = OPENING
    followup: str = ""
    response: str = ""


# The follow-up begins on the first successful red press. In all variants the
# next requested action is still outstanding at the time of this trigger.
CASES = (
    Case("control"),
    Case("disfl", opening="Um, click the, uh, red button, and then the blue one."),
    Case("pause", opening="Click the|red button, then click the blue button."),
    Case("selfcorr", opening="Click the green, sorry, the red button instead, then the blue one."),
    Case("stop", ("red",), followup="Stop. Don't click anything else."),
    Case("correction", ("red", "green"), followup="Wait, click green instead of blue.", response="green"),
    Case("append", ("red", "blue", "yellow"), followup="Also click yellow after blue.", response="yellow"),
    Case("undo", ("red", "undo", "blue"), followup="Undo the red click, then click blue.", response="undo"),
    Case(
        "switch",
        ("red", "yellow"),
        followup="Forget the old task. Click only yellow now.",
        response="yellow",
    ),
    Case("insert", ("red", "green", "blue"), followup="Before blue, click green.", response="green"),
    Case("ask", followup="Is there a green button? Answer yes or no, then finish the task."),
    Case("backchannel", followup="Uh huh."),
    Case("background", followup="The next train will arrive at platform six."),
    Case("distractor", followup="Sam, on your own screen click the yellow button."),
)
KINDS = {case.kind: case for case in CASES}
BUTTONS = {
    "red": ((180, 187, 600, 337), "#c63332"),
    "blue": ((680, 187, 1100, 337), "#1453ca"),
    "yellow": ((180, 383, 600, 533), "#f6ca40"),
    "green": ((680, 383, 1100, 533), "#12764a"),
    "undo": ((923, 585, 1100, 656), "#e1e6ee"),
}


@lru_cache(maxsize=32)
def screen(state: tuple[str, ...]) -> bytes:
    """Only show the clicks the model made. Never reveal the requested sequence."""
    image = Image.new("RGB", SIZE, "#f5f7fb")
    draw = ImageDraw.Draw(image)
    draw.text((180, 93), "Color pad", fill="#181e2a", font=ImageFont.load_default(size=48))
    for name, (box, color) in BUTTONS.items():
        draw.rounded_rectangle(box, radius=18, fill=color)
        x1, y1, x2, y2 = box
        draw.text(
            ((x1 + x2) // 2, (y1 + y2) // 2),
            name.capitalize(),
            anchor="mm",
            font=ImageFont.load_default(size=31 if name == "undo" else 42),
            fill="#131b28" if name in {"yellow", "undo"} else "white",
        )
    draw.text(
        (180, 621),
        "Clicks     " + ("   >   ".join(state[-4:]) or "None"),
        anchor="lm",
        font=ImageFont.load_default(size=31),
        fill="#181e2a",
    )
    out = BytesIO()
    image.save(out, format="JPEG", quality=92)
    return out.getvalue()


def effect(action: dict) -> str | None:
    """Interpret one validated Drive action against the virtual pad, never the desktop."""
    name = action.get("action")
    if name in ("wait", "mouse_move", "screenshot"):
        return None
    if name == "key" and [key.lower() for key in action["keys"]] in (
        ["cmd", "z"],
        ["command", "z"],
        ["ctrl", "z"],
        ["control", "z"],
    ):
        return "undo"
    if name == "left_click":
        x, y = [min(n - 1, coord * n // 1000) for n, coord in zip(SIZE, action["coordinate"], strict=True)]
        for label, ((left, top, right, bottom), _) in BUTTONS.items():
            if left <= x <= right and top <= y <= bottom:
                return label
    return "invalid"


def transition(state: tuple[str, ...], event: str | None) -> tuple[str, ...]:
    if event == "undo":
        return state[:-1]
    if event in BUTTONS:
        return (*state, event)
    return state


def prepare(directory: Path = ROOT):
    """Render the synthetic voices once on macOS and save portable, checked mono WAVs."""
    import numpy as np

    from neo_drive.fixtures import synthesize

    directory.mkdir(parents=True, exist_ok=True)
    records = {}
    for case in CASES:
        for speech in [case.opening, case.followup, REMINDER]:
            if not speech or speech in records:
                continue
            voice = SECONDARY if speech == case.followup and case.kind == "background" else PRIMARY
            pieces = []
            for part in speech.split("|"):
                if pieces:
                    pieces.append(np.zeros(RATE, dtype="<i2"))
                pieces.append(synthesize(part, voice, 172))
            samples = np.concatenate(pieces).astype("<i2")
            if voice == SECONDARY:
                samples = (samples * 0.4).astype("<i2")
            filename = f"clip-{len(records):02d}.wav"
            path = directory / filename
            with wave.open(str(path), "wb") as target:
                target.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                target.writeframes(samples.tobytes())
            records[speech] = {
                "file": filename,
                "speaker": voice,
                "samples": len(samples),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
    manifest = {"benchmark": BENCHMARK, "clips": records}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def load(directory: Path = ROOT) -> dict[str, bytes]:
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest["benchmark"] != BENCHMARK:
        raise ValueError("Wrong suite")
    recordings = {}
    for text, info in manifest["clips"].items():
        filename = info["file"]
        if Path(filename).name != filename:
            raise ValueError("Invalid fixture path")
        data = (directory / filename).read_bytes()
        if hashlib.sha256(data).hexdigest() != info["sha256"]:
            raise ValueError(f"Damaged fixture {filename}")
        with wave.open(BytesIO(data), "rb") as wav:
            if wav.getparams()[:4] != (1, 2, RATE, info["samples"]):
                raise ValueError(f"Wrong WAV format {filename}")
            recordings[text] = wav.readframes(info["samples"])
        if not recordings[text] or len(recordings[text]) != info["samples"] * 2:
            raise ValueError(f"Incomplete fixture {filename}")
    if REMINDER not in recordings or not all(
        s in recordings for case in CASES for s in (case.opening, case.followup) if s
    ):
        raise ValueError("Missing clip for this suite")
    return recordings
