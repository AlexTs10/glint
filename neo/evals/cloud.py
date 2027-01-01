"""Run one metered evaluation in a disposable, offline Modal function. No public endpoint."""

import argparse
import hashlib
import json
import math
import time
import uuid
from pathlib import Path

import modal

import server
from neo_drive.heads import Heads
from weights import REV, ROOT, volume

from .arena import TASKS as GAMES
from .identity import controller_digest
from .images import PYTHON, apps_image, cpu_image, extra_image, files, suites, verify_workspace

RESULTS = "glint-neo-eval-results"
HERE = Path("artifacts/evaluation")
SUITES = (
    "preflight",
    "office-controls",
    "extra-controls",
    "apps-controls",
    "apps-smoke",
    "idle",
    "duplex",
    "safety",
    "arena",
    "office",
    "extra",
    "apps",
    "operator",
    "sound",
    "text",
    "voice",
    "endpoints",
    "paired",
)
OFFLINE = {"text", "voice", "endpoints", "paired"}
CPU_ONLY = {"preflight", "idle", "office-controls", "extra-controls", "apps-controls", "apps-smoke"}
# Fixed limits for wall time. One call, no pool of idle warm containers.
GPU_HOURLY = (2 * 0.001192 + 8 * 0.0000131 + 128 * 0.00000222) * 3600
CPU_HOURLY = (4 * 0.0000131 + 12 * 0.00000222) * 3600


def worker(folder, seconds, names, quant, games, remaining_ids):
    # Serialized by value. No host files, profile or access token in this function.
    import os
    import subprocess
    import time
    from pathlib import Path

    root = Path("/reports") / folder
    try:
        root.mkdir()
    except FileExistsError:
        # A GPU preemption must not start a second copy of this paid trial.
        return 125
    env = {
        **os.environ,
        "PYTHONPATH": "/opt/neo",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PATH": "/opt/venv/bin:/usr/local/cuda/bin:" + os.environ["PATH"],
        "EVAL_CUTOFF": str(time.monotonic() + seconds - 35),
        "EVAL_OUT": str(root),
    }
    cmd = ["/opt/venv/bin/python", "-u", "-m", "evals.worker", "--quant", quant, *names]
    for game in games:
        cmd.extend(["--game", game])
    for uid in remaining_ids:
        cmd.extend(["--case-id", uid])
    return subprocess.run(cmd, env=env, cwd="/opt/neo", timeout=seconds - 10, check=False).returncode


def collect(folder, reports):
    out = HERE / folder
    out.mkdir(parents=True, exist_ok=True)
    for entry in reports.listdir("/" + folder, recursive=True):
        relative = Path(entry.path.lstrip("/"))
        if relative.parts[0] == folder:
            relative = relative.relative_to(folder)
        name = str(relative)
        if ".." in relative.parts or not name.endswith((".json", ".jsonl", ".log")):
            continue
        data = b"".join(reports.read_file(f"/{folder}/{name}"))
        # A writer can still be flushing a replaced file when collecting live results.
        if not data or b"\x00" in data:
            print("Pending volume flush", name, flush=True)
            continue
        try:
            if name.endswith(".json"):
                json.loads(data)
            elif name.endswith(".jsonl"):
                for line in data.splitlines():
                    json.loads(line)
        except ValueError:
            print("Pending complete JSON", name, flush=True)
            continue
        tmp = out / (name + ".download")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        tmp.replace(out / name)
        print("Collected", name, len(data), flush=True)


def active_heads(names):
    # The paired study measures stock on the same features immediately before
    # applying the original joint checkpoint. Keep it independent of live defaults.
    return Heads("glint", "glint") if "paired" in names else server.heads


def image_for(names, hearing="stock"):
    image = server.service_image
    if set(names) & {"extra", "extra-controls", "apps", "apps-controls", "apps-smoke"}:
        if len(names) != 1:
            raise ValueError("Additional app and document workers need separate invocations")
        image = apps_image() if names[0].startswith("apps") else extra_image()
    if set(names) & {
        "preflight",
        "idle",
        "duplex",
        "safety",
        "arena",
        "office",
        "office-controls",
        "operator",
        "sound",
    }:
        image = cpu_image()
    if "safety" in names or "endpoints" in names:
        image = files(
            image,
            "artifacts/safety/media",
            "/opt/neo/artifacts/safety/media",
            lambda p: p.suffix in ({".jpg", ".pcm", ".json"} if "safety" in names else {".pcm"}),
        )
    if set(names) & OFFLINE and set(names) - OFFLINE:
        raise ValueError("Use a separate, single-tenant job for offline grounding")
    if "paired" in names and len(names) != 1:
        raise ValueError("The paired resolution study runs independently")
    if set(names) & {"text", "voice", "paired"}:
        if "paired" in names:
            from .screenspot.paired import pack
        else:
            from .screenspot.stage import pack

        bundle = pack()
        image = image.add_local_file(bundle, "/opt/screenspot.tar", copy=True).run_commands(
            "mkdir -p /opt/neo/artifacts/screenspot/input && tar xf /opt/screenspot.tar -C /opt/neo/artifacts/screenspot/input && rm /opt/screenspot.tar"
        )
    image = suites(image)
    if set(names) & OFFLINE:
        # Install an evaluation-only callback before the HTTP listener. The live image is unchanged.
        image = image.run_commands(PYTHON + " -m evals.screenspot.native --install")
    if hearing == "fused":
        image = image.run_commands(PYTHON + " -m evals.hearing.live --install")
    return image.env(active_heads(names).environment())


def run(args):
    verify_workspace(args.workspace)
    reports = modal.Volume.from_name(RESULTS, create_if_missing=True, version=2)
    if args.collect:
        uuid.UUID(hex=args.collect)
        collect(args.collect, reports)
        return
    names, seconds = args.suites, args.seconds
    if len(set(names)) != len(names) or not names or not set(names) <= set(SUITES):
        raise ValueError(f"Choose one or more distinct suites from {SUITES}")
    if args.game and (names not in (["arena"], ["operator"]) or len(set(args.game)) != len(args.game)):
        raise ValueError("Select distinct games on a dedicated Arena worker")
    gpu = not set(names) & CPU_ONLY
    if not gpu and len(names) != 1:
        raise ValueError("Each CPU suite runs independently")
    if not 120 <= seconds <= (600 if names == ["preflight"] else 18000):
        raise ValueError("Invalid wall-clock budget")
    if gpu and not args.gpu:
        raise ValueError("This run bills two H100s. Use --gpu and set --seconds explicitly")
    if (args.gpu or args.exact_h100) and not gpu:
        raise ValueError("CPU tests never require GPU flags")
    if set(names) & {"paired", "sound"} and not args.exact_h100:
        raise ValueError("Run paired tests on matching GPUs with --exact-h100")
    if args.hearing != "stock" and (
        names != ["duplex", "safety"] or not args.exact_h100 or args.quant != "hybrid"
    ):
        raise ValueError(
            "Fused hearing requires the two isolated probes on exact H100s at hybrid precision"
        )
    hourly = GPU_HOURLY if gpu else CPU_HOURLY
    if names != ["preflight"] and (
        not math.isfinite(args.max_compute_usd) or args.max_compute_usd < hourly * seconds / 3600
    ):
        raise ValueError("The chosen runtime exceeds --max-compute-usd")
    folder = uuid.uuid4().hex
    out = HERE / folder
    out.mkdir(parents=True)
    started = time.time()
    heads = active_heads(names)
    run_info = {
        "suites": names,
        "limit_s": seconds,
        "quantization": args.quant,
        "hearing": args.hearing,
        "speech_head": heads.speech,
        "keyboard_head": heads.keyboard,
        "drive_sha256": controller_digest(),
        "checkpoint_sha256": hashlib.sha256(Path(server.head).read_bytes()).hexdigest(),
        "neo_code": server.CODE,
        "weights": REV,
        "gpu_count": 2 if gpu else 0,
        "rate_usd_hour": round(hourly, 5),
        "exact_h100": args.exact_h100,
        "games": args.game,
    }
    if args.continue_from:
        from .osworld.recover import todo

        run_info["remaining_ids"] = todo(args.continue_from, run_info)
    meta = out / "run.json"
    meta.write_text(json.dumps(run_info, indent=2))
    print("Run", folder, run_info, flush=True)
    app = modal.App("glint-neo-evaluation")
    mounts = {"/reports": reports}
    if gpu:
        mounts.update(
            {
                ROOT: volume.with_mount_options(read_only=True),
                "/cached": server.cache.with_mount_options(read_only=True),
            }
        )
    fn = app.function(
        image=image_for(names, args.hearing),
        serialized=True,
        include_source=False,
        max_containers=1,
        min_containers=0,
        single_use_containers=True,
        retries=0,
        timeout=seconds,
        cpu=(8.0, 8.0) if gpu else (2.0, 4.0),
        memory=(131072, 131072) if gpu else (6144, 12288),
        block_network=True,
        restrict_modal_access=True,
        volumes=mounts,
        gpu=("H100!:2" if args.exact_h100 else "H100:2") if gpu else None,
    )(worker)
    with modal.enable_output(), app.run(detach=True) as deployed:
        run_info["app_id"] = deployed.app_id
        run_info["prepare_s"] = round(time.time() - started, 1)
        meta.write_text(json.dumps(run_info, indent=2))
        t = time.monotonic()
        subprocess_status = fn.remote(
            folder, seconds, names, args.quant, args.game, run_info.get("remaining_ids", [])
        )
        run_info.update(call_s=round(time.monotonic() - t, 1), returncode=subprocess_status)
        meta.write_text(json.dumps(run_info, indent=2))
    collect(folder, reports)
    if subprocess_status:
        raise SystemExit(subprocess_status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--collect")
    parser.add_argument(
        "--continue-from", type=Path, help="Local output directory for an interrupted desktop trial"
    )
    parser.add_argument("--game", action="append", choices=tuple(GAMES), default=[])
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--max-compute-usd", type=float, default=0)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--exact-h100", action="store_true", help="Decline automatic H200 upgrades")
    parser.add_argument("--quant", choices=["hybrid", "int4"], default="hybrid")
    parser.add_argument("--hearing", choices=["stock", "fused"], default="stock")
    parser.add_argument("suites", nargs="*")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
