"""Inside the sealed Linux worker. Start one server for all interactive tests and then stop."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from urllib.request import urlopen

from neo_drive.isolated import stop

BASE = "http://127.0.0.1:18710"
OUT = Path(os.environ.get("EVAL_OUT", "/tmp/glint-eval"))
PYTHON = "/opt/eval/bin/python"


def preflight():
    script = """
import asyncio
from evals.arena import DEFAULT_ARENA
from evals.arena.environment import chromium,isolated_page,setup
from evals.duplex.fixtures import load
from evals.osworld.office import require_isolated,sandbox
from evals.osworld.prepare import ROOT
from evals.osworld.scoring import load as load_office
from pathlib import Path
from tempfile import TemporaryDirectory
async def web():
    async with chromium() as browser, isolated_page(browser,DEFAULT_ARENA,lambda _:None) as (page,errors):
        prompt = await setup(page,DEFAULT_ARENA,'stop',None)
        print("Arena Chromium",browser.version, len(prompt),errors)
        assert not errors and prompt
asyncio.run(web())
print("Duplex fixtures",len(load()))
require_isolated()
bundle=ROOT/'bundle'
rows,metrics=load_office(bundle)
for domain in sorted({r['domain'] for r in rows}):
    row=next(r for r in rows if r['domain']==domain)
    with TemporaryDirectory() as tmp:
        src=bundle/row['id']/('input'+Path(row['filename']).suffix)
        with sandbox(src,row['filename']) as desk:
            frame=desk.observe()
            print(domain,"JPEG",len(frame),flush=True)
            assert frame.startswith(b'\\xff\\xd8')
print("Worker passed all CPU checks")
"""
    subprocess.run([PYTHON, "-u", "-c", script], check=True)


def left():
    return float(os.environ["EVAL_CUTOFF"]) - time.monotonic()


def command(name, games=(), cases=()):
    key, extra = {
        "office": ("osworld", ["--isolated", "--steps", "100", "--seconds", "95"]),
        "extra": ("osworld", ["--isolated", "--extra", "--steps", "100", "--seconds", "95"]),
        "apps": ("osworld", ["--isolated", "--apps", "--steps", "100", "--seconds", "95"]),
        "arena": ("arena.run", []),
        "operator": ("arena.run", ["--operator-start"]),
        "sound": ("arena.sound_study", []),
        "safety": ("safety", []),
        "duplex": ("duplex", []),
    }[name]
    if games:
        if name not in ("operator", "arena"):
            raise ValueError("Game filter requires an Arena run")
        extra.extend(["--tasks", *games])
    if cases:
        if key != "osworld":
            raise ValueError("Case selection is only valid for a desktop run")
        for uid in cases:
            extra.extend(["--id", uid])
    return [
        PYTHON,
        "-u",
        "-m",
        "evals." + key,
        "--url",
        BASE + "/v1/drive",
        "--out",
        str(OUT / (name + ".json")),
        *extra,
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--quant", required=True)
    parser.add_argument("--game", action="append", default=[])
    parser.add_argument("--case-id", action="append", default=[])
    parser.add_argument("suites", nargs="+")
    args = parser.parse_args()
    start = time.monotonic()
    if args.suites == ["apps-smoke"]:
        code = (
            "import json;from evals.osworld.app_desktop import smoke;"
            "print(json.dumps(smoke(), allow_nan=False))"
        )
        data = subprocess.check_output([PYTHON, "-c", code], timeout=max(1, left()))
        (OUT / "apps-smoke.json").write_text(json.dumps(json.loads(data), indent=2) + "\n")
        return 0
    if args.suites in (["office-controls"], ["extra-controls"], ["apps-controls"]):
        name = args.suites[0]
        cmd = [
            PYTHON,
            "-u",
            "-m",
            "evals.osworld",
            "--control",
            "--isolated",
            "--out",
            str(OUT / (name + ".json")),
        ]
        if name == "extra-controls":
            cmd.append("--extra")
        if name == "apps-controls":
            cmd.append("--apps")
        return subprocess.run(cmd, check=False, timeout=max(1, left())).returncode
    if args.suites == ["preflight"]:
        preflight()
        (OUT / "preflight.json").write_text(json.dumps({"ok": True, "seconds": time.monotonic() - start}))
        return 0
    if args.suites == ["idle"]:
        # A full passive score for every ladder, with no inference or desktop connection.
        cmd = [PYTHON, "-u", "-m", "evals.arena.run", "--idle", "--out", str(OUT / "idle.json")]
        return subprocess.run(cmd, check=False, timeout=max(1, left())).returncode
    info = {
        "suites": args.suites,
        "status": {},
        "quantization": args.quant,
        "hardware": subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], text=True
        ).splitlines(),
    }

    def save():
        info["runtime_s"] = round(time.monotonic() - start, 2)
        (OUT / "worker.json").write_text(json.dumps(info, indent=2))

    save()
    print("Hardware", info["hardware"], flush=True)
    if len(info["hardware"]) != 2:
        raise RuntimeError("Two GPUs required")
    with tarfile.open("/cached/sm90-cu128.tar") as archive:
        archive.extractall("/root", filter="data")
    for path in Path("/cached").glob("qwen4_*"):
        shutil.copytree(path, Path("/kernels") / path.name, dirs_exist_ok=True)
    info["cache_s"] = round(time.monotonic() - start, 2)
    offline = bool({"text", "voice", "endpoints", "paired"} & set(args.suites))
    env = dict(os.environ, OSWORLD_VIS_LRU_CAP="32")
    if offline:
        env["NEO_EVALUATE_OFFLINE"] = ",".join(args.suites)
        env["NEO_EVALUATE_QUANT"] = args.quant
    cmd = [
        sys.executable,
        "-u",
        "serve.py",
        "--arch",
        "oss",
        "--tp",
        "2",
        "--quant",
        args.quant,
        "--host",
        "127.0.0.1",
        "--port",
        "18710",
    ]
    p = subprocess.Popen(cmd, env=env, start_new_session=True)
    try:
        while left() > 0:
            if p.poll() is not None:
                raise RuntimeError("TP server exited during evaluation")
            if offline and (OUT / "offline-status.json").is_file():
                return int(json.loads((OUT / "offline-status.json").read_text())["returncode"])
            try:
                with urlopen(BASE + "/health", timeout=1) as r:
                    health = json.load(r)
                    if health.get("ready"):
                        break
            except OSError:
                time.sleep(0.5)
            if not offline and time.monotonic() - start > 720:
                raise TimeoutError("GPU startup did not complete")
        else:
            raise TimeoutError("GPU budget reached")
        if offline:
            raise RuntimeError("Offline hook skipped")
        info["ready_s"] = round(time.monotonic() - start, 2)
        print("Warm engine", info["ready_s"], flush=True)
        save()
        for name in args.suites:
            if left() < 10 or p.poll() is not None:
                return 124
            print("Starting", name, "with", int(left()), "seconds left", flush=True)
            t = time.monotonic()
            try:
                code = subprocess.run(
                    command(name, args.game, args.case_id), timeout=max(1, left() - 3), check=False
                ).returncode
            except subprocess.TimeoutExpired:
                code = 124
            used = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], text=True
            )
            info["status"][name] = {
                "returncode": code,
                "elapsed_s": round(time.monotonic() - t, 2),
                "memory_mib": [int(v) for v in used.splitlines()],
            }
            print("Completed", name, info["status"][name], flush=True)
            save()
            if code and name in {"duplex", "safety"}:
                # Don't keep billing through additional suites with a broken transport.
                return code
        return int(any(s["returncode"] for s in info["status"].values()))
    finally:
        stop(p)
        save()
        print("Stopped TP workers", info["runtime_s"], flush=True)


if __name__ == "__main__":
    sys.exit(main())
