"""Replay the two feedback builders against generated CPU tensors, without an inference server."""

import argparse
import hashlib
import importlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from evals.report import save
from neo_drive.native import DriveMixin

REVISION = "aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a"
HASHES = {
    "live_server.py": "59d9ba9bbb909cce89d20c661968d5ba1546acd20bfaf968faa8a76ffa304583",
    "hot_harness_policy.py": "11ce8bb5b1acb1c8e5f61edf8fc50c2adb1f0119a7fb8e589c4733fa1dbf2929",
}


def pinned(root):
    sources = {}
    for name, digest in HASHES.items():
        path = root / "oss/server" / name
        source = path.read_bytes()
        if hashlib.sha256(source).hexdigest() != digest:
            raise ValueError(f"{name} must match {REVISION}")
        sources[name] = source
    return sources


def compare(root):
    sources = pinned(root)
    import torch

    # Stage only verified files. No GPU runtime is initialized and the stubbed
    # modules must never be called by the feedback methods under test.
    torch.set_num_threads(1)
    stubs = {
        name: Mock()
        for name in ("desktop_tools", "duplex", "settings", "tp_qwen4_mtp_engine", "visual_inputs")
    }
    stubs["duplex"].DuplexHarness = object
    rows = []
    with TemporaryDirectory() as tmp, patch.dict(sys.modules, stubs):
        server = Path(tmp) / "oss" / "server"
        server.mkdir(parents=True)
        for name, data in sources.items():
            (server / name).write_bytes(data)
            sys.modules.pop(Path(name).stem, None)
        with patch.object(sys, "path", [str(server), *sys.path]):
            native = importlib.import_module("live_server").LiveHarness

            class Drive(DriveMixin, native):
                pass

            for kind in ("left_click", "key", "type"):
                for changed in (0, 32, 400, 1200):
                    rows.append(
                        {
                            "input": kind,
                            "changed_pixels": changed,
                            "upstream": probe(object.__new__(native), kind, changed),
                            "drive": probe(object.__new__(Drive), kind, changed),
                        }
                    )
        if any(stub.mock_calls for stub in stubs.values()):
            raise ValueError("Unexpected call into an unavailable GPU dependency")
    return {
        "scope": "CPU-only synthetic replay of individual pinned feedback functions with two repeated posts. No model or GUI.",
        "revision": REVISION,
        "files_sha256": HASHES,
        "frame_size": [1280, 800],
        "rows": rows,
    }


def probe(instance, kind, changes):
    import torch

    instance.outcome = "posted"
    instance._tok_dt = lambda s: s
    state = SimpleNamespace()
    args = {
        "left_click": {"coordinate": [400, 300]},
        "type": {"text": "Check"},
        "key": {"keys": ["cmd", "s"]},
    }[kind]
    before = torch.zeros((800, 1280, 3), dtype=torch.uint8)
    signals = []
    for _ in range(2):
        parsed = {
            "has_tool_call": True,
            "action_type": kind,
            "tool_name": "computer_use",
            "arguments": {**args, "action": kind},
            "pixel_coordinate": [512, 240] if kind == "left_click" else None,
        }
        state._last_screen_u8 = before
        instance._classify_reply_and_track_gui(state, parsed, has_voice=False)
        after = before.clone()
        after.view(-1, 3)[:changes] = 255 - after.view(-1, 3)[:changes]
        note, _ = instance._build_unchanged_screen_suffix(state, after)
        if not note:
            signals.append("none")
        elif "Repeating" in note:
            signals.append("repeated")
        elif "screen did not change" in note:
            signals.append("unchanged")
        elif "input status: posted" in note:
            signals.append("posted")
        else:
            raise ValueError("Unexpected feedback")
        before = after
    return signals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("--out", type=Path, default=Path("results/evaluation/controller-feedback.json"))
    args = parser.parse_args()
    save(args.out, compare(args.upstream))
