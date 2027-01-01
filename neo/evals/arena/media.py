"""English prompt speech, benchmark audio, and headless viewport encoding."""

import base64
import shutil
import subprocess
import sys
import wave
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw

from neo_drive.protocol import RATE

PACKET = RATE // 25  # The Mac client sends 40 ms little-endian PCM16 packets.


def speech(text):
    """Render the published prompt offline to a file, with no speaker output."""
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "prompt.wav"
        for speed in (210, 245, 285):
            if shutil.which("espeak-ng"):
                voice = "espeak-ng/en-us"
                cmd = ["espeak-ng", "-v", "en-us", "-s", str(speed), "-w", str(path), "--stdin"]
            elif sys.platform == "darwin" and shutil.which("say"):
                voice = "say/Samantha"
                cmd = [
                    "say",
                    "-v",
                    "Samantha",
                    "-r",
                    str(speed),
                    "-o",
                    str(path),
                    "--data-format=LEI16@16000",
                ]
            else:
                raise RuntimeError("Install espeak-ng in the evaluation image")
            subprocess.run(cmd, input=text.encode(), check=True, timeout=90)
            with wave.open(str(path), "rb") as audio:
                if audio.getsampwidth() != 2 or audio.getnchannels() != 1:
                    raise ValueError("Expected mono PCM16")
                x = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
                hz = audio.getframerate()
                if not x.size or not x.any():
                    raise ValueError("Empty speech synthesis")
                if hz != RATE:
                    x = np.interp(np.arange(0, x.size, hz / RATE), np.arange(x.size), x).astype("<i2")
            # Leave margin under Drive's 256 * 240 ms per-turn guard.
            if x.size < RATE * 56:
                return x.tobytes(), {"voice": voice, "wpm": speed}
    raise ValueError("Spoken prompt exceeds the Drive input window")


class Sound:
    def __init__(self, monitor_only=False):
        self.monitor_only = monitor_only
        self.prompt = b""
        self.buffer = bytearray()
        self.samples = self.nonzero = self.peak_samples = 0
        self.padded = self.reconciled = 0

    def append(self, encoded):
        data = base64.b64decode(encoded, validate=True)
        self.samples += len(data) // 2
        self.nonzero += int(np.count_nonzero(np.frombuffer(data, dtype="<i2")))
        if self.monitor_only:
            return
        self.buffer.extend(data)
        self.peak_samples = max(self.peak_samples, len(self.buffer) // 2)

    def packet(self, i):
        width = 2 * PACKET
        frame = self.prompt[i * width : (i + 1) * width].ljust(width, b"\0")
        if self.monitor_only or not self.samples:
            return frame
        # The 40 ms packet clock also runs during delayed browser callbacks.
        # Reconcile a late block of *exact digital silence* with zeros already
        # sent during that gap. Never drop or inspect a spoken or musical cue.
        debt = self.padded - self.reconciled
        if debt and len(self.buffer) > width:
            cap = min(debt, (len(self.buffer) - width) // 2)
            leading = self.buffer[: 2 * cap]
            n = (len(leading) - len(leading.lstrip(b"\0"))) // 2
            del self.buffer[: 2 * n]
            self.reconciled += n
        if len(self.buffer) > 2 * RATE:
            raise RuntimeError("Benchmark audio over one second behind real time")
        pcm = np.frombuffer(frame, dtype="<i2").astype(np.int32)
        part = self.buffer[:width]
        del self.buffer[:width]
        self.padded += PACKET - len(part) // 2
        pcm[: len(part) // 2] += np.frombuffer(part, dtype="<i2")
        return pcm.clip(-32768, 32767).astype("<i2").tobytes()


def jpeg(image_data, cursor):
    """Add the last pointer position, which headless viewport captures omit."""
    with Image.open(BytesIO(image_data)) as image:
        rgb = image.convert("RGB")
    x, y = cursor
    tip = [(0, 0), (0, 16), (4, 12), (7, 18), (10, 17), (7, 11), (12, 11)]
    ImageDraw.Draw(rgb).polygon([(x + dx, y + dy) for dx, dy in tip], fill="black", outline="white")
    out = BytesIO()
    rgb.save(out, "JPEG", quality=78)
    return out.getvalue()
