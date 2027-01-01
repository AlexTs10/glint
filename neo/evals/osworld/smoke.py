"""Fixture policy for one positive and one negative control, never a model score."""

from neo_drive.fixtures import read_wave
from neo_drive.protocol import STRIDE, Decision, Signal

from .prepare import ROOT


class Scripted:
    def __init__(self, task_id, actions):
        (wav,) = (ROOT / "bundle").glob(task_id + "*/prompt.wav")
        self.samples = read_wave(wav).tobytes()
        self.actions = iter(actions)
        self.index = 0

    @classmethod
    def noop(cls):
        return cls("73c99fb9", [])

    @classmethod
    def transpose(cls):
        def key(*chord):
            return {"action": "key", "keys": list(chord)}

        return cls(
            "eb03d19a",
            [
                key("ctrl", "home"),
                *[key("down") for _ in range(7)],
                key("right"),
                {"action": "type", "text": "=TRANSPOSE(B2:F5)"},
                key("ctrl", "shift", "enter"),
            ],
        )

    def hear(self, packets):
        result = []
        for data in packets:
            start = self.index * STRIDE * 2
            expected = self.samples[start : start + len(data)].ljust(len(data), b"\0")
            if data != expected:
                raise ValueError("Script received different audio from the staged prompt")
            self.index += 1
            label = 0 if start < len(self.samples) else (1 if start - len(self.samples) < STRIDE * 2 else 2)
            result.append(Signal(tuple(float(label == j) for j in range(4)), 1, 1, None))
        return result

    def prepare(self, _frame):
        pass

    def decode(self, frame, _request, _rollback):
        if frame.image().size != (1920, 1080):
            raise ValueError("Missing or unexpected desktop frame")
        action = next(self.actions, None)
        return Decision("action", action=action) if action else Decision("done", "Script finished")

    def close(self):
        pass
