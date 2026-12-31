"""Reserve a single sandbox. CPU preflight is the default. --gpu runs both benchmarks."""

import argparse
import os
import time
from pathlib import Path

import modal

import server
from neo_drive.fixtures import load
from weights import ROOT, volume

DATA = Path("artifacts/synthetic")
OUT = Path("artifacts/results")
# Hard wall time including startup. Main program also exits well before this deadline.
BUDGET = 1140


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--workspace", required=True, help="Expected Modal billing workspace")
    args = parser.parse_args()
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    if workspace.name != args.workspace or os.environ.get("NEO_DUPLEX_HEAD"):
        raise ValueError("Check billing workspace and unset NEO_DUPLEX_HEAD")
    rows = load(DATA)
    approved = {"manifest.json", "screen.jpg", "result.jpg", "train.jsonl", "test.jsonl"}
    approved.update(row["wav"] for row in rows)
    if {p.name for p in DATA.iterdir() if p.is_file() and not p.is_symlink()} != approved:
        raise ValueError("Use a fresh synthetic fixture directory")
    image = server.image.add_local_dir(
        DATA, remote_path="/opt/synthetic", copy=True, ignore=lambda path: path.name not in approved
    )
    OUT.mkdir(exist_ok=True, parents=True)
    with modal.enable_output(), modal.App("glint-neo-isolated").run() as app:
        image.build(app)
        print("Starting", "2 x H100" if args.gpu else "CPU", "in", workspace.name, flush=True)
        started = time.monotonic()
        sandbox = modal.Sandbox.create(
            "/usr/bin/tail",
            "-f",
            "/dev/null",
            app=app,
            image=image,
            workdir="/opt/neo",
            cpu=8,
            memory=131072 if args.gpu else 16384,
            region="eu",
            gpu="H100:2" if args.gpu else None,
            timeout=BUDGET if args.gpu else 300,
            block_network=True,
            volumes={
                ROOT: volume.with_mount_options(read_only=True),
                "/cached": server.cache.with_mount_options(read_only=True),
            },
        )
        print("Sandbox", sandbox.object_id, flush=True)
        try:
            cmd = "/opt/venv/bin/python -u -m neo_drive.isolated" + (" --gpu" if args.gpu else "")
            job = sandbox.exec("bash", "-c", cmd + " 2>&1", timeout=1070 if args.gpu else 260)
            for line in job.stdout:
                print(line, end="", flush=True)
            result = job.wait()
            if args.gpu:
                files = sandbox.exec("ls", "-1", "/tmp/neo-results")
                for name in files.stdout.read().splitlines():
                    if name.endswith((".npz", ".json")) and Path(name).name == name:
                        content = sandbox.filesystem.read_bytes("/tmp/neo-results/" + name)
                        (OUT / name).write_bytes(content)
                        print("Collected", name, len(content), flush=True)
            if result:
                raise SystemExit(result)
        finally:
            sandbox.terminate(wait=True)
            print("Terminated sandbox after", round(time.monotonic() - started, 1), "seconds", flush=True)


if __name__ == "__main__":
    main()
