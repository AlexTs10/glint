"""The contract between the Drive controller and one conversation on a model."""

from dataclasses import dataclass
from typing import Literal, Protocol

from .protocol import Decision, Frame, Signal


@dataclass(frozen=True)
class Task:
    """Bounded context for a backend that does not retain its own conversation."""

    goal: tuple
    instruction: tuple | None = None
    steps: int = 0
    last_action: dict | None = None
    status: str = ""


@dataclass(frozen=True)
class Request:
    voice: tuple | None
    outcome: str = ""
    task: Task | None = None
    interrupted: Literal["", "queued", "withheld", "unconfirmed"] = ""
    reset: bool = False
    mode: Literal["drive", "context", "request", "resume"] = "drive"


class Backend(Protocol):
    """Hearing can run concurrently with the serial prepare/decode worker.

    Features are opaque to Drive. The latest instruction takes precedence over
    the original goal. Only the current voice is new input, except when
    'queued' marks an original goal that has never been decoded. A task is
    context, never a request to execute its last action again. On rollback the
    preceding decision was superseded or invalid. A dispatched input without
    confirmation could already have affected the screen. A reset discards
    the previous desktop conversation before processing a new request.
    In context mode only a resolution is valid. The subsequent request or
    resume mode consumes that choice against a new frame, without repeating
    the audio. The task retains the goal and latest accepted instruction.
    """

    def hear(self, blocks: list[bytes]) -> list[Signal]: ...

    def prepare(self, frame: Frame) -> None: ...

    def decode(self, frame: Frame, job: Request, rollback: bool) -> Decision: ...

    def close(self) -> None: ...
