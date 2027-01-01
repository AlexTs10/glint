"""Inside an isolated Modal sandbox. Bind only loopback, stop both TP ranks on exit."""

import argparse
import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import traceback
from pathlib import Path

from .fixtures import load
from .replay import check

DATA = Path("/opt/synthetic")
OUTPUT = Path(os.environ.get("NEO_STUDY_OUTPUT", "/tmp/neo-results"))
PYTHON = sys.executable
START = time.monotonic()


def preflight():
    rows = load(DATA)
    print("Validated", len(rows), "aligned synthetic examples", flush=True)
    subprocess.run([PYTHON, "serve.py", "--arch", "oss", "--tp", "2", "--check"], check=True)
    subprocess.run(
        [
            PYTHON,
            "train.py",
            "--arch",
            "oss",
            "--stage",
            "stage1",
            "--init-ckpt",
            "/weights/oss/Skydive-Neo-OSS.safetensors",
            "--train-jsonl",
            str(DATA / "train.jsonl"),
            "--val-jsonl",
            str(DATA / "test.jsonl"),
            "--out-dir",
            "/tmp/input-validation",
            "--val-pack-size",
            "2",
            "--check-all",
        ],
        check=True,
    )
    print("Input and checkpoint checks passed", flush=True)


def stop(group):
    try:
        os.killpg(group.pid, signal.SIGTERM)
        group.wait(timeout=8)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        os.killpg(group.pid, signal.SIGKILL)
        group.wait(timeout=5)


def run(quant, replay):
    marker = OUTPUT / f"{quant}-ready.json"
    marker.unlink(missing_ok=True)
    env = dict(os.environ, NEO_STUDY_DIR=str(DATA), NEO_STUDY_START=str(time.monotonic()))
    proc = subprocess.Popen(
        [
            PYTHON,
            "-u",
            "serve.py",
            "--arch",
            "oss",
            "--tp",
            "2",
            "--quant",
            quant,
            "--host",
            "127.0.0.1",
            "--port",
            "18710",
        ],
        env=env,
        start_new_session=True,
    )
    try:
        while not marker.is_file():
            if proc.poll() is not None:
                raise RuntimeError(f"TP launch failed ({proc.returncode})")
            if time.monotonic() >= float(env["NEO_STUDY_CUTOFF"]):
                raise TimeoutError("Stopping within sandbox budget")
            time.sleep(0.5)
        if replay and time.monotonic() + 50 < float(env["NEO_STUDY_CUTOFF"]):
            import urllib.request

            for _ in range(50):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:18710/health", timeout=2) as r:
                        assert json.loads(r.read())["ready"]
                        break
                except OSError:
                    time.sleep(0.1)
            results = asyncio.run(check(DATA))
            (OUTPUT / f"{quant}-replay.json").write_text(json.dumps(results, indent=2))
    finally:
        stop(proc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--int4-only", action="store_true")
    parser.add_argument("--budget", type=int, default=1000)
    args = parser.parse_args()
    os.environ["PATH"] = "/opt/venv/bin:/usr/local/cuda/bin:" + os.environ["PATH"]
    if not args.gpu:
        preflight()
        return
    OUTPUT.mkdir(exist_ok=True)
    os.environ["NEO_STUDY_CUTOFF"] = str(START + args.budget)
    with tarfile.open("/cached/sm90-cu128.tar") as kernels:
        kernels.extractall("/root", filter="data")
    for path in Path("/cached").glob("qwen4_*"):
        shutil.copytree(path, Path("/kernels") / path.name, dirs_exist_ok=True)
    if args.int4_only:
        run("int4", Path("/opt/compare.npz").exists())
        return
    run("hybrid", True)
    elapsed = time.monotonic() - START
    # Keep one reservation. A second cold start is worthwhile only with ample time left.
    if elapsed + 450 < args.budget and (OUTPUT / "hybrid-baseline.json").is_file():
        try:
            run("int4", False)
        except (RuntimeError, TimeoutError, OSError):
            traceback.print_exc()
    print("Study complete", round(time.monotonic() - START, 1), "seconds", flush=True)


if __name__ == "__main__":
    main()
