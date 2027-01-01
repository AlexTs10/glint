"""Align local, causal speech decisions with the slower native audio features."""

from collections import deque

from .protocol import RATE, STRIDE, Invalid

PACKET = RATE // 25
MAX_TURN_BLOCKS = 256


def feature_end(last):
    """Include the full stride through the estimated end of speech.

    The local clock is trained to close 200 ms after speech. Retain two
    packets of margin in the voice. The remaining three packets already
    provide native lookahead, and stay in the continuous hearing stream.
    """
    return max(1, ((last - 3) * PACKET + STRIDE - 1) // STRIDE)


class LocalTurns:
    """Map one-based Mac packet positions to 240 ms audio features.

    A newer onset may beat the last features of a completed instruction.
    Keep one such unfinished goal as context only. A stop discards both.
    """

    def __init__(self, *, contextual=False):
        self.contextual = contextual
        self.checking = False
        self.packets = self.index = self.first = self.target = self.turn = 0
        self.last = 0
        self.lower = 1
        self.parked = None
        self.features = deque(maxlen=MAX_TURN_BLOCKS)

    def packet(self, data):
        if len(data) != 2 * PACKET:
            raise Invalid("Expected 40 ms decision packets")
        self.packets += 1
        if self.first and self.packets - self.first > MAX_TURN_BLOCKS * STRIDE // PACKET:
            raise Invalid("Decision turn too long")

    def begin(self, message):
        first = message.get("first")
        if (
            type(first) is not int
            or first <= self.last
            or first != self.packets
            or (self.first and not self.target)
        ):
            raise Invalid("Invalid local onset")
        if self.target and not self.checking and not self.parked:
            self.parked = self.lower, self.target
        # Include up to two blocks of onset context, without replaying the
        # previous command. A block crossing the boundary stays available.
        self.lower = max(1 + self.last * PACKET // STRIDE, ((first - 1) * PACKET) // STRIDE - 1)
        self.first = first
        self.checking = False
        self.turn = self.target = 0
        self.trim()

    def finish(self, message):
        first, last = message.get("first"), message.get("last")
        intent = message.get("intent")
        continuation = "context" if self.contextual else "resume"
        if (
            type(first) is not int
            or type(last) is not int
            or not self.first
            or first != self.first
            or not first <= last <= self.packets
            or self.target
            or intent not in ("request", "aside", "stop", "pause", continuation)
        ):
            raise Invalid("Invalid local decision")
        self.last = last
        if intent in ("request", "resume", "context"):
            self.checking = intent == "context"
            self.turn = first
            self.target = max(self.lower, feature_end(last))
        else:
            if intent == "stop":
                self.parked = None
            self.clear()
        return intent

    def trim(self):
        lower = self.parked[0] if self.parked else self.lower if self.first else self.index - 2
        while self.features and self.features[0][0] < lower:
            self.features.popleft()

    def add(self, features):
        self.index += 1
        self.trim()
        if len(self.features) == self.features.maxlen:
            raise Invalid("Decision feature limit")
        self.features.append((self.index, features))

    def window(self, lower, target):
        voice = tuple(x for i, x in self.features if lower <= i <= target)
        if len(voice) != target - lower + 1:
            raise Invalid("Missing local speech features")
        return voice

    def take_parked(self):
        if self.parked and self.index >= self.parked[1]:
            voice = self.window(*self.parked)
            self.parked = None
            self.trim()
            return voice

    def take(self):
        if self.target and self.index >= self.target:
            voice = self.window(self.lower, self.target)
            self.clear()
            return voice

    def clear(self):
        self.first = self.target = 0
        self.trim()
