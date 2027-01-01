"""Drive v1. The wire carries samples, frames, and explicit native model outputs only."""

import json
import math
import re
import struct
from dataclasses import dataclass, replace
from io import BytesIO

from PIL import Image

VERSION = "neo-drive/1"
LIMIT = 2 * 1024**2 - 1
RATE = 16_000
STRIDE = 3_840  # 240 ms
LOOKAHEAD = 1_440  # 90 ms
HEADER = struct.Struct("!cQ")
LABELS = ("hold", "end", "background", "interrupt")
RESOLUTIONS = ("stop", "pause", "resume", "aside", "request")
POINTER = {
    "left_click",
    "right_click",
    "double_click",
    "triple_click",
    "middle_click",
    "mouse_move",
    "left_click_drag",
    "left_mouse_down",
    "left_mouse_up",
}
MODIFIERS = {"cmd", "command", "ctrl", "control", "option", "alt", "shift", "fn", "meta", "super"}


class Invalid(ValueError):
    """Invalid or ambiguous message. Never try to repair an action."""


@dataclass(frozen=True)
class Frame:
    number: int
    jpeg: bytes

    def image(self):
        with Image.open(BytesIO(self.jpeg), formats=["JPEG"]) as image:
            if min(image.size) < 32 or max(image.size) > 2048:
                raise Invalid("Unsupported frame size")
            return image.convert("RGB")


@dataclass(frozen=True)
class Signal:
    probabilities: tuple[float, ...]
    end_probability: float
    speaker_probability: float
    features: object
    busy_probabilities: tuple[float, ...] | None = None
    endpoint_probabilities: tuple[float, ...] | None = None

    def select(self, *, opened, busy=False):
        primary = self
        if busy and self.busy_probabilities is not None:
            primary = replace(self, probabilities=self.busy_probabilities)
        # An optional second readout may only close an existing utterance.
        # It cannot initiate speech, override an interruption, or generate input.
        if opened and self.endpoint_probabilities is not None and primary.label in ("background", "hold"):
            alternate = replace(self, probabilities=self.endpoint_probabilities)
            if alternate.label == "end":
                return alternate
        return primary

    @property
    def label(self):
        p = self.probabilities
        values = (*p, self.end_probability, self.speaker_probability)
        if len(p) != 4 or any(not 0 <= x <= 1 for x in values) or abs(sum(p) - 1) > 0.01:
            raise Invalid("Bad duplex probabilities")
        return LABELS[max(range(4), key=p.__getitem__)]


def idle_stream(signals):
    """Apply the same selection to an offline stream with no active desktop work."""
    opened = False
    for signal in signals:
        selected = signal.select(opened=opened)
        if selected.label in ("hold", "interrupt"):
            opened = True
        elif selected.label == "end":
            opened = False
        yield selected


@dataclass(frozen=True)
class Decision:
    kind: str
    text: str = ""
    action: dict | None = None
    resume: bool = False
    awaiting_user: bool = False

    def validate(self, *, contextual=False):
        if contextual:
            if (
                self.kind != "resolved"
                or self.text not in RESOLUTIONS
                or self.action is not None
                or self.resume is not False
                or self.awaiting_user is not False
            ):
                raise Invalid("Unclear instruction. Drive is paused.")
            return
        if self.kind not in ("action", "reply", "done") or not isinstance(self.text, str):
            raise Invalid("Invalid model decision")
        if type(self.resume) is not bool or type(self.awaiting_user) is not bool:
            raise Invalid("Invalid continuation")
        if (self.resume or self.awaiting_user) and (
            self.kind != "reply" or (self.resume and self.awaiting_user)
        ):
            raise Invalid("Conflicting continuation")
        if self.kind == "action":
            if not isinstance(self.action, dict):
                raise Invalid("Missing input")
            validate_action(self.action)
        elif self.action is not None:
            raise Invalid("Unexpected input")


def unpack(data, counters):
    if not HEADER.size < len(data) <= LIMIT:
        raise Invalid("Invalid packet size")
    kind, seq = HEADER.unpack_from(data)
    stream = b"F" if kind == b"R" else kind
    if stream not in (b"A", b"F") or seq != counters.get(stream, 0) + 1:
        raise Invalid("Media sequence gap")
    payload = data[HEADER.size :]
    if kind == b"A" and (len(payload) % 2 or len(payload) > STRIDE * 2):
        raise Invalid("Expected 16 kHz PCM16")
    if kind == b"F" and not payload[8:].startswith(b"\xff\xd8"):
        raise Invalid("Expected JPEG")
    if kind == b"R" and len(payload) != 8:
        raise Invalid("Invalid frame reference")
    counters[stream] = seq
    return kind, seq, payload


def validate_action(args, size=None):
    """Validate the native tool schema before crossing the network."""
    args = dict(args)
    action = args.get("action")
    if not isinstance(action, str):
        raise Invalid("Missing action")
    fields = {"action"}
    if action in POINTER or action in ("scroll", "hscroll"):
        if "coordinate" in args or action in POINTER - {"left_mouse_down", "left_mouse_up"}:
            fields.add("coordinate")
            xy = args.get("coordinate")
            if (
                not isinstance(xy, list)
                or len(xy) != 2
                or not all(type(v) is int and 0 <= v <= 1000 for v in xy)
            ):
                raise Invalid("Expected two integer coordinates in 0..1000")
            # Backends return canonical desktop coordinates. Only the native
            # parser has a model canvas that needs conversion.
            w, h = size if size else (1, 1)
            # The pinned vision encoder adds black bars on ultrawide displays.
            if w > 1.85 * h:
                canvas = round(w * 9 / 16)
                y = (xy[1] * canvas - ((canvas - h) // 2) * 1000) / h
                if not 0 <= y <= 1000:
                    raise Invalid("Coordinate in letterbox")
                args["coordinate"] = [xy[0], round(y)]
        if action in ("scroll", "hscroll"):
            fields.add("pixels")
            if type(args.get("pixels")) is not int or not 1 <= abs(args["pixels"]) <= 4096:
                raise Invalid("Invalid scroll distance")
    elif action in ("key", "hold_key", "key_down", "key_up"):
        fields.add("keys")
        keys = args.get("keys")
        if (
            not isinstance(keys, list)
            or not 1 <= len(keys) <= 6
            or not all(
                isinstance(k, str)
                and 1 <= len(k) <= 24
                and k.isascii()
                and (k.isalnum() or (len(k) == 1 and k.isprintable() and not k.isspace()))
                for k in keys
            )
        ):
            raise Invalid("Expected an array of keys")
        if action in ("key_down", "key_up") and len(keys) != 1:
            raise Invalid("Expected one key")
        if action == "key" and all(k.lower() in MODIFIERS for k in keys):
            raise Invalid("Missing non-modifier key in shortcut")
    elif action == "type":
        fields.add("text")
        if not isinstance(args.get("text"), str) or not 1 <= len(args["text"]) <= 4096:
            raise Invalid("Invalid text")
    elif action not in ("wait", "screenshot"):
        raise Invalid("Unsupported action")
    if action in ("hold_key", "wait"):
        fields.add("time")
        t = args.get("time")
        if type(t) not in (int, float) or not 0 < t <= 10 or not math.isfinite(t):
            raise Invalid("Invalid duration")
    if set(args) != fields:
        raise Invalid("Unexpected parameters")
    return args


def parse_output(output, size, *, contextual=False):
    """Parse exactly one public Qwen call. Never interpret hidden thoughts or generated code."""
    text = output.strip()
    if not text or "<think>" in text or "</think>" in text:
        raise Invalid("No public output")
    if "<tool_call>" not in text:
        if contextual:
            raise Invalid("Expected an intent check")
        if any(tag in text for tag in ("<function", "<parameter", "</tool_call>")):
            raise Invalid("Incomplete tool call")
        return Decision("reply", text)
    if text.count("<tool_call>") != 1 or text.count("</tool_call>") != 1:
        raise Invalid("Expected a single complete tool call")
    prose, body = text.split("<tool_call>")
    match = re.fullmatch(
        r"\s*<function=(computer_use|reply)>(.*?)</function>\s*</tool_call>", body, re.DOTALL
    )
    if not match:
        raise Invalid("Invalid tool envelope")
    tool, rest = match.groups()
    args = {}
    while rest.strip():
        param = re.match(r"\s*<parameter=(\w+)>(.*?)</parameter>", rest, re.DOTALL)
        if not param or param[1] in args or "<parameter=" in param[2]:
            raise Invalid("Invalid tool parameters")
        name, raw = param.groups()
        raw = raw.removeprefix("\n").removesuffix("\n")
        if name == "text":
            args[name] = raw
        elif name in ("action", "status"):
            args[name] = raw.strip()
        else:
            try:
                args[name] = json.loads(raw)
            except ValueError:
                raise Invalid("Invalid parameter JSON") from None
        rest = rest[param.end() :]
    if contextual:
        # A check has no permission to use a tool, post input or auto-continue.
        # Only a single public reply with an exact disposition can complete it.
        if (
            prose.strip() not in ("", "Action: Reply to the user.")
            or tool != "reply"
            or set(args) != {"text", "continue_previous_task"}
            or args["continue_previous_task"] is not False
        ):
            raise Invalid("Unclear instruction. Drive is paused.")
        result = Decision("resolved", args["text"].strip().lower())
        result.validate(contextual=True)
        return result
    if tool == "reply":
        resume = args.get("continue_previous_task", False)
        if (
            type(resume) is not bool
            or not args.get("text")
            or set(args) - {"text", "continue_previous_task"}
        ):
            raise Invalid("Invalid reply")
        return Decision("reply", args["text"], resume=resume)
    if args.get("action") == "terminate":
        if args.get("status") not in ("success", "failure") or set(args) - {"action", "status", "text"}:
            raise Invalid("Missing completion status")
        return Decision(
            "done", args.get("text") or prose.strip().removeprefix("Action: ") or args["status"]
        )
    if args.get("action") == "call_user":
        if not args.get("text") or set(args) != {"action", "text"}:
            raise Invalid("Missing question")
        return Decision("reply", args["text"], awaiting_user=True)
    return Decision("action", action=validate_action(args, size))
