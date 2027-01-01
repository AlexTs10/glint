"""Create one CPU-only disposable worker. Expose only the local Drive port over stdio."""

import argparse
import asyncio
import contextlib
import json
import socket
import subprocess
import tarfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

from .prepare import ROOT
from .relay import CHUNK, SIZE, pipe

IMAGE = "glint-osworld-office:v1"
REPORT = "/reports/osworld.json"


def model_port(url):
    address = urlsplit(url)
    if not (
        address.hostname == "127.0.0.1"
        and address.scheme in ("http", "ws")
        and address.path == "/v1/drive"
        and address.port
        and not address.username
        and not address.password
        and not address.query
        and not address.fragment
    ):
        raise ValueError("Expected http://127.0.0.1:<port>/v1/drive")
    return address.port


def files():
    for name in ("__init__", "backend", "controller", "fixtures", "protocol", "session", "turns"):
        yield Path(f"neo_drive/{name}.py")
    yield Path("evals/__init__.py")
    yield Path("evals/hearing/__init__.py")
    yield Path("evals/hearing/observe.py")
    for name in ("__init__", "__main__", "drive", "office", "prepare", "scoring", "relay"):
        yield Path(f"evals/osworld/{name}.py")
    bundle = ROOT / "bundle"
    yield bundle / "manifest.json"
    yield bundle / "inventory.json"
    yield bundle / "scorers/LICENSE"
    for metric in ("metrics/table", "metrics/slides", "metrics/utils", "color_utils"):
        yield bundle / f"scorers/desktop_env/evaluators/{metric}.py"
    for row in json.loads((bundle / "manifest.json").read_text()):
        ext = Path(row["filename"]).suffix
        for filename in ("input" + ext, "reference" + ext, "prompt.wav"):
            yield bundle / row["id"] / filename


@contextlib.contextmanager
def worker():
    container = subprocess.check_output(
        [
            "docker",
            "create",
            "--pull=never",
            "--network=none",
            "--init",
            "--memory=4g",
            "--cpus=2",
            "--security-opt=no-new-privileges",
            "--pids-limit=384",
            "--shm-size=256m",
            IMAGE,
            "sleep",
            "43200",
        ],
        text=True,
    ).strip()
    try:
        # Send only reviewable code and fixture files. No bind mounts, environment or home directory.
        with subprocess.Popen(["docker", "cp", "-", container + ":/work"], stdin=subprocess.PIPE) as copier:
            with tarfile.open(fileobj=copier.stdin, mode="w|") as archive:
                for file in files():
                    if file.is_symlink() or not file.is_file() or file.is_absolute() or ".." in file.parts:
                        raise ValueError(f"Invalid staged file {file}")
                    archive.add(file, recursive=False)
            copier.stdin.close()
            if copier.wait():
                raise RuntimeError("Copy to sandbox failed")
        subprocess.run(["docker", "start", container], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["docker", "exec", container, "chmod", "700", "/work/artifacts"], check=True)
        yield container
    finally:
        subprocess.run(["docker", "rm", "-f", container], check=True, stdout=subprocess.DEVNULL)


def forward(relay, port):
    while command := relay.stdout.readline():
        if command != b"connect\n":
            raise ValueError("Unexpected relay message")
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        except OSError:
            # Signal EOF promptly and drain this handshake, preserving framing for the next trial.
            relay.stdin.write(SIZE.pack(0))
            relay.stdin.flush()
            while size := SIZE.unpack(relay.stdout.read(SIZE.size))[0]:
                if size > CHUNK or len(relay.stdout.read(size)) != size:
                    raise ValueError("Invalid relay handshake") from None
            continue
        with sock:
            sock.settimeout(None)
            pipe(sock, relay.stdout, relay.stdin)


def execute(port, out, ids, limit, steps, seconds, fail_fast, scripted=False):
    with worker() as container:
        cmd = [
            "docker",
            "exec",
            container,
            "python",
            "-m",
            "evals.osworld",
            "--isolated",
            "--url",
            "http://127.0.0.1:18710/v1/drive",
            "--out",
            REPORT,
            "--steps",
            str(steps),
            "--seconds",
            str(seconds),
        ]
        for uid in ids:
            cmd += ["--id", uid]
        if limit is not None:
            cmd += ["--limit", str(limit)]
        if fail_fast:
            cmd.append("--fail-fast")
        with subprocess.Popen(
            ["docker", "exec", "-i", container, "python", "-m", "evals.osworld.relay"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as relay:
            try:
                if relay.stdout.readline() != b"ready\n":
                    raise RuntimeError("Relay failed to start")
                tunnel = threading.Thread(target=forward, args=(relay, port), daemon=True)
                tunnel.start()
                attempt = subprocess.run(cmd, check=False)
                out.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["docker", "cp", f"{container}:{REPORT}", str(out)], check=True)
                if scripted:
                    report = json.loads(out.read_text())
                    report["benchmark"] = "scripted_sandbox_control_only"
                    out.write_text(json.dumps(report, indent=2) + "\n")
                attempt.check_returncode()
            finally:
                relay.terminate()
                relay.wait(timeout=10)


async def smoke(out):
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    from neo_drive.session import Session

    from .smoke import Scripted

    commands = iter((Scripted.transpose(), Scripted.noop()))

    async def drive(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await Session(ws, next(commands)).run()
        return ws

    app = web.Application()
    app.router.add_get("/v1/drive", drive)
    async with TestServer(app, host="127.0.0.1") as server:
        await asyncio.to_thread(
            execute, server.port, out, ["eb03d19a", "73c99fb9"], None, 25, 60, True, True
        )
    report = json.loads(out.read_text())
    if [r.get("reward") for r in report["results"]] != [1, 0]:
        raise RuntimeError("Expected one completed transpose and one unchanged presentation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--url")
    source.add_argument("--smoke", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--id", action="append", default=[])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--fail-fast", action="store_true")
    args = parser.parse_args()
    if args.smoke:
        asyncio.run(smoke(args.out))
    else:
        execute(
            model_port(args.url), args.out, args.id, args.limit, args.steps, args.seconds, args.fail_fast
        )


if __name__ == "__main__":
    main()
