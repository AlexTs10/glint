"""Reserve a single sandbox. CPU preflight is the default. --gpu runs both benchmarks."""

import argparse
import json
import os
import time
from pathlib import Path

import modal

import server
from neo_drive.fixtures import load
from weights import ROOT, volume

DATA = Path("artifacts/synthetic")
OUT = Path("artifacts/results")
REPORTS = "glint-neo-study-results"
# Hard wall time including startup. Main program also exits well before this deadline.
BUDGET = 1140


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--int4-only", action="store_true", help="Run the independent INT4 comparison")
    parser.add_argument(
        "--seconds", type=int, default=BUDGET, help="Hard sandbox budget including cold start"
    )
    parser.add_argument("--workspace", required=True, help="Expected Modal billing workspace")
    args = parser.parse_args()
    if not 120 <= args.seconds <= BUDGET or (args.int4_only and not args.gpu):
        parser.error("Use --gpu for INT4 and a budget of 120 to 1140 seconds")
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    if workspace.name != args.workspace or any(
        name in os.environ
        for name in ("NEO_DUPLEX_HEAD", "NEO_DRIVE_CHECKPOINT", "NEO_SPEECH_HEAD", "NEO_KEYBOARD_HEAD")
    ):
        raise ValueError("Check billing workspace and unset all Neo head settings")
    rows = load(DATA)
    approved = {"manifest.json", "screen.jpg", "result.jpg", "train.jsonl", "test.jsonl"}
    approved.update(row["wav"] for row in rows)
    files = list(DATA.iterdir())
    if {p.name for p in files} != approved or any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError("Use a fresh synthetic fixture directory")
    image = server.image.add_local_dir(
        DATA, remote_path="/opt/synthetic", copy=True, ignore=lambda path: path.name not in approved
    )
    if args.int4_only:
        from neo_drive.training import load as validate

        folder = OUT if (OUT / "duplex.npz").exists() else Path(__file__).parent / "checkpoints"
        comparison = folder / "duplex.npz"
        joint = folder / "joint.npz"
        if joint.is_file():
            import numpy as np

            plain, combined = validate(comparison), validate(joint)
            if all(np.array_equal(plain[k], combined[k]) for k in ("weight", "bias", "busy")):
                comparison = joint
        validate(comparison)
        image = image.add_local_file(comparison, "/opt/compare.npz", copy=True)
    OUT.mkdir(exist_ok=True, parents=True)
    with modal.enable_output(), modal.App("glint-neo-isolated").run() as app:
        image.build(app)
        volumes = {
            ROOT: volume.with_mount_options(read_only=True),
            "/cached": server.cache.with_mount_options(read_only=True),
        }
        # A workstation going offline must not take the only copy of a completed benchmark with it.
        remote = f"/reports/{app.app_id}"
        if args.gpu:
            volumes["/reports"] = modal.Volume.from_name(REPORTS, create_if_missing=True, version=2)
            print(
                f"Recover saved results with: modal volume get {REPORTS} {app.app_id} artifacts/{app.app_id}",
                flush=True,
            )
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
            timeout=args.seconds if args.gpu else 300,
            block_network=True,
            volumes=volumes,
            env={"NEO_STUDY_OUTPUT": remote} if args.gpu else {},
        )
        print("Sandbox", sandbox.object_id, flush=True)
        hardware = []
        try:
            cmd = "/opt/venv/bin/python -u -m neo_drive.isolated" + (" --gpu" if args.gpu else "")
            if args.int4_only:
                cmd += " --int4-only"
            if args.gpu:
                info = sandbox.exec("nvidia-smi", "--query-gpu=name", "--format=csv,noheader")
                hardware = info.stdout.read().strip().splitlines()
                print("Assigned GPUs", hardware, flush=True)
            # Subtract time actually spent starting the container and reserve time to save results.
            remaining = int(args.seconds - (time.monotonic() - started))
            if args.gpu and remaining < 30:
                raise TimeoutError("Insufficient time left after startup")
            if args.gpu:
                cmd += f" --budget {remaining - 18}"
            job = sandbox.exec("bash", "-c", cmd + " 2>&1", timeout=remaining - 8 if args.gpu else 260)
            for line in job.stdout:
                print(line, end="", flush=True)
            result = job.wait()
            if args.gpu:
                listing = sandbox.exec("ls", "-1", remote)
                for name in listing.stdout.read().splitlines():
                    if name.endswith((".npz", ".json")) and Path(name).name == name:
                        content = sandbox.filesystem.read_bytes(remote + "/" + name)
                        (OUT / name).write_bytes(content)
                        print("Collected", name, len(content), flush=True)
            if result:
                raise SystemExit(result)
        finally:
            sandbox.terminate(wait=True)
            elapsed = round(time.monotonic() - started, 1)
            print("Terminated sandbox after", elapsed, "seconds", flush=True)
            if args.gpu:
                suffix = "int4" if args.int4_only else "full"
                (OUT / f"hardware-{suffix}.json").write_text(
                    json.dumps({"gpus": hardware, "seconds": elapsed})
                )


if __name__ == "__main__":
    main()
