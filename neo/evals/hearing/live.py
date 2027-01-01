"""Install the fused hearing experiment inside the private, throwaway test worker only."""

import argparse
import json
import os
import time
from pathlib import Path
from types import MethodType

from .routing import fused_projection, verify


def prepare(harness, host):
    """Run before the listener starts. A packing error terminates this disposable process."""
    if (
        host != "127.0.0.1"
        or not os.getenv("EVAL_OUT")
        or not os.getenv("NEO_DRIVE_CHECKPOINT")
        or os.getenv("NEO_STUDY_DIR")
        or os.getenv("NEO_EVALUATE_OFFLINE")
    ):
        raise ValueError("Requires the dedicated loopback evaluation process")
    import torch

    start = time.monotonic()
    thinker = harness.q3_thinker24
    verify(thinker)
    devices = sorted({str(w.gu_fp8.device) for w in thinker.layer_weights})
    before = [torch.cuda.memory_allocated(d) for d in devices]
    replacement = fused_projection(thinker, replace=True)
    thinker._run_moe = MethodType(replacement, thinker)
    marker = {
        "hearing": "fused",
        "layers": len(thinker.layer_weights),
        "setup_s": round(time.monotonic() - start, 3),
        "memory_delta_mib": [
            round((torch.cuda.memory_allocated(d) - n) / 2**20, 2)
            for d, n in zip(devices, before, strict=True)
        ],
    }
    (Path(os.environ["EVAL_OUT"]) / "fused.json").write_text(json.dumps(marker, indent=2))
    print("Hearing", marker, flush=True)


def instrument(src):
    anchor = "    metadata = {k: info[k]"
    if src.count(anchor) != 1 or "hearing.live" in src or "screenspot.native" in src:
        raise ValueError("Unexpected Neo Drive integration")
    return src.replace(
        anchor,
        "    from evals.hearing.live import prepare as prepare_fused\n    prepare_fused(harness, host)\n"
        + anchor,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", required=True)
    parser.parse_args()
    path = Path("/opt/neo/neo_drive/web.py")
    updated = instrument(path.read_text())
    compile(updated, str(path), "exec")
    path.write_text(updated)
