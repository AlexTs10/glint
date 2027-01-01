"""Keep a shared checkpoint file from masking different active heads or control code."""

import hashlib
from pathlib import Path


def controller_digest():
    root = Path(__file__).resolve().parents[1] / "neo_drive"
    digest = hashlib.sha256()
    for path in sorted(root.glob("*.py")):
        digest.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def settings(run):
    # Runs before the split installed both sets of rows from the same file.
    return {
        "speech_head": run.get("speech_head", "glint"),
        "keyboard_head": run.get("keyboard_head", "glint"),
        "drive_sha256": run.get("drive_sha256", "legacy"),
    }
