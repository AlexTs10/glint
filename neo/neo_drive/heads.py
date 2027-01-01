"""Independent switches for the two reviewed readouts in a Drive checkpoint."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Heads:
    speech: str = "glint"
    keyboard: str = "glint"

    def __post_init__(self):
        if self.speech not in ("stock", "glint", "combined") or self.keyboard not in ("stock", "glint"):
            raise ValueError("Unknown speech or keyboard head")

    def environment(self):
        return {"NEO_SPEECH_HEAD": self.speech, "NEO_KEYBOARD_HEAD": self.keyboard}

    @classmethod
    def from_env(cls, env):
        return cls(env.get("NEO_SPEECH_HEAD", cls.speech), env.get("NEO_KEYBOARD_HEAD", cls.keyboard))


def deployment(env, checkpoint: Path):
    # Old commands selected both updates by file. Never silently change what they enable.
    if "NEO_DUPLEX_HEAD" not in env:
        # A worker may re-import the entry point after the two settings are
        # resolved. Its bundled file is independent of the legacy override.
        return Path(env.get("NEO_DRIVE_CHECKPOINT", checkpoint)), Heads.from_env(env)
    if any(key in env for key in Heads().environment()):
        raise ValueError("Use either the legacy checkpoint setting or the independent head settings")
    legacy = env["NEO_DUPLEX_HEAD"]
    if legacy in ("", "stock"):
        return checkpoint, Heads("stock", "stock")
    from .training import load

    return Path(legacy), Heads("glint", "glint" if "delta" in load(legacy) else "stock")
