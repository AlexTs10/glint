"""Exercise the actual Modal routing and handshake on a short-lived CPU endpoint."""

import asyncio
import json
import platform
import subprocess
import time
from pathlib import Path

import modal

app = modal.App("neo-transport-check")


@app.function(
    image=modal.Image.debian_slim(python_version="3.12")
    .pip_install("aiohttp==3.13.3", "numpy", "pillow")
    .add_local_dir(
        Path(__file__).parent / "neo_drive",
        remote_path="/root/neo_drive",
        ignore=lambda p: p.suffix != ".py",
    ),
    region="eu",
    routing_region="eu-west",
    cpu=1,
    timeout=120,
    max_containers=1,
    scaledown_window=4,
)
@modal.concurrent(max_inputs=4)
@modal.web_server(18710, startup_timeout=45, requires_proxy_auth=True)
def echo():
    subprocess.Popen(
        [
            "python",
            "-c",
            """
from aiohttp import web
from neo_drive.web import application
from neo_drive.protocol import Signal, Decision

class Fixture:
    def __init__(self):
        self.chunks = 0

    def prepare(self, frame):
        pass

    def hear(self, blocks):
        return [self._hear(b) for b in blocks]

    def _hear(self, block):
        self.chunks += 1
        return Signal((1,0,0,0) if self.chunks == 1 else (0,1,0,0), 0.0, 1.0, 0)

    def decode(self, frame, job, rollback):
        if job.voice:
            return Decision("action", action={"action": "screenshot"})
        return Decision("done", "Complete")

    def close(self):
        pass

app = application(Fixture, {"ready": True, "architecture": "Skydive-Neo-OSS", "tp_size": 2})
web.run_app(app, host="0.0.0.0", port=18710, access_log=None)
""",
        ]
    )


async def verify(remote):
    from aiohttp import ClientSession

    from connect import proxy_token, ready
    from neo_drive.protocol import HEADER, STRIDE
    from neo_drive.session import AFTER

    async with ClientSession() as client:
        async with client.get(remote + "/health", allow_redirects=False) as response:
            if response.status not in (401, 403):
                raise RuntimeError(f"Unexpected unauthenticated status {response.status}")
        async with proxy_token() as auth:
            await ready(client, remote, auth)
            started = time.monotonic()
            async with client.ws_connect(remote + "/v1/drive", headers=auth, compress=0) as ws:
                assert (await ws.receive_json(timeout=10))["type"] == "ready"
                print("Authenticated websocket handshake (ms)", round(1000 * (time.monotonic() - started)))
                start = time.monotonic()
                await ws.send_bytes(HEADER.pack(b"F", 1) + AFTER.pack(0) + b"\xff\xd8frame")
                for i in range(1, 4):
                    await ws.send_bytes(HEADER.pack(b"A", i) + bytes(STRIDE * 2))
                while True:
                    event = await ws.receive_json(timeout=10)
                    if event["type"] == "action":
                        print(
                            "Synthetic action, including uplink and downlink (ms)",
                            round(1000 * (time.monotonic() - start)),
                        )
                        await ws.send_json(
                            {"type": "result", "epoch": 0, "id": 1, "frame": 1, "status": "observed"}
                        )
                        await ws.send_bytes(HEADER.pack(b"F", 2) + AFTER.pack(1) + b"\xff\xd8result")
                    if event["type"] == "done":
                        break
            if platform.system() == "Darwin":
                grant = json.dumps(
                    {"url": remote.replace("https://", "wss://") + "/v1/drive", "headers": auth}
                )
                await ready(client, remote, auth)
                proc = await asyncio.create_subprocess_exec(
                    "artifacts/transport-check", stdin=asyncio.subprocess.PIPE
                )
                try:
                    await asyncio.wait_for(proc.communicate(grant.encode()), 30)
                    if proc.returncode:
                        raise RuntimeError("Swift transport check failed")
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
    print("Private transport passed. Temporary token revoked.")


if __name__ == "__main__":
    if platform.system() == "Darwin":
        Path("artifacts").mkdir(exist_ok=True)
        subprocess.run(
            [
                "swiftc",
                "-parse-as-library",
                "mac/Sources/DriveCore/Transport.swift",
                "mac/Sources/DriveCore/Wire.swift",
                "mac/Checks/TransportCheck.swift",
                "-o",
                "artifacts/transport-check",
            ],
            check=True,
        )
    with modal.enable_output(), app.run():
        asyncio.run(verify(echo.get_web_url().rstrip("/")))
