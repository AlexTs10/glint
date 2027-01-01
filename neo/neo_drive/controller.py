"""Own the lifetime of a task separately from a single proposed Mac input."""

from dataclasses import dataclass, replace

from .backend import Request, Task
from .protocol import Decision, Invalid


@dataclass(frozen=True)
class Issued:
    epoch: int
    serial: int
    frame: int
    action: dict

    def matches(self, message):
        return (self.epoch, self.serial, self.frame) == (message["epoch"], message["id"], message["frame"])


class Controller:
    """Synchronous state transitions. The socket and inference workers can yield between them."""

    def __init__(self):
        self.epoch = self.serial = self.observed = 0
        self.task: Task | None = None
        self.request: Request | None = None
        self.decoding: Request | None = None
        self.pending: Issued | None = None
        self.cancelled: Issued | None = None
        self.rollback = False
        self.reset = False
        self.stopped_at = 0
        self.interrupted = ""
        self.outcome = ""

    @property
    def busy(self):
        return bool(self.request or self.decoding or self.pending)

    def interrupt(self):
        if self.pending:
            self.cancelled = self.pending
            self.interrupted = "unconfirmed"
        elif self.decoding:
            self.interrupted = "withheld"
        elif self.request and self.request.voice and self.request.mode != "context":
            self.park(self.request.voice)
        if self.pending or self.decoding:
            self.rollback = True
        # A pause preserves the task and any unconsumed observation, never the action.
        self.pending = self.decoding = self.request = None
        self.epoch += 1

    def park(self, voice):
        if not self.task:
            self.task = Task(voice)
            self.interrupted = "queued"

    def submit(self, voice, *, contextual=False):
        if self.busy or not voice:
            raise Invalid("Expected an idle controller and a complete turn")
        self.request = Request(voice, mode="context" if contextual else "drive")

    def stop(self):
        if self.busy:
            raise Invalid("Cancel active work before stopping")
        # Keep the wire sequence and any outstanding receipt. The next
        # command starts a new model context even when its pixels match.
        self.task = None
        self.outcome = self.interrupted = ""
        self.rollback = False
        self.reset = True
        self.stopped_at = self.serial

    def begin(self):
        if self.request is None or self.pending or self.decoding:
            raise Invalid("Unexpected decode")
        job = replace(
            self.request,
            outcome=self.outcome,
            task=self.task,
            interrupted=self.interrupted,
            reset=self.reset,
        )
        self.reset = False
        if job.voice and not self.task and job.mode != "context":
            self.task = Task(job.voice)
        self.decoding = job
        self.request = None
        rollback, self.rollback = self.rollback, False
        self.interrupted = ""
        return job, rollback

    def reject(self):
        if self.decoding and self.decoding.mode == "context":
            # A failed check cannot erase a goal or create a resumable one.
            self.decoding = None
            self.rollback = True
            if not self.task:
                self.stop()
            return
        self.decoding = self.task = None
        self.outcome = ""
        self.rollback = True

    def resolve(self, decision: Decision):
        job = self.decoding
        if not job or job.mode != "context" or not job.voice:
            raise Invalid("No pending intent check")
        decision.validate(contextual=True)
        self.decoding = None
        self.outcome = ""
        intent = decision.text
        if intent == "resume" and not self.task:
            intent = "pause"
        if intent == "request":
            self.task = replace(self.task, instruction=job.voice) if self.task else Task(job.voice)
        if intent in ("request", "resume"):
            self.request = Request(None, mode=intent)
        elif intent == "stop" or not self.task:
            self.stop()
        return intent

    def finish(self, decision: Decision, frame: int):
        """Only the current epoch may commit a proposal or schedule further work."""
        job = self.decoding
        if not job or job.mode == "context" or not self.task:
            raise Invalid("No active request")
        self.decoding = None
        self.outcome = ""
        if decision.kind == "action":
            if job.voice and job.task:
                self.task = replace(self.task, instruction=job.voice)
            self.serial += 1
            self.pending = Issued(self.epoch, self.serial, frame, decision.action)
        elif (
            decision.kind == "reply"
            and decision.resume
            and job.task
            and (job.voice or job.outcome or (job.mode == "request" and job.task.instruction))
        ):
            # Consume a continuation once. A chain of replies without any new
            # instruction or input receipt must not keep scheduling itself.
            self.request = Request(None)
        elif decision.kind == "done" or not decision.awaiting_user:
            self.task = None

    def ack(self, message):
        if (
            not isinstance(message, dict)
            or message.get("type") != "result"
            or any(type(message.get(k)) is not int for k in ("id", "epoch", "frame"))
        ):
            raise Invalid("Expected action acknowledgement")
        status = message.get("status")
        if status not in ("posted", "observed", "failed"):
            raise Invalid("Unknown action status")
        late = message["epoch"] < self.epoch
        if late:
            if not self.cancelled or not self.cancelled.matches(message):
                return False
            issued, self.cancelled = self.cancelled, None
            if issued.serial <= self.observed:
                return False
            if issued.serial <= self.stopped_at or issued.serial != self.serial or self.task is None:
                # The client now tags captures with this receipt. Advance the
                # frame clock without changing a newer input or a terminal turn.
                self.observed = issued.serial
                return True
            if self.decoding:
                # The correction started on a pre-ack frame. Recompute just that
                # unissued decision after a new capture, never the older input.
                newer = self.decoding
                self.interrupt()
                self.request = Request(newer.voice, mode=newer.mode)
            else:
                self.rollback = False
            self.interrupted = ""
        else:
            if not self.pending or not self.pending.matches(message):
                raise Invalid("Stale or duplicate action acknowledgement")
            issued, self.pending = self.pending, None
            self.request = Request(None)
        self.observed = issued.serial
        self.outcome = status
        if self.task:
            self.task = replace(
                self.task, steps=self.task.steps + 1, last_action=issued.action, status=status
            )
        return True
